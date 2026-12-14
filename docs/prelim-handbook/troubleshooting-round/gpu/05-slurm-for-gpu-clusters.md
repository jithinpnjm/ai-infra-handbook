---
id: "tr-gpu-05"
title: "Slurm for GPU clusters"
sidebar_label: "5. Slurm for GPU clusters"
sidebar_position: 5
description: "Slurm architecture and installation, GPU scheduling with GRES and MIG, job submission, multi-node training launch, operations with drain and reason codes, with console troubleshooting cases."
---

# Slurm for GPU clusters

Many GPU clusters do not run Kubernetes for training. They run Slurm. Slurm is a workload manager. It decides which jobs run on which servers, and it keeps a record of who used what. This chapter teaches Slurm from the ground up. It covers how the parts fit together, how GPUs are handed to a job, how a job starts across many servers, and how an operator keeps nodes healthy. Each part starts with plain definitions. Then it gives the theory and the depth an interview round asks for.

## 6.13 Slurm architecture and installation

### Basics before you start

In simple words, a GPU cluster is many servers that many people share. Slurm is the program that decides who gets which servers, and when. A server in the cluster is called a node. A job is a request for resources, such as two nodes with eight GPUs each for twelve hours. A partition is a named group of nodes, such as `gpu` or `cpu`, so users can ask for a group by one short name.

Slurm works like a ticket queue at a busy counter. You hand in a request. It waits until everything you asked for is free at the same time. Then it starts the whole job at once. This is called gang scheduling. All the pieces of a job start together, or none of them start.

Slurm runs as a few background programs. A background program is a daemon. A daemon is a program that runs without a user at the keyboard. The main Slurm daemons are these.

- `slurmctld`, the controller. It holds the queue and makes the placement decisions.
- `slurmd`, the node agent. One copy runs on each compute node. It starts and watches the job's processes.
- `slurmdbd`, the accounting daemon. It writes job history into a database.

Munge is a small service that proves who sent a request. Every node holds the same secret key, and munge uses that key to sign and check the proof.

A tiny example makes this concrete. A user runs `sbatch train.sh` and asks for two nodes. The job waits in the state `PENDING`, which means it is queued and has no servers yet. When two nodes are free, the job moves to `RUNNING`. When it ends, its record goes to the database. The user reads that record with `sacct`.

Some words in this part come up again and again. A cgroup is a Linux feature that groups processes and limits what they can use, such as CPU, memory and devices. The prolog is a script that runs on a node before a job starts. The epilog runs after the job ends. The state of a node, such as `idle`, `alloc`, `drain` or `down`, tells you whether the scheduler can use it.

### 2. The daemons

![Slurm and GPUs: how a job gets its GPUs](/img/tr/gpu-05/01-slurm-gpus.jpg)

*Figure 6.13.1. Slurm daemons, gres.conf with AutoDetect, srun --gres and cgroup device isolation.*

When a job is stuck, the first question is which daemon is involved. Slurm is a small set of cooperating daemons, which are background services that each do one job. Learn their names and responsibilities, because every later part assumes you know them. The diagram below shows where each one sits and which ones talk to which.

`slurmctld`, the controller. This is the single brain of the cluster, listening on port 6817 by default. It holds the authoritative in-memory state of every node, partition, job and reservation. It runs the scheduling algorithms, decides allocations, tells compute nodes what to launch, and notices when nodes stop responding. Think of it as the API server, scheduler and controller-manager of Kubernetes combined in one process. Because so much state sits in one process, much of its work is serialised behind internal locks. That is the root cause of the "controller overloaded" failures in the failure list below. You can run more than one `slurmctld` for high availability, but only one is active at a time (section 5).

`slurmd`, the node agent. You get one per compute node, listening on port 6818. It registers the node with the controller, reporting CPUs, memory, GPUs and uptime. It answers health pings, and it launches and supervises job processes on request. It also runs the prolog and epilog scripts that prepare and clean the node before and after jobs. When the controller stops hearing from a `slurmd` for longer than `SlurmdTimeout`, it marks the node DOWN. A DOWN node is not offered to new jobs until someone or something brings it back.

`slurmstepd`, the step daemon. When a job step starts on a node, `slurmd` forks a `slurmstepd` first. That process starts and watches your program. This is where the work happens: tracking processes through cgroups, applying limits, setting up the task environment, forwarding standard output, and collecting per-step usage. Take a job allocated across 16 nodes. Each step of that job therefore runs 16 of these processes, one per node. When `srun` starts tasks, it talks directly to the allocated nodes' daemons. The controller is involved only to create the allocation. That design is why a job can launch thousands of tasks quickly without overwhelming the controller.

`slurmdbd`, the accounting daemon. Slurm runs without it, but you need it in practice. It sits between `slurmctld` (and the query tools) and a MariaDB or MySQL database, on port 6819. It stores job history, the account and user hierarchy, usage totals, and the limits and QoS definitions that accounting-based policy depends on. Features you might think of as core scheduling require accounting. These include fairshare priority, per-user or per-account limits, QoS, and usage reports with `sacct` and `sreport`. Keeping the database behind a separate daemon is deliberate, because a slow SQL query then cannot stall the scheduling loop. If the database or `slurmdbd` is down for a while, `slurmctld` queues the records it has to write and replays them later, up to a memory limit.

`slurmrestd`, the REST API. This is an optional gateway that exposes Slurm over HTTP with JSON. It is authenticated by JWT or munge. Use it for portals, orchestration and integrations that should not shell out to command-line tools. You will meet it with Slinky and with web front ends. It is always version-matched to the controller, so upgrade it with the controller.

`sackd` and login nodes. On newer versions, a small daemon called `sackd` can run on login or submit nodes. It provides authentication and configuration from the controller, without a local copy of `slurm.conf`. That keeps login nodes from drifting out of step with the rest of the cluster.

munge, not part of Slurm but required by default. This is an authentication service that every node runs. It creates and validates credentials that prove which user and group sent a request, using a key shared by all nodes. Without munge running, almost nothing in Slurm can talk to anything else.

The command-line tools (`sbatch`, `srun`, `salloc`, `squeue`, `sinfo`, `scancel`, `scontrol`, `sacct`, `sacctmgr`, `sreport`, `sdiag`) are all clients. They speak the same RPC protocol to the daemons. An RPC is a remote procedure call, a request sent over the network that waits for an answer. A login node needs nothing special beyond the client tools, a valid `slurm.conf` (or configless access) and munge.

### How it fails (installation and early operation)

Something will go wrong during your first install, and you need a path to follow when it does. The failures below each give you the symptom, the cause, how to diagnose it, and the fix. Each one is a real pattern from first installs, so read them even if your install goes smoothly.

#### 1. "Invalid authentication credential" or "Unable to contact slurm controller"

Every command fails straight away. `slurmd` cannot register, and the logs show munge errors such as `Rewound credential` or `Invalid credential`. The cause can be different munge keys, clock skew over a few minutes, `munged` not running, or wrong permissions on `/etc/munge` or `/run/munge`. To diagnose it, check `systemctl status munge`, and run `munge -n | unmunge` locally and across nodes. Compare `md5sum /etc/munge/munge.key` on each node, and check `chronyc tracking`. The fix is to redistribute the key, correct the permissions, and fix time sync. Then restart munge, and then Slurm.

#### 2. Node shows `invalid`, `drain` with "Low RealMemory" or "Low socket*core*thread count"

Picture a new node that the controller accepts for a few seconds and then pulls out of service. The controller has compared what the node reported with what the configuration promised, and the two did not match. Nothing is broken in the node itself. The problem is the gap between the blueprint and the building, and closing that gap is the job of the checks below.

The node registers and then drains straight away. The node line in `slurm.conf` does not match what `slurmd` discovers. Possible causes are BIOS settings, hyperthreading toggled, memory modules removed, or a GPU missing. Run `slurmd -C` on the node and compare the output with `scontrol show node`, then check the `Reason`. Correct the node definition, or the hardware. Then run `scontrol reconfigure`, followed by `scontrol update nodename=gpu01 state=resume`.

#### 7. "Socket timed out on send/recv operation" and a sluggish controller: RPC overload

Commands hang or fail intermittently. `squeue` takes seconds, and the log warns about an RPC backlog. The causes include polling loops, such as users or monitors running `squeue` every second from hundreds of clients. Very high job counts, a too small `MaxJobCount`, accounting back-pressure, a slow `StateSaveLocation`, or thousands of short jobs can also cause it. Each of these adds requests to a controller that serves them one lock at a time.

A useful habit here is to measure before you change anything. The diagnostic counters tell you which kind of request is piling up, and that tells you whether the fix belongs to the users, the monitoring tools or the controller settings. Raising a limit without that information only moves the queue to a different place.

Run `sdiag`. Look at "Remote Procedure Call statistics by message type" and by user, and check the scheduler cycle times. Then throttle and cache the polling. Use `sacct` instead of `squeue` for history, use `squeue --noheader` sparingly, and use exporters that poll once. Set `RPC rate limiting` where available, and raise limits only after you have found the source. This is the first failure to expect at scale, so treat the controller as a shared service with an API budget.

### Common mistakes (part 6.13)

- Turning on accounting enforcement before the account tree exists. Every user without an association is then rejected, and the whole cluster looks broken.
- Copying an old `slurm.conf` that still uses removed or deprecated names, such as `ControlMachine` or `FastSchedule`.
- Writing the `NodeName` line from a guess instead of running `slurmd -C` on the real node.
- Installing munge with different keys on different nodes, or letting clocks drift. Test munge first, before anything else.
- Upgrading `slurmctld` before `slurmdbd`. The upgrade order is database, then controller, then compute nodes.
- Running `slurmctld -c` in production to clear an error. That flag deletes every queued and running job.

### Checkpoint questions (20)

<details>
<summary>2. What does `slurmctld` (port `6817`) do, and why can it become a bottleneck at scale?</summary>

`slurmctld` is the single central brain of the cluster, and it listens on port `6817`. It holds all node, partition and job state in memory. It runs the scheduling and backfill loops, and it processes every submit, query (`squeue`, `sinfo`) and state-change RPC. Much of its state mutation is serialized behind internal locks. That is why polling storms, such as `squeue` in tight loops, or tens of thousands of short jobs can saturate its RPC threads. You can see that saturation in `sdiag`.
</details>

<details>
<summary>8. What three prerequisites does `munge` require across every node in the cluster, and how do you test it?</summary>

Three prerequisites apply to every node. First, all nodes need an identical secret key at `/etc/munge/munge.key`, with mode `0400` and owned by `munge`. This covers every controller, login, database and compute node. Second, the numeric UIDs and GIDs must match, because munge encodes them. Every user and system account, such as `slurm` and `munge`, needs the exact same UID and GID everywhere. Third, clocks must agree within munge's TTL window, which is 5 minutes by default, through `chrony` or `ntp`. Test locally with `munge -n | unmunge`, and across nodes with `munge -n | ssh node1 unmunge`.
</details>

<details>
<summary>10. Why must you run `slurmd -C` on a physical compute node before writing its `NodeName` line in `slurm.conf`?</summary>

`slurmd -C` probes the node's real hardware. It prints the exact `CPUs`, `Boards`, `SocketsPerBoard`, `CoresPerSocket`, `ThreadsPerCore` and `RealMemory` values that `slurmd` will report at registration. If `slurm.conf` declares more RAM or cores than `slurmd` detects at startup, `slurmctld` refuses to schedule onto the node. It drains the node with state `invalid`, and the reason is `Low RealMemory` or `Low socket*core*thread count`. Set `RealMemory` slightly below the `slurmd -C` total, or use `MemSpecLimit`, to leave headroom for the OS.
</details>

<details>
<summary>14. What do `ConstrainCores=yes`, `ConstrainRAMSpace=yes`, and `ConstrainDevices=yes` in `cgroup.conf` do?</summary>

`ConstrainCores=yes` pins the job step to its allocated CPU cores through the `cpuset` cgroup controller. `ConstrainRAMSpace=yes` enforces the job's requested memory limit (`--mem`) through the `memory` cgroup controller. A runaway process then triggers a cgroup OOM kill, instead of crashing the whole node. `ConstrainDevices=yes` uses the `devices` cgroup controller, or an eBPF device filter under cgroup v2, to hide unallocated `/dev/nvidia*` GPUs. For example, a job that asks for 2 GPUs on an 8-GPU node can only access its 2 assigned GPUs.
</details>

<details>
<summary>18. How do you diagnose an RPC storm or sluggish `slurmctld` controller using `sdiag` (*Supercomputers for Linux SysAdmins*)?</summary>

Run `sdiag` and inspect three things. First, check the `Agent queue size` and the server thread count, comparing the thread count against its maximum. Second, check the scheduler and backfill cycle times, which show how many microseconds or seconds each pass takes. Third, check the `Remote Procedure Call statistics by message type`, such as `REQUEST_PARTITION_INFO` or `REQUEST_JOB_INFO`, and the statistics `by user`. The by-user view quickly shows which user's monitoring script is hammering `squeue` hundreds of times per second.
</details>

<details>
<summary>19. What happens to already-running compute jobs if `slurmctld` crashes or is stopped for an upgrade?</summary>

Suppose the controller crashes in the middle of a run. Already-running jobs keep executing normally on the compute nodes. `slurmstepd` and `slurmd` keep supervising the application processes on each node. They buffer completion notifications until `slurmctld` restarts, or until the backup `slurmctld` takes over, within `SlurmdTimeout`. Only new job submissions, new `srun` step launches and queue queries pause while the controller is down.
</details>

## 6.14 Slurm GPU scheduling: GRES, NVML autodetect, MIG and device constraints

![Slurm and GPUs: GRES and isolation](/img/tr/gpu-05/10-slurm-gres.jpg)

*Figure 6.14.1. slurm.conf, gres.conf, requesting GPUs and cgroup device isolation.*

### Basics before you start

In simple words, Slurm does not know a GPU by itself. It knows only what you tell it. A generic resource, called a GRES, is any countable item that a job can ask for. GPUs are the most common GRES. You list GPUs in two places. The `slurm.conf` file names the type of resource and how many a node has. The `gres.conf` file says where each GPU lives on the device side, such as `/dev/nvidia0`.

A device file is how Linux exposes a piece of hardware to programs. Each GPU has one, and a job needs access to the right ones. NVML is NVIDIA's management library. It is the software that can ask a GPU about itself, such as how many GPUs exist and what type they are. Slurm can use NVML to fill in the `gres.conf` file for you. This is called AutoDetect.

Three more ideas matter in this part.

- `CUDA_VISIBLE_DEVICES` is an environment variable. It lists the GPU numbers a program may use. It is a hint for the program, not a lock. Real isolation comes from Linux cgroups, which can block access to device files.
- MIG, which stands for Multi-Instance GPU, splits one physical GPU into several smaller, isolated slices. Each slice acts like a small GPU. The slices must be created before Slurm starts.
- MPS, which stands for Multi-Process Service, lets several processes share one GPU's compute at the same time. It shares a GPU. It does not split it.

A tiny example makes the whole idea clear. A node has eight GPUs. A user asks for `--gres=gpu:1`. Slurm picks one free GPU, lets the job see only that device, and counts one GPU in the accounting record. The job does not know about the other seven.

### 1. Generic resources (GRES)

Your first GPU node is on the rack, and the controller has never heard of its GPUs. Before Slurm can place a job on a GPU, it needs to know that the GPU exists. The diagram below shows how that knowledge gets built up from two files and then applied at launch time.

That knowledge lives in configuration. A GRES, or generic resource, is a consumable resource other than CPU and memory. Consumable means that Slurm keeps a count and subtracts what each job takes. GPUs are the common case, but licences, network devices, burst buffers and bandwidth tokens also count as GRES. Each one has a name, such as `gpu`. It can also have a type, such as `h100` or `a100_3g.20gb`, a count per node, and optionally device files and topology. The configuration is split across two files. The first one lives with the controller and describes the whole cluster. The second one lives on each GPU node and describes the hardware in front of it. Keeping those two views separate means the controller can plan without needing to probe every device, while each node still reports exactly what it has.

The configuration is split across two files.

Start with `slurm.conf`. Here you declare the GRES types for the whole cluster, along with the node counts.

```ini
GresTypes=gpu,shard
AccountingStorageTRES=gres/gpu,gres/gpu:h100
NodeName=gpu[01-16] ... Gres=gpu:h100:8
```

The second file is `gres.conf`. It describes the devices on each node, including their device files, types, CPU affinity and links. According to the man page, if the `Gres` information in `slurm.conf` already describes the resources by name and count alone, `gres.conf` can be minimal. For GPUs with device files and topology, though, you need `gres.conf`, or you need `AutoDetect`.

#### AutoDetect

Typing out every device by hand is slow and easy to get wrong. A single typo in a device path can leave one GPU invisible to the scheduler until someone notices. `AutoDetect` in `gres.conf` asks slurmd to discover the hardware for you. The man page lists these values for the current development version. `nvml` covers NVIDIA GPUs through the NVIDIA Management Library, and it needs Slurm built with NVML support and the library present. `nvidia` covers NVIDIA GPUs without a library. It "doesn't detect MIGs or NVlinks", and it was added in 24.11. `rsmi` and `amd` cover AMD GPUs. `oneapi` covers Intel. `nrt` covers AWS Trainium and Inferentia. `full` tries all of these in order, and `off` turns detection off.

For NVIDIA data-centre nodes, use `AutoDetect=nvml`. It fills in `Type`, `File`, `Cores` (the CPU affinity), `Links` (the NVLink connectivity) and `UUID` for each GPU. It is also the only mode that handles MIG devices. To check the result, run `slurmd -G`. When you read its output, check three things for each device. Confirm that the type matches the product you bought, that the file list covers every GPU in the box, and that the cores belong to the socket the GPU is attached to. A mistake in any of the three shows up later as a job that gets the wrong GPU or the wrong CPUs. The man page says it "prints GRES configuration (based upon `slurm.conf` GRES merged with `gres.conf` contents for this node) and exit":

```bash
slurmd -G        # run on the GPU node; check type, file, cores, links for each device
```

A cluster can use different settings for different node groups. The man page examples include `NodeName=tux[0-7] AutoDetect=nvml` and `NodeName=tux[8-11] AutoDetect=rsmi`. They also show `NodeName=tux[12-15] Name=gpu File=/dev/nvidia[0-3]` for nodes with a manual definition. A single node can set `AutoDetect=off` to override its group. This matters in a mixed cluster, where an older AMD node and a newer NVIDIA node share one config.

### 2. Requesting GPUs

Many users type `--gres=gpu:1` and expect something sensible. Whether they get it depends on which request option they use, so it helps to know the differences. A user who asks for four GPUs per node in a two-node job and a user who asks for four GPUs in total have asked for very different allocations. The table lists the main options from the `sbatch`, `srun` and `salloc` man pages.

| Option | Meaning |
|---|---|
| `--gres=gpu:N` or `gpu:type:N` | **Per node** count (`name[[:type]:count]`). In a multi-node job this is per node |
| `--gpus=N` (`-G`) | **Total** GPUs for the job (Slurm decides the per-node split) |
| `--gpus-per-node=N` | Per node |
| `--gpus-per-socket=N` | Per socket (requires a socket-count request) |
| `--gpus-per-task=N` | Per task; requires an explicit task count; **implicitly sets** `--tres-bind=gres/gpu:per_task:N` |
| `--cpus-per-gpu=N` | CPUs per allocated GPU (not compatible with `--cpus-per-task`) |
| `--mem-per-gpu=SIZE` | Memory per GPU; mutually exclusive with `--mem` and `--mem-per-cpu`; default is the partition's `DefMemPerGPU` |
| `--gpu-bind=[verbose,]TYPE` | Same as `--tres-bind=gres/gpu:TYPE` |
| `--gpu-freq=...` | Request GPU (and memory) clocks `low`, `medium`, `high`, `highm1` or MHz; applied per regular step, not in the batch script itself |
| `--gres-flags=...` | `enforce-binding`, `disable-binding`, `enforce-links`, `ignore-links`, `one-task-per-sharing`, `multiple-tasks-per-sharing` and others |

The first two rows cause the most confusion. `--gres=gpu:N` counts GPUs per node, so in a multi-node job it applies to every node. `--gpus=N` counts the total for the whole job, and Slurm decides how to split it. Choose the option that matches the shape of your job.

- Single-node training, all GPUs of a node: Use `--gres=gpu:8` or `--gpus-per-node=8`. Add `--exclusive` if the whole node should be dedicated. Watch how `Flags=explicit` and the partition's `Exclusive` setting interact.
- Multi-node, one process per GPU: This is the standard PyTorch layout. Use `--nodes=N --ntasks-per-node=8 --gpus-per-node=8`, or `--gres=gpu:8`. Add `--cpus-per-gpu` or `--cpus-per-task` for the data-loader threads. The result is N x 8 ranks, one GPU each. When the job needs a regular shape, prefer `--gpus-per-node` over `--gpus`.
- Flexible total: `--gpus=16` lets Slurm pack 16 GPUs across fewer or more nodes. That can fragment placement and hurt NCCL performance, so use it only for jobs that tolerate it.
- Several independent tasks in one allocation: Add `--gpus-per-task=1` with an explicit `-n`. Each task then gets its own GPU.
- Interactive: Request a GPU with `salloc --gres=gpu:1 --cpus-per-gpu=8 --mem-per-gpu=64G --time=1:00:00`, then run `srun --pty bash`. See part 6.15 for the rest of the workflow.

Defaults protect users who type only `--gres=gpu:1`. Think of the defaults as the rule that fills in the blanks on a form. The user writes the GPU count, and the partition writes the CPU and memory lines that the user forgot. The partition settings `DefCpuPerGPU` and `DefMemPerGPU` (see part 6.13) give each GPU a sensible share of CPUs and memory. Without them, a job that asks for GPUs but no CPUs can block on a node where CPUs are scarce, or it can get a starved allocation. The defaults are a safety net, though. They are not a substitute for asking for what you need in the script.

#### What the job sees

Once the job starts, it needs to know which GPUs it received. Slurm sets a group of environment variables for this, and the `sbatch` man page lists them. `SLURM_JOB_GPUS` holds the GPU indices allocated to the job on the node. The others are `SLURM_GPUS_ON_NODE`, `SLURM_GPUS_PER_NODE`, `SLURM_GPUS_PER_SOCKET`, `SLURM_GPUS` (the total requested) and `SLURM_GPU_BIND`. Each task also gets `CUDA_VISIBLE_DEVICES`. For other vendors, the matching variables are `ROCR_VISIBLE_DEVICES`, `ZE_AFFINITY_MASK` and `GPU_DEVICE_ORDINAL`. When device constraints are on, the indices are relative to the job's allocation. The first allocated GPU is `0`, even if its physical index is 3. That is why a script that hard-codes `CUDA_VISIBLE_DEVICES=3` breaks on one node and works on another. The job sees a renumbered world, and the scripts should follow the renumbering rather than the physical labels.

The helper `code/part06/gpu_env_check.py` prints all of these, plus the output of `nvidia-smi -L`. Run it as the job step to compare request variants:

```bash
srun --gpus-per-node=2 --ntasks-per-node=2 python gpu_env_check.py
srun --gpus-per-node=2 --ntasks-per-node=2 --gpus-per-task=1 python gpu_env_check.py     # one GPU each
srun --gpus-per-node=2 --ntasks-per-node=2 --gpu-bind=none python gpu_env_check.py       # no per-task binding
```

On a machine with no Slurm and no GPUs, the script prints each key as `<unset>` and `nvidia-smi not found`. That confirms the script runs, but the useful output appears only on the cluster. Run all three variants there and compare which GPUs each rank receives before you pick a request style for a real job. The three lines differ in one way each, so the comparison tells you exactly what each option changes.

### 4. Isolation: what actually stops a job from using other GPUs

An environment variable is only a suggestion. A user's job runs `nvidia-smi` and lists every GPU in the box, and the reason is that nothing stopped it. A process can ignore `CUDA_VISIBLE_DEVICES` and open `/dev/nvidia3` directly, even if that GPU belongs to someone else. Real isolation comes from cgroup device control. Set `TaskPlugin=task/cgroup` and `ConstrainDevices=yes` in `cgroup.conf` (part 6.13). The default for `ConstrainDevices` is `no`, so you have to turn it on. With it on, the job's cgroup gets only the device files of its allocated GRES. Opening any other device then fails with a permission error, and `nvidia-smi` lists only the GPUs you were allocated. This requires that GRES have `File=` entries, or that autodetect supplied them.

Three details matter in practice. The control files `/dev/nvidiactl`, `/dev/nvidia-uvm` and `/dev/nvidia-caps/*` (the last one for MIG) are shared, and jobs are allowed to use them. Containers run the same risk in a different package. A container that starts without the device nodes or the driver libraries will see no GPU at all, which looks like a broken node even when the node is fine. Containers need the device nodes and driver libraries injected, through enroot and pyxis or `nvidia-container-toolkit`, but the cgroup limits still apply to the container's processes. Finally, test isolation every time you change drivers, the kernel, systemd or the container runtime. A systemd update, run with `systemctl daemon-reload`, or a cgroup v2 mismatch has historically reset device permissions and broken isolation on running nodes. Treat that as an operations lesson, and verify it against your own versions. A short incident story shows why. A node runs fine for weeks. Then a routine systemd update runs, and the next job on that node sees every GPU, because the device permissions were reset. Nobody changed the Slurm config, so the team has to check the isolation after every update to be sure.

Two commands make a quick check. The first should list one GPU. The second should not reveal any GPU outside the allocation.

```bash
srun --gres=gpu:1 bash -c 'nvidia-smi -L; ls /dev/nvidia*'          # one GPU listed
srun --gres=gpu:1 bash -c 'CUDA_VISIBLE_DEVICES=1 nvidia-smi -L'    # should not reveal GPUs outside the allocation
```

Run these checks after every driver or runtime change, before you trust the node with jobs again. A check that takes a minute is far cheaper than a job that quietly shares a GPU with someone else. Read the output with a specific question in mind. The first command should show exactly one GPU in the list. The second should show no GPU that the job was not given.

### How it fails (GPU scheduling symptoms)

A job stays pending, or a node sits in drain, and it is not clear whether the fault is in Slurm or in the training script. Picture the page at two in the morning. The training script looks fine, and the queue is not moving. The checks below separate the two, so you know which team needs to look first. Start with the three quick triage commands, because they take seconds and rule out whole categories at once.

Check node states across the cluster with `sinfo -N -l`. The output shows states such as `idle`, `alloc`, `down` or `drain`. To bring a virtual or recovered test node back, run `scontrol update NodeName=node[6-7] State=RESUME`. Next, verify that `slurmctld` registered the GPUs on each node with `scontrol show nodes | grep Gres`. Last, test single-GPU allocation outside your training script with `srun -N 1 --gres=gpu:1 nvidia-smi -L`. If this fails, the fault is in Slurm's `gres.conf` or cgroup setup, not in your PyTorch code.

The table maps common symptoms to their likely causes and to the place to look first.

| Symptom | Likely cause | Check |
|---|---|---|
| `Invalid generic resource (gres) specification` | Type or name not in `GresTypes`/node `Gres` | `scontrol show node`, `slurmd -G`, typo in type |
| Job pending `Resources` / `ReqNodeNotAvail` for GPUs | Request not satisfiable (type, count, memory per GPU, sockets with `enforce-binding`), nodes drained | `scontrol show job`, `sinfo -o "%N %G %t"` |
| Node DRAIN `gres/gpu count too low (0 < 8)` | NVML/driver failed to load, GPU missing; slurmd saw fewer devices than configured | `nvidia-smi`, slurmd log, `slurmd -G`, dmesg Xid |
| `CUDA_VISIBLE_DEVICES` empty or unset in job | No `File=` / device constraint config, `--gres` not requested, `--gpu-bind=none` interplay | `gres.conf`, `scontrol show job` `TresPerNode` |
| Job sees all GPUs | `ConstrainDevices=no` | `cgroup.conf` (part 6.13) |
| Two ranks use one GPU | No per-task binding; `--gpus-per-task` missing; sharing configured | `gpu_env_check.py` output per rank |
| Slow host-device copies / data loading | CPUs on wrong NUMA node | `--gres-flags=enforce-binding`, `Cores=`, `taskset`, `nvidia-smi topo -m` |
| NVLink-poor GPU pairs allocated | `Links` missing | `slurmd -G`, `--gres-flags=enforce-links` |
| MIG count wrong after reboot | MIG layout not recreated before slurmd | systemd ordering, `nvidia-smi -L` |
| `slurmd` fails: "unable to load NVML" | Slurm built without NVML, or library missing | build config, `ldconfig -p \| grep nvidia-ml` |

Match the symptom to the message you see, then work through the check column for that row. Most of the checks are a single command. Keep the table open while you work, because the first two or three rows cover most of the tickets you will see. When a row matches, run its check before you change any configuration. Changing the config first can hide the evidence you needed. Start with the message, because the same symptom can have a different cause on a different cluster, and the message tells you which branch of the table you are on.

### Common mistakes (part 6.14)

- Listing a GPU type in a batch script that is not in `GresTypes` or on the node's `Gres` line. The job is rejected before it starts.
- Setting `Gres=gpu:8` on a node that has only seven working GPUs. The node then drains with a count error.
- Relying on cluster defaults for CPUs and memory. A script that works on a lab cluster can fail on a production cluster with other defaults. State `--cpus-per-gpu`, `--mem` and `--time` in the script.
- Setting `ConstrainDevices=no` and assuming `CUDA_VISIBLE_DEVICES` is a security boundary. Any process can open another device file.
- Creating MIG slices after `slurmd` has started. Slurm then sees the wrong number of GPUs until the node is restarted in the right order.
- Reading `100%` GPU utilization as proof of useful work. A stalled collective can also show full utilization.

### Checkpoint questions (20)

<details>
<summary>1. What is a Slurm GRES, and which two configuration files define GPUs on a cluster (Supercomputers for Linux SysAdmins, and `gres.conf(5)`)?</summary>

A GRES, or generic resource, is any consumable node resource beyond CPU and memory. GPUs are the usual example, but MIG slices, MPS shares, shards and fast local storage count too. Two files define the GPUs. In `slurm.conf`, which applies cluster-wide, you declare `GresTypes=gpu`, `AccountingStorageTRES=gres/gpu,...` and each node's inventory, such as `NodeName=gpu[01-16] Gres=gpu:h100:8`. In `gres.conf`, which is node-level, you set `AutoDetect=nvml` or give the device attributes by hand, such as `Name`, `Type`, `File=/dev/nvidia[0-7]`, `Cores`, `Links` and `Flags`.
</details>

<details>
<summary>2. Compare `AutoDetect=nvml` vs `AutoDetect=nvidia` vs `AutoDetect=rsmi` in `gres.conf`, and how do you verify what `slurmd` detected?</summary>

- **`AutoDetect=nvml`:** It asks NVIDIA's Management Library, `libnvidia-ml.so`, for the details. It fills in `Type`, `File`, `Cores` (the NUMA CPU affinity), `Links` (the NVLink connectivity), `UUID` and MIG instances. Use `nvml` on every NVIDIA data-center node.
- **`AutoDetect=nvidia`:** This is a lightweight fallback. It finds the `/dev/nvidia*` device files without linking against NVML. It does not detect MIG instances or NVLink links.
- **`AutoDetect=rsmi` / `amd`:** These query AMD ROCm SMI for Instinct GPUs.

To check what `slurmd` found, run `slurmd -G` on the compute node. It prints the merged `slurm.conf`, `gres.conf` and NVML-discovered GRES records, then exits.
</details>

<details>
<summary>6. Compare `--gres=gpu:4`, `--gpus-per-node=4`, `--gpus=8`, and `--gpus-per-task=1` for a 2-node PyTorch job.</summary>

- **`--gres=gpu:4` and `--gpus-per-node=4`:** These allocate 4 GPUs on each node, so 8 in total across 2 nodes. The layout is symmetric, which suits multi-node NCCL collectives.
- **`--gpus=8` (`-G 8`):** This requests 8 GPUs across the whole job. Slurm can pack them unevenly, such as 6 on one node and 2 on the other, which hurts collective balance.
- **`--gpus-per-task=1`:** This gives each task (`-n`) one GPU. It also turns on `--tres-bind=gres/gpu:per_task:1` implicitly, so each task is bound to its own GPU.
</details>

<details>
<summary>8. Suppose a 2-task job is allocated physical GPUs `3` and `7` (`SLURM_JOB_GPUS=3,7`). What does `CUDA_VISIBLE_DEVICES` equal for each task when `ConstrainDevices=yes` and `--gpus-per-task=1`?</summary>

With `TaskPlugin=task/cgroup` and `ConstrainDevices=yes`, cgroup device fencing hides `/dev/nvidia0,1,2,4,5,6`. Only the two allocated GPUs remain, and inside the job they appear as relative indices `0` and `1`. With `--gpus-per-task=1`, Task 0 gets `CUDA_VISIBLE_DEVICES=0`, which is physical GPU 3. Task 1 gets `CUDA_VISIBLE_DEVICES=1`, which is physical GPU 7.
</details>

<details>
<summary>9. Why is `CUDA_VISIBLE_DEVICES` alone insufficient for multi-tenant GPU isolation, and what enforces real hardware isolation?</summary>

`CUDA_VISIBLE_DEVICES` is only an environment variable in user space. Any process can unset or override it, or open `/dev/nvidia*` directly. Real kernel-level isolation needs `TaskPlugin=task/cgroup` in `slurm.conf` and `ConstrainDevices=yes` in `cgroup.conf`. Note that the default for `ConstrainDevices` is `no`. With it turned on, the Linux cgroup device controller (`devices.allow`, or an eBPF device program under cgroup v2) makes any unallocated `/dev/nvidiaN` fail with `EPERM`.
</details>

<details>
<summary>16. Why does a compute node enter `DRAIN` state with reason `gres/gpu count too low (0 < 8)` after a reboot, and how do you fix it (Distributed AI Systems, and `gres.conf(5)`)?</summary>

`slurmd` may have started before the NVIDIA kernel module (`nvidia.ko`), the NVML library or the MIG partition layout was ready. Or a GPU may have fallen off the PCIe bus, which shows up as an `Xid` hardware fault in `dmesg`. To check, confirm that all 8 GPUs appear in `nvidia-smi` and in `slurmd -G`. Make sure the systemd service starts `slurmd.service` after `nvidia-persistenced` and the MIG setup. Then clear the drain with `scontrol update NodeName=<node> State=RESUME`.
</details>

<details>
<summary>20. What three quick Slurm commands isolate whether a GPU launch failure is caused by unavailable nodes, missing GRES registration, or the user's training script (Distributed AI Systems)?</summary>

1. **`sinfo -N -l`:** It shows whether the target nodes are `idle`, `alloc`, `down` or `drain`.
2. **`scontrol show nodes | grep Gres`:** It confirms that `slurmctld` sees the expected `Gres=gpu:...` inventory on each node.
3. **`srun -N 1 --gres=gpu:1 nvidia-smi -L`:** It tests the raw Slurm GPU allocation and cgroup device visibility, without Python or PyTorch involved.
</details>

## 6.15 Submitting and launching jobs: sbatch, srun, salloc, arrays, dependencies

### Basics before you start

In simple words, Slurm gives you three ways to ask for resources and run work. An allocation is a reserved set of nodes and GPUs that belongs to your job for a while. A batch script is a text file with the commands you want to run, plus `#SBATCH` lines that describe what you need. A job step is a group of tasks that a single `srun` command starts inside an allocation.

The three main commands are these.

- `sbatch` submits a batch script. The job runs later, without you, and its output goes to a file.
- `srun` starts tasks. Outside an allocation it creates one. Inside a batch script it starts the parallel tasks, one per process.
- `salloc` asks for an allocation and gives you a shell on the login node. You then use `srun` to run work on the reserved nodes.

A job array runs the same script many times with a different index each time, such as for a hyperparameter grid. A dependency makes one job wait for another to finish, such as a training job followed by an evaluation job. A signal is a message the operating system sends to a process. Slurm can warn your script with a signal shortly before the time limit, so it can save a checkpoint. A checkpoint is a saved copy of training progress. A requeue puts a job back in the queue, for example after a node failure.

A tiny example shows the difference. The batch script below runs `srun hostname` twice. Each `srun` is a job step. Each step starts one task on each node in the allocation. Without `srun`, the command would run once, on the first node only.

### 1. Allocations, batch jobs and steps

Picture a script that works perfectly on your workstation. You copy it to the cluster, ask for two nodes, and find that only one of them did any work. The GPU graphs on the second node are flat. Nothing crashed, and the scheduler reports success. The reason is almost always where each command runs, so that is where this section starts.

Slurm separates three ideas, and you need all three to predict what a script will do. A useful way to hold them is a restaurant booking. The reservation is the table and the chairs you hold for the evening. The note you leave with the host says what should happen at that table. Each dish the kitchen sends out to the table is a separate event. In Slurm, the reservation is the allocation, the note is the batch script, and each dish is a job step.

An allocation is a set of resources: nodes, CPUs, GPUs and memory. Slurm holds them for a time limit under one job ID. Nothing runs on them yet. They are simply yours until the limit ends or you release them.

A batch job is a request you queue with `sbatch script`. When resources are free, Slurm runs your script on the first allocated node, as the batch step. Commands in the script run only on that node, unless you launch them across the allocation. This is why a plain `python train.py` line in a two-node script still uses only one node.

A job step is started by `srun ...`. It launches tasks across all or part of the allocation. A batch script usually contains one or more `srun` steps. Each step gets an ID such as `JOBID.0` or `JOBID.1`, and accounting records every step. When you later look at a job in `sacct`, the steps are the lines that show how the time and memory were spent.

The commands below create allocations, launch steps and manage jobs. Notice that `srun` behaves differently depending on whether an allocation already exists. Outside an allocation, it asks for one and waits. Inside an allocation, it simply starts a step.

| Command | Does |
|---|---|
| `sbatch script.sh` | Submit a batch script; returns the job ID immediately |
| `salloc ...` | Obtain an allocation and start a shell (or command) with the allocation environment; you then run `srun` steps interactively |
| `srun ...` | Inside an allocation: launch a step. Outside one: create an allocation **and** run the command (blocking) |
| `scancel`, `squeue`, `sinfo`, `scontrol`, `sacct`, `sstat`, `sprio`, `sshare`, `sreport` | Control and query |

In a multi-node batch script, a command without `srun` runs once, on the first node. A script linter warns about multi-node scripts that contain neither `srun` nor `mpirun`, and that warning exists for exactly this reason. Here is a small test that makes the point. Suppose the script requests `#SBATCH --nodes 2` and `#SBATCH --ntasks-per-node 2`, and then runs `echo Start; srun hostname; echo End`. The two `echo` lines run once, on the first allocated node, which is Step 0. The `srun hostname` line runs four times across the two nodes (`n10`, `n11`, `n11`, `n10`, in arbitrary completion order). The `srun` prefix is what spreads the work across the nodes. Remove it, and the same script runs its commands once, on the first node, while the second node stays idle.

You can even launch multiple `srun` steps in parallel inside a single allocation. Sometimes you want two different jobs side by side, such as a small data preparation step and a larger trainer, sharing the same reservation. For example, inside a 4-CPU allocation, you can run `srun -n 1 ... &` alongside `srun -n 3 ... &`. The `&` sends each step to the background, so the script continues without waiting. The srun part explains what happens when two steps want the same CPUs.

### 2. A batch script

It is Monday morning, and you want to start a BERT pretraining run across two nodes that have eight GPUs each. You could type every setting at the prompt, but then nobody can repeat the run next week. A batch script puts all the settings in one file that you can read, review and submit again. The script below requests a two-node job named `bert-pretrain`. Read it from top to bottom, because each `#SBATCH` line sets a resource or a behaviour before the job starts.

```bash
#!/bin/bash
#SBATCH --job-name=bert-pretrain
#SBATCH --partition=gpu
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=8          # one task per GPU
#SBATCH --gpus-per-node=8
#SBATCH --cpus-per-gpu=12
#SBATCH --mem=0                      # all memory on the (exclusive) node
#SBATCH --exclusive
#SBATCH --time=12:00:00
#SBATCH --requeue
#SBATCH --signal=B:USR1@300          # warn the batch shell 5 minutes before the limit
#SBATCH --output=logs/%x-%j.out
#SBATCH --open-mode=append

set -euo pipefail
module purge
module load cuda/12.4 nccl/2.21
export OMP_NUM_THREADS=$SLURM_CPUS_PER_GPU   # set per your site
srun --mpi=pmix python train.py --resume-if-exists
```

The details below come from the `sbatch(1)` man page. Every `#SBATCH` line must come before the first executable command, because the shell treats those lines as comments once real commands start. Command-line options override them, so you can change a value for one run without editing the file. The script must also start with `#!`, which tells the system which interpreter to use. A script that skips the `#!` line is the first error the linter in section 9 catches.

Set the time with `--time=D-HH:MM:SS` or `HH:MM:SS`. Always provide one, because backfill works best with an accurate limit. Backfill is the scheduler's habit of slipping short jobs into the gaps in front of bigger ones, and it can only do that if it knows how long each job will take. The scheduling policy notes cover backfill. A flexible job can use `--time-min` to start with less time, which gives the scheduler more room to fit it in.

By default, stdout and stderr go to `slurm-%j.out` in the submission directory. For arrays, the default is `slurm-%A_%a.out`. The filename patterns include `%j` for the job ID, `%A` and `%a` for the array job and index, `%x` for the job name, `%N` for the short hostname (one file per node), `%u` for the user, `%t` for the `srun` task ID, and `%%` for a literal percent sign. **The directory in `--output` must exist before the job starts.** If it does not, the job fails silently with no log. Create it in a wrapper script, or submit from a directory that already has it. It is an easy mistake to make, and it hides the cause of the failure.

The `--open-mode` option accepts `append` or `truncate`, and its default comes from the cluster's `JobFileAppend` setting. A requeued job reuses its job ID, so its log filename is the same as before. With truncate mode, the second run erases the first run's log, including the traceback that explains the crash. Use `append`, or include something unique in the filename, so the history of every attempt is kept.

The default for `--export` is `ALL`, which copies the submitter's environment into the job. That includes loaded modules and conda environments, so the job depends on whatever the shell happened to have when you submitted. For reproducibility, use `--export=NONE` with an explicit `module purge` and `module load`, or with `source`, inside the script. With `NONE`, you must also use absolute paths or set `PATH` yourself. On some sites, `--export=NONE` with `sbatch` also needs `--get-user-env` or login-shell tricks, so check your local documentation before you rely on it.

`--container` is available in recent releases (OCI). OCI means the Open Container Initiative, the standard that container images follow. Sites that use pyxis add `--container-image` and similar options. Container launch is covered by the container notes. Use `--constraint="h100&ib"` to select nodes by feature, as explained in the Slurm configuration notes. A feature is a label that the administrator puts on nodes, such as a GPU model or a fast network, so your job can ask for exactly the hardware it needs.

Use `--wrap="command"` to submit a one-line command without a script file. This is handy for a quick test, but a script file is better for anything you will repeat. Use `--test-only` to check a request, which reports when and where the job would start without submitting it. Use `--parsable` in scripts, because it prints only the job ID, which makes the next submission in a chain easy to write. Set `--mail-type=END,FAIL --mail-user=...` for notifications, but only if the site runs mail. The options `--begin=now+1hour`, `--deadline=...`, `--hold`, `--nice`, `--reservation`, `--qos` and `--account` control scheduling, and The scheduling policy notes cover them.

### 3. srun

Picture a colleague who opens a second terminal on their interactive allocation, types `srun nvidia-smi` to check the GPUs, and sees the prompt sit there with no output. Nothing is broken. The first terminal already holds the GPUs, and a second step has to wait for them. Understanding why that happens is the key to using `srun` well.

`srun` launches a step, which is one parallel run inside an allocation. It connects to the allocation, or creates one if none exists. It starts the requested number of tasks on the nodes, forwards stdin, stdout and stderr, and returns the exit status. The key options come from the `srun(1)` man page. They include `-n/--ntasks`, `-N/--nodes`, `--ntasks-per-node`, `-c/--cpus-per-task`, `--cpu-bind`, `--mem-bind`, `--gpu-bind` and `--gpus-per-task`. Others include `--mpi=<type>`, where `list` shows plugins and `pmix` and `pmi2` are common, plus `--export`, `-K/--kill-on-bad-exit`, `--label` (which prefixes output with the task id), `--output/--error` per-step patterns, `--time`, `--wait` and `--pty`.

Steps inside an allocation behave in a few specific ways, and these are the ones that surprise people. Steps do not share resources by default. A second concurrent `srun` that wants CPUs or GPUs already used by the first step either waits or is rejected, unless you pass `--overlap`. The man page says `--overlap` "allows steps to share all resources (CPUs, memory, and GRES) with all other steps." This explains why `srun nvidia-smi` in a second terminal of an interactive allocation can hang. It also explains why you monitor a running training job's GPUs with `srun --overlap --jobid=JOBID ...`. The overlap flag is a deliberate choice, because it lets a diagnostic step borrow resources that the training step is already using. Part 6.17 returns to this.

Without `--exact`, a step may use "all non-GRES resources on each node in the step allocation." GRES means Generic Resources, the counted devices such as GPUs that Slurm tracks. So a step without `--exact` can take more CPU and memory than it needs. With `--exact`, it is limited to exactly what it requested. If you run several concurrent steps with different shapes, use `--exact`. In current versions it is often the default when you set `--cpus-per-task` or `--cpus-per-gpu`, so check your release before you assume either way.

With `-K`, or `--kill-on-bad-exit`, a single non-zero exit ends the whole step. The default comes from the cluster's `KillOnBadExit` setting. For tightly coupled jobs, you want this. Without it, one dead rank leaves the others hanging in a collective until the time limit. A collective is an operation where every rank must take part, such as an all-reduce that sums gradients across GPUs. If one rank has died, the rest wait for it forever, and that is a classic way to waste GPU hours.

Run `srun` without an allocation and it creates one for the command. For example, `srun -N1 --gres=gpu:1 --pty bash` gives you an interactive session in a single command. The `--pty` flag asks for a terminal, so the shell behaves as if you had logged in directly. Use `srun --jobid=<id>` to attach to a running job's allocation. This works for your own job, and it is the usual way to look inside a job that is already running.

### How it fails (job submission)

1. A multi-node script runs everything on one node. The launcher line, such as `srun` or `torchrun`, is missing. Check the step list with `sacct` and the node list in `$SLURM_NODELIST`.
2. The job log is empty. The directory in `--output` does not exist, or a requeued job overwrote the file. Check the path and make sure the directory exists before you submit.
3. A downstream job waits in `PENDING` with `DependencyNeverSatisfied`. The upstream job failed, so an `afterok` condition can never become true. Check the chain with `squeue` and `sacct`, and use `--kill-on-invalid-dep=yes` so the waiting job is cancelled.
4. A large array floods shared storage. The array has no `%N` throttle, so too many tasks run at once. Use `--array=0-N%k` and check the running count with `squeue -r`.
5. A cancel removes more than you meant. `scancel 12345_7` ends one array task, while `scancel 12345` ends the whole array. Read the ID before you press enter.
6. A training run is killed at its time limit with no checkpoint. The script never received a warning signal. Add `--signal=B:USR1@N` and a trap in the script that saves state.
7. A second `srun` inside an allocation waits and does not start. Job steps do not share resources by default, so the first step holds them. Compare the `--overlap` option against your needs, and check the step list with `squeue -s`.
8. The data loaders starve and the GPUs sit idle. `--mem` or `--cpus-per-task` was left unset, so the job got too little CPU or memory. State both in the script.
9. The job runs with libraries you did not intend. `--export=ALL` carried an old conda environment or modules into the job. Use `module purge` and activate the environment explicitly.
10. Checkpoints fill the home quota. Training writes checkpoints to `$HOME`, which has a small quota. Write checkpoints to scratch storage instead.

### 11. Common mistakes

These are the mistakes that turn into support tickets. They are grouped below by what they break, so you can spot the pattern when a job misbehaves.

If the directory in `--output` does not exist, the job fails without a log. A requeued job can overwrite its own log, or restart training from scratch. Both problems hide the evidence you need to understand the failure, so they feel worse than they are.

Using `mpirun` or `torchrun` once per node incorrectly is one slip. Forgetting `srun` is another, and it leaves everything running on node 0. Asking for `--gres=gpu:8` in a multi-node job is a third, and it is easy to forget that the request applies per node. Across two nodes, that request asks for twice as many GPUs as you may have meant.

Leaving `--mem` or `--cpus-per-task` unset on GPU jobs starves the data loaders. The loaders are the processes that feed the GPUs, so a starved loader leaves the GPUs idle while they wait. The default `--export=ALL` can carry a stale conda environment into your jobs, and then the job runs with libraries you did not intend.

A second concurrent `srun` blocks, because steps do not share resources by default. A dependency on a job that times out, using `afterok`, makes the chain die silently. Nothing errors, and the downstream job just sits pending.

Massive arrays without a throttle can flood the system. Confusing `scancel` on a pending array element with `scancel` on the whole array is another mistake. The command `scancel 12345_7` ends one task, while `scancel 12345` ends all of them, so check the ID before you press enter.

Writing results to `$HOME` on a quota-limited file system can exhaust the quota. A training run that writes checkpoints to the home directory can stop the next run from saving anything at all.

Run through this list before you submit a new script, since these are the mistakes that become support tickets.

### Checkpoint questions (20)

<details>
<summary>3. How does `srun` behave when called *outside* an existing allocation versus *inside* an `sbatch` or `salloc` allocation?</summary>

Outside an allocation, `srun` first requests a new one from `slurmctld`. It waits in the queue until resources are granted, then launches the step across the allocated nodes. Inside an existing `sbatch` or `salloc` allocation, `srun` launches a job step, `JOBID.N`, at once, using the resources you already hold.
</details>

<details>
<summary>5. What placement and syntax rules apply to `#SBATCH` directives, and what happens if the directory in `--output=logs/%x-%j.out` does not exist?</summary>

The batch script must begin with a `#!` shebang on line 1. Every `#SBATCH` directive must appear before the first executable shell command. Command-line flags passed to `sbatch` override the `#SBATCH` lines. If the parent directory, `logs/`, does not exist when the job starts, the job fails immediately and produces no log file.
</details>

<details>
<summary>11. Why does running a second concurrent `srun` inside an allocation hang by default, and what do `--overlap` and `--exact` do?</summary>

By default, a job step claims the CPUs and GPUs allocated on its nodes exclusively. A second parallel `srun` therefore waits until the first step finishes. `--overlap` lets the new step share CPUs, memory and GRES with steps already running. That is essential for diagnostics such as `srun --overlap --jobid=JOBID nvidia-smi`. `--exact` restricts a step to the exact CPU and memory slice it requested, so several sub-node steps can run side by side inside one allocation.
</details>

<details>
<summary>12. What does `srun -K` (`--kill-on-bad-exit`) do, and why is it critical for multi-node GPU training?</summary>

`-K`, or `--kill-on-bad-exit=1`, ends all tasks in the step as soon as any single task exits with a non-zero status. Without it, suppose rank 5 crashes with an exception. The remaining 63 GPUs then sit idle, spinning in `NCCL` collective barriers. They wait until the job hits its 24-hour wall-clock timeout.
</details>

<details>
<summary>18. Decode the `squeue` compact state codes `PD`, `R`, `CG`, `CD`, `CA`, `TO`, `NF`, and `F`, and explain why `CG` (`COMPLETING`) sticking is a warning sign (*Supercomputers for Linux SysAdmins*, `Table 15-2`).</summary>

`PD` means `PENDING`, `R` means `RUNNING`, `CG` means `COMPLETING`, `CD` means `COMPLETED`, `CA` means `CANCELLED`, `TO` means `TIMEOUT`, `NF` means `NODE_FAIL`, and `F` means `FAILED`. Picture a job stuck in `CG`. It means `slurmstepd` sent `SIGKILL` to the job's processes on the nodes listed in `%N`, but a process is still wedged in uninterruptible kernel sleep. That `D` state usually points to a hung Lustre/NFS mount or a GPU driver bug. The `Epilog` script may also be hanging. Either way, a job that stays in `CG` is a warning sign.
</details>

<details>
<summary>19. How do you inspect the estimated start time of a pending job, extend a running job's walltime, and view `MaxRSS` of a completed or running job?</summary>

- Estimated start time: `squeue -j <jobid> --start`
- Extend walltime, as an operator or admin: `scontrol update job <jobid> TimeLimit=+2:00:00`
- Memory usage, `MaxRSS`: use `sstat -j <jobid>.0 --format=JobID,AveCPU,MaxRSS` while the job runs, or `sacct -j <jobid> --format=JobID,State,ExitCode,Elapsed,MaxRSS,AllocTRES%50` after it completes.
</details>

## 6.16 Multi-node training on Slurm: PMIx, torchrun, NCCL environment, binding

![Multi-node training on Slurm](/img/tr/gpu-05/11-multinode-slurm.jpg)

*Figure 6.16.1. sbatch, srun or torchrun launch, rendezvous, NCCL settings and failures.*

### Basics before you start

In simple words, a multi-node training job runs one process per GPU, and those processes live on several servers. Each process is called a rank. The rank number tells a process which piece of the work it owns. The world size is the total number of ranks in the job.

Before training starts, every rank must find the others. This step is called rendezvous. One address is agreed on as the master, and every rank contacts it first. After that, the ranks talk to each other directly. NCCL, the NVIDIA Collective Communications Library, moves the data during training. For example, it adds up gradients across all GPUs.

Four tools appear in this part. PMIx is a standard interface that lets Slurm start and wire up parallel processes. `srun` is Slurm's launcher, and it can use PMIx to give each rank its rank number. `torchrun` is PyTorch's launcher, and it starts one process per GPU on a node. Binding means pinning a process to specific CPU cores, so that its CPU work stays on the same CPU socket as its GPU.

A tiny example shows the layers. Slurm gives a job four nodes with eight GPUs each. A launcher starts 32 processes, one per GPU. Each process gets a rank from 0 to 31. The first rank is the master. Every process then connects to that master and joins the NCCL group. If one node cannot be reached, the group never forms, and the whole job waits.

### 2. Two launch styles

Imagine two teams that both want to run a four-node job. One team writes a launch line that asks Slurm to start every GPU process. The other team asks torchrun to start the GPU processes on each node. Both work, and both are common. The launch style decides how much control Slurm keeps and how much work your training script has to do. There are two common styles, and you should pick one before you write the batch script.

Style A is `srun`, with one task per GPU. Slurm starts every rank.

```bash
#SBATCH --nodes=4 --ntasks-per-node=8 --gpus-per-node=8 --cpus-per-gpu=12 --exclusive
export MASTER_ADDR=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n1)
export MASTER_PORT=$((10000 + SLURM_JOB_ID % 20000))
srun --kill-on-bad-exit=1 --cpu-bind=cores --gpu-bind=closest python train.py   # train.py derives RANK etc. from SLURM_*
```

Slurm keeps control of binding, cgroups, accounting per step, signals and failure handling, and no per-node launcher process is needed. Each GPU process is a Slurm task, so Slurm can place it, limit it and count its usage. The cost is that the training script must read `SLURM_PROCID`, `SLURM_LOCALID` and `SLURM_NTASKS`, or you must wrap it in a small shim that does the translation.

Style B is `torchrun`, with one task per node. torchrun starts the 8 local ranks.

```bash
#SBATCH --nodes=4 --ntasks-per-node=1 --gpus-per-node=8 --cpus-per-task=96 --exclusive
srun torchrun --nnodes=$SLURM_NNODES --nproc-per-node=8 \
  --rdzv-backend=c10d --rdzv-endpoint=$MASTER_ADDR:29500 --rdzv-id=$SLURM_JOB_ID train.py
```

Slurm sees one task per node in this style, and torchrun starts the eight local ranks. The benefit is that torchrun adds elastic features, such as restart on failure and rendezvous. It also sets all the variables, so the script does not depend on the launcher. The costs are coarser per-rank binding and GPU isolation, because Slurm sees one task per node. Process monitoring belongs to torchrun, and `--cpus-per-task` must cover all 8 ranks, so the CPU budget for the node has to be planned together.

Use **srun-per-GPU** for tightly controlled bare-metal clusters with strong binding requirements. Use torchrun when portability or elasticity matters, for example when the same script must run on a laptop, on Kubernetes and on Slurm. Both styles appear in NVIDIA reference setups. Frameworks add launchers of their own. DeepSpeed has its `deepspeed` launcher, which can use pdsh, mpirun or Slurm runners. Megatron-LM scripts are built on `torchrun`, and NeMo launchers generate `sbatch` for you. When you read someone else's launch script, first ask which style it uses, because that answer tells you where the binding and the rank variables come from.

Choose the launch style before you write the batch script, because the training code has to match it. A script written for style A may read the wrong values under style B, because Slurm sees one task per node there, while torchrun sets the per-GPU variables itself.

### 3. The glue

Your training script needs a rendezvous set before it can join a process group. Slurm already holds most of the values, so a small function can turn them into that set. The function is the glue between the scheduler and PyTorch, and it is where most launch bugs hide. Because it is small, you can test it on a laptop, which is much cheaper than finding a bug on a shared cluster. The file `code/part06/slurm_dist_init.py` does exactly this.

```python
def dist_env(env=None, port_base=10000):
    e = os.environ if env is None else env
    job = int(e.get("SLURM_JOB_ID", "0"))
    return {
        "RANK": e["SLURM_PROCID"], "LOCAL_RANK": e["SLURM_LOCALID"], "WORLD_SIZE": e["SLURM_NTASKS"],
        "MASTER_ADDR": e.get("MASTER_ADDR") or first_host(e["SLURM_JOB_NODELIST"]),
        "MASTER_PORT": e.get("MASTER_PORT") or str(port_base + job % 20000),
    }
```

Read the function as a table of translations. `RANK` comes from the global task number. `LOCAL_RANK` comes from the position of the task on its own node. `WORLD_SIZE` is the total number of tasks. The master address and port come from the environment if someone set them, and otherwise from the nodelist and the job ID. The fallback in the last two lines means a value you set yourself always wins over the computed one.

`first_host` calls `scontrol show hostnames` and falls back to a local hostlist expander. A hostlist is Slurm's compressed way of writing a list of nodes, such as `gpu[01-03,07]`. That expander was unit-checked, and `gpu[01-03,07],cpu1,x[9-10]` expands correctly. `ddp_toy.py` calls it, initialises `torch.distributed` with `env://`, and checks an all-reduce against `world*(world+1)/2`. An all-reduce sums a value from every rank and gives the total back to all of them, so the check tells you that every rank took part. The script then runs one DDP step with different data on each rank. Finally, it verifies that the resulting weights are identical on all ranks, which shows that gradient averaging works. It saves a checkpoint from rank 0 and resumes from that checkpoint.

The fake launcher, `fake_srun.py 2 2 python ddp_toy.py`, started 4 processes with `SLURM_PROCID=0..3`, `SLURM_LOCALID`, `SLURM_NODEID`, `SLURM_NTASKS=4` and `SLURM_JOB_NODELIST=node[01-02]`. Think of it as a stand-in for `srun`, which sets the same variables on a real cluster. The output looked like this:

```text
rank 0/4 local=0 master=127.0.0.1:14242 allreduce_ok weights_identical=True start_step=0
rank 1/4 local=1 ... weights_identical=True start_step=0
rank 2/4 local=0 ... start_step=0
rank 3/4 local=1 ... start_step=0
(second run) ... start_step=1   # resumed from the rank-0 checkpoint
```

The port came out as 14242 from job ID 4242, which matches the formula. `MASTER_ADDR` was overridden to 127.0.0.1 because `node01` does not resolve on a laptop. On a GPU cluster, set `BACKEND=nccl` and move tensors to `cuda:LOCAL_RANK`. With `ConstrainDevices`, each task sees its GPUs renumbered from 0, as covered in part 6.14. Also pass `device_ids=[local_rank]`, so that DDP knows which GPU belongs to this process. This is a **logic test of the glue**, not of fabric behaviour. It proves the variables are mapped correctly. It does not prove that the network is fast or that NCCL picks the right card.

An environment lesson came out of the same session. Installing PyTorch with pip into a conda environment that already provided LLVM's OpenMP produced `OMP: Error #15: Initializing libomp.dylib, but found libomp.dylib already initialized` and an abort. That is the "two OpenMP runtimes in one process" hazard from the framework notes. The unsafe workaround `KMP_DUPLICATE_LIB_OK=TRUE` exists, and it silences the abort without removing the conflict. The right fix is one environment with one runtime, and a clean virtual environment gave exactly that.

Run this glue test on a laptop before you trust a new launch script, because it checks the variable mapping without a cluster. A mistake here is cheap to fix on a laptop and expensive to find in the queue.

### 5. NCCL environment variables

NCCL is the library that moves tensors between GPUs, and it has many switches. Many NCCL problems come from one variable set to the wrong value. A typical case is a cluster where a container exposes the `docker0` bridge, and NCCL picks it up instead of the fast network. Nothing crashes, but the training runs slowly. The table lists the variables covered here, taken from the NCCL user guide (`env.rst`, checked in the clone).

| Variable | Meaning and notes |
|---|---|
| `NCCL_DEBUG` | `VERSION`, `WARN`, `INFO` (and more detail via subsystems); first tool for any hang. `NCCL_DEBUG_SUBSYS` selects subsystems (`INIT,NET,GRAPH,ENV`...); `NCCL_DEBUG_FILE=file.%h.%p` writes per host/process |
| `NCCL_SOCKET_IFNAME` | Interfaces for NCCL's bootstrap and socket transport: prefixes, comma-separated, `^` excludes, `=` exact names. Typical use: `^lo,docker` or an explicit fabric/Ethernet NIC |
| `NCCL_IB_HCA` | Which IB/RoCE adapters: comma list of `hca[:port[:rail[:plane]]]`, `^` exclude, `=` exact names (otherwise prefixes). Example `mlx5_0,mlx5_1,...` |
| `NCCL_IB_DISABLE` | Disable the IB transport (falls back to sockets. A performance cliff, used to test) |
| `NCCL_IB_GID_INDEX` | GID index for RoCE (default -1); find it with `show_gids` |
| `NCCL_IB_TIMEOUT` | Verbs timeout, 4.096 µs x 2^value; raise on very large networks if you see `ibv_poll_cq` error 12 |
| `NCCL_CROSS_NIC` | Whether rings may use different NICs on different nodes; depends on whether the fabric is rail-optimised |
| `NCCL_NET_GDR_LEVEL` (formerly `NCCL_IB_GDR_LEVEL`) | Maximum GPU-NIC distance for GPUDirect RDMA |
| `NCCL_P2P_LEVEL`, `NCCL_P2P_DISABLE`, `NCCL_SHM_DISABLE` | Limit or disable intra-node transports (diagnosis) |
| `NCCL_ALGO`, `NCCL_PROTO` | Force algorithm (ring, tree, ...) or protocol; override NCCL's tuning (use only to test) |
| `NCCL_TOPO_DUMP_FILE` / `NCCL_TOPO_FILE` | Dump the detected topology XML / supply one (virtualised or unusual hosts) |
| `NCCL_BUFFSIZE` | Size of internal NCCL communication buffer in bytes. The default is 4 MiB (`4194304`); for large all-reduce operations raise it stepwise while watching GPU memory pressure |
| `NCCL_NSOCKS_PERTHREAD`, `NCCL_SOCKET_NTHREADS` | Socket/TCP transport threads and sockets per thread; `NCCL_NSOCKS_PERTHREAD` × `NCCL_SOCKET_NTHREADS` cannot exceed `64` sockets total per communicator |
| `NCCL_MIN_NCHANNELS`, `NCCL_MAX_NCHANNELS` | Minimum and maximum number of communication channels (subrings). Each channel uses one CUDA block, so leave at default unless tested |
| `NCCL_MNNVL_ENABLE` | Enable multi-node NVLink (`MNNVL`) on systems with multi-node NVLink switches (such as NVL72 GB200/GB300) |
| `NCCL_SHARP_DISABLE` | Set `NCCL_SHARP_DISABLE=1` to disable in-network SHARP aggregation for A/B testing or troubleshooting |
| `NCCL_IGNORE_CPU_AFFINITY` | Set `NCCL_IGNORE_CPU_AFFINITY=1` so NCCL ignores a narrow inherited CPU affinity mask and spreads its proxy/worker threads across cores in the local NUMA domain |
| `NCCL_RAS_ENABLE` etc. | The reliability/availability/serviceability subsystem (newer) |

Read the table by its first column. Most rows are for diagnosis or for tuning a specific fabric, and only a few are safe to leave on for every job. The rows about interfaces and adapters decide where traffic goes. The rows about transports, algorithms and buffers decide how fast it moves. The debug rows are for finding problems, and you should turn them off again afterwards.

Set only the minimum. Default detection is usually right on a well-built node, and every extra variable is one more thing that can be wrong. Put site-wide settings in one file, either `NCCL_CONF_FILE` or `/etc/nccl.conf`, or in the module, so users do not paste folklore into their scripts. Folklore here means a setting copied from an old forum post that nobody remembers testing. Re-verify every variable against the NCCL version you run. The guide gives a "since" note for each variable, and some variables have been renamed, such as the GDR level variable in the table.

Record `NCCL_DEBUG=INFO` output from a healthy run as your baseline. It shows the transports NCCL chose (`NET/IB`, `P2P/CUMEM`, `NVLS`), the rings, the channels and the HCAs in use. An `INFO` line that says `NET/Socket` on an IB cluster is the classic misconfiguration. Without a saved baseline, you cannot tell whether a new line is normal or a sign of trouble, so the baseline is the reference you compare against every time something changes.

PyTorch adds variables of its own: `TORCH_NCCL_ASYNC_ERROR_HANDLING`, `TORCH_NCCL_BLOCKING_WAIT`, process-group timeouts (`init_process_group(timeout=...)`), and flight-recorder settings. Their names vary by version, so check them. A short timeout turns a silent hang into a crash with a stack trace, which is what you want in production, because a crash with a trace can be debugged and a hang cannot.

Save that healthy baseline before you change any NCCL variable, so you have something to compare against.

### How it fails (multi-node training)

1. The job hangs at `init_process_group`. The master address or port is wrong, a firewall blocks the port, or one rank never started. Check the per-rank logs and the listening port on the master.
2. The job hangs at the first collective. NCCL cannot reach its peers. The interface is wrong, or the InfiniBand link is down. Run with `NCCL_DEBUG=INFO` and check the transport it chose.
3. The job runs, but it is slow. NCCL fell back to sockets, or GPUDirect RDMA is off. Check the transport lines in the NCCL log and run `nccl-tests` on the same allocation.
4. One rank dies, and the others wait until the time limit. The launch did not use a kill-on-bad-exit option, and no NCCL timeout was set. Add both.
5. Hangs appear only at a large scale. A flapping link or a sick node is in the job. Check the fabric error counters, and rerun while excluding the suspect nodes.
6. NCCL prints `unhandled system error`. Memory locking is limited, or a device node is missing in the container. Check the memlock limit and `dmesg`.
7. Out-of-memory happens only at a larger scale. Each rank uses more memory as the job grows, and NCCL buffers add to it. Compare the per-rank memory logs at two sizes.
8. The same job runs at a different speed each time. Placement varies, or a noisy neighbour shares the network. Request exclusive nodes and a single switch where you can.
9. A process reads the wrong rank or world size. The environment mapping from Slurm variables to PyTorch variables is wrong. Print the variables inside `srun` on each node.

### Common mistakes (part 6.16)

- Starting `mpirun` inside a batch script without PMIx support. The ranks then get the wrong environment, and the launch can look fine while the ranks never join the group.
- Running `torchrun` under `srun` without thinking about it. Each node can then start duplicate processes.
- Leaving NCCL to pick the network interface. It can pick `docker0` or another interface that does not reach the other nodes. Set `NCCL_SOCKET_IFNAME` to the right interface.
- Reusing a fixed `MASTER_PORT` that another job still holds. The new job then hangs at rendezvous.
- Relying on the time limit to end a hung job. Without a kill-on-bad-exit option, one dead rank leaves the others waiting until the time limit ends the whole job.
- Turning on `NCCL_DEBUG=INFO` only after the failure. The logs you need were never written.

### Checkpoint questions (20)

Try each question before you open its answer. Many of them ask you to name the layer that owns a setting, so start there.

<details>
<summary>3. Compare Launch Style A (`srun` with 1 task per GPU) and Launch Style B (`srun` with 1 `torchrun` per node).</summary>

- **Style A (`--ntasks-per-node=8`, `srun python train.py`):** Slurm launches and tracks every GPU process directly. You get fine-grained per-rank `--cpu-bind` and `--gpu-bind=closest`, cgroup accounting, and `-K` (`--kill-on-bad-exit=1`) failure handling. The cost is that `train.py`, or a wrapper, must translate `SLURM_PROCID`, `SLURM_LOCALID` and `SLURM_NTASKS`.
- **Style B (`--ntasks-per-node=1`, `srun torchrun --nproc-per-node=8 ...`):** torchrun starts the 8 local workers. It exports `RANK`, `LOCAL_RANK` and `WORLD_SIZE` automatically, and it adds elastic restart features. Slurm, however, sees only one coarse task per node.
</details>

<details>
<summary>7. Why does setting `MASTER_ADDR=127.0.0.1` in a multi-node DeepSpeed or DDP script cause a dangerous silent bug?</summary>

If `MASTER_ADDR` is `127.0.0.1` across two physical nodes, each node talks only to its own loopback interface. Each node then forms an independent 1-node process group. Training appears to run without crashing, but gradients are never synchronized across nodes. Always derive `MASTER_ADDR=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n 1)` instead.
</details>

<details>
<summary>9. What do `NCCL_DEBUG=INFO`, `NCCL_DEBUG_SUBSYS`, and `NCCL_DEBUG_FILE=file.%h.%p` do, and what log line reveals an InfiniBand fallback?</summary>

`NCCL_DEBUG=INFO` logs NCCL's topology discovery, its ring and tree channels, HCA selection, and the transport layer. `NCCL_DEBUG_SUBSYS=INIT,NET,GRAPH,ENV` filters the subsystems. `NCCL_DEBUG_FILE=file.%h.%p` writes separate logs for each hostname (`%h`) and PID (`%p`). A line reading **`NCCL INFO NET/Socket`** instead of **`NCCL INFO NET/IB`** on an InfiniBand or RoCE cluster shows that NCCL fell back to slow TCP sockets.
</details>

<details>
<summary>10. How do `NCCL_SOCKET_IFNAME` and `NCCL_IB_HCA` interpret prefix lists, `^`, and `=`?</summary>

By default, comma-separated entries match as **prefixes**. For example, `eth` matches `eth0` and `eth1`, and `mlx5_` matches all `mlx5_*` HCAs. A leading **`^`** **excludes** the matches, so `NCCL_SOCKET_IFNAME=^lo,docker` ignores loopback and Docker bridges. A leading **`=`** forces **exact** matching.
</details>

<details>
<summary>13. Why is leaving `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` in a production batch script disastrous?</summary>

Those diagnostic flags turn off intra-node peer-to-peer (`P2P`) transfers over NVLink or PCIe, and they turn off host shared-memory (`SHM`) transfers. Same-node GPUs then have to stage all collective data through host RAM or network interfaces. Latency rises from a few microseconds to tens of microseconds. Intra-node bandwidth drops from hundreds of GB/s to tens of GB/s.
</details>

<details>
<summary>19. Which PyTorch and Slurm settings ensure that when one rank crashes or stalls, the remaining 63 GPUs fail fast with a diagnostic stack trace instead of hanging for hours?</summary>

Three settings do the work.
1. Pass **`srun -K` (`--kill-on-bad-exit=1`)**, so Slurm tears down the step as soon as any task exits non-zero.
2. Pass an explicit **`timeout`** to `dist.init_process_group(..., timeout=timedelta(minutes=10))`.
3. Enable **`TORCH_NCCL_ASYNC_ERROR_HANDLING=1`**, **`TORCH_NCCL_ENABLE_MONITORING=1`**, and **`TORCH_NCCL_HEARTBEAT_TIMEOUT_SEC`**, so that stuck collectives abort cleanly.
</details>

<details>
<summary>20. How do you separate an underlying InfiniBand/RoCE fabric fault from an application bug on a multi-node Slurm allocation (*Distributed AI Systems*, and nccl-tests)?</summary>

Run `nccl-tests` with `srun all_reduce_perf -b 8 -e 8G -f 2 -g 1`, or run the standalone `diagnose_nccl()` script on the exact same node allocation. That script measures AllReduce bus bandwidth across `[1, 10, 100, 500]` MB using `(size_mb * 2 * 10) / elapsed`, and point-to-point send and receive latency using `(elapsed / 200) * 1e6`. If `all_reduce_perf` hits the expected wire speed, the fault is in the application or the dataloader. If it stalls or reports low bandwidth, bisect the node list with `--exclude`.
</details>

## 6.17 Slurm operations: prolog, epilog, health checks, drain, reason codes, troubleshooting

### Basics before you start

In simple words, Slurm operations is the work that keeps a cluster healthy after it is built. A prolog is a script that runs on a node before each job starts. An epilog runs after the job ends. Both let you prepare the node and clean up after a job, such as resetting a GPU or removing scratch files.

A health check is a test that decides whether a node is fit for work. Slurm uses the result to move nodes between states. A node state tells the scheduler what it may do with the node. `idle` means free for work. `alloc` means a job is using it. `drain` means no new work is placed on it, and running work is left to finish. `down` means Slurm cannot reach it. Each drain or down state carries a reason, which is a short text that tells the operator why.

An unkillable step is a job process that ignores even the strongest kill signal. Such a process is usually waiting for a stuck disk or network read, and it shows the state `D` in `ps`. A reservation holds nodes for a set purpose, such as a maintenance window or a team's dedicated time.

A tiny example makes the lifecycle clear. A GPU fails a health check. The operator drains the node with the reason `gpu health check failed`. Running jobs finish. The operator repairs the GPU, runs the check again, and resumes the node. New jobs then return to it.

### 1. Prolog and epilog

Picture a shared GPU node where one job has just finished. Its temporary files are still on the local disk, a few of its processes may still be holding GPU memory, and the next job is already waiting in the queue. Nobody wants that next job to inherit the mess. Slurm handles this with two scripts that it runs at the edges of every job. A prolog runs on a node before the work starts, and an epilog runs after the allocation is released. An allocation is the set of nodes that Slurm reserved for one job.

Before you write either script, you need to know which machine runs it, as which user, and at which moment. Those three answers decide what the script is allowed to touch and what happens when it fails. The table is a lookup for exactly that.

| Script | Where and who | When |
|---|---|---|
| `Prolog` | Every compute node, as root (slurmd) | When the node first sees a job step of a new allocation (not at allocation), unless `PrologFlags=Alloc` |
| `Epilog` | Every node, root | When the allocation is released, **always** on every node |
| `PrologSlurmctld`, `EpilogSlurmctld` | The controller host | Once per job on the controller |
| `TaskProlog`, `TaskEpilog` | As the user, per task | Before/after each task; `TaskProlog` can print `export VAR=val` lines to set the task environment |
| `SrunProlog`/`SrunEpilog`, `BcastParameters`, `ResvProlog`/`ResvEpilog` | Various | Per `srun`, reservations |

Notice that the prolog and epilog run on every compute node, while `PrologSlurmctld` and `EpilogSlurmctld` run only once per job, on the controller. The node-side scripts touch the hardware, so they carry most of the risk. The controller-side scripts run in one place, which makes them easier to reason about and easier to log.

Failures are where these scripts cause the most trouble, so learn them well. If the prolog exits with a non-zero status, Slurm sets the node to DRAIN and requeues the job. The job is held too, unless `nohold_on_prolog_fail` is set in `SchedulerParameters`. A failing epilog sets the node to DRAIN.

The DRAIN state matters here. A drained node still looks healthy on paper, but Slurm will not give it new work. Someone has to look at the node, fix the cause and resume it by hand. That is the point of the design: a failed prolog is a signal to a human, not a quiet retry on the same bad hardware.

The controller-side scripts behave differently. A failing `PrologSlurmctld` requeues a batch job so it can run elsewhere, but it cancels an interactive job. A failing `EpilogSlurmctld` is only logged. None of these scripts keep their standard output or error, so write your own log. Each script also has a timeout set by `PrologEpilogTimeout`. A slow prolog delays job start, and a slow epilog delays node release. Both delays are easy to miss until a queue starts to back up.

The `PrologFlags` option takes a comma-separated list, and its default is empty. It changes when the prolog runs and what it covers. `Alloc` runs the prolog at allocation, so the job sits in `CONFIGURING` while it runs, and start time goes up. `Contain` creates a job container at allocation for processes Slurm did not launch, such as `pam_slurm_adopt` SSH sessions. It needs `proctrack/cgroup` and implies `Alloc`. `DeferBatch` waits for the prolog on all nodes before the batch script starts, and `NoHold` lets `salloc` avoid blocking. Flags such as `Serial` and `X11` also exist. Treat the flags as a menu. Pick only the ones your site needs, because each one changes the timing that your users see.

Slurm passes job details to these scripts as environment variables. Examples are `SLURM_JOB_ID`, `SLURM_JOB_USER` and `SLURM_JOB_GPUS` in prolog and epilog. `SLURM_SCRIPT_CONTEXT` tells you which script is running. That matters when one file serves more than one role, because the script can branch on the context. The prolog and epilog guide lists the rest.

### 2. Health checks

Picture a GPU that is quietly losing its link to the rest of the node. Nothing has crashed yet, but the next job that uses it will fail in a confusing way, and the user will blame the code. A health check is how the cluster notices this on its own, before a user does.

A health check is a script that Slurm runs on a schedule, as root, on compute nodes. Slurm runs the script but does not judge its output. The program decides what counts as a failure and what to do about it. `HealthCheckProgram` names the script, and `HealthCheckInterval` sets how often it runs. The default interval is 0, which leaves the check disabled. `HealthCheckNodeState` chooses which node states get checked, and its default is `ANY`. Other values include `ALLOC`, `IDLE`, `MIXED` and `CYCLE`. With `CYCLE`, the runs are spread across the interval instead of hitting every node at once. That avoids a thundering herd against shared storage, which is what happens when thousands of nodes all check the same mount in the same second.

The man page is blunt on one point: "Any action to be taken must be explicitly performed by the program." If the script finds a bad node, it has to run something like `scontrol update NodeName=foo State=drain Reason=tmp_file_system_full` itself. Slurm will not drain the node just because the script exited with an error. Many sites use the open-source LBNL NHC (Node Health Check), vendor tools such as DCGM-based or BCM health checks, or custom scripts. LBNL is Lawrence Berkeley National Laboratory, which publishes NHC. BCM is Base Command Manager, NVIDIA's cluster manager.

### 3. Node lifecycle

Picture a Friday afternoon. One GPU shows a rising count of memory errors, and the job on its neighbours is halfway through a long run. You need to take that GPU out of service without killing the work on the other nodes. Node lifecycle is the set of states that tell you what Slurm will do next, and the commands that move a node between them.

Nodes move between states as jobs start and finish, and an operator drives many of the transitions. The diagram shows the main ones, so read it before you run any state-changing command.

These are the commands you will reach for most often.

```bash
sinfo -R -o "%20E %9u %19H %N"            # why nodes are down/drained: reason, who, when, which
sinfo -N -t drain,down -o "%N %T %E"
scontrol update NodeName=gpu[07,12] State=drain Reason="Xid79 GPU3 ticket INC123"
scontrol update NodeName=gpu07 State=resume
scontrol reboot ASAP nextstate=resume reason="kernel update" gpu[01-16]   # drains, reboots when empty, returns to service
scontrol update NodeName=gpu07 State=down Reason="dead PSU"                # jobs on it are requeued/failed
scontrol show node gpu07 | grep -E "State|Reason|Gres|CPULoad|FreeMem"
```

The first two lines are read-only. They list the nodes that are drained or down, along with the reason and the time. Run them first, every time, so you know what the cluster already looks like before you change anything. The third line drains two nodes and attaches a ticket number to the reason. The fourth returns a node to service. The fifth is the clean way to patch a group of nodes, and the sixth marks a node as down because its hardware is dead.

The `scontrol reboot` command is the clean way to patch. It drains the nodes, waits for their jobs to finish, reboots them through `RebootProgram`, and resumes them. The `ASAP` option stops new jobs from starting right away. Always include who, why and the ticket in the reason, because auditors and colleagues rely on it. A reason that says only "maintenance" is hard to act on six weeks later.

Drain and down mean different things. DRAIN stops new work and lets current jobs finish. DOWN means the node is unusable, so its running jobs are requeued if requeue is allowed, or killed. Use down only when the node is truly dead. Draining a node that still has healthy jobs is kinder to those jobs. A simple way to decide is to ask whether the running work can safely finish. If it can, drain. If the node has already crashed, down is the honest state.

A failed node follows a replacement flow. Drain it with a ticket reference, and collect evidence such as logs, a DCGM report and `nvidia-bug-report.sh`. Evidence matters because the vendor will ask for it, and because the logs disappear once the node is rebooted or swapped. Open a vendor case, then swap the hardware. Run burn-in and acceptance tests (burn-in and acceptance tests) before you resume it. Burn-in means running the hardware hard for a while to make the early failures show up. Keep a spare pool, and keep a record of repeat offenders, measured as mean time between failures per node, so marginal hardware shows up early. A node that fails every few weeks is a better candidate for replacement than one that failed once.

Resume a node only after it passes burn-in and acceptance tests, not as soon as the repair is done.

### 6. Troubleshooting playbook

![Slurm: drained nodes and pending jobs](/img/tr/gpu-05/02-slurm-drain.jpg)

*Figure 6.17.1. Node states, the Reason field, drain and resume, and common pending reasons.*

Picture a channel full of messages that say the cluster feels slow. Some jobs are pending, some nodes are down, and nobody agrees on the cause. The fastest way out is a method you follow every time, starting from the symptom. When something breaks, start by finding the symptom in this table. You will see what to check and the usual fix for each row.

| Symptom | Diagnose | Typical resolution |
|---|---|---|
| Node `DOWN`, reason "Not responding" | `ping`, `ssh`, `systemctl status slurmd`, `journalctl -u munge`, time sync | Restart services; reboot; fix network; resume |
| Node `DRAIN` "Kill task failed" | Unkillable step; `ps -eo pid,stat,wchan \| grep ' D'` | Find the D-state cause (mount, GPU); reboot |
| Node `inval` / "Low RealMemory" or "gres count too low" | `slurmd -C`, `slurmd -G`, `nvidia-smi` | Fix hardware/config; DIMM or GPU lost; correct config (parts 6.13 and 6.14) |
| "Prolog error" drain | `slurmd.log` around the time; prolog log | Fix the failing check; resume |
| Jobs fail instantly with `NODE_FAIL` | Node crashed or lost network; `dmesg`, BMC system event log (SEL) | Hardware triage |
| Jobs fail `OUT_OF_MEMORY` | `sacct MaxRSS`, cgroup OOM events in `dmesg` | User request more memory; check `ConstrainRAMSpace`, memory defaults (part 6.13) |
| Job killed `TIMEOUT` | `--time` too small | Checkpointing, signals (part 6.15) |
| Job cannot start: "Requested node configuration is not available" | Request exceeds any node (GPU type, memory) | Correct request or partition |
| Everything slow | `sdiag`, controller CPU, database latency, file system latency | Throttle polling users, tune scheduler, check storage |
| Jobs pending though nodes idle | Reasons (scheduling policy notes), reservations, `MaxCPUsPerNode`, memory defaults, GRES typos | Fix policy/request |
| Accounting missing | `sacctmgr show assoc`, slurmdbd connection | Create associations; check `AccountingStorageHost` and munge |
| GPU job sees no GPU | `gres.conf`, cgroup devices, driver | part 6.14 |
| MPI job fails to launch | `srun --mpi=list`, PMIx versions, firewall | parts 6.16 |
| Scheduler stopped scheduling | `slurmctld` logs, `sdiag`, deadlock after config change, full disk in `StateSaveLocation` | Restart per procedure; fix disk |

Read the table as a set of starting points. Each row names a symptom, the first things to look at, and the usual fix. Use the row to choose where to look, and then confirm the cause before you act. A node that reads "Not responding" might be a dead network, a stopped daemon or a clock that has drifted, and the table tells you which checks separate those cases.

Follow the same method every time, so you do not skip a step. State the symptom exactly, with the job ID, the node and the time. Read `scontrol show` for the object involved, and find the first error in the relevant log near that time. Check the layer below, such as node health, network, storage or time. Change one thing at a time. Finally, record the cause and the fix in the ticket, and update the health check so the next occurrence is caught automatically. Changing one thing at a time matters because, if the cluster recovers after two changes, you will not know which one helped.

### How it fails (node and job operations)

1. A node shows `DOWN` with the reason "Not responding". The controller cannot reach `slurmd`. Check `ping`, `systemctl status slurmd`, the munge service and time sync on the node, then restart the services in that order.
2. A node drains with "Kill task failed". A process is stuck in the `D` state, usually waiting on a stuck mount or device. Find the process with `ps -eo pid,stat,wchan`, fix the cause, and reboot the node if the process cannot be cleared.
3. A node drains with "Prolog error". The prolog exited with a non-zero status. Read the `slurmd` log around that time, and the prolog's own log, then fix the failing check before you resume the node.
4. Jobs fail instantly with `NODE_FAIL`. The node crashed or lost its network. Check `dmesg` and the BMC system event log for hardware faults, then send the node to triage.
5. Jobs end with `OUT_OF_MEMORY`. The memory request is too small for the real use, or the cgroup limit was hit. Compare `MaxRSS` with the request, and read the kernel log for the kill.
6. A job stays in `COMPLETING` for a long time. The epilog is hung, an unkillable step is holding the node, or the node cannot be reached. Check `scontrol show job` and `sinfo` for the nodes involved.
7. Commands are slow, but running jobs keep going. The controller is overloaded by remote procedure calls, often from polling loops. Check `sdiag` for the message types and users that dominate, then throttle the polling.
8. The scheduler stops placing jobs. The controller logs show an error, or the disk that holds `StateSaveLocation` is full. Check the logs, `sdiag`, and free space with `df -h` on the state directory.
9. One GPU node runs every job slowly, but nothing is logged. A GPU dropped off the bus, and no check ran between jobs to catch it. Add a health check that runs between jobs, and drain the node when it fails.
10. Accounting records are missing, or `sacctmgr` cannot connect. The `slurmdbd` service is down, its credentials are wrong, or the user has no association. Check `slurmdbd.log`, then `sacctmgr list associations user=NAME`.

### Common mistakes (part 6.17)

- Draining a node without a reason. Nobody can tell later why it stopped, and the next operator repeats the diagnosis.
- Resuming a node before the cause is fixed. The next job then fails on the same fault.
- Writing a prolog that exits with an error and no log line. The node drains with a vague reason, and the job waits in the queue.
- Writing a health check that is slow or flaky. Nodes move in and out of service, and users see jobs start and fail.
- Rebooting a node with unkillable processes without checking why. A stuck network mount often causes it, and the same mount then hangs the next node.
- Leaving a maintenance reservation in place after the work is done. Nodes stay idle while jobs wait for them.

### Checkpoint questions (20)

<details>
<summary>2. What happens to the compute node and the job when `Prolog`, `Epilog`, or `PrologSlurmctld` exits with a non-zero status?</summary>

If `Prolog` fails, `slurmctld` sets the compute node to **`DRAIN`** and requeues the job. The job is held unless `SchedulerParameters=nohold_on_prolog_fail` is set. If `Epilog` fails, `slurmctld` sets the node to `DRAIN`. If `PrologSlurmctld` fails, batch jobs are requeued and interactive jobs (`salloc` or `srun`) are cancelled.
</details>

<details>
<summary>5. How does `HealthCheckProgram` work in Slurm, what does `HealthCheckNodeState=ANY,CYCLE` do, and does Slurm automatically drain a node when `HealthCheckProgram` exits non-zero?</summary>

`slurmd` runs `HealthCheckProgram` as `root` every `HealthCheckInterval` seconds, on nodes that match `HealthCheckNodeState`. Adding `CYCLE` spreads the runs evenly across the interval, so they do not all hit at the same second and cause a thundering-herd spike against shared storage. Slurm takes no automatic action on the exit code alone. The script itself must explicitly invoke `scontrol update NodeName=... State=drain Reason="..."`.
</details>

<details>
<summary>8. Compare the Slurm node states `DRAINING`, `DRAINED`, and `DOWN`, and when should an operator use `State=drain` vs `State=down`?</summary>

`DRAINING` means the node is marked for drain, refuses new jobs, and waits for its running jobs to finish normally. `DRAINED` means all running jobs have finished, the node is empty, and it stays offline for scheduling until `State=resume`. `DOWN` means the node is unusable at once, and every job running on it is killed or requeued right away. Use `drain` whenever the running jobs can finish safely. Use `down` only when the node has already crashed or suffered a fatal hardware fault.
</details>

<details>
<summary>10. How does `ReturnToService` (`0`, `1`, `2`) interact with nodes drained by `HealthCheckProgram` or an operator?</summary>

With `ReturnToService=1`, which is not the default (`0`), a node that went `DOWN` only because `slurmd` stopped responding (`SlurmdTimeout`) returns to service automatically once it registers with a valid configuration. A node placed in `DRAIN` is different. That covers a drain from an admin, a `Prolog` or `Epilog` failure, or `HealthCheckProgram`. It never resumes on its own under `ReturnToService=0` or `1`. It stays drained until an operator or a verified auto-heal script runs `scontrol update NodeName=... State=resume`.
</details>

<details>
<summary>11. What is an **unkillable step** in Slurm, what is the default `UnkillableStepTimeout`, and how does Slurm respond?</summary>

An unkillable step happens when `slurmstepd` sends `SIGKILL` to a job's processes at termination, but some processes are still alive after `UnkillableStepTimeout`. The default is `60` seconds, or 5 x MessageTimeout, whichever is larger. The usual cause is a thread stuck in uninterruptible kernel sleep (`D` state) inside a hung Lustre or NFS call, an RDMA driver, or a wedged GPU driver. Slurm runs `UnkillableStepProgram` if you configured one, to capture `/proc/<pid>/stack` diagnostics. It also **automatically drains the node**.
</details>

<details>
<summary>12. How do you read `sacct` `ExitCode=0:9` vs `ExitCode=1:0` vs `ExitCode=0:15`?</summary>

Slurm writes `ExitCode` as **`<exit_status>:<signal_number>`**. `0:9` means the process was killed by `SIGKILL` (signal 9). That is typical of the OOM killer, or of `KillWait` expiring after a timeout or cancel. `1:0` means the process exited with a non-zero application return code of 1 and no signal. `0:15` means the process was terminated by `SIGTERM` (signal 15).
</details>

<details>
<summary>19. Why can `nvidia-smi` report `100%` GPU utilization on a completely hung training job, and how do you prove it is a spin-wait hang ?</summary>

When one rank dies or drops off the fabric, the surviving ranks spin in an active `NCCL` CUDA polling kernel while they wait for the collective to finish. That keeps SM occupancy at `100%` in `nvidia-smi`. Check the GPU power draw with `nvidia-smi --query-gpu=utilization.gpu,power.draw`. A spinning H100 draws only about 120 to 180 W at `100%` utilization, while real matrix-multiply work draws 600 to 700 W. Low power at full utilization exposes the hang.
</details>

<details>
<summary>20. What are the five most common causes of `munge` or `slurmd` node registration failures when bringing a compute node online?</summary>

1. Clock skew between the compute node and `slurmctld` that exceeds Munge's TTL. It shows as `Invalid credential`, and the fix is to correct `chronyd`.
2. A mismatched `/etc/munge/munge.key`, or wrong file ownership or permissions. The file must be `0400` and owned by `munge:munge`.
3. Hardware inventory lower than what `slurm.conf` declares. This shows up as `Low RealMemory`, `Low socket*core*thread count`, or `gres/gpu count too low`.
4. A DNS or `/etc/hosts` mismatch between `NodeName` and `NodeAddr`, which causes a `getaddrinfo` failure.
5. A firewall blocking TCP ports `6817` (`slurmctld`), `6818` (`slurmd`) or `6819` (`slurmdbd`).
</details>

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Check the evidence before you change anything. Start with the wide view, find the first error, fix the smallest thing, and then confirm the symptom is gone.

Each case uses the commands from this chapter. Commands that were not run on a live GPU cluster are marked `(not verified on live hardware)`. Check their flags against your Slurm version before you run them.

#### Case 1: A job stays pending, and the reason column shows a value

Situation: a user says a 2-node job on the `gpu` partition has been waiting for an hour. `squeue` shows the state `PD`, which means pending. The reason column shows one of four values: `Resources`, `Priority`, `ReqNodeNotAvail`, or a launch failure such as `launch failed requeued held`.

What you check first:

1. `squeue -j 12345 -o "%i %T %r"` to show the job ID, state and reason on one line.
2. `scontrol show job 12345` for the full record, including the requested nodes, GPUs and time limit.
3. `sinfo -p gpu -o "%N %t %G"` to see the state and GPU count of each node in the partition.
4. `sprio -j 12345` (not verified on live hardware) to see the priority factors of the job.

What the output tells you: `Resources` means the job is waiting for nodes that are busy. This is normal when the queue is full. Check that the request fits the size of the partition. `Priority` means jobs ahead of this one have a higher priority. This is also normal, and the fix is a question about fairness, not a fault. `ReqNodeNotAvail` means the nodes the job needs are down, drained or reserved. Run `sinfo -R` to see why. A launch failure means Slurm tried to start the job on the allocated nodes and could not, often because `slurmd` or a prolog failed on one of them.

The fix: for `Resources` or `Priority`, tell the user the queue position and check that the request is realistic. For `ReqNodeNotAvail`, fix the drained node first (Case 2), or pick another partition. For a launch failure, fix the failing node, then release the held job with `scontrol release 12345` (not verified on live hardware) or resubmit it.

#### Case 2: A node is drained, and the reason is set

Situation: three of sixteen GPU nodes show `drain`. Users see fewer free nodes than the dashboard shows, and jobs queue longer than expected.

What you check first:

1. `sinfo -R` to list every drained or down node with its reason, the time it was set, and the user who set it.
2. `scontrol show node gpu07` to see the `State`, the `Reason`, and the GRES and CPU counts that the controller has on record.
3. `journalctl -u slurmd --since "1 hour ago"` (not verified on live hardware) on the node, or the `slurmd` log file.
4. On the node: `slurmd -C` to compare the hardware with the `NodeName` line, `slurmd -G` to see the GPUs, `nvidia-smi -L` to list the GPUs the driver sees, and `dmesg -T | grep -i xid` for GPU errors.

What the output tells you: a reason such as `gres/gpu count too low (0 < 8)` means the node sees fewer GPUs than configured. Compare `nvidia-smi -L` with `slurmd -G`, and check the Xid lines. A reason such as `Low RealMemory` means the node line in `slurm.conf` claims more memory than `slurmd -C` reports. A reason that names a person or a ticket, such as `replace DIMM, ticket 4411`, means an operator drained the node on purpose. Do not resume that node until the operator confirms the work is done.

The fix: correct the cause first. That can mean reloading the driver, reseating the GPU, or fixing `slurm.conf`. Then check the node again with `slurmd -G` and `nvidia-smi -L`. Resume the node with `scontrol update nodename=gpu07 state=resume`. Confirm with `sinfo -R`, which should show nothing for that node, and `scontrol show node gpu07`, which should show `State=IDLE`.

#### Case 3: The GPU is not visible inside the job

Situation: a job asks for `--gres=gpu:2`. Inside the job, `nvidia-smi -L` lists all eight GPUs on the node, or `CUDA_VISIBLE_DEVICES` is empty, or PyTorch reports zero GPUs.

What you check first:

1. Inside the job, run `echo $CUDA_VISIBLE_DEVICES`, `echo $SLURM_JOB_GPUS`, and `nvidia-smi -L`.
2. `scontrol show job 12345 -d` (not verified on live hardware) to see the GRES that Slurm allocated to the job.
3. On the node, `cat /etc/slurm/gres.conf` (the path can differ on your install) and `slurmd -G`.
4. `cat /etc/slurm/cgroup.conf` and look for `ConstrainDevices=yes`.
5. As a test, run `srun -N1 --gres=gpu:1 nvidia-smi -L`. If this works and the batch script does not, the batch script is the problem.

What the output tells you: if `SLURM_JOB_GPUS` lists GPUs but `CUDA_VISIBLE_DEVICES` is empty, the job received the GPUs and something in the script or the environment cleared the variable. Check how the job starts. If `nvidia-smi -L` lists all eight GPUs, the cgroup is not blocking the devices, so `ConstrainDevices` is off. The variable is only a hint, and any process can still open the device files. If `slurmd -G` shows fewer devices than `gres.conf` names, the device file names in `gres.conf` are wrong, and the GPUs cannot be mapped.

The fix: correct `gres.conf` or `cgroup.conf`, then run `scontrol reconfigure`. Some GRES changes need a restart of `slurmd` on the affected node rather than a reconfigure, so restart it if the test still fails. Run the `srun` test again. The expected result is that `nvidia-smi -L` lists two GPUs and `CUDA_VISIBLE_DEVICES` lists two numbers.

#### Case 4: A multi-node job hangs at NCCL initialization

Situation: a 2-node job with 16 GPUs prints a few NCCL lines and then stops. It produces no error, and the GPUs show 0 percent utilization for thirty minutes.

What you check first:

1. `squeue -j 12345 -o "%i %T %N %r"` to confirm both nodes are allocated and the job is running.
2. `scontrol show hostnames "$SLURM_JOB_NODELIST"` inside the job, and `echo $MASTER_ADDR $MASTER_PORT $WORLD_SIZE` to check the rendezvous values.
3. Re-run with `NCCL_DEBUG=INFO` and read the log for the transport lines, such as `NET/IB` or `NET/Socket`, and for the interface name NCCL chose.
4. On each node, `ibstat` if the fabric is InfiniBand, to check that the port is `Active`.
5. From one node, test that the other node's port answers, for example with `nc -zv <node> <port>` (not verified on live hardware).

What the output tells you: if the log stops after the bootstrap lines and names an interface such as `docker0`, NCCL picked the wrong network. If one rank never prints anything, that rank did not start, so check its per-rank log. If `ibstat` shows `State: Initializing`, the InfiniBand subnet manager is not running. Follow the benchmark ladder in part 6.16 before you blame the training code. If the port in `MASTER_PORT` is already in use, another process holds it.

The fix: set `NCCL_SOCKET_IFNAME` to the interface that reaches the other node. Pick a free `MASTER_PORT`. Fix the subnet manager if the fabric is down. Cancel the stuck job with `scancel 12345`, then resubmit. Add a kill-on-bad-exit option to the launch, such as `srun -K`, so that one dead rank ends the job instead of leaving the others to wait. Then run a short `nccl-tests` check on the same nodes before you rerun the training job.

#### Case 5: `srun` fails to launch, or `slurmd` is down

Situation: `srun` returns an error such as `Unable to create step`, or `sinfo` shows a node as `down*`. The asterisk means the controller cannot reach the node.

What you check first:

1. `scontrol ping` to confirm that `slurmctld` answers. If this fails, the problem is the controller, not the node.
2. `sinfo -N -l` to see the state of every node, one line per node.
3. On the affected node, `systemctl status slurmd` and `journalctl -u slurmd -n 100 --no-pager` (not verified on live hardware) to read the latest errors.
4. On the same node, `systemctl status munge` and `munge -n | unmunge` to check authentication.
5. `scontrol show node gpu03` to see the `Reason` and the last time the node was busy.

What the output tells you: if `slurmd` is failed or inactive, the journal gives the first error. Common causes are a parse error in the configuration, munge not running, or a cgroup mismatch after an OS upgrade. If the munge test fails, check the key and the clock, as in part 6.13. If `slurmd` is active but the node shows `down*`, the controller cannot reach port 6818, so check DNS and the firewall.

The fix: fix the first error in the log, not the last one. Restart `munge` first if authentication failed, then restart `slurmd`. Resume the node if it stays drained after the fix. Confirm with `srun -N1 hostname`, which should print the node name.

#### Case 6: A job ends with OUT_OF_MEMORY or TIMEOUT

Situation: a training job stopped after about two hours. The user asks why, and says the checkpoint was never written.

What you check first:

1. `sacct -j 12345 --format=JobID,State,ExitCode,Elapsed,Timelimit,ReqMem,MaxRSS` to read the final state, the exit code, the elapsed time and the memory use.
2. `scontrol show job 12345` to confirm the `TimeLimit` and the `ReqMem` the job asked for.
3. On the node, `dmesg -T | grep -i -E "killed process|out of memory"` (not verified on live hardware) to see whether the kernel killed a process.
4. The `slurmd` log on the node for messages about the memory limit or the time limit.
5. Check the batch script for `--signal` and for a trap on `SIGUSR1` that saves a checkpoint.

What the output tells you: a state of `OUT_OF_MEMORY`, or an exit code of `0:9`, means a process was killed by signal 9. Compare `MaxRSS` with `ReqMem`. If `MaxRSS` is close to `ReqMem`, the job needed more memory than it asked for. Exit code 137 has the same meaning in a container. A state of `TIMEOUT` where `Elapsed` equals `Timelimit` means the job ran out of time. That is a sizing question, not a bug. If the script has no `--signal` line, Slurm gave the job no warning, so no checkpoint could be saved.

The fix: for memory, set `--mem` (or `--mem-per-gpu`) from the measured `MaxRSS` plus a margin, or fix the leak in the program. For time, ask for a longer `--time` that fits the partition limit. Add `--signal=B:USR1@300` and a trap that saves a checkpoint. Add `--requeue` if the job can resume from its checkpoint. Test the change with a short job first.
