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

### Why this matters for AI infrastructure

Suppose the controller of a GPU cluster dies in the middle of a training run. Which jobs keep running, and which ones are lost? Interviewers ask questions like these, and the answers depend on Slurm. Almost every large GPU cluster that is not Kubernetes-first runs Slurm. NVIDIA DGX SuperPOD reference designs ship with it, and BCM can deploy it for you. The GPU clouds that sell raw clusters to AI labs, such as CoreWeave, Nebius, Lambda, DGX Cloud and others, expose it to customers as the default way to run training jobs. When you log in to one of those clusters for the first time, the scheduler is the first thing you will talk to.

Job descriptions for those roles list Slurm, InfiniBand and NCCL together as hard requirements. The interviews go straight to internals. Interviewers ask what runs where, what happens when the controller dies, how accounting limits actually get enforced, and why a node is `drain`ed. You cannot answer those questions by memorising `sbatch` flags. You need a clear model of the parts and how they talk to each other, and you need to have installed one at least once. The model is the thing that lets you reason about a failure you have never seen before.

This chapter builds that model and walks you through a complete installation. It deliberately stops before partitions, QoS, fairshare and GPU scheduling in depth, which come later in this part. GPU scheduling is in part 6.14, job submission in part 6.15, multi-node training in part 6.16, and operations in part 6.17. Follow the installation yourself, since that is how the parts start to make sense. Reading about a daemon is not the same as watching it refuse to start, and the second experience is the one that sticks.

### 1. What a workload manager does

Picture a cluster with no scheduling software at all. Users ssh to nodes, fight over GPUs, leave stray processes behind, and have no fair way to share the machine. A **workload manager** (also called a batch scheduler or resource manager) fixes this. It solves four separate problems. Keep them apart in your head, because Slurm implements each one with different components.

1. Resource management: know what exists (nodes, CPUs, memory, GPUs, licences) and what is currently in use, and enforce that jobs only use what they were given.
2. Scheduling: decide who runs where and when, given the queue, priorities, limits, fairness policies and the shape of each request. This is the part people usually mean by "the scheduler."
3. Launching and control: start a program on the chosen nodes, set up its environment, track every process it creates, and clean up when it ends or is killed.
4. Accounting: record who used what, for how long, so that you can bill, enforce quotas, balance fairness over time, and answer "why did my job die?" 

Slurm, originally the *Simple Linux Utility for Resource Management*, was created at Lawrence Livermore National Laboratory with several partners. SchedMD leads its development and commercial support. It is open source, written in C, and designed around plugins, which are small add-on modules that the configuration file selects by name. Reports at the end of 2025 said NVIDIA was acquiring SchedMD and promised to keep Slurm open source. Verify the current stewardship before you quote it in an interview. Slurm is the dominant scheduler on the TOP500 supercomputers.

AI training has the same shape as an HPC job. Both are a large, tightly coupled parallel program that must start on many nodes at once. If one node is missing, the whole program waits. That is why Slurm became the natural way to run large GPU training clusters as well, and why a scheduler built for HPC fits AI so well.

The key property to hold on to is that Slurm is a batch system. You describe what you need, such as nodes, GPUs and time, and then submit it. The request waits in a queue until the scheduler can give you exactly that, all at once. Kubernetes works the other way round, with a default model of "start these containers somewhere as soon as possible and keep them running." That difference is why gang scheduling, which starts all the pieces of a job together or not at all, is the default here. Kubernetes needs extra projects to approximate it.

#### Why batch systems exist

Consider a supercomputer that never sits idle. The most efficient pattern is to launch tasks back to back, each one occupying the whole compute field. The moment one task ends, the next one starts. In practice that mode is uncommon, and it usually appears only on a machine built to solve one single task. Most sites run many kinds of work, and not every task can fill the machine. Some tasks only scale to certain sizes. Others need a process count such as a power of two. A scheduler exists to fit that mixed work onto the hardware without leaving holes.

Even when a task could fill the whole machine, someone still has to start the next one right after the last one finishes. Doing that by hand is tedious and easy to get wrong, and it means someone must be awake at the right hour. That is why a machine shared by more than one user needs a batch system, also called a batch manager or resource manager. The phrase "batch processing" comes from old large machines. A single job there had several steps, and each step needed different resources, such as disks, tapes, teletypes and the processor. The batch manager planned the use of all of them as efficiently as possible.

Modern supercomputers rarely describe a job that way. Usually a job asks for one type of resource, such as processors or GPUs, and a count of them. Sometimes it also names attributes, such as memory size or the licenses it needs. Because the way jobs launch and get tracked has changed a lot, older control systems often struggle with today's workloads. The job is now a request, and the batch system is the thing that turns requests into placements.

#### How the pieces of a task management system fit together

A task management system is a software package with at least three parts: the queue manager, the scheduler, and the agents on the compute nodes. Think of the queue manager as the front desk. It accepts a job into the queue, shows the state of queues and jobs, changes the state of nodes, queues and jobs, and launches and tracks each job while it runs. The other two parts do the thinking and the hands-on work, and the front desk coordinates them.

The agents on the compute nodes help start a job and watch it. If a job crashes or someone withdraws it, the agents must stop the processes it left running. That cleanup is what keeps a dead job from holding a node. A node that still holds a dead job's processes looks busy to the scheduler, so the queue behind it waits for nothing.

The scheduler decides when a job starts and which resources it gets. Many systems let you replace the built-in scheduler with a third-party one. The first-come, first-served rule is simple, but it often leaves many processors idle while a large job waits. A better scheduler can use priorities, allowed time windows, and rules that the administrator sets. Those rules are where your site's policy lives.

Choosing the scheduler matters for a second reason. A complex scheduler needs resources of its own. With many nodes and many tasks, it can take tens of minutes to produce a plan, and that is rarely acceptable in production. Pick a scheduler that works well with your own mix of tasks. Some systems use an outside service such as MAUI with Torque. Many commercial and free options exist, including Moab, LSF, Torque, Slurm, SGE, Condor and OpenLava. The best choice is the one your team can operate on a bad night, not the one with the longest feature list.

#### Partitions, batch scripts and the job's view of its resources

The ideas that recur in every HPC resource manager are partitions (often called queues), job priorities, users, agents and schedulers. Partitions matter most because they divide the compute field. Users find it easier to name a partition than to write long lists of extra resources. A GPU partition and a CPU partition let a user say "I want GPUs" in one word, and the scheduler does the rest.

Another key idea is the batch script. Almost every system runs a script rather than a single command line. Even when a system accepts one command, it wraps that command in a temporary script. The batch script runs on the first allocated node when the job starts, and it knows the full details of the resources it received. The script is also the record of what you asked for, so keep it under version control.

Many MPI implementations understand resource managers, so a command such as `mpirun` can run without you listing every node. The PMIx standard gives resource managers and parallel libraries such as MPI one shared interface. A parallel program can then start its processes through the resource manager's agents, which makes startup faster and easier to control. Without that shared interface, every launcher would need its own list of hosts, and a mistake in the list would only show up at run time.

#### Kubernetes and HPC work

Could Kubernetes, Swarm or a similar manager do this work? Sometimes it can, and that can be a good choice. Kubernetes was built to scale services, though. It is not designed for network topology, job priorities or job queuing. Its usual flow is "submit it and forget it," which works when you have more resources than you ask for. When the demand is higher than the supply, that flow starts to fight you.

HPC is usually different. Demand is much higher than supply, so the queue has to be organized carefully. You can make Kubernetes handle this with plugins, sidecars and operators. Before you take that route, ask whether the effort is worth it. There are still cases where it makes sense, so think twice before you choose it for your cluster. The question to ask is which tool keeps the queue fair with the least custom code.

#### Dedicated test partition, scheduler overhead, and compute-node access control (`pam_listfile` and `pam_slurm_adopt`)

In *Supercomputers for Linux SysAdmins* (*Job Management Systems*), Zhumatiy notes that a task management system has at least three components: the **queue manager** itself, the **scheduler**, and the **agents on compute nodes**. Simple "first-come, first-served" queuing leaves many processors idle whenever small tasks wait behind a giant job. An overly complex scheduler, though, can take tens of minutes to compute a schedule across huge resource pools and task queues. That delay is unacceptable in production. The trade-off is between a clever plan that arrives late and a simple plan that arrives on time.

Some legacy systems such as Torque pair with an external scheduler service called **MAUI**. Its site is `http://www.adaptivecomputing.com`. Commercial **Moab** is another option. Other batch managers include **LSF**, **SGE** (Grid Engine), **Condor** and **OpenLava**. You will meet several of these names in old runbooks, so it helps to know which family each one belongs to.

Why not simply use Kubernetes or Swarm for everything? Kubernetes is built for scaling long-running services where capacity exceeds demand, which is the "submit to K8s and forget" model. HPC is different. The resource demand is much higher than the available hardware, and the work needs deep queue prioritization and network topology placement. As Zhumatiy puts it, *"why should you tune a tractor for the Formula-1 races, when you have special race cars?"*

Two practical operational recommendations from that book apply across all HPC batch managers. Both are cheap to set up on day one and expensive to add after users have built habits around the cluster.

1. Dedicated test partition for fast smoke tests: keep production partitions for real work, for example separating nodes with and without accelerators, so users can pick a partition name instead of writing complex resource lists. Then add a small dedicated test partition. Set a strict time limit of `10–15 minutes` and cap the number of queued tasks per user at `3–5`. That policy guarantees that a user can run a quick multi-node test job with minimal data within `1–2 hours`. The test confirms that their code and launch script work before they submit a long production run.
2. Preventing direct compute-node logins (`pam_listfile` and `pam_slurm_adopt`): resource managers allocate nodes to jobs. Unless you lock down SSH access on compute nodes, though, a user can bypass the queue. They can run `ssh` directly to a compute node, or pass an explicit host list to `mpirun`. To prevent unscheduled access, configure PAM (Pluggable Authentication Modules, the Linux login gatekeeper) on compute nodes. Experienced operators find one of two mechanisms to be the best way in practice:
   - Use a scheduler-integrated PAM module such as Slurm's `pam_slurm_adopt`. It lets a user `ssh` into a compute node only if they currently own a running job on that node, and it adopts their SSH session into the job's cgroup.
   - Or have the resource manager's prolog and epilog scripts add and remove the allocated user's name dynamically. They write it to a node-local allowlist file, which the standard `pam_listfile` PAM module checks. The scripts update that file before and after the job runs.

#### Summary: the queue is part of the cluster

The job management system is one of the most important parts of an HPC cluster. Choose it carefully, learn it well and use it wisely. Its configuration shapes how efficiently the cluster works. Different scheduler settings can change how long jobs wait in the queue, and how long nodes sit idle, by several times. A cluster with excellent hardware and a careless queue can feel slower than a modest cluster with a tuned one.

Statistics close the loop. Only with usage statistics can you see how efficiently the supercomputer runs, what real demand exists, and whether you need to expand or modernize. Keep collecting them as part of normal operations. The numbers you collect in a quiet month are the baseline you will compare against when the queue suddenly grows.

### 2. The daemons

When a job is stuck, the first question is which daemon is involved. Slurm is a small set of cooperating daemons, which are background services that each do one job. Learn their names and responsibilities, because every later part assumes you know them. The diagram below shows where each one sits and which ones talk to which.

`slurmctld`, the controller. This is the single brain of the cluster, listening on port 6817 by default. It holds the authoritative in-memory state of every node, partition, job and reservation. It runs the scheduling algorithms, decides allocations, tells compute nodes what to launch, and notices when nodes stop responding. Think of it as the API server, scheduler and controller-manager of Kubernetes combined in one process. Because so much state sits in one process, much of its work is serialised behind internal locks. That is the root cause of the "controller overloaded" failures in section 12. You can run more than one `slurmctld` for high availability, but only one is active at a time (section 5).

`slurmd`, the node agent. You get one per compute node, listening on port 6818. It registers the node with the controller, reporting CPUs, memory, GPUs and uptime. It answers health pings, and it launches and supervises job processes on request. It also runs the prolog and epilog scripts that prepare and clean the node before and after jobs. When the controller stops hearing from a `slurmd` for longer than `SlurmdTimeout`, it marks the node DOWN. A DOWN node is not offered to new jobs until someone or something brings it back.

`slurmstepd`, the step daemon. When a job step starts on a node, `slurmd` forks a `slurmstepd` first. That process starts and watches your program. This is where the work happens: tracking processes through cgroups, applying limits, setting up the task environment, forwarding standard output, and collecting per-step usage. Take a job allocated across 16 nodes. Each step of that job therefore runs 16 of these processes, one per node. When `srun` starts tasks, it talks directly to the allocated nodes' daemons. The controller is involved only to create the allocation. That design is why a job can launch thousands of tasks quickly without overwhelming the controller.

`slurmdbd`, the accounting daemon. Slurm runs without it, but you need it in practice. It sits between `slurmctld` (and the query tools) and a MariaDB or MySQL database, on port 6819. It stores job history, the account and user hierarchy, usage totals, and the limits and QoS definitions that accounting-based policy depends on. Features you might think of as core scheduling require accounting. These include fairshare priority, per-user or per-account limits, QoS, and usage reports with `sacct` and `sreport`. Keeping the database behind a separate daemon is deliberate, because a slow SQL query then cannot stall the scheduling loop. If the database or `slurmdbd` is down for a while, `slurmctld` queues the records it has to write and replays them later, up to a memory limit.

`slurmrestd`, the REST API. This is an optional gateway that exposes Slurm over HTTP with JSON. It is authenticated by JWT or munge. Use it for portals, orchestration and integrations that should not shell out to command-line tools. You will meet it with Slinky and with web front ends. It is always version-matched to the controller, so upgrade it with the controller.

`sackd` and login nodes. On newer versions, a small daemon called `sackd` can run on login or submit nodes. It provides authentication and configuration from the controller, without a local copy of `slurm.conf` (see section 7). That keeps login nodes from drifting out of step with the rest of the cluster.

munge, not part of Slurm but required by default. This is an authentication service that every node runs. It creates and validates credentials that prove which user and group sent a request, using a key shared by all nodes. Section 6 covers it in detail. Without munge running, almost nothing in Slurm can talk to anything else.

The command-line tools (`sbatch`, `srun`, `salloc`, `squeue`, `sinfo`, `scancel`, `scontrol`, `sacct`, `sacctmgr`, `sreport`, `sdiag`) are all clients. They speak the same RPC protocol to the daemons. An RPC is a remote procedure call, a request sent over the network that waits for an answer. A login node needs nothing special beyond the client tools, a valid `slurm.conf` (or configless access) and munge.

### 3. The life of a job

The easiest way to understand the architecture is to follow one job from start to finish. In this example, a user submits a batch script that requests two nodes. Each arrow in the diagram below is one message, and the names on the left are the daemons you have just met.

Read the diagram slowly, one arrow at a time. Each step has a clear owner, and when a job misbehaves, you can ask which owner did not do its part. The walkthrough below follows the same order.

Submission. When you run `sbatch`, it reads your script and extracts the `#SBATCH` directives. It packs the request, covering resources, time limit, account, partition, working directory and environment. It sends that request to `slurmctld` with a munge credential. The controller authenticates the credential and runs any `job_submit` plugin. That plugin is a policy hook that can reject or rewrite requests, for example to force a time limit or add a QoS. The controller also checks the request against the user's association and limits. An association is the link between a user, an account and a cluster, and it is where limits live.

If the request passes, the job gets an ID and enters the queue in state `PENDING`. The user sees "Submitted batch job N" almost immediately, because submission does not wait for scheduling. Only scripts can be submitted with `sbatch`, not binaries. The script is the thing the cluster will run on the first node, so the script itself must be correct before you submit it.

Scheduling. The controller continuously evaluates pending jobs. A main scheduling pass looks at the highest-priority jobs and tries to place them. A separate backfill pass looks further down the queue for smaller jobs that can start now without delaying the expected start of higher-priority jobs. A priority plugin turns age, size, fairshare and QoS into a number that orders the queue. A select plugin decides which CPUs, memory and GPUs on which nodes satisfy the request. For that choice, use `select/cons_tres`. Backfill is the reason a small job can slip past a big one without making the big one wait longer.

The scheduling details, such as priority weights, come later and are beyond this part. For now, remember that the output of scheduling is an allocation, a concrete set of nodes and resources reserved for the job. Until the allocation exists, the job is only a request. After it exists, the job owns those resources until it ends.

A useful way to picture the launch is a fire drill. The controller is the person who rings the bell, and every node must answer that it is ready before the people leave the building. The prolog is the check that the room is safe, and the batch script is the first person to walk out. Each step waits for the one before it, so a single node that never answers holds up the whole allocation, and the logs will say so.

Launch. Once the job is allocated, the controller contacts the first node's `slurmd` to start the batch script. It does not message every node directly, because that would not scale to thousands of nodes. Instead, Slurm uses a hierarchical RPC tree. The controller sends a message to a few nodes, which forward it to others, which forward it again, bounded by the `TreeWidth` setting. Large jobs and node-state updates travel the same way. The tree is what lets a large allocation start in a reasonable time.

Before the script starts, every allocated node runs the prolog, a script you control, to prepare it. For example, it can mount things, check GPU health and set up scratch space. On the first node, `slurmd` forks `slurmstepd`, which starts the batch script as the user. If the prolog fails, the node is not ready, and the job should not start on a broken machine.

Execution and steps. Inside the script, `srun` creates a job step, which is a set of tasks launched in parallel across the allocated nodes. A job can contain many steps. `srun` asks the controller to register the step, and then it contacts the `slurmd` daemons on the allocated nodes. Each of those daemons forks a `slurmstepd` to run its local tasks. This is also where MPI and NCCL-based jobs get their rank and size environment, via PMIx or PMI2 (part 6.16). Rank and size tell each process who it is and how many peers it has.

You can ssh into nodes and run things yourself. Slurm then does not track, limit or clean up those processes, so `srun` is the correct way. A process started by hand can keep using a GPU long after the job that owned it has ended, and nobody will see it on the accounting record.

Completion. When the script ends, or the time limit is hit, or `scancel` is issued, `slurmstepd` makes sure every process in the job's cgroup is gone. The epilog then runs on every node, typically to clean scratch, reset GPUs and check health. Finally, `slurmd` reports completion. The controller frees the nodes, writes the job record to `slurmdbd`, and runs the scheduler again, because the freed resources may let a waiting job start.

These two takeaways also help when a teammate asks why a job is slow. If the training loop itself is slow, the question is about the application and the hardware it runs on. If a command is slow, the question is about the controller or the database. Keeping the two apart saves hours of looking in the wrong place. Write the question down before you open a log, so you know which log to open.

Two takeaways are worth saying out loud in an interview. First, *the controller is on the path of every allocation and every state change, but not on the path of the application's data traffic or of task launch within an allocation.* Second, *the accounting database is written asynchronously from the scheduling path.* Keep both in mind when you debug a slow job, because they tell you where to look first. A slow training job is rarely the controller's fault, and a slow `sacct` is rarely the scheduler's fault.

### 4. Plugins and extension points

Almost every behaviour in Slurm is a **plugin**, and `slurm.conf` picks each one by name. Learn the plugin families and you have a map of the whole configuration file. The table lists each family, the parameter that selects it, and the typical production choice. Read each row as one question Slurm has to answer, such as who is allowed to log in or where a job's processes should run.

| Family | Parameter | What it decides | Typical production choice |
|---|---|---|---|
| Authentication | `AuthType` | How requests are authenticated | `auth/munge` (or `auth/slurm` on newer versions) |
| Node selection | `SelectType` | How CPUs, memory and GPUs are assigned inside nodes | `select/cons_tres` |
| Scheduler | `SchedulerType` | Queue scheduling algorithm | `sched/backfill` |
| Priority | `PriorityType` | How job priority is computed | `priority/multifactor` |
| Preemption | `PreemptType` | Which jobs may be preempted | `preempt/qos` or `preempt/partition_prio` |
| Process tracking | `ProctrackType` | How all processes of a job are found and killed | `proctrack/cgroup` |
| Task launch | `TaskPlugin` | CPU binding and per-task cgroup constraints | `task/affinity,task/cgroup` |
| Accounting storage | `AccountingStorageType` | Where accounting data is stored | `accounting_storage/slurmdbd` |
| Accounting gather | `JobAcctGatherType` | How usage is measured | `jobacct_gather/cgroup` |
| Topology | `TopologyPlugin` | Awareness of the network tree | `topology/tree` or block topology for large IB fabrics |
| MPI | `MpiDefault` | Default `srun --mpi` plugin | `pmix` (if built with PMIx) |
| Job submit | `JobSubmitPlugins` | Policy hook at submission | `lua` for custom rules |
| Task/step hooks | `PlugStackConfig` | SPANK plugins, site-written hooks at launch | for example NVIDIA's Pyxis |

The last column is where to start, not the final answer. Check it against your own site before you copy it. A choice that fits a homogeneous GPU pool may not fit a mixed pool with older nodes, and a choice that fits a lab may not fit a shared production cluster.

Two extension points deserve special mention. The first is `job_submit` plugins, often written in Lua. An administrator uses them to validate and rewrite requests. They can enforce naming, require GPUs to be requested with `--gres`, route a job to the right partition, or add a QoS. Because they run at submission time, a rule here stops a bad request before it reaches the queue.

The second is SPANK plugins (the Slurm plug-in architecture for the job launch path), which hook into the job launch path. Their API stays stable across versions. NVIDIA's Pyxis, which launches containers from `srun`, is a SPANK plugin. Because the interface is stable, a SPANK plugin is the safer place for launch-time site logic than a patched build of Slurm.

Most other plugin interfaces use internal Slurm structures, and they change from version to version. Third-party plugins that are neither SPANK nor `job_submit` therefore tend to break on upgrades. Write your site policy in `job_submit` and SPANK. Avoid custom compiled plugins unless you can maintain them. Every upgrade then costs you a rebuild and a retest, which is time you would rather spend elsewhere.

### 5. State, persistence and high availability

Picture the controller restarting in the middle of a busy afternoon. What does it remember, and what does it have to ask the nodes? The answers depend on where each kind of state lives and what happens when it disappears. The table below sorts the state by where it lives, and the cost of losing each part.

#### What lives where

Before you read the table, think about what a restart would cost you. A lost configuration file is a quick restore from version control. A lost accounting database is a permanent gap in your history. A lost state directory is somewhere in between, because the running jobs may still be on the nodes even though the controller no longer knows about them. Sorting the state by cost tells you where your backup effort should go first.

Each kind of state sits in a different place, and each one has a different cost when it is lost. Read the table as a list of things to back up, and of things that can be rebuilt from other sources.

| What | Where | Lost if it disappears? |
|---|---|---|
| Configuration | `slurm.conf` and friends, in `/etc/slurm` (or served configless) | Cluster cannot start; keep it in version control |
| Controller run-time state: queued and running jobs, node states, reservations | Files in `StateSaveLocation` (for example `/var/spool/slurmctld`) | Queued jobs lost; running jobs may be orphaned or lost |
| Per-node job state | `SlurmdSpoolDir` (for example `/var/spool/slurmd`) | Node forgets running steps on restart |
| Accounting: job history, associations, limits, QoS, usage | MariaDB behind `slurmdbd` | History and every account-based policy |
| Logs | `SlurmctldLogFile`, `SlurmdLogFile`, `SlurmdbdLogFile` or journald | Only diagnosability |

Of these, `StateSaveLocation` is the one that gets operators into trouble. It is how `slurmctld` survives restarts. On startup, the controller reads it back and rebuilds the queue and the cluster state. Then it asks the nodes what is running. The directory must sit on fast, reliable storage with enough free space, and it must be owned by the `SlurmUser`. For HA, it must also be shared between controllers. A state directory that lives on one local disk is a single point of failure that nobody notices until the day it fails.

#### High availability of the controller

Slurm HA (high availability) is active/passive. You list more than one host with `SlurmctldHost`. The first one is primary, and the rest are backups, in order:

```ini
SlurmctldHost=ctl1(10.0.0.10)
SlurmctldHost=ctl2(10.0.0.11)
StateSaveLocation=/shared/slurm/state     # must be reachable and consistent from both
SlurmctldTimeout=120
```

Think of the backup as a second pilot who reads the same checklist as the first. The pilot does not fly the plane, but would take the controls at once if the first pilot stopped responding. The checklist here is the state directory, and the second pilot is only useful if the checklist is current when it is needed.

The primary writes state continuously. The backup runs but stays passive, and it contacts the primary regularly. If the primary does not answer for `SlurmctldTimeout` seconds, the backup takes control, reads the state and starts scheduling. When the primary returns, it resumes control, after the backup hands back state. Three practical consequences follow. Each one is a place where a quiet mistake turns into an outage.

The shared state directory is a single point of failure, unless the storage itself is highly available. Many sites use a replicated or clustered filesystem, or a highly available NFS export. If the storage disappears, the backup has nothing to read, and failover does not help you.

From a user's point of view, the failover looks like a short pause in commands, followed by normal service. The jobs that were running keep running, and the queue picks up where it left off. The pause is the window the clients need to find the new primary, and the length of that window depends on the timeout you set and on how quickly the clients retry.

Clients and `slurmd` try the controllers in order, so failover takes up to about `SlurmctldTimeout` plus reconnection time. During that window nothing new is scheduled, but running jobs continue. Running jobs are not affected, because the work is on the compute nodes, not in the controller.

*Do not* run two active controllers pointing at independent state. The `slurm.conf` manual says that if two controllers are simultaneously acting as primary, the behaviour is destructive. The design requirement is therefore that exactly one controller can ever be primary. To meet it, verify that the standby sees a consistent view of the state directory after the primary's last write, and test that by killing the primary under load. Decide deliberately whether you need external fencing, such as BMC power control, and make sure it does not fight Slurm's own failover. Finally, practise recovery before you need it. A failover you have never run is a guess.

A planned failover is a routine event, not a disaster. You might need to patch the primary controller on a Tuesday morning, and you want the backup to take over in seconds, without a surprise pause for every user. The controls below are the tools for that moment. Practise them on a test cluster first, so that the first real use is not also the first time you have seen the output.

Two controls are worth knowing. `scontrol takeover` tells the first backup to take over immediately, instead of waiting out the timeout. It asks the primary to terminate, or it switches directly if the primary cannot be contacted. That makes it the clean way to do planned maintenance. The parameters `SlurmctldPrimaryOnProg` and `SlurmctldPrimaryOffProg` name programs that run when a controller becomes or stops being primary, so that a virtual IP address can follow the primary. For `slurmd` daemons and clients to find the new primary, they need the full `SlurmctldHost` list. That is one more reason to distribute the same configuration everywhere, or to serve it with configless mode (section 7).

Older tutorials use `ControlMachine`, `ControlAddr` and `BackupController`. Those parameters are deprecated in favour of `SlurmctldHost`. If you copy an old file, check each of those names before you start the daemons, because the error you get may not name the parameter.

#### High availability of accounting

`slurmdbd` has a standby mode too. You set it with `AccountingStorageBackupHost` in `slurm.conf` and with `DbdBackupHost` in `slurmdbd.conf`. The database is the real risk, though. Use a replicated or Galera MariaDB cluster, or a managed database, and back it up. Remember that when accounting is down, `slurmctld` buffers records. If `AccountingStorageEnforce` includes limits, job submission may be rejected, because the limits cannot be checked. Plan for that before the outage, not during it.

### 6. Authentication: munge, and its successor

Every request in Slurm carries an identity. When a user submits a job, when `slurmctld` tells `slurmd` to launch something, or when an admin updates a node, the request arrives with proof of who sent it. By default, that proof is a munge credential. Munge is a tiny service that runs on every node, and it does one thing. Any process can ask the local `munged` for a credential. Any other node's `munged` can decode it and report back the numeric UID and GID of the process that asked for it. This works provided both nodes share the same secret key and their clocks are within a few minutes of each other. This is how Slurm can trust "user 1042 sent this" without passwords. The credential is a short token, and it is checked, not remembered.

Four things follow for installation. Each one is a rule that, when broken, produces an error message that looks like something else.

1. One shared key: every node needs an identical `/etc/munge/munge.key`, on the controller, compute, login and database hosts alike. Only the `munge` user may read it (mode 0400), and `munge` must own it. Create it once, then distribute it securely. A copy that differs by one byte fails in exactly the same way as a missing copy.
2. Consistent identities: munge transports numbers, so the UID and GID numbers must mean the same thing everywhere. Use LDAP/SSSD or a configuration-management system  so that `alice` is UID 1042 on all nodes.
3. Synchronised time: credentials carry a timestamp with a short validity window, five minutes by default. Run chrony or ntpd and monitor skew.
4. A running `munged` and the right socket: the tools talk to `/run/munge/munge.socket.2`. Permissions and directory ownership on that path matter.

Test munge before you install anything else, because it can save you hours. Run these two commands. The first checks the local node, and the second checks the key and clocks across nodes. If both pass, the rest of the install has one less thing to blame.

```bash
munge -n | unmunge                       # local encode and decode
munge -n | ssh node1 unmunge             # cross-node: proves the key and clocks agree
```

If the second command fails, the key or the clocks disagree between the two nodes. Check the key checksum first, then the time sync, because those two causes account for most munge failures.

Newer Slurm releases offer a built-in alternative to munge. It arrived around 23.11 with the `auth/slurm` plugin and the `sackd` daemon. It uses Slurm's own key and token mechanism, which simplifies login nodes. Munge remains the most common deployment. Treat the new method as something to evaluate once you know the basics, and check the SchedMD documentation for your version.

### 7. Configuration files and configless mode

Picture a new compute node that refuses to join the cluster, because its configuration file is one change out of date. Slurm is configured by a family of plain-text files, normally in `/etc/slurm`. Each one covers a different area, and the diagram shows how they connect. Most of the files hang off `slurm.conf`, which is the hub.

Think of `slurm.conf` as the blueprint that every daemon reads from the same page. The controller uses it to decide what exists and how it is scheduled. Each compute node uses it to know its own name, its own size and the controller it should report to. When two copies disagree, each daemon is working from a different blueprint, and no single error message will tell you that. That is why the comparison of configuration files is the first check after any change.

`slurm.conf` is the main file. Historically, it had to be identical on every node. A node whose copy differs from the controller's refuses to join or behaves unpredictably, because the controller compares a hash of the file. Keeping 1,000 copies in sync is how people end up with drift, and drift is hard to see until a job lands on the wrong node. Slurm offers configless mode to avoid that, in which the controller serves the configuration files to nodes and clients itself.

Enabling configless mode takes one line on the controller. Each compute node then needs either a flag or a DNS record to find that controller. Once the nodes can find the controller, they fetch the configuration from it, so you no longer copy files by hand.

```ini
# slurm.conf on the controller
SlurmctldParameters=enable_configless
```

```bash
# on a compute node, start slurmd pointing at the controller
slurmd --conf-server ctl1:6817
# or publish a DNS SRV record _slurmctld._tcp so that no flag is needed
```

Login nodes use `sackd` the same way. With configless mode, you edit configuration only on the controller, run `scontrol reconfigure`, and the nodes pick up the change. Most modern deployments use this mode, including BCM, Slinky and many cloud images. A handful of settings still need a daemon restart rather than a reconfigure, and the manual states which ones. Check the manual before you assume a change took effect.

### 8. Planning and installing

Before you install anything, decide which machine plays which role. In a lab, all the roles can fit on one machine. In a real deployment, you separate them, because a single box that runs the controller, the database and a GPU job will fail in more ways than any one of them alone.

#### Planning roles and sizing

A small production cluster has the roles below. Use the sizing notes as a checklist for each host. Read the table row by row, and ask for each role what would happen if that host went down on a Friday evening.

| Role | Runs | Sizing notes |
|---|---|---|
| Controller(s) | `slurmctld` (primary and backup) | Fast CPU cores (the scheduler is largely single-threaded in critical sections), plenty of RAM, local SSD or a very reliable shared filesystem for `StateSaveLocation`. Not a GPU node. |
| Accounting database host | MariaDB or MySQL, `slurmdbd` | Own host or at least own disk; InnoDB buffer pool sized for the job history. Back it up. |
| Login / submit nodes | client tools, munge, sackd | Scale with number of users; users compile and prepare data here. |
| Compute nodes | `slurmd`, munge | The GPU servers. Reserve some CPU and memory for the OS and daemons (see section 10). |
| Optional | `slurmrestd` host, monitoring exporter | Often on a management node. |

Think of these ports as the doors between rooms in one building. The controller room, the compute room and the database room each need a door the others can open. If a door is shut, the message does not arrive with a helpful note. It simply waits until the sender gives up, which is why this problem so often looks like a slow cluster instead of a network fault.

Open these ports between nodes: 6817 for the controller, 6818 for `slurmd` and 6819 for `slurmdbd`. The `srun` command also opens ephemeral ports on the submit node for I/O and step traffic. If you must restrict those, use `SrunPortRange`. Compute nodes must also resolve and reach each other and the controller by name. A firewall rule that blocks one of these ports usually shows up as a timeout, not as a clear error.

Have these prerequisites in place before you touch any Slurm package. You need DNS or `/etc/hosts` consistency, time sync, and consistent UIDs and GIDs. You also need a shared home or data filesystem, because users need the same paths on every node. Finally, create a dedicated unprivileged `slurm` system user with the same UID on all nodes. Doing this first saves you from debugging a permission problem that was really a naming problem.

#### Installation methods

1. Distribution packages: `apt install slurm-wlm` on Ubuntu or `dnf install slurm` from EPEL on Rocky and RHEL. This is quick to start, but the packages are usually old, and package splits differ between distributions. As listed in *Supercomputers for Linux SysAdmins*, you install `slurm` and `slurm-munge` on compute and control nodes. You can add optional `slurm-perlapi` and `slurm-torque` for Torque script compatibility. The controller node also gets `slurm-slurmctld` and `slurm-plugins`, and compute nodes get `slurm-slurmd`. The database node gets MySQL or MariaDB along with `slurm`, `slurm-munge`, `slurm-slurmdbd`, `slurm-sql`, and `slurm-plugins`. On Slurm 23.11 and later, login nodes can optionally use `slurm-sackd`. Use packages for a lab, and move to source builds once you need a specific version.
2. Build packages from source: download a release from `schedmd.com` or the `https://github.com/SchedMD/slurm` repository. Check out the tag you want, for example `slurm-24-11-5-1`. Then either build directly with `./configure --prefix=/opt/slurm && make && make install`, or build RPMs or DEBs yourself with `rpmbuild -ta slurm-VERSION.tar.bz2` or the Debian packaging flow (`mk-build-deps -i debian/control; debuild -b -uc -us`). This is what serious sites do. You choose the version and enable the features you need: PMIx, NVML, hwloc, UCX, JWT for `slurmrestd`, and the MariaDB `mysql_config` headers for `slurmdbd`. The result is reproducible packages that you can sign and ship in your image pipeline. Install the development headers before you build. A missing `nvml.h` quietly produces a Slurm without `AutoDetect=nvml` support, which is a classic way to lose an afternoon.
3. Use a cluster manager: BCM (Base Command Manager, NVIDIA's cluster manager), DGX OS images or vendor tools install and configure Slurm for you. You still need the knowledge in this chapter to operate it. When the manager's defaults surprise you, this chapter is what lets you read them.
4. Containerised Slurm on Kubernetes: Slinky and Soperator run Slurm in containers. That option suits teams who already run Kubernetes well, and it adds a layer you must understand before you trust it.

#### Versions and upgrades

Think of an upgrade as moving the cluster's memory forward. The database holds the history, the controller holds the live state, and the compute nodes hold only the running work. Upgrading the history first means the newer controller can read what the older one wrote. Upgrading the nodes last means no old node has to understand a message it has never seen. Reversing that order is how a rolling upgrade turns into a stuck cluster.

Releases follow a `YY.MM` scheme and arrive roughly twice a year. Plan each upgrade carefully. Upgrade in this order: `slurmdbd` first, then `slurmctld`, then `slurmd` and clients. Before you start, take a database backup and copy `StateSaveLocation`. Stay within the supported compatibility window. The controller and database daemons understand RPCs and state files from a limited number of earlier major releases, so check the upgrade notes for the exact rule for your version. Skipping versions is the usual way upgrades fail. Upgrades in depth are outside this part.

### 9. Accounting: the account tree

If you install only one optional component, install accounting. Without it you lose fairshare, QoS, per-user and per-account limits, and `sacct`. Suppose you turn on enforcement before the tree exists. A submit from a user with no association is then rejected, and everyone is locked out. The fix is simple, but it is a bad hour to learn it during a live cluster's first day.

The data model is an association tree. Users belong to accounts, and accounts can be nested. An association is a tuple of cluster, account, user and optionally partition. Policy such as limits and shares attaches to associations and accounts. Once enforcement is on, every user must have at least one association before they can submit jobs. Think of the tree as an org chart with a budget attached to each box.

You manage the tree with `sacctmgr`, which creates and modifies the hierarchy and its limits. You read usage with `sacct` and `sreport`. A typical bootstrap looks like this, and the order of the lines matters, because each line depends on the one above it:

```bash
sacctmgr add cluster mycluster
sacctmgr add account ai-research Description="AI research" Organization=lab
sacctmgr add user alice Account=ai-research
sacctmgr list associations format=cluster,account,user,share,qos
```

You set administrative levels per user, using `AdminLevel=Admin`, `Operator` or `None`. Coordinators can manage the users inside an account. That lets a team lead add people to their own group without giving them cluster-wide power. The limits and fairshare weights you attach to accounts are a topic of their own, beyond this part.

The tree is easiest to read when you think of it as a set of budgets. Each account is a pot of shares and limits, and each user draws from the pot of their account. A user who appears under the wrong account is drawing from the wrong pot, and their jobs will be ranked as if they belonged somewhere else. Check the tree after every change, because the mistake is quiet until someone complains about their queue position.

Use `sacctmgr show tree` to check the hierarchy at a glance. The example below shows the cluster, a division account, team sub-accounts and users. Read it from the top down, and check that every user sits under the account you expect.

```
   Cluster  Account       User
 --------   -------       ----
 AIFactory  root
            genai
             llm-pretrain
                          jsmith
            robotics
             cv-vision
                          adoe
```

To create a sub-account, set `parent=`. For example: `sacctmgr add account llm-pretrain parent=genai`. Run `sacctmgr show tree` again afterwards, so you can see the new branch in the picture.

Think of the accounting database as a ledger that grows every day. Without a retention rule, the ledger never closes, and a query that once took a second slowly takes minutes. Purging is the act of closing old pages, and archiving is the act of keeping a copy of those pages somewhere cheap. Pick the retention rule with the people who need the history, because deleting it later is much harder than never deleting it.

Accounting also needs housekeeping, or the database grows without bound. In `slurmdbd.conf`, `PurgeJobAfter` and `PurgeStepAfter`, along with the related `Purge*After` settings, delete old records. If they are unset, records are never purged. Set `ArchiveJobs=yes` if you want purged job records written to an archive. The default is no, and then purged records are simply gone. Decide the retention policy with your finance and audit contacts before you pick the numbers.

`MaxQueryTimeRange` limits how wide a time range one `sacct` or `sreport` query may cover. That protects the database from a single enormous query (failure mode 8). The `slurmdbd.conf` file also holds the database password, so it must be readable only by `SlurmUser`. A password readable by everyone is a leak, even on a private network.

Enforcement is controlled by `AccountingStorageEnforce` in `slurm.conf`, for example `associations,limits,qos`. With enforcement on, a submit from a user with no association is rejected, and limits are applied. Enable it only after the tree exists, or you will lock everyone out. Build the whole tree first, then switch enforcement on.

### 10. A first `slurm.conf`, and the node definition problem

You are about to write your first configuration for a small GPU cluster. Most of the file is routine. The node definition is the line that trips people up, and the rest of this section takes the file one block at a time.

The configuration below is a sound starting point for a small GPU cluster on Slurm 24.x or 25.x. Read each line, because later parts explain the choices in depth. Start from the top, and notice that the file groups its settings by job, so each group answers one question.

```ini
# ---------- slurm.conf ----------
ClusterName=mycluster
SlurmctldHost=ctl1
SlurmUser=slurm
SlurmctldPort=6817
SlurmdPort=6818
StateSaveLocation=/var/spool/slurmctld
SlurmdSpoolDir=/var/spool/slurmd
SlurmctldPidFile=/run/slurmctld.pid
SlurmdPidFile=/run/slurmd.pid
AuthType=auth/munge
CredType=cred/munge

# Scheduling and resource selection
SchedulerType=sched/backfill
SelectType=select/cons_tres
SelectTypeParameters=CR_Core_Memory
GresTypes=gpu
PriorityType=priority/multifactor

# Process tracking and task control with cgroups
ProctrackType=proctrack/cgroup
TaskPlugin=task/affinity,task/cgroup
JobAcctGatherType=jobacct_gather/cgroup

# Accounting
AccountingStorageType=accounting_storage/slurmdbd
AccountingStorageHost=db1
AccountingStorageTRES=gres/gpu
AccountingStorageEnforce=associations,limits,qos
JobCompType=jobcomp/none

# Timers and recovery
SlurmctldTimeout=120
SlurmdTimeout=300
ReturnToService=2
MinJobAge=300
MaxJobCount=50000

# Logging
SlurmctldLogFile=/var/log/slurm/slurmctld.log
SlurmdLogFile=/var/log/slurm/slurmd.log
SlurmctldDebug=info
SlurmdDebug=info

# Nodes and partitions
NodeName=gpu[01-04] CPUs=64 Sockets=2 CoresPerSocket=16 ThreadsPerCore=2 RealMemory=500000 Gres=gpu:8 State=UNKNOWN
PartitionName=gpu Nodes=gpu[01-04] Default=YES MaxTime=2-00:00:00 State=UP
```

```ini
# ---------- cgroup.conf ----------
CgroupPlugin=autodetect       # picks cgroup v1 or v2
ConstrainCores=yes
ConstrainRAMSpace=yes
ConstrainDevices=yes          # required so a job only sees the GPUs it was given
```

```ini
# ---------- gres.conf ----------
AutoDetect=nvml               # needs a Slurm build with NVML support
```

```ini
# ---------- slurmdbd.conf (mode 600, owner slurm) ----------
AuthType=auth/munge
DbdHost=db1
SlurmUser=slurm
LogFile=/var/log/slurm/slurmdbd.log
PidFile=/run/slurmdbd.pid
StorageType=accounting_storage/mysql
StorageHost=localhost
StorageUser=slurm
StoragePass=CHANGE_ME
StorageLoc=slurm_acct_db
```

A few notes cover what older material gets wrong or skips:

- `FastSchedule` was removed years ago. `ControlMachine` and `ControlAddr` are deprecated in favour of `SlurmctldHost`. You do not need an accounting password in `slurm.conf` when you go through `slurmdbd`, because the database password lives only in `slurmdbd.conf`.
- Node definitions are where people suffer. Do not guess the CPU layout. Run `slurmd -C` on the real node. It prints a ready-made `NodeName=... CPUs=... Boards=... SocketsPerBoard=... CoresPerSocket=... ThreadsPerCore=... RealMemory=...` line. Paste that line into your configuration. If `slurmd` registers with a different CPU count, memory or GPU count than `slurm.conf` declares, the controller marks the node `invalid`. It also drains the node, with a reason such as "Low RealMemory" or "Low socket*core*thread count", because it cannot trust the placement it computed. Set `RealMemory` a little below the physical total, so the OS and daemons are not starved. Alternatively, use `MemSpecLimit` and `CoreSpecCount` to formally reserve memory and cores for system use.
- `TaskPlugin=task/cgroup` plus `ProctrackType=proctrack/cgroup` form the foundation of reliable job cleanup. Without them, a killed job can leave a Python process holding GPU memory. The next job then starts with a half-full GPU.
- cgroup v2: modern distributions, such as Ubuntu 22.04 and later and RHEL 9, use cgroup v2 by default. Slurm needs its cgroup v2 support built in, which requires the D-Bus development headers at build time. It also needs the `CgroupPlugin=autodetect` or `cgroup/v2` setting. Mixed or misdetected cgroup versions are a top cause of "slurmd will not start after the OS upgrade" (failure mode 6).
- GPUs: `GresTypes=gpu` plus `Gres=gpu:8` on the node plus `gres.conf` give Slurm the GPU inventory. `ConstrainDevices=yes` is what physically restricts a job to its GPUs. Details, including MIG and per-GPU types, are in part 6.14.
- You can generate a starting cluster configuration with the tool at `slurm.schedmd.com/configurator.html`. Its output is version-specific, so always read it against the manual.

### 11. Bringing it up, and verifying

Picture a first install where the controller starts before the database exists. The controller then fails to reach its accounting host, and the logs point in several directions at once. Order matters when you bring a cluster up for the first time. This sequence works for a first install on a controller, a database host, and compute nodes, and each step depends on the one before it.

1. Users and time: create the `slurm` and `munge` users with fixed, identical UIDs on all nodes. Confirm chrony is synchronised everywhere.
2. Munge: install it, and create the key on one node. Copy the key to all nodes with mode 0400 and owner `munge`. Start `munged`, then test with `munge -n | unmunge` across nodes.
3. Database: install MariaDB, then create the database and the `slurm` user. The SQL below does that in three statements:

   ```sql
   CREATE DATABASE slurm_acct_db;
   CREATE USER 'slurm'@'localhost' IDENTIFIED BY 'CHANGE_ME';
   GRANT ALL ON slurm_acct_db.* TO 'slurm'@'localhost';
   ```

   Then raise `innodb_buffer_pool_size`, `innodb_lock_wait_timeout` and `max_allowed_packet`, as the Slurm documentation recommends for production. A database that starts with default memory settings works for a day and then slows down under a large job history.
4. `slurmdbd`: write `slurmdbd.conf` with mode 600 and owner `slurm`. Start `slurmdbd`, then read its log, because it creates the tables on first start.
5. Controller: put `slurm.conf` (and the other files) in `/etc/slurm`, create the state and log directories owned by `slurm`, and start `slurmctld`.
6. Compute nodes: start `slurmd` on each node. Copy the config, or use configless mode.
7. Accounting hierarchy: run the `sacctmgr` commands from section 9.
8. Verify the cluster with the commands below.

```bash
sinfo                                  # partitions and node states: nodes should be idle, not down or drain
scontrol ping                          # is slurmctld (and the backup) answering?
scontrol show config | less            # the config the controller is really running
scontrol show node gpu01               # per-node state, Gres, CPU layout, Reason if drained
sdiag                                  # scheduler statistics, RPC counts, backfill cycle times
sacctmgr show cluster                  # is the cluster registered in accounting?
srun -N1 -n1 hostname                  # a trivial job end to end
srun -N4 -n4 hostname                  # multi-node launch
sbatch --wrap="sleep 30" && squeue     # batch path, then watch it run
sacct -X --format=JobID,JobName,Partition,Account,AllocCPUS,State,ExitCode   # accounting record
```

A healthy cluster shows nodes `idle`, and `sacct` lists completed jobs with the correct accounts. `scontrol ping` reports the controller as UP. Anything in state `down*`, `drain` or `invalid` carries a Reason. The asterisk in `down*` means the node is not responding. `scontrol show node` and `sinfo -R` both print the reason, and it is nearly always the explanation. Read the reason before you change anything else.

Read the log files when something fails: `slurmctld.log`, `slurmd.log` and `slurmdbd.log`. To see more, run the daemon in the foreground with extra debugging, using `slurmctld -D -vvvv` or `slurmd -D -vvvv`. Then read the first error, not the last one. The first error is usually the cause, and the later ones are the consequences that followed it.

### How it fails (installation and early operation)

Something will go wrong during your first install, and you need a path to follow when it does. The failures below each give you the symptom, the cause, how to diagnose it, and the fix. Each one is a real pattern from first installs, so read them even if your install goes smoothly.

#### 1. "Invalid authentication credential" or "Unable to contact slurm controller"

Every command fails straight away. `slurmd` cannot register, and the logs show munge errors such as `Rewound credential` or `Invalid credential`. The cause can be different munge keys, clock skew over a few minutes, `munged` not running, or wrong permissions on `/etc/munge` or `/run/munge`. To diagnose it, check `systemctl status munge`, and run `munge -n | unmunge` locally and across nodes. Compare `md5sum /etc/munge/munge.key` on each node, and check `chronyc tracking`. The fix is to redistribute the key, correct the permissions, and fix time sync. Then restart munge, and then Slurm.

#### 2. Node shows `invalid`, `drain` with "Low RealMemory" or "Low socket*core*thread count"

Picture a new node that the controller accepts for a few seconds and then pulls out of service. The controller has compared what the node reported with what the configuration promised, and the two did not match. Nothing is broken in the node itself. The problem is the gap between the blueprint and the building, and closing that gap is the job of the checks below.

The node registers and then drains straight away. The node line in `slurm.conf` does not match what `slurmd` discovers. Possible causes are BIOS settings, hyperthreading toggled, memory modules removed, or a GPU missing. Run `slurmd -C` on the node and compare the output with `scontrol show node`, then check the `Reason`. Correct the node definition, or the hardware. Then run `scontrol reconfigure`, followed by `scontrol update nodename=gpu01 state=resume`.

#### 3. Jobs are rejected or accounting commands fail: `slurmdbd` unreachable or DB errors

A quick way to think about this failure is to follow the request. The command talks to `slurmdbd`, `slurmdbd` talks to the database, and the database checks the login. A break at any of those three hops looks the same from the user's chair, which is why the checks below run from the database end back toward the command.

`sacctmgr` hangs, or it says it cannot talk to the database. Once enforcement is on, submissions fail with "Invalid account or account/partition combination". The cause can be `slurmdbd` not running, wrong DB credentials or permissions, `max_allowed_packet` set too small, a blocked port, or no association for the user. Check `slurmdbd.log`, `systemctl status slurmdbd`, `mysql -u slurm -p slurm_acct_db`, and `sacctmgr list associations user=NAME`. Correct the credentials and configuration, and create the association. Switch `AccountingStorageEnforce` on only when the tree is complete.

#### 4. Controller will not start, or starts with an empty queue: `StateSaveLocation` problems

It helps to think of the state directory as the controller's memory on disk. A controller that cannot write to that memory cannot start cleanly, and a controller that reads a damaged memory may start with a missing queue. Both failures look like a broken daemon at first, so check the directory before you touch the daemon.

`slurmctld` exits with a permission or I/O error. Or, after a crash, all queued jobs have vanished. The directory may not be writable by `SlurmUser`. It may sit on a full or slow filesystem, not be shared in an HA pair, or have been wiped during a reinstall. Check the log for `StateSaveLocation` errors, then run `ls -ld` and `df -h`. Correct the ownership and free space, keep state on reliable storage, and back it up before upgrades.

If you must recover from damaged state, know the start-up flags and their cost. By default, `slurmctld` recovers partial state: jobs and node DOWN or DRAIN state with reasons, but not partition state. `slurmctld -R` recovers full state, including partitions. `-i` ignores errors reading state files, and it loses whatever it cannot read. `slurmctld -c` clears all state and deletes every running and queued job. You almost never want that in production. Treat each flag as a decision with a cost, and write down which one you used.

A recovery after two controllers believed they were primary follows a set order. Stop all but one controller first. Restore `StateSaveLocation` from backup, and start with the default or `-R`. Validate with `squeue` and `sinfo` before you reopen the queue. Have users resubmit what was lost. Then find out why the split happened, because the same cause will return if you only fix the symptom.

#### 5. Name resolution and identity problems

Names and numbers are the two ways Slurm identifies a machine and a user. When the name does not resolve, a node cannot be reached. When the number does not match, a user runs with someone else's rights. Both problems are silent until a job misbehaves, which is why it pays to check names and IDs on every node before the first job runs.

`slurmd` logs "Can't find an address", the job runs as the wrong user, or `srun` fails with "Invalid user id". The cause can be a `NodeName` that differs from the real hostname, with no `NodeHostname`/`NodeAddr` set. It can also be DNS or hosts inconsistencies, or UIDs that differ between nodes, because munge forwards numbers. Run `hostname -s`, `getent hosts` and `id user` on each node. Then fix DNS, or set `NodeAddr` or `NodeHostname`. Unify the UIDs through LDAP/SSSD or configuration management.

#### 6. `slurmd` will not start after an OS upgrade: cgroup mismatch

The log reports that a cgroup controller is not available or cannot be mounted. Or all jobs fail at launch. The OS may have switched to cgroup v2 while Slurm was built without v2 support. Alternatively, `cgroup.conf` forces v1, or the systemd unit delegation is missing. Run `stat -fc %T /sys/fs/cgroup`, where `cgroup2fs` means v2. Then run `slurmd -V` and `slurmd -D -vvvv`. Use a Slurm build with cgroup v2 support, set `CgroupPlugin=autodetect`, and keep the OS and Slurm versions on a tested matrix.

#### 7. "Socket timed out on send/recv operation" and a sluggish controller: RPC overload

Commands hang or fail intermittently. `squeue` takes seconds, and the log warns about an RPC backlog. The causes include polling loops, such as users or monitors running `squeue` every second from hundreds of clients. Very high job counts, a too small `MaxJobCount`, accounting back-pressure, a slow `StateSaveLocation`, or thousands of short jobs can also cause it. Each of these adds requests to a controller that serves them one lock at a time.

A useful habit here is to measure before you change anything. The diagnostic counters tell you which kind of request is piling up, and that tells you whether the fix belongs to the users, the monitoring tools or the controller settings. Raising a limit without that information only moves the queue to a different place.

Run `sdiag`. Look at "Remote Procedure Call statistics by message type" and by user, and check the scheduler cycle times. Then throttle and cache the polling. Use `sacct` instead of `squeue` for history, use `squeue --noheader` sparingly, and use exporters that poll once. Set `RPC rate limiting` where available, and raise limits only after you have found the source. This is the first failure to expect at scale, so treat the controller as a shared service with an API budget.

#### 8. Commands slow or timing out while running jobs keep going: the accounting database under strain

`squeue` and `sinfo` hang or time out, but jobs that are already running progress normally. `slurmctld` normally keeps working from a cache when `slurmdbd` is slow. A database problem alone should not freeze scheduling at once, so the time is going somewhere else. A very wide `sacct` or `sreport` query that holds locks is a common culprit. Also, if `slurmdbd` stays down long enough that the controller's accounting queue exceeds its maximum size, messages are dropped. Dropped messages are a gap in the accounting record, and you cannot fill that gap afterwards.

Run `sdiag` and check the server thread count against its maximum, the agent queue and the RPC counts. Check `slurmdbd.log` for lock waits and connection errors. In the database, run `SHOW FULL PROCESSLIST;` to find long-running queries. With the owner's agreement, end the offending query with `KILL <id>;`. Then confirm that `slurmdbd` drains its queue and `slurmctld` recovers. To prevent a repeat, use `MaxQueryTimeRange`, purge old records, and size the database as the Slurm documentation recommends. Ending a query belongs to the database owner, so check before you act.

### 13. Reading the logs: three patterns to recognise

Slurm explains most failures in its logs. You only need to recognise the shapes, and once you have seen them, you will spot them quickly. The three snippets below are illustrative, since the exact wording differs between versions, and each one is an everyday pattern. Treat each snippet as a shape to match, not as text to grep for word for word.

Node flapping. The controller log alternates between "not responding" and "now responding" for the same node. It looks like this:

```
slurmctld: error: Nodes dgx-h100-14 not responding
slurmctld: Node dgx-h100-14 now responding
```

Think of a flapping node like a phone that drops calls in one room of a house. The fault is usually in the wireless path or the handset, not in the phone company's switch. Start with the path between the node and the controller, and only then look at the software on either end.

This is rarely a Slurm problem. Either packets are being dropped on the management network, or the node is so loaded that `slurmd` cannot answer the controller's ping in time. Investigate the network and the node's CPU and I/O load before you touch Slurm settings. Changing a timeout to hide a flapping network only postpones the failure.

Think of a memory limit like the weight limit on a lift. The lift does not argue with the passengers. It simply stops when the limit is crossed, and the user only learns about the limit when the lift stops. A realistic request keeps the lift from stopping in the middle of a ride.

A job killed for memory. A `slurmd` log shows a job's step dying with signal 9 and a memory-limit message for the job's cgroup. The user asked for less memory than the job actually used. The kernel's out-of-memory killer, acting at the cgroup limit, ended the job. This is the same event that gives Kubernetes containers exit code 137, . The fix is a realistic `--mem` request or a leaner program, not a Slurm change.

An invalid RPC after an upgrade. A compute node logs that it received an RPC it does not understand, or that a message had zero bytes. This points to a version mismatch. `slurmd` must never be newer than `slurmctld`. Compute nodes may be older than the controller during a rolling upgrade, which is exactly why the upgrade order is database, then controller, then compute nodes (section 8). Roll the compute node back, or finish upgrading the controller.

### Common mistakes (part 6.13)

- Turning on accounting enforcement before the account tree exists. Every user without an association is then rejected, and the whole cluster looks broken.
- Copying an old `slurm.conf` that still uses removed or deprecated names, such as `ControlMachine` or `FastSchedule`.
- Writing the `NodeName` line from a guess instead of running `slurmd -C` on the real node.
- Installing munge with different keys on different nodes, or letting clocks drift. Test munge first, before anything else.
- Upgrading `slurmctld` before `slurmdbd`. The upgrade order is database, then controller, then compute nodes.
- Running `slurmctld -c` in production to clear an error. That flag deletes every queued and running job.

### Interview angles (part 6.13)

- "What happens to running jobs if `slurmctld` crashes?" The jobs keep running on the compute nodes. New submissions, step launches and queue queries pause until the controller is back or the backup takes over.
- "Why is there a separate `slurmdbd` daemon?" It keeps slow database work away from the scheduling loop. The controller stays fast even when the database is busy.
- "A node shows `drain` with the reason `Low RealMemory`. What do you do?" Run `slurmd -C` on the node, compare it with the `NodeName` line, fix the configuration or the hardware, then resume the node.
- "What is split-brain, and why is it dangerous?" Two active controllers write to the same state directory. They can hand out the same resources twice, which corrupts the cluster state.

### Hands-on lab

A lab that runs on a laptop cannot prove that your cluster works. It can prove that your understanding of the port map, the munge window and the test-partition rule is consistent, and it gives you a quick check before you spend a day on VMs. Run it first, then move to the VM labs, and keep a note of anything the lab predicted that the real system did differently. Those differences are the most useful part of the exercise.

Start with the self-checking Python lab, which you run locally. It checks the Slurm daemon port map (`6817`, `6818`, `6819`), the dedicated test-partition policy from *Supercomputers for Linux SysAdmins* (`check_test_partition_policy`), the `TreeWidth` hierarchical RPC fan-out depth calculator (`compute_rpc_tree_depth`), and the munge shared-key and 5-minute clock-skew validator (`validate_munge_credential`). The three labs below were not run on a live cluster, so they describe the steps you would take, and you should check each result against your own install.

```bash
python3 code/part06/slurm_arch_lab.py
```

**Lab A: a single-node "virtual cluster" on a GCP VM.** The goal is to install the full stack and see every daemon. One machine runs several `slurmd` processes that pretend to be separate nodes. Use an `e2-standard-4` Ubuntu 24.04 VM. If you move to a Nebius GPU VM later, replace the fake nodes with real GPUs. A fake node is a good teacher, because the controller treats it exactly as it treats a real one.

1. Install the prerequisites:

   ```bash
   sudo apt-get update
   sudo apt-get install -y munge mariadb-server slurm-wlm slurmdbd
   ```

   This installs the distribution's Slurm, which is old. Note the version with `slurmd -V`, and compare the parameters you use with that version's man pages (`man slurm.conf`). The goal here is the architecture, not the newest features.
2. Generate the munge key and test it:

   ```bash
   sudo /usr/sbin/mungekey --create --force
   sudo systemctl enable --now munge
   munge -n | unmunge
   ```
3. Create the database as in section 11, step 3. Write `/etc/slurm/slurmdbd.conf` with mode 600 and owner `slurm`, then start `slurmdbd`. Confirm the tables with `mysql -e "show tables" slurm_acct_db`.
4. Write `/etc/slurm/slurm.conf` by using section 10 as a model. This time, define two virtual nodes that share the one machine:

   ```ini
   SlurmctldHost=localhost
   NodeName=vn1 NodeHostname=localhost Port=17001 CPUs=2 RealMemory=3000 State=UNKNOWN
   NodeName=vn2 NodeHostname=localhost Port=17002 CPUs=2 RealMemory=3000 State=UNKNOWN
   PartitionName=debug Nodes=vn[1-2] Default=YES MaxTime=INFINITE State=UP
   ```

   You can also run with `TaskPlugin=task/none` and `ProctrackType=proctrack/linuxproc` on a tiny lab VM if cgroups cause trouble. Note what you gave up.
5. Start `slurmctld`. Then start two `slurmd` processes, one per virtual node, and use `-N` to give each one its node name:

   ```bash
   sudo systemctl start slurmctld
   sudo slurmd -N vn1
   sudo slurmd -N vn2
   ```
6. Verify the setup as in section 11. `sinfo` should show both nodes `idle`. Then run `srun -N2 hostname`, and run `sbatch --wrap="sleep 20"` and watch it with `squeue`.
7. Build the account tree with `sacctmgr`, as in section 9. Turn on `AccountingStorageEnforce=associations` and restart `slurmctld`. Submit as a user with an association and as a user without one, and observe the rejection message. Run `sacct` afterwards.
8. **Observe, do not just run.** Open three terminals and tail `slurmctld.log`, `slurmd.log` and `slurmdbd.log` while you submit a job. Match each log line to a step in the sequence diagram of section 3.

**Lab B: three VMs and a real separation of roles.** Create `ctl1` for the controller and database, and `gpu01` and `gpu02` for compute, all on a private network. Repeat the install with a shared munge key and identically created UIDs. Keep `slurm.conf` identical on all nodes, or use configless mode. Install `slurmd` only on the compute nodes. Add a login VM with only client tools and munge. Verify cross-node `srun -N2 hostname`, and test `scontrol ping`. Then stop `slurmctld` and watch what `sinfo` does. Restart it, and see what happens to a running `sleep` job.

**Lab C: break it on purpose.** On Lab B, break one thing at a time. Stop `munged` on one node. Change the clock by ten minutes. Set `RealMemory` to a larger value than the node physically has, and restart `slurmd`. Make the state directory read-only. Fill the disk that holds it. For each break, write down the symptom, the log line and the fix. Then compare your notes with the eight failure modes above. Breaking one thing at a time is what makes the cause of each symptom clear.

### Exercises

1. Start with the daemons and the RPC fan-out in `code/part06/slurm_arch.py`. Map `slurmctld` (port `6817`), `slurmd` (port `6818`), `slurmstepd`, `slurmdbd` (port `6819`), `slurmrestd`, `sackd` and `munged` to their roles. Then use `compute_rpc_tree_depth(num_nodes=1024, tree_width=50)` to explain how `slurmctld` launches a 1,024-node job in `2` tree hops while sending at most `50` direct RPCs.
2. Work through the munge failures with `validate_munge_credential()` in `code/part06/slurm_arch.py`. Explain what happens when a node has a mismatched `/etc/munge/munge.key`. Explain what happens when its clock is ahead of the controller by more than the 5-minute TTL (`Rewound credential`). Then explain what happens when it is behind by more than 5 minutes (`Expired credential`). Finally, explain to a teammate why numeric UIDs must match across all nodes.
3. Check the test-partition policy with `check_test_partition_policy()` in `code/part06/slurm_arch.py`. This exercise draws on *Supercomputers for Linux SysAdmins*. State the recommended walltime limit (`10–15 minutes`) for a dedicated test partition. State the per-user queued task cap (`3–5` tasks) as well. Then compare `pam_slurm_adopt` with prolog and epilog `pam_listfile` access control.
4. Configure an active/passive `SlurmctldHost` pair with a shared `StateSaveLocation`. Compare the `slurmctld` startup flags, which are default, `-R`, `-i`, and the destructive `-c`. Then write the step-by-step recovery procedure you would follow after a split-brain event. This exercise draws on the HA and failover material in this part.
5. Start with `slurmdbd.conf`. Trace why `slurmctld` talks to MariaDB through `slurmdbd` rather than directly. Build a 3-level `sacctmgr` account tree (`root -> genai -> llm-pretrain -> jsmith`). Then explain why `PurgeJobAfter`, `ArchiveJobs`, and `MaxQueryTimeRange` are required in production. This exercise draws on *Supercomputers for Linux SysAdmins*,.
6. Explain why guessing `RealMemory` or `CoresPerSocket` in `slurm.conf` causes nodes to drain as `invalid` (`Low RealMemory`). Then explain how `ConstrainCores=yes`, `ConstrainRAMSpace=yes`, and `ConstrainDevices=yes` in `cgroup.conf` isolate GPUs and prevent zombie processes. Finally, explain to yourself how `SlurmctldParameters=enable_configless` (`slurmd --conf-server`) eliminates configuration drift across 1,000 nodes.

### Checkpoint questions (20)

<details>
<summary>1. Name the four problems a workload manager solves and the Slurm component most responsible for each.</summary>

The four problems are resource management, scheduling, launching and control, and accounting. For resource management, `slurmctld` tracks state, `slurmd` registers hardware, and `cgroup` enforcement keeps jobs inside their allocation. Scheduling belongs to `slurmctld`'s main scheduling loop, together with the `sched/backfill`, `priority/multifactor` and `select/cons_tres` plugins. Launching and control belongs to `slurmd` and `slurmstepd`, with PMIx wire-up and the prolog and epilog scripts. Accounting belongs to `slurmdbd`, which is backed by MariaDB or MySQL.
</details>

<details>
<summary>2. What does `slurmctld` (port `6817`) do, and why can it become a bottleneck at scale?</summary>

`slurmctld` is the single central brain of the cluster, and it listens on port `6817`. It holds all node, partition and job state in memory. It runs the scheduling and backfill loops, and it processes every submit, query (`squeue`, `sinfo`) and state-change RPC. Much of its state mutation is serialized behind internal locks. That is why polling storms, such as `squeue` in tight loops, or tens of thousands of short jobs can saturate its RPC threads. You can see that saturation in `sdiag`.
</details>

<details>
<summary>3. Why does Slurm use a separate `slurmdbd` daemon (port `6819`) rather than writing to MariaDB directly from `slurmctld`?</summary>

`slurmdbd` keeps the real-time scheduling loop in `slurmctld` away from SQL database latency, lock waits and maintenance outages. It also handles heavy `sacct` and `sreport` queries directly. If `slurmdbd` or MariaDB is temporarily unreachable, `slurmctld` buffers job completion records in memory. It replays them once `slurmdbd` recovers.
</details>

<details>
<summary>4. What is the difference between `slurmd` (port `6818`) and `slurmstepd` on a compute node?</summary>

`slurmd` is the persistent node agent, with one per compute node, listening on port `6818`. It registers hardware with `slurmctld`, answers health pings, and runs node-level prolog and epilog scripts. Whenever a job or `srun` step starts on the node, `slurmd` forks a dedicated `slurmstepd` process for that step. That process creates the job's cgroup, applies CPU, RAM and GPU device constraints, drops privileges to the user, spawns the application tasks, and forwards stdio. When the step ends, it kills all processes in the cgroup.
</details>

<details>
<summary>5. Walk through the life of a batch job from `sbatch` to the accounting record, noting where `munge` and the `TreeWidth` RPC tree act.</summary>

Start with `sbatch`, which sends the job script and resource request to `slurmctld` with a munge credential. The controller then verifies the credential, runs `job_submit` plugins, checks `sacctmgr` associations and limits, and queues the job as `PENDING`. Next, the main or backfill scheduler selects nodes through `select/cons_tres` and moves the job to `RUNNING`. The controller then fans out launch RPCs, authenticated with munge, across the `TreeWidth` RPC tree to the allocated `slurmd` daemons. Each of those runs `prolog`. The first node forks `slurmstepd` to run the batch script, and for `srun` steps, every node forks one. At the end, `slurmstepd` cleans up the cgroup, `slurmd` runs `epilog` and notifies `slurmctld`, and `slurmctld` frees the nodes and sends the usage record asynchronously to `slurmdbd`.
</details>

<details>
<summary>6. What is stored in `StateSaveLocation`, and what do the `slurmctld` startup flags `-R`, `-i`, and `-c` do?</summary>

`StateSaveLocation` holds the controller's persistent runtime state on disk. That includes all queued and running jobs, node `DOWN` and `DRAIN` states with their reasons, and reservations. The startup flags change how much of that state comes back.

- **Default startup:** recovers jobs and node states, but resets partition states to `slurm.conf`.
- **`slurmctld -R`:** recovers full state, including dynamic partition changes.
- **`slurmctld -i`:** ignores errors while reading corrupted state files, which loses the unreadable records.
- **`slurmctld -c`:** **clears all state and deletes every running and queued job.** Never run `-c` in production unless you deliberately want to wipe the queue.
</details>

<details>
<summary>7. How does active/passive `slurmctld` High Availability work, what is `scontrol takeover`, and why is split-brain destructive?</summary>

You list the primary and backup controllers with multiple `SlurmctldHost` lines. They share a common `StateSaveLocation` on HA storage. The primary writes state continuously, while the backup polls it. If the primary stops responding for `SlurmctldTimeout` seconds, the backup reads `StateSaveLocation` and takes over. An admin can also run **`scontrol takeover`** for planned maintenance. `SlurmctldPrimaryOnProg`/`OffProg` can move a VIP. If both controllers ever become active simultaneously (**split-brain**), they overwrite `StateSaveLocation` and issue conflicting allocations to `slurmd` nodes. That corrupts the cluster state.
</details>

<details>
<summary>8. What three prerequisites does `munge` require across every node in the cluster, and how do you test it?</summary>

Three prerequisites apply to every node. First, all nodes need an identical secret key at `/etc/munge/munge.key`, with mode `0400` and owned by `munge`. This covers every controller, login, database and compute node. Second, the numeric UIDs and GIDs must match, because munge encodes them. Every user and system account, such as `slurm` and `munge`, needs the exact same UID and GID everywhere. Third, clocks must agree within munge's TTL window, which is 5 minutes by default, through `chrony` or `ntp`. Test locally with `munge -n | unmunge`, and across nodes with `munge -n | ssh node1 unmunge`.
</details>

<details>
<summary>9. What is Slurm **configless mode** (`enable_configless`), and how do compute and login nodes use it?</summary>

Setting `SlurmctldParameters=enable_configless` on `slurmctld` lets the controller serve `slurm.conf`, `gres.conf`, `cgroup.conf` and `topology.conf` over the network. Compute nodes can find it with `slurmd --conf-server ctl1:6817`, or through a `_slurmctld._tcp` DNS SRV record. Login nodes running `sackd` use it too. You edit the files in one place on the controller and run `scontrol reconfigure`. That removes configuration drift across hundreds of nodes.
</details>

<details>
<summary>10. Why must you run `slurmd -C` on a physical compute node before writing its `NodeName` line in `slurm.conf`?</summary>

`slurmd -C` probes the node's real hardware. It prints the exact `CPUs`, `Boards`, `SocketsPerBoard`, `CoresPerSocket`, `ThreadsPerCore` and `RealMemory` values that `slurmd` will report at registration. If `slurm.conf` declares more RAM or cores than `slurmd` detects at startup, `slurmctld` refuses to schedule onto the node. It drains the node with state `invalid`, and the reason is `Low RealMemory` or `Low socket*core*thread count`. Set `RealMemory` slightly below the `slurmd -C` total, or use `MemSpecLimit`, to leave headroom for the OS.
</details>

<details>
<summary>11. What is the mandatory component upgrade order in Slurm, and why does violating it cause `invalid RPC` errors?</summary>

Always upgrade in this order: `slurmdbd` first, then `slurmctld`, then the `slurmd` compute nodes and client tools. Stay within the supported 2-major-release compatibility window, and back up the MariaDB database and `StateSaveLocation` before you start. Higher-level daemons understand RPCs from older lower-level daemons during a rolling upgrade. A newer `slurmd` that sends new RPCs to an older `slurmctld` fails with unknown or invalid RPC errors.
</details>

<details>
<summary>12. What time limit and per-user queued task cap does *Supercomputers for Linux SysAdmins* recommend for a dedicated test partition, and what two PAM mechanisms stop users from bypassing the scheduler via direct SSH to compute nodes?</summary>

Set a `10–15 minutes` walltime limit, and cap queued tasks at `3–5` per user. That way, researchers can always run a quick multi-node smoke test within `1–2 hours`.

Two PAM mechanisms block unscheduled SSH to compute nodes. The first is Slurm's **`pam_slurm_adopt`** module. It permits SSH only if the user owns a running job on that node. It also places the SSH session inside the job's cgroup, which requires `PrologFlags=Contain`. The second is to have the job `prolog` and `epilog` scripts add and remove the user dynamically in an allowlist. **`pam_listfile`** then enforces that allowlist.
</details>

<details>
<summary>13. Which two plugin types in Slurm have stable APIs across versions and are recommended for custom site policy (*Supercomputers for Linux SysAdmins*)?</summary>

The two are `job_submit` plugins and SPANK plugins. `job_submit` plugins, especially `job_submit/lua`, run inside `slurmctld` at submission time. They can validate, reject or rewrite requests, such as assigning partitions, enforcing `--gres=gpu`, or setting default time limits. SPANK plugins, which are listed in `plugstack.conf`, hook into the job and step launch path on nodes. They use a C API that stays stable across versions. NVIDIA's **Pyxis** container plugin uses this to add `--container-image` to `srun` and `sbatch`.
</details>

<details>
<summary>14. What do `ConstrainCores=yes`, `ConstrainRAMSpace=yes`, and `ConstrainDevices=yes` in `cgroup.conf` do?</summary>

`ConstrainCores=yes` pins the job step to its allocated CPU cores through the `cpuset` cgroup controller. `ConstrainRAMSpace=yes` enforces the job's requested memory limit (`--mem`) through the `memory` cgroup controller. A runaway process then triggers a cgroup OOM kill, instead of crashing the whole node. `ConstrainDevices=yes` uses the `devices` cgroup controller, or an eBPF device filter under cgroup v2, to hide unallocated `/dev/nvidia*` GPUs. For example, a job that asks for 2 GPUs on an 8-GPU node can only access its 2 assigned GPUs.
</details>

<details>
<summary>15. How do you build Slurm RPM or DEB packages from a source tarball (*Supercomputers for Linux SysAdmins*), and why must development headers (`nvml.h`, `mysql_config`, `dbus`) be installed *before* building?</summary>

For RPMs, run `rpmbuild -ta slurm-XX.YY.Z.tar.bz2`. For DEBs, run `mk-build-deps -i debian/control && debuild -b -uc -us`. You can also build from source with `./configure --prefix=/opt/slurm && make && make install`. Slurm's `configure` script auto-detects optional features at build time. The `nvml.h` header comes from the CUDA and driver development files, `mysql_config` from MariaDB development, and `dbus` supports cgroup v2. If any of those headers is missing on the build host, the build still succeeds, but silently, and without `AutoDetect=nvml`, MySQL storage for `slurmdbd`, or cgroup v2 support. That is why you install the headers before you build.
</details>

<details>
<summary>16. What are the three administrative privilege levels in `sacctmgr` (*Supercomputers for Linux SysAdmins*)?</summary>

The first is `Administrator`, also written `Admin`. It has full control over all Slurm and database operations, and `root` and `SlurmUser` have it by default. The second is `Operator`. It can add, modify and remove database objects such as users and accounts, manage reservations, and view `PrivateData`-restricted information. The third is `Coordinator`, a trusted team lead for specific accounts. A coordinator can add users and subaccounts, adjust association limits up to the parent limits, and cancel or requeue jobs within those accounts. You set the level with `sacctmgr update user name=<user> set adminlevel=[admin|operator|coordinator|none]`.
</details>

<details>
<summary>17. In `slurmdbd.conf`, what happens if `PurgeJobAfter` is left unset, and what does `MaxQueryTimeRange` protect against?</summary>

If `PurgeJobAfter` and `PurgeStepAfter` are unset, `slurmdbd` never purges historical records. The MariaDB database then grows without bound until queries slow down. Set `ArchiveJobs=yes` alongside `PurgeJobAfter` to archive records before they are deleted. `MaxQueryTimeRange` caps the time span that a single `sacct` or `sreport` command can query. That stops a user from running an unindexed multi-year query that locks the database.
</details>

<details>
<summary>18. How do you diagnose an RPC storm or sluggish `slurmctld` controller using `sdiag` (*Supercomputers for Linux SysAdmins*)?</summary>

Run `sdiag` and inspect three things. First, check the `Agent queue size` and the server thread count, comparing the thread count against its maximum. Second, check the scheduler and backfill cycle times, which show how many microseconds or seconds each pass takes. Third, check the `Remote Procedure Call statistics by message type`, such as `REQUEST_PARTITION_INFO` or `REQUEST_JOB_INFO`, and the statistics `by user`. The by-user view quickly shows which user's monitoring script is hammering `squeue` hundreds of times per second.
</details>

<details>
<summary>19. What happens to already-running compute jobs if `slurmctld` crashes or is stopped for an upgrade?</summary>

Suppose the controller crashes in the middle of a run. Already-running jobs keep executing normally on the compute nodes. `slurmstepd` and `slurmd` keep supervising the application processes on each node. They buffer completion notifications until `slurmctld` restarts, or until the backup `slurmctld` takes over, within `SlurmdTimeout`. Only new job submissions, new `srun` step launches and queue queries pause while the controller is down.
</details>

<details>
<summary>20. How do you run a multi-node virtual Slurm cluster on a single Linux VM for testing (*Distributed AI Systems* and Lab A)?</summary>

In `slurm.conf`, declare several virtual `NodeName` entries, such as `vn1` and `vn2`. Each one sets `NodeHostname=localhost` with its own port, either `Port=17001` or `Port=17002`. Then start one `slurmd` per virtual node on the VM, using `-N <nodename>`, as in `sudo slurmd -N vn1` and `sudo slurmd -N vn2`.
</details>

## 6.14 Slurm GPU scheduling: GRES, NVML autodetect, MIG and device constraints

### Basics before you start

In simple words, Slurm does not know a GPU by itself. It knows only what you tell it. A generic resource, called a GRES, is any countable item that a job can ask for. GPUs are the most common GRES. You list GPUs in two places. The `slurm.conf` file names the type of resource and how many a node has. The `gres.conf` file says where each GPU lives on the device side, such as `/dev/nvidia0`.

A device file is how Linux exposes a piece of hardware to programs. Each GPU has one, and a job needs access to the right ones. NVML is NVIDIA's management library. It is the software that can ask a GPU about itself, such as how many GPUs exist and what type they are. Slurm can use NVML to fill in the `gres.conf` file for you. This is called AutoDetect.

Three more ideas matter in this part.

- `CUDA_VISIBLE_DEVICES` is an environment variable. It lists the GPU numbers a program may use. It is a hint for the program, not a lock. Real isolation comes from Linux cgroups, which can block access to device files.
- MIG, which stands for Multi-Instance GPU, splits one physical GPU into several smaller, isolated slices. Each slice acts like a small GPU. The slices must be created before Slurm starts.
- MPS, which stands for Multi-Process Service, lets several processes share one GPU's compute at the same time. It shares a GPU. It does not split it.

A tiny example makes the whole idea clear. A node has eight GPUs. A user asks for `--gres=gpu:1`. Slurm picks one free GPU, lets the job see only that device, and counts one GPU in the accounting record. The job does not know about the other seven.

### Why this matters for AI infrastructure

Suppose a job asks for one GPU and then sees all 8 GPUs on the node. Or two jobs land on the same GPU, and both slow to a crawl. These are the symptoms that make GPU scheduling a separate topic from ordinary HPC scheduling. Users must get exactly the GPUs they asked for, close to the right CPU cores and memory, isolated from other jobs, and counted in accounting. When any of these fails, the symptoms are easy to miss. Training can run 30 percent slower because its CPU threads sit on the wrong NUMA node, which is the part of the server that owns a group of CPU cores and the memory attached to them. Nothing crashes, and the training log looks normal. A 4-GPU job can also wait forever, because no node can satisfy its request, and the queue shows only a vague pending reason.

GPU scheduling is also where the cost shows up most clearly. An idle GPU that a job reserved but never used is money spent on nothing. A GPU that two jobs share by accident can corrupt the timing of both. The fixes live in a few configuration files and in the batch script, so the work is less about deep GPU knowledge and more about being precise about what you ask for.

This chapter builds on the `Gres` and `ConstrainDevices` settings from part 6.13 and goes deeper into them. It then covers request syntax, binding and sharing, and diagnosis.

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

#### Manual definition

Sometimes autodetection is not possible, or you want to override what it finds. In that case you write the definitions yourself. Imagine a driver update that stops the detection library from loading. Your manual lines keep the scheduler correct until the library is back.

```ini
# gres.conf
NodeName=gpu[01-16] Name=gpu Type=h100 File=/dev/nvidia[0-3] Cores=0-31  Links=-1,18,18,18,0,0,0,0
NodeName=gpu[01-16] Name=gpu Type=h100 File=/dev/nvidia[4-7] Cores=32-63
```

This example is illustrative. A real `Links` list needs one entry per device of that name, and when you give `Links`, each record covers one device. The `File` entry is what turns a name into an actual device the cgroup can allow or deny, so a missing or wrong file is the most common reason that isolation fails. The `Cores` entry is what lets Slurm keep a GPU's CPUs close to it. The table below explains each parameter, as the man page defines it. `Cores` and `Links` shape scheduling the most, so read those rows carefully.

| Parameter | Meaning |
|---|---|
| `Name`, `Type`, `Count` | Resource name, optional model/type label, number (default 1 per File) |
| `File` | Device files (`/dev/nvidia[0-7]`). Required for cgroup device constraint and for `CUDA_VISIBLE_DEVICES` |
| `Cores` | **Logical core indices** (as in `lstopo -l` "Core L#", not physical OS numbering) that are close to the device; whole sockets (or NUMA nodes with `SlurmdParameters=numa_node_as_socket`) must be specified together because Slurm co-allocates GRES and CPUs at socket granularity. A restart of `slurmctld` is needed after changing `Cores` |
| `Links` | Connection counts to other devices of the same name (`-1` self, `0` none), used to prefer well-connected GPUs; usually autodetected. Note the `/dev/nvidiaN` minor number may differ from the GPU index, which is sorted by PCI bus ID |
| `MultipleFiles` | Several device files per card |
| `UUID` | Device UUID; with `Flags=env_uuid`, `CUDA_VISIBLE_DEVICES` carries UUIDs instead of indices |
| `Flags` | `CountOnly` (count-only resource with no device plugin), `explicit` (not allocated to whole-node jobs unless explicitly requested), `env_uuid`, `one_sharing`/`all_sharing` for MPS |
| `ChunkSizes`/`ChunkOrder` | Restrict how GPU counts are granted (advanced topologies) |

Set `Type` to the product name, such as `h100`, `a100` or `l40s`. Users can then ask for a specific model with `--gres=gpu:h100:4`, and mixed clusters stay schedulable. Keep type strings short and stable. Once they appear in accounting and user scripts, they are hard to rename. The MIG profile docs say a type may be requested as a substring-compatible token.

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

#### Portable resource allocation rules (from *Distributed AI Systems*)

*Distributed AI Systems* (*Best practices: Resource allocation*) makes a point that matters here. Relying on implicit cluster defaults is one of the most common causes of silent training failures. The failures usually appear when batch scripts move from a lab cluster to a shared production HPC system. A script that worked on the lab cluster quietly inherits different defaults on the production system, and the training run fails somewhere far from the cause. The fix is to make every GPU batch script portable and self-documenting. You do that by naming all five core resource dimensions explicitly.

1. Always specify `--nodes`, `--gres`, `--cpus-per-task` (or `--cpus-per-gpu`), `--mem` (or `--mem-per-cpu` / `--mem-per-gpu`), and `--time`. Clusters set very different defaults, such as 1 CPU core or 2 GiB of host RAM per task. With those defaults, PyTorch `DataLoader` workers (`num_workers > 0`) can exhaust host memory and get killed by the Linux OOM killer, even while GPU VRAM has plenty of headroom.
2. Use `--exclusive` for large multi-node training. It guarantees that no other jobs share your allocated nodes. That removes interference from PCIe, NUMA memory bandwidth and the shared filesystem page cache, even if your job does not request every CPU core on the node.

Before you move a batch script to another cluster, write down all five dimensions in its header. That header is the first thing the next person will read, and it saves them from guessing what the cluster used to supply by default.

#### What the job sees

Once the job starts, it needs to know which GPUs it received. Slurm sets a group of environment variables for this, and the `sbatch` man page lists them. `SLURM_JOB_GPUS` holds the GPU indices allocated to the job on the node. The others are `SLURM_GPUS_ON_NODE`, `SLURM_GPUS_PER_NODE`, `SLURM_GPUS_PER_SOCKET`, `SLURM_GPUS` (the total requested) and `SLURM_GPU_BIND`. Each task also gets `CUDA_VISIBLE_DEVICES`. For other vendors, the matching variables are `ROCR_VISIBLE_DEVICES`, `ZE_AFFINITY_MASK` and `GPU_DEVICE_ORDINAL`. When device constraints are on, the indices are relative to the job's allocation. The first allocated GPU is `0`, even if its physical index is 3. That is why a script that hard-codes `CUDA_VISIBLE_DEVICES=3` breaks on one node and works on another. The job sees a renumbered world, and the scripts should follow the renumbering rather than the physical labels.

The helper `code/part06/gpu_env_check.py` prints all of these, plus the output of `nvidia-smi -L`. Run it as the job step to compare request variants:

```bash
srun --gpus-per-node=2 --ntasks-per-node=2 python gpu_env_check.py
srun --gpus-per-node=2 --ntasks-per-node=2 --gpus-per-task=1 python gpu_env_check.py     # one GPU each
srun --gpus-per-node=2 --ntasks-per-node=2 --gpu-bind=none python gpu_env_check.py       # no per-task binding
```

On a machine with no Slurm and no GPUs, the script prints each key as `<unset>` and `nvidia-smi not found`. That confirms the script runs, but the useful output appears only on the cluster. Run all three variants there and compare which GPUs each rank receives before you pick a request style for a real job. The three lines differ in one way each, so the comparison tells you exactly what each option changes.

### 3. Binding GPUs to tasks and CPUs

Binding answers two separate questions. The first is which GPU each task gets. The second is which CPUs a task may use, given its GPU. Picture four ranks on one node. If rank 2 gets a GPU that sits on the other side of the machine from its CPU cores, every host-to-device copy crosses the slow path. The data still arrives, so nothing fails, but each copy takes the long way round. Binding is how you prevent that. It is a promise made at launch, and it costs nothing when the layout is already right.

The first question is answered by `--gpu-bind` or `--tres-bind=gres/gpu:...`. The `srun` man page describes the options. `closest` binds each task to the nearest GRES, which may be several in a NUMA environment. `map:<list>` assigns GPU IDs to tasks, as in `map:0,1,2,3` or `map:0*4,1*4`. `mask:<list>` uses hexadecimal masks per task. `none` turns binding off, including the implicit binding from `--gpus-per-task`.

The same man page also lists `per_task:N`, `single:N` and a `verbose` prefix. With `task/cgroup` and `ConstrainDevices=yes`, the IDs are zero-based indexes relative to the job's allocation. Without that setting, they are global IDs, and you need a whole-node allocation to get predictable results. A `verbose` prefix prints the binding decision, which is useful the first time you test a request.

The first question decides which GPU a rank uses. The second question decides which CPUs that rank may run on, and it is controlled by `Cores=` in `gres.conf` and by `--gres-flags`. By default, the cores near a GPU are preferred. `--gres-flags=enforce-binding` restricts the job to the cores bound to its GRES. That gives better performance, but the job may wait longer. The man page example is a 2-GPU, 1-CPU job that is delayed until both GPUs on one socket are free. `disable-binding` allows any core, which you need when a job wants more CPUs than its GPUs have bound to them. Keep the socket granularity in mind as well. You cannot prefer different cores of the same socket for different GPUs.

A short walkthrough makes the idea concrete. Take a typical 8-GPU, 2-socket HGX node. GPUs 0 to 3 sit on socket 0 (NUMA 0), and GPUs 4 to 7 sit on socket 1. Eight tasks run with `--gpus-per-task=1 --cpus-per-gpu=N --gpu-bind=closest` put each rank on a GPU, with CPUs from the same NUMA node. That matters for host-to-device bandwidth and for NIC proximity, because the NIC also hangs off a socket. Parts 9 and 12 cover the NIC side. To verify the layout, use `nvidia-smi topo -m` for the affinity columns, and `taskset -pc $$` on each rank. 6.12 goes through the launch details.

Before you choose a `--gpu-bind` mode, decide whether your ranks need their GPUs placed near their CPUs, and confirm the layout with `nvidia-smi topo -m`. If the answer is yes, bind. If your ranks do not share data much, a looser setting may be fine. A common mistake is to copy a binding flag from a forum post without checking the topology of the node you are on. The flag is correct for one layout and wrong for another.

### 4. Isolation: what actually stops a job from using other GPUs

An environment variable is only a suggestion. A user's job runs `nvidia-smi` and lists every GPU in the box, and the reason is that nothing stopped it. A process can ignore `CUDA_VISIBLE_DEVICES` and open `/dev/nvidia3` directly, even if that GPU belongs to someone else. Real isolation comes from cgroup device control. Set `TaskPlugin=task/cgroup` and `ConstrainDevices=yes` in `cgroup.conf` (part 6.13). The default for `ConstrainDevices` is `no`, so you have to turn it on. With it on, the job's cgroup gets only the device files of its allocated GRES. Opening any other device then fails with a permission error, and `nvidia-smi` lists only the GPUs you were allocated. This requires that GRES have `File=` entries, or that autodetect supplied them.

Three details matter in practice. The control files `/dev/nvidiactl`, `/dev/nvidia-uvm` and `/dev/nvidia-caps/*` (the last one for MIG) are shared, and jobs are allowed to use them. Containers run the same risk in a different package. A container that starts without the device nodes or the driver libraries will see no GPU at all, which looks like a broken node even when the node is fine. Containers need the device nodes and driver libraries injected, through enroot and pyxis or `nvidia-container-toolkit`, but the cgroup limits still apply to the container's processes. Finally, test isolation every time you change drivers, the kernel, systemd or the container runtime. A systemd update, run with `systemctl daemon-reload`, or a cgroup v2 mismatch has historically reset device permissions and broken isolation on running nodes. Treat that as an operations lesson, and verify it against your own versions. A short incident story shows why. A node runs fine for weeks. Then a routine systemd update runs, and the next job on that node sees every GPU, because the device permissions were reset. Nobody changed the Slurm config, so the team has to check the isolation after every update to be sure.

Two commands make a quick check. The first should list one GPU. The second should not reveal any GPU outside the allocation.

```bash
srun --gres=gpu:1 bash -c 'nvidia-smi -L; ls /dev/nvidia*'          # one GPU listed
srun --gres=gpu:1 bash -c 'CUDA_VISIBLE_DEVICES=1 nvidia-smi -L'    # should not reveal GPUs outside the allocation
```

Run these checks after every driver or runtime change, before you trust the node with jobs again. A check that takes a minute is far cheaper than a job that quietly shares a GPU with someone else. Read the output with a specific question in mind. The first command should show exactly one GPU in the list. The second should show no GPU that the job was not given.

### 5. Sharing a GPU: MIG, MPS and sharding

Whole-GPU allocation is the default, and it is the right default for training. Small workloads such as inference, notebooks and debugging are different. If each one takes a whole 80 GB GPU, the rest of that capacity goes unused. Slurm offers three mechanisms for sharing, and the `gres` documentation describes each of them. Each one trades isolation for density, so choose by what the workload can tolerate.

#### MIG (Multi-Instance GPU)

NVIDIA A100 and H100-class GPUs can be partitioned in hardware into up to seven isolated instances. Each instance gets its own compute units (SMs), memory and bandwidth. Slurm treats each MIG instance as a GPU, "complete with cgroup isolation and task binding." Configuration takes two parts. You turn on `AutoDetect=nvml` in `gres.conf`, and you declare the instances in `slurm.conf`. You can give them types, which must be a substring of the profile string reported at the `debug2` log level:

```ini
AccountingStorageTRES=gres/gpu,gres/gpu:a100,gres/gpu:a100_3g.20gb
GresTypes=gpu
NodeName=tux[1-16] Gres=gpu:a100:1,gpu:a100_3g.20gb:2
```

The key point is that Slurm does not partition the GPU. The MIG instances must already exist. You create them with `nvidia-smi mig` or the GPU Operator's MIG manager, before slurmd starts. The docs say Slurm "does not support dynamic MIG partitioning." The sanity-check AutoDetect mode is also not supported for MIG. To change the layout, you drain the node, reconfigure MIG and restart slurmd. Think of the MIG layout as part of the node's hardware setup, not as something the scheduler can change between jobs. A practical sequence for a layout change is to drain the node, wait for its jobs to finish, recreate the instances, restart `slurmd`, and then resume the node and run a single-GPU test job.

MIG gives you strong isolation and predictable performance. The costs are that it is static, and that it fragments. A 3g.20gb instance, for example, cannot be merged with another instance. MIG instances also have no NVLink or multi-GPU use, and some CUDA features are limited. A MIG slice is a good home for a notebook. It is a poor home for a job that needs to talk to its neighbors over NVLink. Matching the workload to the mechanism is most of the decision, and the table in this section is a quick way to check your choice.

#### MPS (Multi-Process Service)

MPS lets several processes share one GPU at the same time. Each process gets a percentage of the GPU's resources, requested through the `gres/mps` count. In `slurm.conf` you declare it as `Gres=gpu:2,mps:200`, which means 100 per GPU. You can also declare it in `gres.conf`. The count is translated into a percentage, so use multiples of 100 per GPU. The `Cores` parameter is ignored for MPS, because it is copied from the GPU. By default, only one sharing job is allowed per GPU, which is the `one_sharing` setting. The docs say MPS requires `select/cons_tres`. MPS does not isolate memory, so one client can exhaust the GPU's memory. Use it only among users you trust. Picture a notebook fleet where one user loads a large model. Every other user on that GPU can start to see out-of-memory errors, even though their own code did nothing wrong.

#### Sharding

`gres/shard` lets several jobs take turns on a GPU. The docs say that "by default it does not fence the processes running on the GPU nor constrain its device memory." You declare it as `Gres=gpu:2,shard:64`, which gives 32 shards per GPU. Sharding suits homogeneous small jobs. The docs recommend limiting shards per node to the maximum number of simultaneous jobs. Newer versions add opt-in shard device-memory enforcement, which the same docs page describes. If you enable that enforcement, read the docs for your version before you count on it.

#### Choosing

Match your need to a mechanism with the table below. Read down the first column and find the workload that looks like yours.

| Need | Use |
|---|---|
| Training, multi-GPU, performance-sensitive | Whole GPUs, never share |
| Many small inference/dev jobs, isolation required | MIG |
| Many cooperating small processes, throughput | MPS (trusted users) |
| Maximum density, trusted workloads, simple | Sharding |
| Fractional GPUs for notebooks/serving across a platform | Consider Kubernetes (time-slicing, MIG, DRA) |

Mixing MIG and whole-GPU nodes in one cluster is common. A MIG partition serves interactive work, and a whole-GPU partition serves training. Keep them separate so users are not surprised. A quick way to check the split is to submit a one-GPU test to each partition and compare the `nvidia-smi -L` output, because the device names make the difference obvious. A user who lands a training job on a MIG slice will see a slow run and assume their code is at fault, when the real cause is the partition they were sent to.

### 6. Accounting and limits for GPUs

Someone will always ask who used the GPUs and how much. A manager wants to know which team used the most H100 hours last month. Accounting answers that question, and limits cap what any one account can take. When the question arrives, you want the answer to come from the database, not from a spreadsheet that someone updated by hand. Start by adding `AccountingStorageTRES=gres/gpu` and any typed variants. That makes GPU usage appear in `sacct` and `sreport`. You can check it with `sacct -X --format=JobID,AllocTRES%60`.

For limits, `GrpTRES=gres/gpu=64` goes on accounts, and `MaxTRESPerUser=gres/gpu=32` goes on QOS (see the Slurm accounting material). For billing, give GPUs a high weight with `TRESBillingWeights=GRES/gpu=10,...` on the partition. Add `PriorityFlags=MAX_TRES_GRES`, which the man page says needs Slurm 25.05 or later. That way GPU hours dominate cost and fair-share. Typed TRES, such as `gres/gpu:h100`, let you set per-model limits and reports.

The real cost problem is GPU hours consumed by idle jobs. A job that holds a GPU for hours while doing nothing looks identical in the accounting database to a job that is training hard. The database counts allocated time, not useful work. When you read a GPU-hours report, ask whether the hours came from a job that computed or from a job that waited. Those two numbers can look identical in the report and differ completely in cost. Pair accounting with utilisation monitoring. That means DCGM (NVIDIA's Data Center GPU Manager), and the `sstat` and `sacct` GPU usage fields. Those fields appear when `AccountingStorageTRES` includes `gres/gpuutil` or `gres/gpumem`, and they are enabled by `JobAcctGatherParams` and the `acct_gather_energy`/`gpu` plugin. The exact spelling depends on the version.

### 7. Operational notes

Slurm does not know GPU health by itself, so the faults you care about have to be caught elsewhere. Think of Slurm as the scheduler that trusts the node until something tells it otherwise. A GPU that falls off the bus, or that reports Xid, ECC or NVLink faults, should drain its node (see part 6.17). A node health check, a prolog or NHC, and DCGM diagnostics (`dcgmi diag`) can all help you find these faults.

An epilog can reset GPU state between jobs. It can kill leftover processes, though `fuser -k /dev/nvidia*` needs care, and it can clear persistent mode problems (see part 6.17). Persistence mode and MIG state must stay consistent across reboots. Set them in systemd units that run before slurmd starts. If they run after, the node comes up with a layout that does not match the config, and the scheduler sees the wrong devices.

Rolling driver upgrades need an empty node. Use `Reason` strings and reservations to manage that (see part 6.15). A short incident helps here. A GPU on one node fails, and the node stays in service, because the failure is quiet. A training job then runs slowly for hours and nobody knows why. The fault is a GPU that dropped off the bus, and the check that would have caught it is a health check that runs between jobs. Heterogeneous clusters need care too. Avoid letting `--gres=gpu:1` land on an old GPU when the user needs an H100. Use types, partitions, features or a job submit plugin default to prevent it. When you change GRES counts, drain the node first, as the man page notes. Then restart `slurmctld` or `slurmd` as required. Pyxis and enroot expose GPUs according to the Slurm allocation (see part 6.13).

Decide now who drains a node when a GPU fails. That decision is much easier before the page arrives. Write the name of the person or the rotation on the runbook, and write the exact command they run. A runbook that says drain the node, with the command next to it, saves a lot of time in the middle of an incident.

#### Live GPU job monitoring and distributed profiling (from *Distributed AI Systems*)

Once a multi-node GPU job is running, you need to confirm that every allocated GPU is actually computing. A GPU can look idle because it is waiting on data loading or on a hung collective. A collective is an operation, such as an all-reduce, in which every rank in the job must take part before any of them can continue. *Distributed AI Systems*, covers monitoring and debugging. Three approaches help.

1. You can inspect the queue and the GPUs without SSH. Watch job state change in real time with `watch -n 1 squeue -u $USER` and `watch -n 1 scontrol show job <job_id>`. Even on clusters where direct `ssh` to compute nodes is disabled, you can attach to a running job's allocation. Use `srun --jobid=<job_id> nvidia-smi`, or `srun -N 2 nvidia-smi` inside an interactive `salloc` shell, to see `nvidia-smi` across nodes. Stream the output with `tail -f slurm-<job_id>.out`. After a job finishes, query its CPU and memory footprint with `sacct -j <job_id> --format=JobID,JobName,Elapsed,MaxRSS,MaxVMSize,State` and `sacct -u $USER --starttime=2024-01-01`.

2. The SLURMJobMonitor approach polls per-GPU utilisation and VRAM across every node in a job. List the nodes with `squeue -j <job_id> -o "%N" -h`. Then run `srun -w <node> nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits` on each one. The chapter flags two classic anomalies. A straggler or stalled rank shows `utilization < 50%`. That can mean CPU data-loader starvation, a slow storage read, or a rank waiting at a barrier. Imminent VRAM OOM shows as `memory_used_gb / memory_total_gb > 0.95`. That means CUDA caching allocator fragmentation or activation spikes are within 5 percent of exhausting HBM.

3. You can profile GPU compute against `ncclAllReduce` communication. When GPU utilisation looks high but step throughput is slow, the cause may be NCCL polling loops, which spin CUDA kernels at 100% utilization. Wrap 5 training steps in `torch.profiler.profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], record_shapes=True, profile_memory=True, with_stack=True)`. Put `record_function("forward")`, `record_function("backward")` and `record_function("optimizer")` around the matching parts. Export the Chrome trace only on rank 0, with `if dist.get_rank() == 0: prof.export_chrome_trace("trace.json")`. Then print `prof.key_averages().table(sort_by="cuda_time_total", row_limit=10)`. If `ncclAllReduce` dominates `cuda_time_total`, you have an inter-node communication bottleneck. The remedies are a larger micro-batch size, gradient accumulation, or overlapping communication with computation. For lower-level transport diagnostics, enable `export NCCL_DEBUG=INFO`, `export NCCL_DEBUG_SUBSYS=ALL` and `export TORCH_DISTRIBUTED_DEBUG=DETAIL` selectively. Run this profile before you change the model code, because it shows whether the time goes to compute or to communication.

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

#### Other ways this part fails

1. A job asks for a GPU type that Slurm does not know. The job is rejected with an invalid generic resource error. Check that the type appears in `GresTypes` and on the node's `Gres` line, then run `scontrol show node` and `slurmd -G`.
2. A job waits in `PENDING` with a reason such as `Resources` or `ReqNodeNotAvail`. The request cannot be met, for example because of the GPU type, the count, or the memory per GPU. Compare `scontrol show job` with what `sinfo` reports for the nodes.
3. A node drains with `gres/gpu count too low`. NVML or the driver did not load, or a GPU is missing. Check `nvidia-smi`, the `slurmd` log, `slurmd -G`, and `dmesg` for Xid lines.
4. A job sees every GPU in the box. `ConstrainDevices` is off, so the cgroup does not block other device files. Check `cgroup.conf`.
5. Two ranks in one job use the same GPU. The job has no per-task binding, or `--gpus-per-task` is missing. Run the environment check on each rank and compare the output.
6. Copies between host and GPU are slow. The CPU cores for a rank sit on the other NUMA node. Use `--gres-flags=enforce-binding`, and check the layout with `nvidia-smi topo -m`.
7. A job that needs fast GPU-to-GPU links gets a pair with no NVLink. The `Links` field is missing from `gres.conf`. Add the links, and use `--gres-flags=enforce-links` where the job needs them.
8. The MIG slice count is wrong after a reboot. The MIG layout was not created before `slurmd` started. Check the systemd order and run `nvidia-smi -L`.
9. `slurmd` fails with "unable to load NVML". Slurm was built without NVML support, or the NVML library is not on the library path. Check the build and run `ldconfig -p | grep nvidia-ml`.
10. A GPU falls off the bus, but the node stays in service. Slurm trusts the node until something tells it otherwise. Add a health check between jobs, such as `dcgmi diag`, and drain the node when it fails.

### 9. Lab (self-checking simulator; live GPU cluster parts not verified)

Start on your own machine. The Python lab checks the logic without any GPU, so you can run it on a laptop during a commute. It is a model of the logic, not a replacement for the cluster. It verifies that `code/part06/gpu_env_check.py` prints all 15 GPU and Slurm environment variables. It simulates `ConstrainDevices=yes` against `ConstrainDevices=no`, which is cgroup fencing of `/dev/nvidia*` devices. It also simulates task-relative `CUDA_VISIBLE_DEVICES` remapping (`[3, 7] -> 0, 1`). Finally, it tests the SLURMJobMonitor `nvidia-smi` CSV parser and its anomaly detector, which flag `< 50%` GPU utilization stragglers and `> 95%` VRAM OOM risk. Both come from *Distributed AI Systems*.

```bash
python3 code/part06/gpu_env_check_lab.py
```

The steps after the lab need a GPU cluster or a test VM. They were not run on a live cluster, so read each one as a plan to carry out. Once the simulator passes, move to a GPU cluster or a test VM and work through these steps.

1. On a GPU node, run `slurmd -C` and `slurmd -G` with `AutoDetect=nvml`. Record the type, file, cores and links for each GPU, then compare them with `nvidia-smi topo -m`.
2. Write `slurm.conf` and `gres.conf` for the node, then restart. `scontrol show node` should then show `Gres=gpu:h100:8`, or the type you chose.
3. Run `code/part06/gpu_env_check.py` under the three `srun` variants from section 2. Record the environment and the `nvidia-smi -L` output for each rank.
4. Toggle `ConstrainDevices`, and use the isolation script to prove the difference.
5. With 4 tasks, compare `--gpu-bind=closest`, `map:0,1,2,3` and `none`. Print `taskset -pc` and the GPU for each rank.
6. Request more CPUs than are bound to a GPU, first with and then without `--gres-flags=disable-binding`. Observe the pending reason each time.
7. Create two MIG instances with `nvidia-smi mig`, configure Slurm for them, and run two simultaneous jobs.
8. Practise without GPUs by using fake devices in the style of `Name=gpu File=/dev/null Count=4`. Write down the limits you hit. Then check that requests, binding variables and accounting TRES behave as expected.
9. Add `gres/gpu` to `AccountingStorageTRES`, run a job, and check the result with `sacct -X --format=JobID,AllocTRES`.

Finish the simulator first, so that cluster time goes to the parts that only a real node can show. Each simulator check that passes is one less surprise on the node, and each surprise on the node costs a slot that other people wanted.

### Common mistakes (part 6.14)

- Listing a GPU type in a batch script that is not in `GresTypes` or on the node's `Gres` line. The job is rejected before it starts.
- Setting `Gres=gpu:8` on a node that has only seven working GPUs. The node then drains with a count error.
- Relying on cluster defaults for CPUs and memory. A script that works on a lab cluster can fail on a production cluster with other defaults. State `--cpus-per-gpu`, `--mem` and `--time` in the script.
- Setting `ConstrainDevices=no` and assuming `CUDA_VISIBLE_DEVICES` is a security boundary. Any process can open another device file.
- Creating MIG slices after `slurmd` has started. Slurm then sees the wrong number of GPUs until the node is restarted in the right order.
- Reading `100%` GPU utilization as proof of useful work. A stalled collective can also show full utilization.

### 10. Interview angles

Interviewers ask these questions to see whether you can reason about a GPU cluster, not just recite flags. Talk through the trade-off first, and then name the setting that implements it. Each one starts from a symptom or a trade-off, so picture the node or the job behind it. Answer them in your own words.

- How does Slurm know how many GPUs a node has, and how do you verify it?
- What is the difference between `--gres=gpu:4`, `--gpus=4`, `--gpus-per-node=4` and `--gpus-per-task=1`?
- How do you guarantee a job cannot touch GPUs it did not request?
- What are `Cores` and `Links` in `gres.conf` for? What does `enforce-binding` trade off?
- Compare MIG, MPS and sharding on isolation, flexibility and use cases. Can Slurm create MIG slices?
- A multi-node PyTorch job is 25 percent slower than last week. What scheduler-side causes would you check?
- How do you bill GPU hours fairly in fair-share?
- Describe what happens when a GPU falls off the bus mid-job.

### Exercises

The exercises use the lab code and the configuration from this chapter. Each one starts from a situation and then asks you to run something, check a result, or write a configuration. Ask one question at a time as you work, and write down each answer before you check it. Compare your answer with the code or the output named in each exercise. If the two differ, find out which one is wrong before you move on.

1. A user says that Task 0 and Task 1 seem to use the wrong GPUs. Check the `gpu_env_check.py` remapping logic by running the lab with `python3 code/part06/gpu_env_check_lab.py`. Then use `simulate_gpu_binding_and_isolation([3, 7], ntasks=2, constrain_devices=True, gpu_bind="per_task:1")` to see why Task 0 gets `CUDA_VISIBLE_DEVICES=0` and Task 1 gets `CUDA_VISIBLE_DEVICES=1`. Even though `SLURM_JOB_GPUS=3,7` and the cgroup exposes `/dev/nvidia3,/dev/nvidia7`, the indices are relative to the job. Next, set `constrain_devices=False` and `gpu_bind="none"`. Both tasks should then see all 8 `/dev/nvidia0..7` devices and `CUDA_VISIBLE_DEVICES=3,7`.
2. You are building the config for a new cluster with 16 whole-GPU nodes and 4 interactive MIG nodes. Write the `GresTypes`, `AccountingStorageTRES` and `NodeName` entries for `slurm.conf`. The whole-GPU nodes are `gpu[01-16]`, and each has 8 `h100` GPUs. Then write the `gres.conf` entry with `AutoDetect=nvml`. The MIG nodes are `mig[01-04]`. Each one has a whole `a100` GPU and 2 `a100_3g.20gb` MIG instances. This exercise draws on Supercomputers for Linux SysAdmins, and the Slurm `gres` docs. Start with the GPU counts, because every other line depends on them. Then explain how to verify the merged configuration on a node before you start `slurmd`.
3. You are writing the header of a training batch script. It needs 2 nodes, with 4 GPUs on each node. Write a complete `#SBATCH` header with `--nodes=2`, `--ntasks-per-node=4`, `--gres=gpu:4`, `--cpus-per-task=8`, `--mem=128G`, `--time=04:00:00` and `--exclusive`. Follow the resource-allocation guidance in *Distributed AI Systems*. Write each line on its own, and say what it protects against. Then explain why `--gpus-per-node=4` (or `--gres=gpu:4`) is preferred over `--gpus=8` for multi-node NCCL collectives. Think about how many GPUs each node contributes to the collective.
4. A user's 2-GPU job is slow to copy data to the GPUs. The node is a 2-socket, 64-core, 8-GPU HGX node. The `Cores=0-31` entry covers socket 0, which holds GPUs `0–3`. The `Cores=32-63` entry covers socket 1, which holds GPUs `4–7`. Read those two entries as the layout that `gres.conf` describes. Compare what happens with default binding, with `--gres-flags=enforce-binding`, and with `--gres-flags=disable-binding`. Then explain how `Links=-1,18,18,18,0,0,0,0` helps `select/cons_tres` avoid allocating poorly connected GPU pairs.
5. The SLURMJobMonitor anomaly detector is flagging a GPU, and you want to confirm the alert. Feed this output to `parse_nvidia_smi_csv_and_detect_anomalies()` in `code/part06/gpu_env_check_lab.py`. The command is `nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits`. Its output is `94, 65536, 81920` for GPU 0 and `32, 79872, 81920` for GPU 1. Check that GPU 1 triggers both alerts. Explain which alert would have fired on GPU 0 as well, if its values were lower. The straggler alert fires for `< 50%` utilization at `32%`. The high-memory alert fires for `> 95%` VRAM at `78.0 / 80.0 GiB`.
6. You want to see where the time goes in a multi-node training job. The question you are answering is whether compute or communication, and specifically `ncclAllReduce`, takes most of the step. Show how you would instrument 5 steps with `torch.profiler.profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], record_shapes=True, profile_memory=True, with_stack=True)`. Explain why `prof.export_chrome_trace("trace.json")` must be guarded by `if dist.get_rank() == 0:`. Then name the three environment variables that help diagnose low-level NCCL ring and tree stalls: `NCCL_DEBUG=INFO`, `NCCL_DEBUG_SUBSYS=ALL` and `TORCH_DISTRIBUTED_DEBUG=DETAIL`.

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
<summary>3. What core numbering does `Cores=` in `gres.conf` use, and why must `Cores=` cover whole sockets (or NUMA nodes)?</summary>

`Cores=` uses abstract logical core indices. They match `lstopo -l` "Core L#", not the physical OS processor IDs in `/proc/cpuinfo`. Slurm co-allocates GRES and CPUs at socket granularity, so `Cores=` must list every core on the GPU's attached socket. If `SlurmdParameters=numa_node_as_socket` is enabled, it must list the cores of the NUMA node instead. Changing `Cores=` requires a `slurmctld` restart.
</details>

<details>
<summary>4. What does `Links=` in `gres.conf` represent, and how does `slurmctld` use it?</summary>

`Links=` is a comma-separated vector of integer link weights, one entry for each GPU on the node. The value `-1` marks the GPU itself, `0` means no direct link, and higher integers such as `18` stand for NVLink bonds. `slurmctld` uses these weights, which `AutoDetect=nvml` fills in automatically, to group strongly connected GPUs. It does this when a job asks for only some of a node's GPUs.
</details>

<details>
<summary>5. What do `Flags=explicit` and `Flags=env_uuid` do in `gres.conf`?</summary>

- **`Flags=explicit`:** It keeps the GRES out of whole-node `--exclusive` jobs. Users must request it by name with `--gres=...`.
- **`Flags=env_uuid`:** It fills `CUDA_VISIBLE_DEVICES` with GPU or MIG `UUID` strings, such as `GPU-...` or `MIG-...`, instead of integer device indices.
</details>

<details>
<summary>6. Compare `--gres=gpu:4`, `--gpus-per-node=4`, `--gpus=8`, and `--gpus-per-task=1` for a 2-node PyTorch job.</summary>

- **`--gres=gpu:4` and `--gpus-per-node=4`:** These allocate 4 GPUs on each node, so 8 in total across 2 nodes. The layout is symmetric, which suits multi-node NCCL collectives.
- **`--gpus=8` (`-G 8`):** This requests 8 GPUs across the whole job. Slurm can pack them unevenly, such as 6 on one node and 2 on the other, which hurts collective balance.
- **`--gpus-per-task=1`:** This gives each task (`-n`) one GPU. It also turns on `--tres-bind=gres/gpu:per_task:1` implicitly, so each task is bound to its own GPU.
</details>

<details>
<summary>7. Why should batch scripts explicitly specify `--nodes`, `--gres`, `--cpus-per-task`, `--mem`, and `--time` (Distributed AI Systems), and how do `DefCpuPerGPU` and `DefMemPerGPU` protect users who forget?</summary>

Clusters set different defaults, and they often give 1 CPU and very little RAM. Then multi-worker PyTorch `DataLoader` processes can run out of host memory or starve the GPU kernels. Administrators can protect users who forget. At the partition level, set `DefCpuPerGPU`, for example to `8` or `16`, and `DefMemPerGPU`, for example to `65536` for 64 GiB. Then CPU and RAM scale with the number of GPUs whenever a user writes only `--gres=gpu:N`.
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
<summary>10. Which `/dev/nvidia*` control devices must remain accessible to all GPU jobs even when `ConstrainDevices=yes` is enabled?</summary>

Some shared driver control devices must stay open to every GPU job, even with `ConstrainDevices=yes`. They are `/dev/nvidiactl`, `/dev/nvidia-uvm` (Unified Virtual Memory), `/dev/nvidia-uvm-tools` and `/dev/nvidia-caps/*`. The last group is required for MIG capability access.
</details>

<details>
<summary>11. Compare `--gpu-bind=closest`, `--gpu-bind=map:0,1,2,3`, and `--gpu-bind=none`.</summary>

- **`--gpu-bind=closest`:** It binds each task to the GPUs nearest its allocated CPU cores or NUMA domain.
- **`--gpu-bind=map:0,1,2,3`:** It maps task 0 to job GPU 0, task 1 to job GPU 1, task 2 to job GPU 2, and task 3 to job GPU 3.
- **`--gpu-bind=none`:** It turns off per-task binding, including the implicit binding from `--gpus-per-task`. Every task then sees all GPUs allocated to the job on that node.
</details>

<details>
<summary>12. What is the trade-off between `--gres-flags=enforce-binding` and `--gres-flags=disable-binding`?</summary>

- **`--gres-flags=enforce-binding`:** Slurm takes CPUs only from the socket or NUMA cores listed in `Cores=` for the allocated GPUs. That keeps PCIe, NVLink and NUMA locality as good as possible. The cost is that the job may wait longer until matching CPUs and GPUs are free together.
- **`--gres-flags=disable-binding`:** Slurm can pair a GPU with cores from any socket on the node. You need it when a job wants more CPUs per GPU than the GPU's own socket holds.
</details>

<details>
<summary>13. How does Slurm schedule NVIDIA MIG (Multi-Instance GPU) slices, and can Slurm dynamically partition a GPU into MIG instances?</summary>

With `AutoDetect=nvml` in `gres.conf` and typed `Gres=gpu:a100_3g.20gb:2` entries in `slurm.conf`, Slurm schedules each MIG slice as its own GPU. Each slice gets cgroup isolation and task binding. Slurm cannot create or destroy MIG partitions itself. You create the instances first, with `nvidia-smi mig` or with systemd or GPU Operator scripts, and they must exist before `slurmd` starts.
</details>

<details>
<summary>14. Compare MIG, MPS (`gres/mps`), and Sharding (`gres/shard`) for sharing a single GPU across multiple Slurm jobs.</summary>

- **MIG (`gpu:<profile>`):** It partitions the GPU in hardware, covering SMs, L2 cache and HBM bandwidth. Up to 7 instances fit on A100 and H100. You get hardware fault and memory isolation, but the layout is static, and there is no multi-GPU NVLink across slices.
- **MPS (`gres/mps`, such as `mps:200` for 2 GPUs, which is 100 percent per GPU):** It shares SM compute percentages spatially, through the CUDA MPS daemon. It needs `select/cons_tres`. It suits high throughput from cooperating small processes. It has no hardware memory isolation, so one process can run the GPU out of memory.
- **Sharding (`gres/shard`, such as `shard:64`):** It is a generic token for time-sliced sharing across jobs. It is simple and flexible. By default it does not fence GPU processes or their memory, unless you turn on opt-in shard memory enforcement.
</details>

<details>
<summary>15. How do you track per-GPU-model usage in `slurmdbd` and ensure GPUs dominate fair-share billing?</summary>

1. Add both generic and typed GPU TRES to `slurm.conf`: `AccountingStorageTRES=gres/gpu,gres/gpu:h100,gres/gpu:a100`.
2. Configure high GPU billing weights on the partition (`TRESBillingWeights="GRES/gpu=10,CPU=1,Mem=0.1G"`), and optionally set `PriorityFlags=MAX_TRES` (or `MAX_TRES_GRES` in Slurm 25.05 and later) so GPU hours determine fair-share billing.
</details>

<details>
<summary>16. Why does a compute node enter `DRAIN` state with reason `gres/gpu count too low (0 < 8)` after a reboot, and how do you fix it (Distributed AI Systems, and `gres.conf(5)`)?</summary>

`slurmd` may have started before the NVIDIA kernel module (`nvidia.ko`), the NVML library or the MIG partition layout was ready. Or a GPU may have fallen off the PCIe bus, which shows up as an `Xid` hardware fault in `dmesg`. To check, confirm that all 8 GPUs appear in `nvidia-smi` and in `slurmd -G`. Make sure the systemd service starts `slurmd.service` after `nvidia-persistenced` and the MIG setup. Then clear the drain with `scontrol update NodeName=<node> State=RESUME`.
</details>

<details>
<summary>17. How can you inspect live `nvidia-smi` metrics across all nodes of a running batch job when direct SSH to compute nodes is disabled (Distributed AI Systems)?</summary>

Attach a diagnostic step to the running job's allocation with **`srun --jobid=<job_id> nvidia-smi`**. To query one allocated node, add `-w <node>` and the query flags: `srun --jobid=<job_id> -w <node> nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits`.
</details>

<details>
<summary>18. In the SLURMJobMonitor tool (Distributed AI Systems), what two thresholds detect straggler ranks and imminent VRAM OOM across allocated GPUs?</summary>

- **Low GPU utilization (`utilization < 50%`):** It flags a straggler or stalled GPU. Common causes are a CPU `DataLoader` bottleneck, a slow storage read, or a rank blocked at a collective barrier.
- **High GPU memory usage (`memory_used_gb / memory_total_gb > 0.95`):** It flags a GPU using more than 95% of its total HBM, which warns of an imminent OOM crash.
</details>

<details>
<summary>19. Why can `nvidia-smi` report `100%` GPU utilization even when a distributed job is stalled or bottlenecked on communication, and how do you confirm the real bottleneck (Distributed AI Systems)?</summary>

Active NCCL spin-wait kernels keep the CUDA streaming multiprocessors busy while they wait for network packets. So `nvidia-smi` can show `100%` `utilization.gpu` even when the job is stalled on communication. To confirm the real bottleneck, wrap 5 training steps in `torch.profiler.profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], ...)`. Then inspect `prof.key_averages().table(sort_by="cuda_time_total")`, or open the Chrome `trace.json` exported on rank 0. Those show whether `ncclAllReduce` communication kernels dominate the CUDA execution time.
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

### Why this matters for AI infrastructure

Picture a researcher who submits a training job on Friday evening, goes home, and comes back on Monday to an empty log file. The job either ran for hours and left nothing useful behind, or it never ran at all. Nothing in the training code was wrong. The mistake was in how the job was asked for, and the cluster did exactly what the script said.

The user-facing side of a GPU cluster is a handful of commands, so most of the expensive mistakes are small. A multi-node script runs everything on one node, because one line is missing its launcher. An array of 1,000 jobs has no throttle, so it floods the shared file system with reads at the same moment. A requeued job overwrites its own log, and that erases the only evidence of the crash. A training run is killed at its time limit without a checkpoint, so the GPUs spent the night and left nothing behind. And `mpirun` is launched inside a batch script without binding, so the processes may land on cores in a way the scheduler did not plan for.

Operators write the documentation, the templates, the `job_submit` plugins and the wrapper scripts that prevent these mistakes. They also answer the tickets when the mistakes happen anyway. A `job_submit` plugin is a small hook in the scheduler that can check or change a job at the moment it is submitted. This chapter gives you the working vocabulary for both sides, so you can write the script yourself and read the support ticket from the other end.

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

In a multi-node batch script, a command without `srun` runs once, on the first node. The linter in section 9 warns about multi-node scripts that contain neither `srun` nor `mpirun`, and that warning exists for exactly this reason. Here is a small test that makes the point. Suppose the script requests `#SBATCH --nodes 2` and `#SBATCH --ntasks-per-node 2`, and then runs `echo Start; srun hostname; echo End`. The two `echo` lines run once, on the first allocated node, which is Step 0. The `srun hostname` line runs four times across the two nodes (`n10`, `n11`, `n11`, `n10`, in arbitrary completion order). The `srun` prefix is what spreads the work across the nodes. Remove it, and the same script runs its commands once, on the first node, while the second node stays idle.

You can even launch multiple `srun` steps in parallel inside a single allocation. Sometimes you want two different jobs side by side, such as a small data preparation step and a larger trainer, sharing the same reservation. For example, inside a 4-CPU allocation, you can run `srun -n 1 ... &` alongside `srun -n 3 ... &`. The `&` sends each step to the background, so the script continues without waiting. Section 3 explains what happens when two steps want the same CPUs.

#### The 6-stage Slurm job life cycle (*Supercomputers for Linux SysAdmins*)

Slurm carries out a sequence of steps behind the scenes for every job. You never type these steps, but they explain a lot of what you see. They explain why a job is rejected at submit time, why a broken node drains right after launch, and how stray processes get reaped at the end. The sequence below comes from *Supercomputers for Linux SysAdmins*, *Job Life Cycle*.

Stage 1 is submission, through `sbatch`, `srun` or `salloc`. The controller, `slurmctld`, checks whether your association and QoS allow the job to queue. A QoS is a quality-of-service policy that sets limits and priorities for a class of jobs or users. The controller then invokes registered SPANK plugins. SPANK plugins are small add-ons that can add custom flags to `sbatch` and `srun`, such as NVIDIA `pyxis` adding `--container-image`. It also invokes `job_submit` plugins, which validate or rewrite job requests. If a request is going to be wrong, this is the stage where it should be caught, because nothing has been spent yet.

Stage 2 runs the `Prolog` script or scripts. A Prolog is a script that the administrator runs before user code starts. Before your code runs, Slurm executes them as `root` on every allocated compute node. They verify hardware readiness and clean `/tmp`, `/dev/shm` and leftover IPC semaphores. Shared memory and semaphores are how processes on one node coordinate, so stale ones from an earlier job can confuse a new one. Remember that `Prolog` execution time is bounded. If a `Prolog` script returns a non-zero exit code, Slurm aborts the job launch, drains the offending node, and requeues or cancels the job. Draining means the node stops taking new work until someone checks it.

Stage 3 creates the job step. `slurmd` spawns `slurmstepd`, which invokes step plugin hooks. The step daemon creates the Linux cgroup namespace (`task/cgroup`), applies CPU, RAM and GPU device constraints, and starts Step `0`. Step 0 is the batch script itself, running on the first node. This is where the limits you asked for become real, so a process that exceeds its memory request is stopped here by the kernel, not by Slurm polling it.

Stage 4 is the running phase. Each `srun` you issue launches a numbered step, such as `JOBID.0` or `JOBID.1`. At every `HealthCheckInterval`, `slurmd` runs the configured `HealthCheckProgram`. That program must be fast and completely non-intrusive, because it runs often and must not slow down your job. It checks for kernel `dmesg` or GPU hardware errors, and it drains unhealthy nodes. A node that starts throwing GPU errors in the middle of a run is caught here, before the next job lands on it.

Stage 5 is preemption, and it happens only when triggered. Higher-priority jobs preempt running jobs according to `PreemptType` and `PreemptMode`. The modes are `REQUEUE`, `CANCEL` and `SUSPEND,GANG`. Requeue puts your job back in the queue, cancel ends it, and suspend with gang scheduling pauses it so that another job can use the same resources for a while. The scheduling policy notes cover them.

Stage 6 is the end of the job. The batch script may exit, be cancelled, or hit its `--time` limit. In every case, Slurm sends `SIGTERM` to all job processes across the allocated nodes. `SIGTERM` is a polite request to stop, and a well-written program can use it to save its state. After `KillWait`, Slurm follows with `SIGKILL`, which cannot be caught and ends the process at once. Then it runs the `Epilog` script as `root` on every allocated node, to verify cleanup. The Epilog is the mirror image of the Prolog. It is where stray processes are removed and the node is made ready for the next job.

#### Simulating a multi-node GPU cluster on a single physical machine (from *Distributed AI Systems*)

You have written a multi-node training script, and the shared production queue is busy. Each test submission can wait for hours before it even starts, and a bug found at the end of that wait costs the whole afternoon. A faster way is to test the script on one multi-GPU workstation first. You can run several `slurmd` daemons, each on its own TCP port, so that they act as separate nodes. The scheduler sees two machines, and your script sees two nodes, even though only one physical box is involved.

This technique is covered in *Distributed AI Systems* under *Simulating a Multi-Node cluster*. It requires Slurm built with `--enable-multiple-slurmd`. The configuration below creates two virtual nodes on one 8-GPU host. Each virtual node gets its own port, and each one is mapped to its own physical GPU device, so that the two nodes do not fight over the same card.

```ini
# slurm.conf — two virtual nodes (node6, node7) on one 8-GPU host
NodeName=node6 NodeHostname=localhost Port=17016 CPUs=112 RealMemory=240000 Gres=gpu:1 State=UNKNOWN
NodeName=node7 NodeHostname=localhost Port=17017 CPUs=112 RealMemory=240000 Gres=gpu:1 State=UNKNOWN
PartitionName=gpu Nodes=node[6-7] Default=YES MaxTime=INFINITE State=UP

# gres.conf — map each virtual node to a dedicated physical GPU (/dev/nvidia6 and /dev/nvidia7)
NodeName=node6 Name=gpu File=/dev/nvidia6
NodeName=node7 Name=gpu File=/dev/nvidia7
```

Once the daemons start, `sinfo` reports `gpu* up infinite 2 idle node[6-7]`. That line is your first proof that the scheduler sees two nodes. You can then verify multi-node execution with `srun -N 1 hostname` and `srun -N 2 hostname`, or with a quick smoke test such as `srun -N 2 --gres=gpu:1 --cpus-per-task=4 python code/train.py`. The first command should print one hostname, and the second should print two. Run these checks before you move the script to production, because a mistake that is cheap to find here is expensive to find in the shared queue.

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
export OMP_NUM_THREADS=$SLURM_CPUS_PER_GPU   # see section 7; set per your site
srun --mpi=pmix python train.py --resume-if-exists
```

The details below come from the `sbatch(1)` man page. Every `#SBATCH` line must come before the first executable command, because the shell treats those lines as comments once real commands start. Command-line options override them, so you can change a value for one run without editing the file. The script must also start with `#!`, which tells the system which interpreter to use. A script that skips the `#!` line is the first error the linter in section 9 catches.

Set the time with `--time=D-HH:MM:SS` or `HH:MM:SS`. Always provide one, because backfill works best with an accurate limit. Backfill is the scheduler's habit of slipping short jobs into the gaps in front of bigger ones, and it can only do that if it knows how long each job will take. The scheduling policy notes cover backfill. A flexible job can use `--time-min` to start with less time, which gives the scheduler more room to fit it in.

By default, stdout and stderr go to `slurm-%j.out` in the submission directory. For arrays, the default is `slurm-%A_%a.out`. The filename patterns include `%j` for the job ID, `%A` and `%a` for the array job and index, `%x` for the job name, `%N` for the short hostname (one file per node), `%u` for the user, `%t` for the `srun` task ID, and `%%` for a literal percent sign. **The directory in `--output` must exist before the job starts.** If it does not, the job fails silently with no log. Create it in a wrapper script, or submit from a directory that already has it. It is an easy mistake to make, and it hides the cause of the failure.

The `--open-mode` option accepts `append` or `truncate`, and its default comes from the cluster's `JobFileAppend` setting. A requeued job reuses its job ID, so its log filename is the same as before. With truncate mode, the second run erases the first run's log, including the traceback that explains the crash. Use `append`, or include something unique in the filename, so the history of every attempt is kept.

The default for `--export` is `ALL`, which copies the submitter's environment into the job. That includes loaded modules and conda environments, so the job depends on whatever the shell happened to have when you submitted. For reproducibility, use `--export=NONE` with an explicit `module purge` and `module load`, or with `source`, inside the script. With `NONE`, you must also use absolute paths or set `PATH` yourself. On some sites, `--export=NONE` with `sbatch` also needs `--get-user-env` or login-shell tricks, so check your local documentation before you rely on it.

`--container` is available in recent releases (OCI). OCI means the Open Container Initiative, the standard that container images follow. Sites that use pyxis add `--container-image` and similar options. Container launch is covered by the container notes. Use `--constraint="h100&ib"` to select nodes by feature, as explained in the Slurm configuration notes. A feature is a label that the administrator puts on nodes, such as a GPU model or a fast network, so your job can ask for exactly the hardware it needs.

Use `--wrap="command"` to submit a one-line command without a script file. This is handy for a quick test, but a script file is better for anything you will repeat. Use `--test-only` to check a request, which reports when and where the job would start without submitting it. Use `--parsable` in scripts, because it prints only the job ID, which makes the next submission in a chain easy to write. Set `--mail-type=END,FAIL --mail-user=...` for notifications, but only if the site runs mail. The options `--begin=now+1hour`, `--deadline=...`, `--hold`, `--nice`, `--reservation`, `--qos` and `--account` control scheduling, and The scheduling policy notes cover them.

#### Summary of primary `sbatch` / `srun` keys (*Supercomputers for Linux SysAdmins*)

The table below lists the primary `sbatch` and `srun` keys and what each one means. Keep it open the first few weeks you write scripts, because most of the options you need are in it.

| Key | Meaning |
|---|---|
| `-p partition` / `--partition` | Target partition name |
| `-n NUMBER` / `--ntasks` | Total number of tasks (processes) |
| `-N NUMBER` / `--nodes` | Number of compute nodes |
| `--ntasks-per-node N` | Number of tasks launched on each node (combined with `-n`/`-N`) |
| `-A account` / `--account` | Charge resource usage to the specified account |
| `--gres=NAME:NUMBER[,...]` | Request Generic Resources per node (e.g., `--gres=gpu:8`) |
| `-C` / `--constraint=...` | Require node feature expressions (e.g., `--constraint="h100&ib"`) |
| `-d condition` / `--dependency` | Defer job start until dependency condition holds (e.g., `afterok:123`) |
| `-i` / `-o` / `-e file` | Standard input, output, and error file paths (default `slurm-%j.out`) |
| `-J name` / `--job-name` | Job name (defaults to script filename or command) |
| `--requeue` / `--no-requeue` | Allow or forbid automatic requeuing on node failure or preemption |
| `-t` / `--time=TIME` | Maximum wall-clock limit (`D-HH:MM:SS`); job is terminated on expiration |
| `-w nodelist` / `--nodelist` | Request specific node hostnames |
| `-x nodelist` / `--exclude` | Exclude specific broken or slow nodes |
| `--qos=NAME` | Request a specific Quality of Service (`QoS`) |

Read the table as a quick reference. Options such as `--dependency` and `--requeue` are the ones this chapter returns to in later sections. The `-x` option is worth remembering too. When one node keeps failing your jobs, you can exclude it for a single submission while the administrator looks at it.

#### Rank-specific logging vs interleaved stdout (from *Distributed AI Systems*)

Imagine a multi-rank training job that has been running for a while. You open the log to check the loss, and you find progress bars, warnings and a stack trace all mixed together, with lines from different processes in the middle of each other. In multi-node distributed training, every rank writes to the same `slurm-%j.out` file by default, so this is what you get. *Distributed AI Systems* under *Logging and output*, covers this. You have three clean layers of control, and each one fixes a different part of the problem.

Layer 1 is a per-node log file. Use `#SBATCH --output=logs/train_%j_%N.out` and `#SBATCH --error=logs/train_%j_%N.err`, so that each node (`%N`) writes to its own file. This keeps the nodes apart, but the ranks on one node still share a file.

Layer 2 is task-prefixed output. Running `srun --label python train.py` prefixes every stdout and stderr line with the global task ID, such as `0: ...` or `1: ...`. Now you can grep for one rank and see only its lines. This is the quickest fix when you are debugging.

Layer 3 is a per-rank Python log. Configure Python's `logging` module so that every rank logs to `train_rank_{rank}.log`. Only `rank == 0` attaches a `logging.StreamHandler()` to console stdout. The other ranks write quietly to their own files, and the console shows the progress of the one rank that matters most for a human reading along.

#### Environment variables

Slurm sets many environment variables, and the man pages list them all. The ones below are the ones you will use constantly. Picture a script that works when you test it by hand inside `salloc`, then fails inside a batch job with an empty rank. The fix is almost always to know which variable exists in which context, so the table is worth a careful read.

| Variable | Meaning |
|---|---|
| `SLURM_JOB_ID`, `SLURM_JOB_NAME`, `SLURM_JOB_PARTITION`, `SLURM_SUBMIT_DIR` | Job identity and where you submitted from |
| `SLURM_JOB_NODELIST` (`SLURM_NODELIST`), `SLURM_JOB_NUM_NODES` (`SLURM_NNODES`) | Nodes of the allocation. The nodelist is compressed (`gpu[01-04]`): expand with `scontrol show hostnames "$SLURM_JOB_NODELIST"` |
| `SLURM_NTASKS`, `SLURM_NTASKS_PER_NODE`, `SLURM_TASKS_PER_NODE`, `SLURM_CPUS_PER_TASK`, `SLURM_CPUS_ON_NODE`, `SLURM_MEM_PER_NODE` | Shape of the allocation |
| `SLURM_PROCID`, `SLURM_LOCALID`, `SLURM_NODEID` | Set **per task by srun**: global rank, node-local rank, node index |
| `SLURM_ARRAY_JOB_ID`, `SLURM_ARRAY_TASK_ID`, `SLURM_ARRAY_TASK_COUNT` | Array identity |
| `SLURM_RESTART_COUNT` | How many times the job was requeued (0 on the first run) |
| `SLURM_JOB_GPUS`, `SLURM_GPUS_ON_NODE`, ... | GPU information (part 6.14) |

`SLURM_PROCID` and its relatives exist only inside tasks launched by `srun`, not in the batch shell. The batch script itself has `SLURM_NODEID=0`, because it runs on the first node, but it has no task rank of its own. This is the usual cause of an empty variable. If you need the rank in your code, make sure the code runs under `srun`, and that the variable is read inside that `srun` command, not earlier in the script.

#### Distributed-training rendezvous from Slurm variables

Think of a group of workers that start on four nodes at the same moment. Each one needs to find the others before any training can begin. PyTorch needs a master address, a port, a world size and a rank before its workers can find each other. This handshake is called rendezvous, which simply means a meeting point that everyone agrees on in advance. If the address is wrong, the workers wait forever, with no error message, because each one is still looking for the master.

With one task per GPU launched by `srun`, you can build all four values from Slurm variables. The first line picks the first host in the allocation as the master. The second line picks a port that is unlikely to collide with another job on the same nodes. The `srun` line then sets the rank and world size for each task, from Slurm's own counters.

```bash
MASTER_ADDR=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n 1)
MASTER_PORT=$((10000 + SLURM_JOB_ID % 20000))   # avoid collisions between jobs on shared nodes
export MASTER_ADDR MASTER_PORT
srun bash -c 'export RANK=$SLURM_PROCID LOCAL_RANK=$SLURM_LOCALID WORLD_SIZE=$SLURM_NTASKS; exec python train.py'
```

A different option is one task per node, which launches `torchrun --nnodes=$SLURM_NNODES --nproc-per-node=8 --rdzv-backend=c10d --rdzv-endpoint=$MASTER_ADDR:29500 train.py`. In that layout, torchrun starts the per-GPU processes on each node itself. Part 6.16 compares the two approaches. The `MASTER_PORT` formula is a convenience, not a guarantee. Two jobs can still pick the same port by chance, and some sites provide port management through `--resv-ports` or through MPI and PMIx plugins. Choose your launcher first, then check what port management your site provides.

### 3. srun

Picture a colleague who opens a second terminal on their interactive allocation, types `srun nvidia-smi` to check the GPUs, and sees the prompt sit there with no output. Nothing is broken. The first terminal already holds the GPUs, and a second step has to wait for them. Understanding why that happens is the key to using `srun` well.

`srun` launches a step, which is one parallel run inside an allocation. It connects to the allocation, or creates one if none exists. It starts the requested number of tasks on the nodes, forwards stdin, stdout and stderr, and returns the exit status. The key options come from the `srun(1)` man page. They include `-n/--ntasks`, `-N/--nodes`, `--ntasks-per-node`, `-c/--cpus-per-task`, `--cpu-bind`, `--mem-bind`, `--gpu-bind` and `--gpus-per-task`. Others include `--mpi=<type>`, where `list` shows plugins and `pmix` and `pmi2` are common, plus `--export`, `-K/--kill-on-bad-exit`, `--label` (which prefixes output with the task id), `--output/--error` per-step patterns, `--time`, `--wait` and `--pty`.

Steps inside an allocation behave in a few specific ways, and these are the ones that surprise people. Steps do not share resources by default. A second concurrent `srun` that wants CPUs or GPUs already used by the first step either waits or is rejected, unless you pass `--overlap`. The man page says `--overlap` "allows steps to share all resources (CPUs, memory, and GRES) with all other steps." This explains why `srun nvidia-smi` in a second terminal of an interactive allocation can hang. It also explains why you monitor a running training job's GPUs with `srun --overlap --jobid=JOBID ...`. The overlap flag is a deliberate choice, because it lets a diagnostic step borrow resources that the training step is already using. Part 6.17 returns to this.

Without `--exact`, a step may use "all non-GRES resources on each node in the step allocation." GRES means Generic Resources, the counted devices such as GPUs that Slurm tracks. So a step without `--exact` can take more CPU and memory than it needs. With `--exact`, it is limited to exactly what it requested. If you run several concurrent steps with different shapes, use `--exact`. In current versions it is often the default when you set `--cpus-per-task` or `--cpus-per-gpu`, so check your release before you assume either way.

With `-K`, or `--kill-on-bad-exit`, a single non-zero exit ends the whole step. The default comes from the cluster's `KillOnBadExit` setting. For tightly coupled jobs, you want this. Without it, one dead rank leaves the others hanging in a collective until the time limit. A collective is an operation where every rank must take part, such as an all-reduce that sums gradients across GPUs. If one rank has died, the rest wait for it forever, and that is a classic way to waste GPU hours.

Run `srun` without an allocation and it creates one for the command. For example, `srun -N1 --gres=gpu:1 --pty bash` gives you an interactive session in a single command. The `--pty` flag asks for a terminal, so the shell behaves as if you had logged in directly. Use `srun --jobid=<id>` to attach to a running job's allocation. This works for your own job, and it is the usual way to look inside a job that is already running.

#### MPI and launching

Imagine a launch script that calls `mpirun` on a two-node job, and the ranks land on the wrong cores. Nobody notices until the throughput is half of what the benchmark promised. `srun --mpi=pmix` hands rank wire-up to Slurm's PMIx plugin. Wire-up is the step where each process learns where its peers are. Part 6.16 covers that path. Running `mpirun` inside a script also works with Open MPI's Slurm integration. The catch is that `mpirun` does its own launching and binding. Binding is the decision about which cores each process uses. Prefer `srun`, because then Slurm sets the binding through `--cpu-bind` and `--gpu-bind`, tracks processes in the job cgroup, and accounts usage per step.

### 4. Interactive jobs

Suppose you have written a new data loader and want to check it on a real GPU before you commit a long batch run. You need a shell on a compute node, with the GPU attached, for an hour or two. `salloc` and interactive steps give you that shell.

```bash
salloc --partition=gpu --gres=gpu:1 --cpus-per-gpu=8 --mem-per-gpu=64G --time=2:00:00
# a shell opens; Slurm variables are set; then:
srun --pty bash                # a shell on the compute node
srun python quick_test.py      # or run a step
exit                           # releases the allocation
```

If you want it in one step, use `srun --partition=gpu --gres=gpu:1 --time=1:00:00 --pty bash`. That single command requests the resources, waits for them and drops you into a shell on the node. It is the shorter path when you do not need to run several steps in the same session.

By default, `salloc` runs its own shell on the submission host, which is the login node. That is a shared machine, and a heavy test there can slow down everyone else. Many sites prefer a shell on the compute node instead. The current way to get one is `LaunchParameters=use_interactive_step` in `slurm.conf`. With it, `salloc` starts `srun` with `InteractiveStepOptions`, so you land on a node of the allocation. The default for `InteractiveStepOptions` is `--interactive --preserve-env --pty $SHELL`, according to the man page. The interactive step consumes no resources, so other steps can run in parallel with it. The old `SallocDefaultCommand` parameter no longer appears in the `slurm.conf` man page, so older guides that mention it may be out of date.

Interactive policy matters, because an idle shell still holds its resources. Think about a GPU reserved all afternoon for a session that only ran a few commands. Sites typically use short time limits, and a dedicated `interactive` or `debug` partition with high priority and small size. Notebooks can use MIG or shared GPUs, covered in part 6.14. MIG means Multi-Instance GPU, a way to split one physical GPU into smaller pieces. Idle jobs can be reaped, which means the scheduler or an admin ends them after a period of inactivity. Open OnDemand, serves Jupyter and VS Code. An idle `salloc` holding 8 GPUs for a day is an expensive nap. Consider a `job_submit` plugin or an epilog that kills idle interactive allocations.

Give every interactive allocation a short time limit, and release it when you finish. The `exit` line in the example above is the release. Forgetting it is how an allocation quietly runs until its limit.

### 5. Job arrays

You have 100 learning-rate and batch-size settings to try before the morning standup. Submitting 100 near-identical scripts by hand is slow, and it is easy to lose track of which one wrote which result. A hyperparameter sweep is the usual reason to reach for a job array. Instead of submitting many near-identical jobs by hand, you submit one array, and each task picks its own configuration from its index.

The command `sbatch --array=0-99%10 script.sh` creates 100 tasks, with indices 0 to 99. At most 10 of them run at once, because of the `%10` throttle. Without the throttle, all 100 would compete for the GPUs and the file system at once. You can also write the indices as `0-15`, `0,6,16-32` or `0-15:4`, where the last form uses a step of 4, so it picks indices 0, 4, 8 and 12. Each index must stay below `MaxArraySize`. The total count is limited by `max_array_tasks` in `SchedulerParameters`. Heterogeneous jobs cannot be arrays, so every task in an array must have the same kind of request.

Each task is an independent job with its own `SLURM_JOB_ID` and its own `SLURM_ARRAY_TASK_ID`. All tasks share a `SLURM_ARRAY_JOB_ID`, which is the first task's ID. Slurm calls that first task the array's master. By default, output goes to `slurm-%A_%a.out`, so each task writes its own file. You can manage the array as a whole, with `scancel 12345` to cancel every task, or one task at a time, with `scancel 12345_7`. The `squeue` command condenses pending arrays into one line, and `-r` expands them again so you can see each task.

Arrays suit hyperparameter sweeps, per-shard preprocessing and evaluation over checkpoints. A per-shard job runs the same preprocessing on each piece of a large dataset, so the pieces are handled in parallel.

```bash
#SBATCH --array=0-31%8
CONFIG=$(sed -n "$((SLURM_ARRAY_TASK_ID+1))p" configs.txt)
srun python train.py $CONFIG
```

Each task reads its own line of `configs.txt`, selected by its index plus one. The `sed` line uses the index to pick a row, and the `+1` exists because `sed` line numbers start at 1 while array indices start at 0. That small detail is an easy source of an off-by-one error, so check it with one small test run before you submit the full array.

Always throttle with `%N`, because the throttle protects shared storage and fair-share scheduling. Fair-share is the scheduler's way of giving less priority to users who have already used more than their share. Keep tasks reasonably long. Arrays of 5-second tasks overload the controller, which has to record every start and finish, so batch them instead. Write the results for each task into a separate directory, so two tasks never write to the same file. For very large sweeps, use a workflow tool, or run `srun --multi-prog` or GNU parallel inside one allocation.

#### 2D hyperparameter grid search with job arrays (from *Distributed AI Systems*)

Imagine you want all 12 combinations of 4 learning rates and 3 batch sizes. You could write 12 config files, but then the files and the array can drift apart. Instead of keeping an external config file, you can map `SLURM_ARRAY_TASK_ID` straight onto a 2D grid. In bash, integer modulo (`%`) selects the learning rate, and integer division (`/`) selects the batch size. Modulo gives the remainder after dividing by the number of learning rates, and integer division gives the whole part. Together they turn one number into a pair of indices. The method comes from *Distributed AI Systems* under *Job arrays for hyperparameter tuning* and *Implement job array for hyperparameter search*.

```bash
#!/bin/bash
#SBATCH --job-name=hp-search
#SBATCH --array=0-11%4
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --time=01:00:00
#SBATCH --output=logs/hp_%A_%a.out

LEARNING_RATES=(1e-4 3e-4 1e-3 3e-3)
BATCH_SIZES=(16 32 64)
NUM_LR=${#LEARNING_RATES[@]}
LR_IDX=$((SLURM_ARRAY_TASK_ID % NUM_LR))
BS_IDX=$((SLURM_ARRAY_TASK_ID / NUM_LR))
LR=${LEARNING_RATES[$LR_IDX]}
BS=${BATCH_SIZES[$BS_IDX]}

python train.py --lr "$LR" --batch-size "$BS" --output-dir "results/hp_${SLURM_ARRAY_TASK_ID}"
```

Walk through one task to see the arithmetic work. Task 5 has `LR_IDX` equal to 5 modulo 4, which is 1, so it takes the second learning rate, `3e-4`. Its `BS_IDX` is 5 divided by 4, rounded down, which is 1, so it takes the second batch size, 32. That is the pair `(3e-4, 32)`, and the same pair appears in exercise 4 at the end of this chapter.

Once all 12 tasks finish, a lightweight Python collector gathers the results. The collector is `collect_hp_results("results")` from *Distributed AI Systems*. It globs `results/hp_*/metrics.json`, and it sorts the dictionary list by `val_loss` with `results.sort(key=lambda x: x["val_loss"])`. Then it prints the top 5 `(lr, batch_size, val_loss)` configurations. Because each task wrote into its own `results/hp_` directory, the collector never has to untangle files that tasks wrote together.

Pick the throttle before you submit, because it caps how many tasks hit shared storage at once. In this grid, `%4` means four training runs read the dataset at the same time, and the other eight wait their turn.

### 6. Dependencies and pipelines

A training run can need more wall-clock time than one batch job is allowed. You could submit the next segment by hand after each one finishes, but that means you must be awake at the right moment. Dependencies let the next segment start when the previous one ends, so the run continues without you resubmitting it by hand. The same idea lets an evaluation wait for training, and a cleanup job run only when something went wrong.

`--dependency=<type>:<jobid>[:<jobid>...]` defers a job until conditions on other jobs are met, according to the man page. The types are listed in the table below. The table is a lookup, so read the row that matches what you want to happen after the previous job.

| Type | Starts when |
|---|---|
| `after:ID[+minutes]` | Listed jobs have started or been cancelled (plus optional delay) |
| `afterany:ID` | They have terminated for any reason (**default type**) |
| `afterok:ID` | They completed successfully (exit code 0) |
| `afternotok:ID` | They failed (non-zero, cancelled, timeout, node failure): for cleanup or notification jobs |
| `aftercorr:ID` | The matching task of an array completed successfully |
| `afterburstbuffer:ID`, `singleton` | After burst-buffer stage-out; only one job of the same name/user at a time |

You can combine conditions with a comma, which means all must hold, or with a question mark, which means any one is enough. Use only one separator type in each expression. For example, `afterok:20:21,afterany:23` uses commas, and `afterok:20:21?afterany:23` uses question marks. Read the first one as "job 20 and job 21 must succeed, and job 23 must finish." Read the second as "either job 20 and job 21 succeed, or job 23 finishes."

Failure behaviour matters most here. The man page says that "once a job dependency fails due to the termination state of a preceding job, the dependent job will never be run, even if the preceding job is requeued and has a different termination state in a subsequent execution". By default, such a job stays pending forever, with the reason `DependencyNeverSatisfied`. Setting `--kill-on-invalid-dep=yes`, or the cluster's `kill_invalid_depend`, cancels it instead. Pipelines can leave zombie pending jobs behind, so always clean up after them. A zombie pending job sits in the queue, looks alive, and will never run.

The following chain lets you continue training past one time limit. Each segment waits for the one before it, and the evaluation waits for the last segment to succeed. Notice that the first line saves each job ID, so the next line can refer to it.

```bash
J1=$(sbatch --parsable train.sh)
J2=$(sbatch --parsable --dependency=afterany:$J1 train.sh)      # resume run 2
J3=$(sbatch --parsable --dependency=afterok:$J2 evaluate.sh)
```

Use `afterany` between training segments, because a timeout counts as a failure. If you used `afterok` there, a segment that stopped cleanly at its time limit would leave the next one waiting forever. Each segment should resume from the latest checkpoint, so that the second segment picks up where the first one stopped and does not repeat the work. For a self-resubmitting job, trap the warning signal, checkpoint, and run `scontrol requeue $SLURM_JOB_ID`.

### 7. Time limits, signals, checkpoints, requeue

At three in the morning, a node fails in the middle of a long run. Or the job reaches its time limit, one minute before the last checkpoint. Either way, the training must survive the interruption and continue from where it stopped. Training must survive the time limit, preemption and node failures. Slurm provides a tool for each. The scheduling policy notes cover preemption.

The `--signal=[R:|B:]<sig>[@seconds]` option sends a signal a set number of seconds before the limit. The signal gives your program a chance to save its state. Slurm can send it up to 60 seconds early, because of its resolution. If you give no time, the signal goes 60 seconds before the limit. By default, only job steps are signalled, not the batch shell. Use `B:` to signal the batch shell, which is the script itself, so that a bash trap can react to it. `R:` allows overlap with a reservation that has a start delay.

On preemption, `GraceTime` sets the window between `SIGTERM` and `SIGKILL`. It is set per partition or per QOS, and The scheduling policy notes cover it. The grace window is the time your program has to save before it is killed outright. The `--requeue` and `--no-requeue` options decide whether the job restarts from the beginning of the script, with the same job ID, after a node failure, an admin action or preemption. The script can read `SLURM_RESTART_COUNT` to learn which attempt it is. Run `scontrol requeue JOBID` to requeue explicitly.

A robust pattern looks like this:

```bash
#!/bin/bash
#SBATCH --signal=B:USR1@600 --requeue --open-mode=append
checkpoint_and_requeue() { scancel --signal=USR1 --batch-only ${SLURM_JOB_ID} 2>/dev/null || true; kill -TERM "$PID"; wait "$PID"; scontrol requeue "$SLURM_JOB_ID"; }
trap checkpoint_and_requeue USR1
srun python train.py --resume-latest &
PID=$!
wait "$PID"
```

Read the script in this order. The `#SBATCH` line asks Slurm to send `USR1` to the batch shell at the time set after `@`, before the limit, and to allow requeue. The function is the handler that runs when that signal arrives. It sends `USR1` to the training program, stops the training process, and requeues the job. The `trap` line connects the signal to the function. Then the `srun` line starts the training in the background, and `wait` keeps the batch shell alive until the training finishes. The `2>/dev/null || true` part hides the error when `scancel` cannot send the signal, so the handler carries on.

This is the commonly used pattern, but the exact signal plumbing varies. Your training program should handle SIGTERM and SIGUSR1 by writing a checkpoint, and the launcher must forward the signal to the ranks. A launcher that does not forward it leaves the ranks running and unaware. Test the whole path end to end before you rely on it. Checkpointing strategy is covered separately, and Part 6.16 covers launcher details.

The simplest dependable approach is **periodic checkpoints plus idempotent resume**, which means a resumed run is safe to repeat. If the job is killed with no warning at all, you still lose only the work since the last checkpoint, so a checkpoint every few minutes is the real safety net. The signal handler is an optimisation on top of that. It saves you the wait for the next scheduled checkpoint when the warning arrives in time.

In Python, you can wrap signal handling in a `SLURMCheckpointer` class. The example comes from *Distributed AI Systems* under *Checkpointing and job resumption* and *Implement automatic checkpointing with SLURM*. The class registers a handler for `signal.SIGUSR1`, which `#SBATCH --signal=SIGUSR1@90` sends 90 seconds before `--time` expires. It also registers a handler for `signal.SIGTERM`, which `scancel`, a node drain or QoS preemption sends.

```python
import os, signal

class SLURMCheckpointer:
    def __init__(self, checkpoint_dir: str, model, optimizer):
        self.checkpoint_dir = checkpoint_dir
        self.model = model
        self.optimizer = optimizer
        self.step = 0
        self.should_stop = False
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGUSR1, self._handle_signal)

    def _handle_signal(self, signum, frame):
        self.should_stop = True
```

The handler does very little on purpose. It only sets a flag, because a signal can arrive in the middle of almost anything, and writing a large checkpoint from inside a handler is unsafe. Each rank checks `if checkpointer.should_stop:` at the end of the current training step. When the flag is set, the checkpoint gets written, at a point where the model is in a consistent state. For replicated DDP state, rank 0 writes it. DDP means DistributedDataParallel, where every GPU holds a full copy of the model. For FSDP or Megatron, all ranks write it through `torch.distributed.checkpoint`, because each rank holds only a slice of the state. Then rank 0, identified by `int(os.environ.get("SLURM_PROCID", 0)) == 0`, either calls `scontrol requeue $SLURM_JOB_ID` or submits a continuation job with `sbatch --dependency=singleton train.slurm`.

Test the signal path on a short time limit before you rely on it in a long run. Section 12 gives you a short test for exactly this.

### 8. Monitoring, modifying, cancelling

Once a job is queued or running, you will ask two questions again and again. Where is it, and what is it doing? A job that has been pending since lunch makes the first question urgent, and a job that is running but quiet makes the second one urgent. Slurm's query commands answer both.

`squeue` supports short (`-o`) and long (`-O`) format specifiers, as shown in *Supercomputers for Linux SysAdmins*, `Table 15-2`. The default format is `"%.18i %.9P %.8j %.8u %.2t %.10M %.6D %R"`, where a dot right-aligns the column. You can change the format to show exactly the columns you care about, which is much easier to read than the default when you have many jobs.

The identity and placement fields are `%i` (`taskid`), `%j` (`name`), `%P` (`partition`), `%u` (`username`), `%U` (`userid`), `%a` (`account`), `%v` (`reservation`) and `%o` (`command`). For resources and nodes, use `%C` (`numcpus`), `%D` (`numnodes`), `%N` (`nodes`, or nodes not yet released during `COMPLETING`) and `%r` (`reason`). The reason field is the one to read first when a job is pending, because it tells you what the scheduler is waiting for.

For time and status, `%V` gives `submittime`, `%M` gives `eligiletime` or runtime, `%l` gives `timelimit`, `%L` gives `timeleft`, `%e` gives `endtime`, and `%T` gives the state expanded. The `%t` field prints a compact state: `PD` pending, `R` running, `CA` canceled, `CF` configuring, `CG` completing, `CD` completed, `F` failed, `TO` timeout, `NF` node failure, and `SE` special exit.

The commands below cover the common cases. The comments on the right say what each line does. Read them as a short menu. Each line answers one question, such as where a job is, why it is waiting, or what it cost.

```bash
squeue -u $USER -o "%.10i %.9P %.20j %.8T %.10M %.6D %R"      # job id, partition, name, state, runtime, nodes, reason/nodes
squeue -j JOBID --start                                         # estimated start
scontrol show job JOBID                                         # everything (Reason, TresPerNode, StdOut, WorkDir, NodeList...)
scontrol update job JOBID TimeLimit=+2:00:00                    # extend (privileged) or reduce
scontrol update job JOBID Dependency=afterok:123
scontrol hold JOBID ; scontrol release JOBID
sacct -j JOBID --format=JobID,JobName,Partition,State,ExitCode,Elapsed,TotalCPU,MaxRSS,AllocTRES%50
sacct -X -u $USER -S now-7days --format=JobID,State,Elapsed,NodeList
sstat -j JOBID.0 --format=JobID,AveCPU,MaxRSS                  # running steps
scancel JOBID ; scancel -u $USER --state=PENDING ; scancel --signal=USR1 JOBID
```

Know these states: `PENDING`, `RUNNING`, `COMPLETING`, `COMPLETED`, `FAILED`, `CANCELLED`, `TIMEOUT`, `NODE_FAIL`, `OUT_OF_MEMORY`, `PREEMPTED`, `REQUEUED` and `SUSPENDED`. Reasons for a pending job are explained in the scheduling policy notes. The `scontrol show job` output reports the exit code and signal together, as in `ExitCode=0:15`. The first number is the exit code, and the second is the signal that ended the job, so `0:15` means the job was stopped by signal 15, which is `SIGTERM`. After a job completes, use `sacct`, because the controller forgets completed jobs after `MinJobAge`.

To peek into a running job, use `srun --overlap --jobid=JOBID --pty bash`. That lands you on the first node and shares its resources. Or run `srun --overlap --jobid=JOBID -w NODE nvidia-smi` to check one node's GPUs. Site policy decides whether this is allowed, so ask before you try it on a shared cluster. The `pam_slurm_adopt` module also allows SSH to nodes where you hold a job, which is another way to look around without a new step.

Use `sstat` for a step that is still running, and `sacct` once it has finished. Running `sacct` too early shows a job that looks unfinished, and running `sstat` after a step has ended returns nothing useful. Knowing which tool to reach for saves a lot of confusion.

### 9. A linter for batch scripts

A colleague's script has a small typo in a directive, and it sits in the queue for two hours before it fails with a message nobody understands. A linter catches that kind of mistake before the script ever reaches the queue. The script `code/part06/sbatch_lint.py` reads the `#SBATCH` lines in a batch script. It checks each option against a list taken from the `sbatch` man page. It also checks the rules that the man page states, along with standard practice. Here is the output for one clean script and one broken script.

```text
== good.sbatch
no findings
== bad.sbatch
ERROR no shebang line; sbatch rejects scripts that do not start with #!
warn  line 8: --tasks-per-node is not in the reference option list (typo, or a different Slurm version?)
warn  no --time: the partition default applies; backfill works best with an accurate limit (6.9)
ERROR --mem, --mem-per-gpu are mutually exclusive
ERROR --cpus-per-gpu is not compatible with --cpus-per-task
ERROR --gpus-per-task needs an explicit task count (-n/--ntasks or --ntasks-per-node with --nodes)
info  job array without a %N throttle can flood the scheduler and the file system
warn  requeued job writes to a fixed output name; use --open-mode=append or include %j
info  --requeue without --signal: the job gets no warning before preemption/time limit; checkpoint on SIGTERM/USR1
warn  module load without module purge: inherited modules can mix toolchains (6.6)
info  no 'set -e'/errexit: a failed setup step will not stop the script
info  mpirun inside a batch script: srun --mpi=pmix lets Slurm launch and bind the ranks (6.12)
```

Read the output by its prefix. An `ERROR` means the script is wrong and should not be submitted. A `warn` means the script will probably run, but it is likely to cause a problem later. An `info` line is advice. The typo on line 8 is the kind of thing the linter is good at. The `--tasks-per-node` option is a near-miss for `--ntasks-per-node`, and a person reading quickly would likely miss it.

You can run a linter from a `job_submit` plugin, which is written in Lua, or from a wrapper around `sbatch`. Either one can reject or warn about bad requests. Either one can also set defaults for the partition, the time, the GPU CPU and memory settings, and the account, and route jobs. Keep the policy visible. A clear message is better than a silent rewrite, because a silently changed request surprises the person who submitted it.

### 10. Submission patterns for AI workloads

Most of the time you do not need to invent a submission. You need to recognise which kind of work you have, and then use the pattern that already works for it. Each row of the table pairs a common AI workload with the submission pattern that suits it.

| Workload | Pattern |
|---|---|
| Single-GPU experiment | `--gpus=1 --cpus-per-gpu=8 --mem-per-gpu=...`, short time, `debug` or `interactive` partition |
| Multi-GPU single node | `--gpus-per-node=8 --ntasks-per-node=8 --exclusive`, `torchrun --standalone` or `srun` per GPU |
| Multi-node DDP/FSDP | `--nodes=N --ntasks-per-node=8`, `srun` or `torchrun` with rendezvous from `scontrol show hostnames` (part 6.16) |
| Hyperparameter sweep | Job array with `%throttle`, one config per index |
| Long run | Checkpoints every K minutes, `--requeue`, `--signal=B:USR1@...`, dependency chain |
| Data preprocessing | CPU array jobs on a cpu partition; write sharded outputs; later GPU job reads them |
| Evaluation after training | `--dependency=afterok:$TRAIN` or triggered from the training script |
| Inference server batch | One job per replica; health endpoint; service discovery via a shared file or the Slurm nodelist (or move serving to Kubernetes) |
| Debugging a hang | `salloc` same shape, `srun --pty`, `py-spy`, `NCCL_DEBUG=INFO` (parts 6.16 and 6.17) |

Long runs combine several of these patterns at once: checkpoints, requeue, a signal and a dependency chain. Match your job to a row first. Then check the long run row before you submit anything that might hit its time limit. A debugging hang is the row you will reach for most often, so keep it close. The `salloc` line gives you the same shape as the failing job, and `py-spy` shows what each Python process is doing.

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

### 12. Lab (self-checking linter lab; cluster parts not verified on live hardware)

Picture a new team member who has just received a set of batch scripts and a cluster account. They want to know whether their scripts are safe before they touch the shared queue. The lab below gives them that safety net in two parts. The Python part runs on any laptop. The cluster part needs a real Slurm system, or a single-host virtual cluster.

The Python part of the lab was run on a workstation and passed. The cluster steps that follow were not run on a live cluster, so run them on a real cluster or on a single-host virtual cluster, and check the results yourself.

Start with the self-checking Python lab, `code/part06/sbatch_lint_lab.py`, which you run locally. It verifies `code/part06/sbatch_lint.py` against a clean multi-node GPU script, which should give `0` findings. It also checks a broken script, which should give `4` `ERROR`s and `8` warnings or infos. The lab tests the 12-task 2D hyperparameter job-array mapping, where `SLURM_ARRAY_TASK_ID` runs from `0..11` across 4 learning rates × 3 batch sizes. Finally, it verifies `SLURMCheckpointer` signal handling for `SIGUSR1` and `SIGTERM`, from *Distributed AI Systems*.

```bash
python3 code/part06/sbatch_lint_lab.py
```

Then work through these steps on a cluster, or on a single-host virtual cluster. Each step names one situation and one thing to check.

1. Run `sbatch_lint.py` on your own scripts, and fix every ERROR and warn. Keep the linter output next to each script, so you can see what changed.
2. Write a 2-node, 16-rank hello script that prints `hostname`, `SLURM_PROCID`, `SLURM_LOCALID` and `SLURM_NODEID` via `srun`. Then run the same commands without `srun`. Compare the two results, and notice which variables are empty.
3. Submit with `--test-only` first, then submit for real. Use `squeue --start`, `scontrol show job` and `sacct` to follow the job. Ask which command tells you the estimated start time.
4. Submit an array with a `%2` throttle over 6 indices. Inspect the output files, and use `squeue -r` to see the tasks. Count how many tasks run at the same time.
5. Build a dependency chain: train, then evaluate with `afterok`. Make the first job fail and watch for `DependencyNeverSatisfied`. Then add `--kill-on-invalid-dep=yes`. Check whether the second job is cancelled.
6. Start an interactive session with `salloc`, then `srun --pty bash`. Run a second `srun nvidia-smi` and observe the blocking. Retry it with `--overlap`. Write down what changed.
7. Rehearse the time limit with `--time=00:03:00 --signal=B:USR1@60`, using a script that traps USR1 and writes a "checkpoint" file. Verify that the signal fires before TIMEOUT. Then add requeue and check `SLURM_RESTART_COUNT`.
8. Write a site template repository with scripts for the patterns in section 10, plus a README. Keep each script short, so a new user can read it in one sitting.

Finish step 1 before you submit anything, so that lint errors never reach the queue.

### 13. Interview angles

Interviewers use these questions to check whether you can explain the layers, not just recall flags. A good answer names the layer first, then the command, then the behaviour you would see.

- Explain allocation, batch step, job step. What runs where in a multi-node batch script?
- What is the difference between `sbatch`, `srun` and `salloc`?
- What does `--overlap` do and when do you need it?
- How do you get rank, world size and master address inside a Slurm job?
- How do you make a job survive its time limit?
- What does `afterok` do if the first job is requeued after failing?
- Why throttle arrays? What limits array size?
- A user's job log is empty. What are three causes?
- How would you design a `job_submit` plugin policy for a GPU cluster?
- How do you attach to a running job to look at GPUs?

### Exercises

Work through these exercises on your own machine. Explain each answer in your own words, because the explanation is where the learning sticks.

1. Run `python3 code/part06/sbatch_lint_lab.py` first. Then open `code/part06/sbatch_lint.py` and find the four hard ERRORs that the linter reports on `bad.sbatch`. Explain the missing `#!` shebang. Explain why `--mem` and `--mem-per-gpu` cannot appear together. Explain why `--cpus-per-gpu` clashes with `--cpus-per-task`. Explain why `--gpus-per-task` needs a task count. Finally, explain why `--requeue` needs `--open-mode=append` or `%j` in `--output`.
2. Simulate a 2-node GPU cluster on one workstation, following *Distributed AI Systems*. Write the `slurm.conf` entries for `node6` on `Port=17016` and `node7` on `Port=17017`. Write the matching `gres.conf` entries that map them to `/dev/nvidia6` and `/dev/nvidia7`. Then write the `sinfo` command and one `srun` command for 1-node execution and one for 2-node execution.
3. Derive the PyTorch rendezvous variables from Slurm. Write the bash line that exports `MASTER_ADDR` from `SLURM_JOB_NODELIST`, using `scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n 1`. Randomize `MASTER_PORT` with `MASTER_PORT=$((29500 + RANDOM % 1000))`. Write the second option with `10000 + SLURM_JOB_ID % 20000`. Then map `WORLD_SIZE`, `RANK` and `LOCAL_RANK` inside `srun`. Explain why `SLURM_PROCID` and `SLURM_LOCALID` are empty in the top-level batch shell.
4. Map an array onto a 2D hyperparameter grid. Use `map_array_task_to_hp()` in `code/part06/sbatch_lint_lab.py` to map `--array=0-11%4` across `LEARNING_RATES=(1e-4 3e-4 1e-3 3e-3)` and `BATCH_SIZES=(16 32 64)`. Check which `(lr, batch_size)` pair runs on `SLURM_ARRAY_TASK_ID=5`. The answer should be `(3e-4, 32)`. Then explain why the `%4` throttle protects shared storage and fair-share.
5. Write a preemption-safe checkpoint handler with `SLURMCheckpointer`. Implement the `SIGUSR1` and `SIGTERM` handler pattern from *Distributed AI Systems*. Add the matching `#SBATCH --signal=B:USR1@300` line, or the `--signal=SIGUSR1@90` line. Then explain the difference between `--signal=USR1@300`, which signals job steps only, and `--signal=B:USR1@300`, which signals the batch shell.
6. Chain multi-segment training and evaluation with `--dependency`. Write a three-job pipeline. Make `J1` and `J2` back-to-back training segments, and make `J3` run evaluation only if `J2` succeeds. Explain why `J2` must use `afterany:$J1` rather than `afterok:$J1` when `J1` exits on wall-clock timeout. Then explain how `--kill-on-invalid-dep=yes` prevents zombie `DependencyNeverSatisfied` jobs.

### Checkpoint questions (20)

<details>
<summary>1. Distinguish between a Slurm **allocation**, a **batch step**, and a **job step**, and state where commands without `srun` run in a multi-node batch script (*Supercomputers for Linux SysAdmins*).</summary>

- An allocation is the set of nodes, CPUs, GPUs and RAM reserved under a `SLURM_JOB_ID` for a wall-clock limit.
- The batch step, called Step 0, is the shell script you submit with `sbatch`. It runs only on the first allocated node, Node 0. Any command in the script that is not prefixed with `srun` (or `mpirun`) runs once, on Node 0 only.
- A job step, such as `JOBID.0` or `JOBID.1`, is a parallel task launch that `srun` creates across all or a subset of the allocation's nodes.
</details>

<details>
<summary>2. What are the 6 stages of the Slurm job life cycle (*Supercomputers for Linux SysAdmins*), and what happens if a root `Prolog` script exits with a non-zero code?</summary>

There are six stages. First, you submit with `sbatch`, `srun` or `salloc`. Slurm checks eligibility and runs the SPANK and `job_submit` plugins. Second, the root `Prolog` runs on all allocated nodes to check the hardware and clean `/tmp` and `/dev/shm`. If `Prolog` exits non-zero, Slurm aborts the job startup, drains the offending node, and requeues or cancels the job. Third, `slurmstepd` starts, creates the cgroup container and launches Step 0. Fourth, the job runs `srun` steps while `HealthCheckProgram` runs periodic, non-intrusive node health checks. Fifth, preemption is optional, and higher-priority work can evict or requeue the job. Sixth, when the job ends, Slurm sends `SIGTERM` and then `SIGKILL` to all job processes across the nodes, and runs the root `Epilog` cleanup script.
</details>

<details>
<summary>3. How does `srun` behave when called *outside* an existing allocation versus *inside* an `sbatch` or `salloc` allocation?</summary>

Outside an allocation, `srun` first requests a new one from `slurmctld`. It waits in the queue until resources are granted, then launches the step across the allocated nodes. Inside an existing `sbatch` or `salloc` allocation, `srun` launches a job step, `JOBID.N`, at once, using the resources you already hold.
</details>

<details>
<summary>4. How can you simulate a 2-node GPU cluster on a single 8-GPU machine for testing distributed scripts (*Distributed AI Systems*)?</summary>

Build Slurm with `--enable-multiple-slurmd`. Then define two virtual nodes in `slurm.conf`. Both share the local hostname, but each uses its own port, as in `NodeName=node6 Port=17016 Gres=gpu:1` and `NodeName=node7 Port=17017 Gres=gpu:1`. Finally, map each virtual node in `gres.conf` to its own physical GPU, as in `NodeName=node6 Name=gpu File=/dev/nvidia6` and `NodeName=node7 Name=gpu File=/dev/nvidia7`.
</details>

<details>
<summary>5. What placement and syntax rules apply to `#SBATCH` directives, and what happens if the directory in `--output=logs/%x-%j.out` does not exist?</summary>

The batch script must begin with a `#!` shebang on line 1. Every `#SBATCH` directive must appear before the first executable shell command. Command-line flags passed to `sbatch` override the `#SBATCH` lines. If the parent directory, `logs/`, does not exist when the job starts, the job fails immediately and produces no log file.
</details>

<details>
<summary>6. Name six filename pattern symbols supported in `--output` / `--error` and explain how to avoid interleaved multi-rank logs (*Distributed AI Systems*).</summary>

The symbols include `%j` for job ID, `%x` for job name, `%N` for short node hostname, `%u` for username, `%A` for array master job ID, `%a` for array task index, and `%t` for task rank ID in `srun`. To avoid interleaved logs from many ranks, you have three options. Use `#SBATCH --output=logs/train_%j_%N.out` to write one file per node. Pass `srun --label` to prefix each line with its rank ID. Or configure Python's `logging` module to write per-rank `train_rank_{rank}.log` files, while only `rank == 0` logs to stdout.
</details>

<details>
<summary>7. Why must a job that uses `--requeue` also specify `--open-mode=append` (or a unique retry filename)?</summary>

A requeued job keeps the same `SLURM_JOB_ID`, which is `%j`, and increments `SLURM_RESTART_COUNT`. With `--open-mode=truncate`, the restarted run truncates `slurm-%j.out`. That erases the crash traceback and the training progress from the previous run.
</details>

<details>
<summary>8. Why is `--export=ALL` (the default) hazardous for reproducibility, and what is the clean alternative?</summary>

`--export=ALL` copies every variable from your login shell into the batch job. That includes stale `PATH` and `LD_LIBRARY_PATH` values, `PYTHONPATH`, and any activated Conda environment, so runs stop being reproducible. The clean alternative is `--export=NONE`, or to start the script with `module purge` and explicit `module load` or `conda activate` commands. Either way, the script becomes self-contained.
</details>

<details>
<summary>9. How do you expand Slurm's compressed `SLURM_JOB_NODELIST` (`gpu[01-04]`) into individual hostnames and map Slurm variables to PyTorch `env://` variables (*Distributed AI Systems*)?</summary>

Expand the nodelist with `scontrol show hostnames "$SLURM_JOB_NODELIST"`. Then export `MASTER_ADDR=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n 1)`. Export `MASTER_PORT=$((29500 + RANDOM % 1000))`, or use `10000 + SLURM_JOB_ID % 20000`. Inside the `srun` task environment, set `WORLD_SIZE=$SLURM_NTASKS`, `RANK=$SLURM_PROCID` and `LOCAL_RANK=$SLURM_LOCALID`.
</details>

<details>
<summary>10. Why are `SLURM_PROCID` and `SLURM_LOCALID` unset (or `0`) in the top-level batch script, and where are they populated?</summary>

The batch script runs as one shell process on Node 0, before any parallel tasks exist. So those variables are unset there, or `0`. Slurm populates `SLURM_PROCID` and `SLURM_LOCALID` per task, when `srun` (`slurmstepd`) launches a job step. `SLURM_PROCID` is the global rank, from `0..NTASKS-1`. `SLURM_LOCALID` is the node-local rank, from `0..NTASKS_PER_NODE-1`.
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
<summary>13. Where does `salloc`'s shell run by default, and how does `LaunchParameters=use_interactive_step` change it?</summary>

By default, `salloc` starts a new shell on the submission or login node, with `SLURM_*` variables exported. You then run `srun --pty bash` to land on a compute node. Setting `LaunchParameters=use_interactive_step` in `slurm.conf` changes this. `salloc` then launches an interactive `srun` step, `--interactive --preserve-env --pty $SHELL`, directly on the first allocated compute node.
</details>

<details>
<summary>14. How does `sbatch --array=0-11%4` work, what environment variables identify each array task, and how do you map `SLURM_ARRAY_TASK_ID` to a 2D hyperparameter grid (*Distributed AI Systems*)?</summary>

The command submits 12 independent tasks, numbered `0` through `11`. The `%4` throttle allows at most 4 of them to run at once. Each task gets `SLURM_ARRAY_JOB_ID`, which is `%A` and is the master ID. It also gets `SLURM_ARRAY_TASK_ID`, which is `%a` and runs from `0` to `11`, and its own `SLURM_JOB_ID`, which is `%j`. For a grid of `NUM_LR` learning rates and a set of batch sizes, set `LR_IDX=$((SLURM_ARRAY_TASK_ID % NUM_LR))` and `BS_IDX=$((SLURM_ARRAY_TASK_ID / NUM_LR))`.
</details>

<details>
<summary>15. Compare `--dependency=afterok:ID`, `afterany:ID`, `afternotok:ID`, `aftercorr:ID`, and `singleton`.</summary>

- `afterok:ID` starts only if job `ID` finished with exit code `0`, meaning success.
- `afterany:ID` starts once job `ID` terminates for any reason. That suits multi-segment training chains that hit the walltime limit.
- `afternotok:ID` starts only if job `ID` failed or timed out. Use it for cleanup or alerting.
- `aftercorr:ID` starts array task k as soon as task k of job `ID` succeeds.
- `singleton` starts only when no other job with the same `--job-name` and user is running or queued earlier.
</details>

<details>
<summary>16. What is the `DependencyNeverSatisfied` trap with `afterok`, and what flag fixes it?</summary>

Imagine that job `J1` fails or times out, any job `J2` waiting on `afterok:$J1` fails its dependency check for good. That stays true even if `J1` is later requeued and succeeds. By default, `J2` sits in `PENDING (DependencyNeverSatisfied)` forever. Submitting it with `--kill-on-invalid-dep=yes` fixes that. The cluster-wide setting `SchedulerParameters=kill_invalid_depend` does the same job for every submission.
</details>

<details>
<summary>17. What is the difference between `#SBATCH --signal=USR1@300` and `#SBATCH --signal=B:USR1@300`, and why should training code trap both `SIGUSR1` and `SIGTERM` (*Distributed AI Systems*)?</summary>

Without `B:`, Slurm sends `SIGUSR1` 300 seconds before `--time` expires, to the running `srun` job steps. With `B:`, Slurm sends `SIGUSR1` to the batch shell itself, which lets a bash `trap` coordinate checkpointing and `scontrol requeue`. Training code, such as the `SLURMCheckpointer` class in *Distributed AI Systems*, should trap both `SIGUSR1`, which warns about the time limit, and `SIGTERM`. Slurm sends `SIGTERM` immediately on `scancel`, on a node drain, or during QoS preemption, within `GraceTime`.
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

<details>
<summary>20. What four hard `ERROR`s does `code/part06/sbatch_lint.py` reject before a script ever reaches the cluster?</summary>

The linter rejects four hard errors.

1. A missing `#!` shebang on line 1, because `sbatch` rejects scripts without one.
2. Mutually exclusive memory flags, `--mem`, `--mem-per-cpu` and `--mem-per-gpu`.
3. Incompatible CPU flags, `--cpus-per-gpu` combined with `--cpus-per-task`.
4. `--gpus-per-task` without an explicit task count, meaning `-n` or `--ntasks`, or `--ntasks-per-node` with `--nodes`.
</details>

## 6.16 Multi-node training on Slurm: PMIx, torchrun, NCCL environment, binding

### Basics before you start

In simple words, a multi-node training job runs one process per GPU, and those processes live on several servers. Each process is called a rank. The rank number tells a process which piece of the work it owns. The world size is the total number of ranks in the job.

Before training starts, every rank must find the others. This step is called rendezvous. One address is agreed on as the master, and every rank contacts it first. After that, the ranks talk to each other directly. NCCL, the NVIDIA Collective Communications Library, moves the data during training. For example, it adds up gradients across all GPUs.

Four tools appear in this part. PMIx is a standard interface that lets Slurm start and wire up parallel processes. `srun` is Slurm's launcher, and it can use PMIx to give each rank its rank number. `torchrun` is PyTorch's launcher, and it starts one process per GPU on a node. Binding means pinning a process to specific CPU cores, so that its CPU work stays on the same CPU socket as its GPU.

A tiny example shows the layers. Slurm gives a job four nodes with eight GPUs each. A launcher starts 32 processes, one per GPU. Each process gets a rank from 0 to 31. The first rank is the master. Every process then connects to that master and joins the NCCL group. If one node cannot be reached, the group never forms, and the whole job waits.

### Why this matters for AI infrastructure

Picture a 64-GPU job that hangs at start. The logs show nothing except a quiet wait. Or picture a job that scales badly, so that doubling the nodes barely speeds it up. Or picture a job where one rank crashed and the other ranks sat waiting for six hours, burning GPU time the whole while. Most tickets like these are launch-layer problems, not model problems. The rendezvous address may be wrong. Ranks may sit on the wrong NUMA node, which is the group of cores and memory attached to one CPU socket. NCCL may choose the management NIC instead of the fast fabric. A `-K` may be missing from the launch line, or library versions may not match across nodes.

None of these problems shows up in the model code, and that is what makes them frustrating. The training script looks fine, the loss curve is normal on the one node that started, and the failure only appears when the job spreads across many machines. An engineer who can read a launch script and predict how it will fail is worth a great deal on an AI cluster, because that engineer can stop the failure before the GPUs are reserved for an afternoon.

### 1. Layers

Picture a job that starts on four nodes and then sits silent for twenty minutes. Every node shows a Python process, and every process is waiting. The first question is which layer is waiting, because each layer owns different variables and fails in different ways. Asking the question in the right order saves the most time. The diagram shows the stack from the scheduler down to the hardware.

Read the diagram from the top down, as a list of who hands work to whom. Slurm decides *where* processes run and constrains them. The launcher then starts them. Rendezvous is how ranks find each other. For MPI programs, PMIx performs the wire-up through the Slurm step daemons. For PyTorch, the `env://` method uses a TCP store at `MASTER_ADDR:MASTER_PORT`, and that same store distributes NCCL's unique id. The unique id is a small token that every rank needs before NCCL can build its communication rings.

After rendezvous, NCCL talks directly over the fabric, so Slurm and PMIx are out of the data path. The data path is where the gradients and activations move, and it is the part that determines training speed. PyTorch does not use PMIx at all. It needs the four variables below, plus one more for the GPU index.

Know which layer owns each variable before you change it. If you set `MASTER_ADDR` in the wrong place, the symptom looks like a network problem, but the cause is in the launcher. If you set an NCCL variable in the training script, it may be read too late to take effect.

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

### 4. Rendezvous gotchas

A job that stalls before training starts often fails at rendezvous. Rendezvous is the meeting point, and a meeting fails when people cannot find the room or the door is locked. The checks below are the gotchas to run through first, in the order they are most likely to bite.

- `MASTER_ADDR` must resolve and be reachable from every node, on the interface you intend to use. The first hostname in the nodelist is usually the management name, so ask whether the management network is the one you want. If the management and fabric networks differ, torch's TCP store uses whichever address `MASTER_ADDR` resolves to, and that is fine. NCCL's bootstrap, however, uses `NCCL_SOCKET_IFNAME`, covered below. The two can end up on different networks, which is why both need checking.
- Ports can collide on shared nodes. Derive the port from the job ID, or ask the site which ports are free. Firewalls must allow the port range between compute nodes. A blocked port can leave the other nodes waiting with no clear error.
- With torchrun's c10d rendezvous, the endpoint host must be reachable, and `--rdzv-id` must be unique for each job. Reusing an ID means a new run can collide with an earlier run that used it, which is confusing and hard to debug.
- Only one job should use a given port on a given node at a time. `--exclusive` helps with that, because the nodes are then yours alone.
- If ranks start at different times, for example after a slow image pull or a slow module load, the rendezvous timeout may fire. Increase the timeout, and fix the slow start as well. A longer timeout hides the symptom, but the slow pull is still costing you time on every run.

When your job stalls at rendezvous, check the port first, derived from the job ID, and make sure the firewall allows that range between compute nodes. Port problems are quiet, so they often look like a slow start rather than a broken one.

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

### 6. Binding for training jobs

Binding decides which CPU cores each rank may use. Think of a rank as a worker who needs a desk near the tools it uses. A worker placed on the far side of the building, away from its GPU and its network card, spends its time walking back and forth. Binding puts each rank close to its hardware. The target is simple. Each rank runs on cores in the socket or NUMA node closest to its GPU and NIC. Data-loader workers stay inside the same cpuset, which is the set of cores the rank is allowed to use, and nothing is oversubscribed.

On Slurm, you control binding with `--cpus-per-gpu`, `--cpu-bind=cores` (or `rank` or `map_cpu`), `--gpu-bind=closest` and `--gres-flags=enforce-binding`. Each flag answers a different question. The CPU count says how many cores each GPU gets. The CPU bind says how those cores are grouped. The GPU bind says which GPU a rank should prefer, and the enforce flag makes that preference binding. Set `CoreSpecCount` to reserve cores for the system, as covered in parts 6.13 and 6.14, so the operating system and the daemons keep their own cores.

Set `OMP_NUM_THREADS` to the CPUs per rank minus the share used by data-loader workers. If you skip this, each rank starts as many threads as the node has cores, and the threads fight with each other and with the loaders. You can also set `torch.set_num_threads` and `MKL_NUM_THREADS`, but keep them consistent with the OpenMP setting, or the numbers disagree.

Run `srun ... bash -c 'echo $SLURM_PROCID $(taskset -pc $$) $CUDA_VISIBLE_DEVICES'`, then check `nvidia-smi topo -m`, `numactl -s` and NCCL's INFO output. The `taskset` output tells you which cores the rank can use. The `nvidia-smi topo -m` table shows how GPUs and NICs connect to CPUs. The lines `GPU Direct RDMA Enabled for GPU x / HCA y` show which NIC each GPU uses. If a GPU uses a NIC on the other NUMA node, the traffic crosses the CPU interconnect, and throughput falls.

A typical 8-GPU HGX node has two NUMA domains with four GPUs each. HGX is NVIDIA's reference server board for eight GPUs. Its NICs are often distributed, usually one per GPU, in a layout called "rail-optimised". In that layout, each GPU has a dedicated path to the fabric. Rank i should use NIC i. NCCL maps this automatically when topology detection works. Containers and VMs can break that detection, because they hide the real PCI layout, and `NCCL_TOPO_FILE` is the setting to check when the map looks wrong.

The `--bind-to none` flag in `mpirun` examples, covered in the MPI notes, is for PyTorch cases with workers. Under Slurm, use `--cpu-bind` instead, because Slurm then owns the binding and reports it in the accounting.

Under Slurm, set binding with `--cpu-bind`, and check it on every node before you trust the throughput numbers. A benchmark on an unbound node measures the placement, not the fabric.

### 7. Framework patterns

Each framework expects its launcher to set up variables in a slightly different way. You can think of the launcher as the person who hands out name badges at the door. Some frameworks read the badges from the launcher. Others read them from the scheduler directly, and a few need one badge written by hand. The table compares how the four major distributed training stacks work with Slurm environment variables and launchers.

| Framework | Launcher under `srun` | Distributed Init | Slurm Environment Handling |
|---|---|---|---|
| **PyTorch DDP** | `torchrun` or direct `srun python` | Manual (`dist.init_process_group(backend="nccl")`) | Export `MASTER_ADDR`, `MASTER_PORT`, `WORLD_SIZE`, `RANK`, `LOCAL_RANK` |
| **PyTorch FSDP** | `torchrun` | Manual (`dist.init_process_group(backend="nccl")`) | Same as DDP (`--cpus-per-task=28`, `--mem=200G` for sharded CPU offload) |
| **DeepSpeed (ZeRO-1/2/3)** | `srun --label bash -c "... python train.py --deepspeed ..."` | Automatic (`deepspeed.init_distributed()`) | Reads Slurm vars directly, but requires explicit `export LOCAL_RANK=$SLURM_LOCALID`, `RANK=$SLURM_PROCID`, `CUDA_VISIBLE_DEVICES=$SLURM_LOCALID` |
| **Megatron-LM** | `srun --label bash -c "... torchrun ... pretrain_gpt.py ..."` | Automatic (via `megatron.training`) | Reads Slurm/torchrun vars directly; requires `CUDA_DEVICE_MAX_CONNECTIONS=1` and `OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK` |

The table is a lookup, so read the row for the framework you use and check its launcher column first. Then check the Slurm column for what you must export yourself.

DDP replicates the entire model on each GPU, with `DDP(model, device_ids=[local_rank])`, and all-reduces the gradients. Each GPU runs its own forward and backward pass on its own slice of the batch, and then the gradients are averaged across all GPUs before the optimizer step. On an 8-GPU node you can launch one `torchrun` per node, as in style B above, with `srun torchrun --nproc_per_node=8 --nnodes=$SLURM_JOB_NUM_NODES --node_rank=$SLURM_NODEID --master_addr=$MASTER_ADDR --master_port=$MASTER_PORT code/train_ddp.py`. Or you can launch `srun python code/train_ddp.py` directly, after exporting `WORLD_SIZE=$SLURM_NTASKS`, `RANK=$SLURM_PROCID` and `LOCAL_RANK=$SLURM_LOCALID`. Set `find_unused_parameters` only if you need it, because it has a cost. The cost is an extra pass that looks for parameters that took no part in the step, and it slows every step down.

FSDP shards parameters, gradients and optimizer states across GPUs. Sharding means each GPU keeps only a slice of the model state, so a model too large for one GPU can still train. It uses `FullyShardedDataParallel` with `size_based_auto_wrap_policy` and `CPUOffload(offload_params=True)` in FSDP1, or `fully_shard()` and `CPUOffloadPolicy` in PyTorch 2.4+ FSDP2. All-gather and reduce-scatter dominate its traffic. An all-gather collects the slices before a layer runs, and a reduce-scatter sums the gradients and returns each GPU its own slice. Use `--ntasks-per-node=8` with consistent block ordering, where `--distribution=block` is the default, so that adjacent ranks share a node. Use `torch.distributed.checkpoint` so each rank writes its own shard without gathering the full model on rank 0. Gathering the full model on one rank can run that rank out of memory, even when the sharded state fits easily.

DeepSpeed is different from DDP and FSDP. It calls `deepspeed.init_distributed()`, and then `model_engine, optimizer, _, _ = deepspeed.initialize(model=model, model_parameters=model.parameters(), config="ds_zero3_offload.json")`. Your loop then calls `model_engine.backward(loss)` and `model_engine.step()`, so DeepSpeed owns the backward pass and the step. In `ds_zero3_offload.json`, `"stage": 3` shards parameters across GPUs. The two offload entries, `"offload_param": {"device": "cpu", "pin_memory": true}` and `"offload_optimizer": {"device": "cpu", "pin_memory": true}`, move states into pinned host RAM. Pinned memory is host memory that the GPU can copy from directly, which makes the transfer faster. Validate the NCCL and Slurm wiring with ZeRO stage `1` or `2` first, because a simpler stage makes a wiring problem easier to see. In `run.slurm`, always derive `MASTER_ADDR` with `scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n 1`, never `127.0.0.1`. That address silently creates isolated 1-node process groups on each host. Exclude virtual and loopback interfaces with `export NCCL_SOCKET_IFNAME=^docker,lo`, and set `export GLOO_SOCKET_IFNAME=eth0`. Finally, export `LOCAL_RANK=\$SLURM_LOCALID` inside the `srun --chdir="$SLURM_SUBMIT_DIR" --label bash -c "..."` subshell. The backslash keeps the variable from expanding in the outer shell, where it would be empty.

Megatron-LM builds tensor, pipeline, context or sequence, and data parallelism from the ranks, using `--tensor-model-parallel-size` and `--pipeline-model-parallel-size`. Tensor parallelism splits one layer across GPUs, so the GPUs must talk constantly, and that is why tensor-parallel groups must stay inside a node over NVLink. Pipeline parallelism splits the layers into stages, which talk less often and can span nodes. The PyPI `megatron-core` package ships only the `megatron.core` building blocks. To run `pretrain_gpt.py`, you clone `NVIDIA/Megatron-LM` and install from source with `pip install --no-build-isolation '.[mlm,dev]'`. Set `export CUDA_DEVICE_MAX_CONNECTIONS=1` and `export OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK`.

Megatron-LM checkpoints are larger than the weights alone, so size them before you plan storage. For an 8B GPT model with 8.03 billion parameters, bf16 weights take about 16.06 GB and the fp32 Adam states take about 64.24 GB. That is 80.30 GB in theory, yet the checkpoint measured about 108 GB on disk, in four distributed checkpoint shards of 27 GB. Optimizer metadata and alignment padding explain the gap. Checkpoint layout is outside this part and storage planning. To serve the model, convert the shards into a standalone weight-only checkpoint with `convert_megatron_checkpoint.py`, or use `NVIDIA-NeMo/Megatron-Bridge` for HuggingFace format. The storage lesson is that the checkpoint on disk is several times what you expect from the weights, and a run that saves every few minutes can fill a file system quickly.

Checkpointing and resume need their own plan. Write periodic async checkpoints, so that the training loop does not stop while the write finishes. Key the resume logic on `SLURM_RESTART_COUNT`, or on whether the latest checkpoint exists. The toy script shows that pattern. Coordinate it with `--signal` and `--requeue`, covered in part 6.15, section 7.

Containers are the last piece. Use pyxis or enroot with `--container-image` and `--container-mounts`. NCCL and CUDA come from the image, while the host provides the driver and the IB device nodes, covered in part 6.13. This split explains many version errors. If the image ships a NCCL that the host driver is too old to support, the job can fail at setup or at the first collective.

Before you port a script to a new framework, check which variables that framework expects the launcher to export. Porting is where most of the subtle bugs appear, because a variable that one framework sets for you is one another framework will leave empty.

### 8. Failure and diagnosis

A job that hangs, runs slowly or loses one rank leaves you a few clues. The trick is to read the clues in order, from the most common cause to the least common. The table pairs each symptom with its likely causes and the first checks to run.

| Symptom | Likely causes | First checks |
|---|---|---|
| Hangs at `init_process_group` | Wrong `MASTER_ADDR`/port, firewall, a rank failed to start, version mismatch, one node's image pull slow | Per-rank logs, `ss -ltnp` on master, `srun -l hostname`, compare environment per node |
| Hangs at first collective | NCCL cannot connect (wrong interface/HCA, `NCCL_SOCKET_IFNAME` picked docker0), IB link down, GID/RoCE misconfiguration | `NCCL_DEBUG=INFO`, `ibstat`, `NCCL_IB_HCA`, `show_gids` |
| Runs but slow | Fell back to sockets, no GDR, wrong NIC mapping, cross-NIC on a rail fabric, CPU bound data loader, oversubscribed threads, throttled GPU | INFO transports, `nccl-tests` all_reduce_perf on the allocation, `nvidia-smi dmon`, `top` |
| One rank dies, others hang until time limit | No `-K`/`--kill-on-bad-exit`, no NCCL async error handling or timeout | `srun -K`, set timeouts, flight recorder |
| Sporadic hangs at scale | A flapping link or sick node; congestion; rank desync | Fabric error counters, per-node GPU/XID errors, rerun excluding nodes (`--exclude`) |
| `NCCL WARN ... unhandled system error` | Verbs errors, memlock limits, missing devices in container | `ulimit -l unlimited` (limits in slurm/systemd), device nodes, `dmesg` |
| OOM only at larger scale | Memory per rank, cache allocator fragmentation, NCCL buffers | per-rank memory logs |
| Different speed per rerun | Placement/topology variance, noisy neighbours | `--switches`, exclusive nodes, topology config (part 6.13) |

Work from small to large. If you can reproduce the problem on 1 node, try 2 nodes next. A problem that shows up only at scale is much harder to reason about, so shrinking the job is the fastest way to a cause. Run `nccl-tests` with `srun` on the same allocation, using `all_reduce_perf -b 8 -e 8G -f 2 -g 1`. That separates fabric problems from application problems, covered in the acceptance-testing notes. Compare the result with the baseline bus bandwidth for your node type, and bisect by node subsets. Bisecting means you split the node list in half, test each half, and keep the half that fails, until one bad node is left.

A short script can do the same job as `nccl-tests` with nothing but PyTorch. Called `diagnose_nccl()` here, it runs under `srun` and checks connectivity, ring all-reduce bandwidth and point-to-point latency across nodes. It has three steps, and each one answers a different question. The first asks whether the nodes can reach each other at all. The second asks how fast the big transfers run. The third asks how long a small message takes.

1. Verify basic IP reachability first with `srun -N 2 bash -c 'echo "$(hostname): $(ping -c 1 node6 | grep time=)"'`. If this fails, nothing above it can work.
2. Sweep AllReduce tensor sizes over `sizes_mb = [1, 10, 100, 500]`. For each size, allocate `torch.randn(int(size_mb * 1e6 / 4)).cuda()`. Run 3 warmup `dist.all_reduce(tensor)` calls, followed by `torch.cuda.synchronize()`. The warmup lets NCCL build its channels before the clock starts, and the synchronize call makes the timer wait for the GPU to finish. Time 10 benchmark iterations as `elapsed`, then compute the effective Ring AllReduce bandwidth as `(size_mb * 2 * 10) / elapsed`.
3. Measure point-to-point latency from rank 0 to the target. Loop over 100 round-trip `dist.send(tensor, dst=target)` and `dist.recv(tensor, src=target)` pairs on a 1-element tensor, `torch.zeros(1).cuda()`. Compute the one-way latency in microseconds as `(elapsed / 200) * 1e6`. A round trip has two messages, which is why the one-way figure divides by 200.

#### 8.1 When the job hangs: flight recorder and ncclras

Timeouts turn a hang into a crash, but a crash message rarely says which rank was stuck on which collective. Two tools answer that. The PyTorch flight recorder keeps a ring buffer of recent collectives on every rank. A ring buffer is a fixed-size log that overwrites its oldest entries, so it always holds the latest history. Set `TORCH_NCCL_TRACE_BUFFER_SIZE` to a non-zero entry count, for example 2000, and `TORCH_NCCL_DUMP_ON_TIMEOUT=1`. When the watchdog fires, each rank dumps its buffer to the file named by `TORCH_NCCL_DEBUG_INFO_TEMP_FILE`. Comparing the dumps shows the first collective that some ranks entered and others never did, and that points at the stuck rank.

The second tool is the NCCL reliability, availability and serviceability subsystem, known as RAS, available from NCCL 2.24. While a job runs, the `ncclras` client connects to the RAS port on a node, which is 28028 by default, and prints which ranks and nodes NCCL considers alive or unresponsive. Use the flight recorder when a rank has already timed out, because its dump explains what happened. Use `ncclras` when the job is still hanging and you want to see who is missing before you cancel it. The two tools answer different moments in the same incident.

#### 8.2 Six multinode communication pitfalls

Most multinode slowdowns and stalls trace back to a short list of host and launch mistakes. Each item below is a mistake that is easy to make, easy to miss, and easy to check once you know to look.

1. Falling back to the CPU `gloo` backend instead of `nccl`. Collectives then go through host memory and TCP rather than GPUDirect RDMA. As a lower bound, 400 MB over a 2 GB/s TCP path takes at least 200 ms, while 100 GB/s InfiniBand takes about 4 ms. A ring all-reduce on 8 GPUs sends about 1.75 times the tensor size per GPU, so real times are higher. Check the active backend with `torch.distributed.get_backend()`.
2. Mismatched NCCL versions across nodes. PyTorch's bundled NCCL against a different system `libnccl`, or different versions on different nodes, causes hangs or silent fallbacks. Print `torch.cuda.nccl.version()` on every rank at startup, so the logs show the versions in use before anything else happens.
3. TCP port exhaustion during NCCL bootstrap. A narrow `ip_local_port_range` stalls the setup handshakes, because the node runs out of local ports to open. Widen it in `/etc/sysctl.conf`, and set `NCCL_SOCKET_IFNAME` and `MASTER_PORT` explicitly.
4. A silent fallback to `eth0`, `docker0` or `lo` instead of the fabric. Missing `/dev/infiniband` mounts in containers or a wrong RoCE GID index cause it. Read the `NCCL_DEBUG=INFO` transport lines and confirm `lsmod | grep nvidia_peermem`, which checks that the GPU memory module for RDMA is loaded.
5. Straggler nodes. In synchronous collectives the slowest GPU sets the step time for everyone. A straggler is one slow node or GPU, and it drags the whole job down. Enable `TORCH_NCCL_ENABLE_MONITORING=1`, `TORCH_NCCL_HEARTBEAT_TIMEOUT_SEC` and `TORCH_NCCL_ASYNC_ERROR_HANDLING=1` so stalled ranks abort instead of hanging the allocation.
6. Allocator fragmentation under UCX and RDMA. PyTorch's caching allocator keeps freed blocks in its own cache. Reserved memory can grow while allocated memory reads zero. That happens because the blocks are free to PyTorch but still held by the process. `PYTORCH_ALLOC_CONF="max_split_size_mb:128,expandable_segments:True"` reduces it.

#### 8.3 Six NCCL communicator and environment gotchas

1. Creating communicators inside the training loop. Each `dist.init_process_group("nccl")` call performs handshakes, exchanges unique IDs, builds rings and trees, and allocates GPU buffers. Created once at startup it is cheap. Created every step it can cost tens of milliseconds, which for a `0.5 ms` collective is a slowdown of more than 98 percent. Create the global group once.
2. Recreating subcommunicators on every step. For tensor or pipeline parallel subgroups, call `torch.distributed.new_group()` once and reuse the groups. All participating ranks must create and destroy them in lockstep, because a rank that skips the call leaves the others waiting.
3. Leaving diagnostic variables on. `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` force same-node traffic through host memory or the network, which cuts bandwidth from hundreds of GB/s to tens. Lower `NCCL_DEBUG` from `INFO` to `WARN` after troubleshooting. The tuning limits for sockets, buffers and channels are in the table in section 5.
4. Collapsed CPU affinity for NCCL proxy threads. A launcher that pins a rank to a very narrow CPU mask squeezes NCCL's network threads onto one core. Bind each rank to its GPU's local NUMA domain, for example GPUs 0 to 3 on NUMA node 0, and set `NCCL_IGNORE_CPU_AFFINITY=1` if the inherited mask is still too narrow.
5. Ignoring NCCL warnings. A warning such as "unable to enable P2P, falling back to copy" means GPUs sit across PCIe root complexes that cannot do peer access. A line saying `NET/Socket: using Ethernet interface eth0` means the job used `eth0` where the fabric was expected. Both lines are cheap to read and expensive to miss.
6. No fail-fast handling. When one rank crashes, collectives on the surviving ranks hang unless asynchronous abort is on. Set `TORCH_NCCL_ASYNC_ERROR_HANDLING=1`. Failures are routine at scale. Meta reported 419 unexpected interruptions in 54 days on 16,384 H100 GPUs, about 8 a day, and faulty GPUs were the largest single cause.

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

### 9. Lab

Picture yourself on Monday with a new launch script and a shared cluster that is busy all week. The sensible plan is to spend your own laptop time first, so that the cluster time goes only to what the laptop cannot check. The lab follows that plan, with the laptop steps first.

Start with the self-checking Python lab, `code/part06/slurm_dist_init_lab.py`. It verifies `expand_hostlist()` and `dist_env()` in `code/part06/slurm_dist_init.py`, where `SLURM_JOB_ID=4242` gives `MASTER_PORT=14242`. It also checks the Megatron-LM `8.03B` parameter distributed checkpoint math. There, `16.06 GB` of `bf16` weights plus `64.24 GB` of `fp32` Adam states makes `80.30 GB` in theory, against `4 * 27G = 108.0 GB` of `.distcp` shards. Next it checks the `gloo` (`200.0 ms`) and `nccl` (`4.0 ms`) estimates. Last, it tests the `diagnose_nccl()` AllReduce bandwidth and point-to-point latency formulas.

```bash
python3 code/part06/slurm_dist_init_lab.py
```

The laptop steps were run on a workstation, and the cluster steps were not run on live hardware. Keep that split in mind as you read the list, because only the first four steps have been checked end to end.

1. Create a venv with CPU-only PyTorch on your laptop. This keeps the test away from any system libraries you may already have.
2. Run `python code/part06/fake_srun.py 2 2 python code/part06/ddp_toy.py` twice. Confirm that `start_step` goes from 0 to 1 on the second run.
3. Change the world to 2 nodes x 4 tasks. Confirm that the all-reduce assertion still holds.
4. Unset `MASTER_ADDR` in `fake_srun.py`. Observe that the node name does not resolve. Those are steps 1 to 4.
5. Run the `srun` style and the `torchrun` style on 2 nodes with `NCCL_DEBUG=INFO`. Save the logs, and find the transport lines.
6. Run `all_reduce_perf` across 2 nodes, and record the bus bandwidth. Compare it with the baseline for your node type.
7. Deliberately set `NCCL_IB_DISABLE=1`, and compare the run with the one from step 5. Note how much slower it becomes.
8. Kill one rank mid-run, once with `-K` and once without it. Note how long the rest of the job takes to stop in each case.
9. Print `taskset -pc` and the GPU for each rank, with and without `--gpu-bind=closest`. Check whether the binding changed.
10. Write the site's standard multi-node template. Keep it in the repository next to the lab.

Run the laptop steps first, so the cluster time goes only to what the laptop cannot check.

### Common mistakes (part 6.16)

- Starting `mpirun` inside a batch script without PMIx support. The ranks then get the wrong environment, and the launch can look fine while the ranks never join the group.
- Running `torchrun` under `srun` without thinking about it. Each node can then start duplicate processes.
- Leaving NCCL to pick the network interface. It can pick `docker0` or another interface that does not reach the other nodes. Set `NCCL_SOCKET_IFNAME` to the right interface.
- Reusing a fixed `MASTER_PORT` that another job still holds. The new job then hangs at rendezvous.
- Relying on the time limit to end a hung job. Without a kill-on-bad-exit option, one dead rank leaves the others waiting until the time limit ends the whole job.
- Turning on `NCCL_DEBUG=INFO` only after the failure. The logs you need were never written.

### 10. Interview angles

Interviewers like these questions because each one has a clear layer to name. Answer each question by naming the layer it belongs to: Slurm, the launcher, rendezvous or NCCL. Then name the variable or command that you would check. You will know the material well if you can do both without notes.

- Walk through what happens from `sbatch` to the first all-reduce on 32 nodes.
- `srun` per GPU versus `torchrun` per node: what are the trade-offs?
- Where do `RANK` and `WORLD_SIZE` come from under Slurm? How is `MASTER_ADDR` chosen?
- A 128-GPU job hangs at start, while 16 GPUs work fine. What do you check?
- Which NCCL variables do you set, and why? Which do you avoid?
- How would you prove the job is using InfiniBand and GPUDirect RDMA?
- Why do tensor-parallel groups stay inside a node?
- What happens when one rank crashes? How do you make the job fail fast?

### Exercises

These exercises check your understanding by running the lab code and writing the launch blocks yourself. Work each one by hand first, and then check your answer against the lab script.

1. Test the Slurm-to-PyTorch rendezvous glue without a cluster. Use `code/part06/slurm_dist_init.py` and `slurm_dist_init_lab.py`. Run `python3 code/part06/slurm_dist_init_lab.py`. Check that `expand_hostlist("gpu[01-03,07],cpu1,x[9-10]")` expands the zero-padded ranges correctly. Check the unpadded ones too. Then check that `dist_env()` maps `SLURM_JOB_ID=4242` to `MASTER_PORT=14242`. It should also map `SLURM_JOB_NODELIST="gpu[01-03,07]"` to `MASTER_ADDR=gpu01`.
2. Compare `srun`-per-GPU with `torchrun`-per-node launch scripts. Write both `#SBATCH` and `srun` launch blocks for a 4-node training job. Each node has 8 GPUs, so the job has `32` GPUs in total. Pattern A uses `--ntasks-per-node=8 --gpus-per-node=8 --cpus-per-gpu=12` with `srun --kill-on-bad-exit=1 --cpu-bind=cores --gpu-bind=closest python train.py`. Pattern B uses `--ntasks-per-node=1 --gpus-per-node=8 --cpus-per-task=96` with `srun torchrun --nnodes=$SLURM_NNODES --nproc-per-node=8 ...`. Then explain the trade-offs between cgroup CPU and GPU binding and elasticity.
3. Write a DeepSpeed ZeRO-3 launch, and look at the `127.0.0.1` trap. Write the `srun --chdir="$SLURM_SUBMIT_DIR" --label bash -c "..."` block that launches `python train.py --deepspeed --deepspeed_config ds_zero3_offload.json` across 2 nodes. Explain why you must export `LOCAL_RANK=$SLURM_LOCALID` manually for `deepspeed.init_distributed()`. Then explain what happens on a 2-node cluster if `MASTER_ADDR` defaults to `127.0.0.1`.
4. Work out the Megatron-LM 8B checkpoint footprint, and learn how to convert `.distcp` shards. Use `megatron_checkpoint_gb(8.03, 4, 27.0)` in `code/part06/slurm_dist_init_lab.py`. Calculate the exact `bf16` parameter size, which is `16.06 GB`. Calculate the `fp32` Adam optimizer state size, which is `64.24 GB`. Add them to get the theoretical total of `80.30 GB`. Then calculate the 4-shard `.distcp` disk footprint, which is `108.0 GB`. Finally, explain how you would convert the `.distcp` shards into a standalone PyTorch checkpoint for vLLM or SGLang inference.
5. Quantify `gloo` against `nccl` bandwidth and communicator init overhead. Take a gradient tensor of `400 MB`, which holds `100M` `fp32` values. Calculate its all-reduce time over `2 GB/s` TCP with `gloo`. The answer is `200.0 ms`. Then do the same over InfiniBand at `100 GB/s`, which is `800 Gb/s`, with `nccl`. That takes `4.0 ms`. Both are lower bounds that ignore the ring traffic factor. Then explain why calling `dist.init_process_group("nccl")` inside the training step loop adds `48.0 ms` per step. Add the `0.5 ms` collective, and you get `48.5 ms` in total. That is a slowdown of `>98%`.
6. Benchmark multi-node NCCL with the diagnostic metrics. Use `nccl_diag_metrics()` in `code/part06/slurm_dist_init_lab.py`. Compute the effective Ring AllReduce bandwidth as `(size_mb * 2 * 10) / elapsed`. Take `100 MB` over 10 iterations as the input. The expected result is `100.0 GB/s`, in `20.0` units. Then compute the one-way point-to-point latency as `(elapsed / 200) * 1e6`. Use 100 round-trips that take `0.004 s` in total. The expected result is `20.0 us`.

### Checkpoint questions (20)

Try each question before you open its answer. Many of them ask you to name the layer that owns a setting, so start there.

<details>
<summary>1. Separate the responsibilities of **Slurm**, the **launcher (`srun`/`torchrun`)**, **rendezvous (`env://` / PMIx)**, and **`NCCL`** during a multi-node training job.</summary>

- **Slurm (`slurmctld` / `slurmd`):** Slurm allocates the nodes and GPUs, creates Linux cgroups (`ConstrainDevices=yes`), and spawns `slurmstepd`.
- **Launcher (`srun` or `torchrun`):** The launcher spawns the per-GPU rank processes and fills in their rank environment variables.
- **Rendezvous (`c10d` TCP store at `MASTER_ADDR:MASTER_PORT` or PMIx):** Ranks discover each other out of band, and they exchange NCCL's `ncclUniqueId`.
- **NCCL (data plane):** NCCL detects intra-node topology (NVLink or NVSwitch) and inter-node topology (GPUDirect RDMA over InfiniBand or RoCE). It runs collectives directly over the fabric, without involving Slurm.
</details>

<details>
<summary>2. Does PyTorch `torch.distributed` use PMIx for collective communication, and which five environment variables does `init_method="env://"` require?</summary>

No. PyTorch does not use PMIx for data-plane collectives. It uses `c10d` TCP rendezvous, followed by NCCL (or `gloo`). With `init_method="env://"`, you need **`MASTER_ADDR`**, **`MASTER_PORT`**, **`WORLD_SIZE`**, **`RANK`**, and, for GPU device selection, **`LOCAL_RANK`**.
</details>

<details>
<summary>3. Compare Launch Style A (`srun` with 1 task per GPU) and Launch Style B (`srun` with 1 `torchrun` per node).</summary>

- **Style A (`--ntasks-per-node=8`, `srun python train.py`):** Slurm launches and tracks every GPU process directly. You get fine-grained per-rank `--cpu-bind` and `--gpu-bind=closest`, cgroup accounting, and `-K` (`--kill-on-bad-exit=1`) failure handling. The cost is that `train.py`, or a wrapper, must translate `SLURM_PROCID`, `SLURM_LOCALID` and `SLURM_NTASKS`.
- **Style B (`--ntasks-per-node=1`, `srun torchrun --nproc-per-node=8 ...`):** torchrun starts the 8 local workers. It exports `RANK`, `LOCAL_RANK` and `WORLD_SIZE` automatically, and it adds elastic restart features. Slurm, however, sees only one coarse task per node.
</details>

<details>
<summary>4. How do `code/part06/fake_srun.py`, `slurm_dist_init.py`, and `ddp_toy.py` test Slurm-to-PyTorch DDP glue on a laptop without a cluster?</summary>

On a laptop, `fake_srun.py 2 2` starts 4 local processes. It sets `SLURM_JOB_ID=4242`, `SLURM_JOB_NODELIST=node[01-02]`, `SLURM_PROCID=0..3`, `SLURM_LOCALID=0..1`, `SLURM_NTASKS=4`, and `MASTER_ADDR=127.0.0.1`. Then `slurm_dist_init.py` maps those values to `RANK`, `LOCAL_RANK`, `WORLD_SIZE`, and `MASTER_PORT=14242`. `ddp_toy.py` checks `dist.all_reduce` (`world*(world+1)/2`). It checks that the DDP weights are identical across all ranks after a step (`weights_identical=True`), and it checks rank-0 checkpoint save and resume (`start_step=0 -> 1`).
</details>

<details>
<summary>5. What causes `OMP: Error #15: Initializing libomp.dylib, but found libomp.dylib already initialized`, and what is the proper fix?</summary>

Two incompatible OpenMP runtime libraries end up in the same Python process. For example, Intel `libiomp5` from Conda or MKL can collide with LLVM `libomp`, or with GNU `libgomp` from a pip wheel, as covered in the framework notes. The setting `KMP_DUPLICATE_LIB_OK=TRUE` suppresses the abort, but it does so unsafely. The proper fix is a clean virtual environment with one consistent OpenMP runtime.
</details>

<details>
<summary>6. How do DDP, FSDP, DeepSpeed, and Megatron-LM differ in how they initialize distributed state under Slurm?</summary>

- **DDP & FSDP:** You initialize manually with `dist.init_process_group(backend="nccl")`. The code reads the standard `RANK`, `LOCAL_RANK`, `WORLD_SIZE`, `MASTER_ADDR` and `MASTER_PORT` variables, which `torchrun` or your batch script exports.
- **DeepSpeed:** `deepspeed.init_distributed()` reads the Slurm variables directly. The exception is `LOCAL_RANK`, which you must export from `SLURM_LOCALID` inside the `srun` subshell.
- **Megatron-LM:** `megatron.training` initializes automatically when you launch with `srun ... torchrun ... pretrain_gpt.py`. It requires `CUDA_DEVICE_MAX_CONNECTIONS=1` and `OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK`.
</details>

<details>
<summary>7. Why does setting `MASTER_ADDR=127.0.0.1` in a multi-node DeepSpeed or DDP script cause a dangerous silent bug?</summary>

If `MASTER_ADDR` is `127.0.0.1` across two physical nodes, each node talks only to its own loopback interface. Each node then forms an independent 1-node process group. Training appears to run without crashing, but gradients are never synchronized across nodes. Always derive `MASTER_ADDR=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n 1)` instead.
</details>

<details>
<summary>8. Why does an `8.03B` parameter Megatron-LM GPT model produce a `~108 GB` distributed checkpoint directory, and how do you export it for inference?</summary>

- **Theoretical size (`80.30 GB`):** `bf16` model weights take 8.03 billion times 2 bytes is **16.06 GB**. The `fp32` Adam states use 4 bytes for momentum and 4 bytes for variance, so they take 8.03 billion times 8 bytes is **64.24 GB**.
- **On-disk size (`~108 GB`, four `.distcp` shards of 27 GB):** The checkpoint is four shards of 27 GB each. Distributed optimizer metadata and parallel I/O alignment padding add about 28 GB.
- **Export for inference:** Run `convert_megatron_checkpoint.py`, or use `Megatron-Bridge`, to strip the optimizer states and merge the `.distcp` shards. The result is a standalone PyTorch `model.pt` or a HuggingFace checkpoint.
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
<summary>11. What do `NCCL_IB_GID_INDEX`, `NCCL_IB_TIMEOUT`, and `NCCL_NET_GDR_LEVEL` control?</summary>

- **`NCCL_IB_GID_INDEX`:** Selects the RoCE v2 Global Identifier index, which you inspect with `show_gids`. The index decides whether RDMA traffic uses the correct VLAN, DSCP and PFC priority queue.
- **`NCCL_IB_TIMEOUT`:** Sets the InfiniBand Verbs queue-pair timeout to 4.096 microseconds times 2 to the power of the value. On large fabrics, increase it if congestion triggers `ibv_poll_cq` error `12`.
- **`NCCL_NET_GDR_LEVEL`:** Sets the maximum PCIe or NUMA topological distance between a GPU and a NIC at which GPUDirect RDMA (`GDR`) stays enabled.
</details>

<details>
<summary>12. What constraint applies to `NCCL_NSOCKS_PERTHREAD` and `NCCL_SOCKET_NTHREADS`, and how should `NCCL_BUFFSIZE` be tuned?</summary>

When you tune TCP socket transport, the product **`NCCL_NSOCKS_PERTHREAD` × `NCCL_SOCKET_NTHREADS` cannot exceed `64` sockets** per communicator. When you tune `NCCL_BUFFSIZE` for large collectives, start at **`4 MB` (`4194304` bytes)** and increase it step by step, while you watch GPU VRAM pressure.
</details>

<details>
<summary>13. Why is leaving `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` in a production batch script disastrous?</summary>

Those diagnostic flags turn off intra-node peer-to-peer (`P2P`) transfers over NVLink or PCIe, and they turn off host shared-memory (`SHM`) transfers. Same-node GPUs then have to stage all collective data through host RAM or network interfaces. Latency rises from a few microseconds to tens of microseconds. Intra-node bandwidth drops from hundreds of GB/s to tens of GB/s.
</details>

<details>
<summary>14. How do you bind each rank to the right CPU cores, GPU, and NIC under Slurm, and when is `NCCL_IGNORE_CPU_AFFINITY=1` needed?</summary>

Pin the ranks with `srun --cpus-per-gpu=12 --cpu-bind=cores --gpu-bind=closest`, together with `--gres-flags=enforce-binding`. Then check the result with `taskset -pc $$`, `nvidia-smi topo -m`, and the `GPU Direct RDMA Enabled for GPU x / HCA y` lines in NCCL's log. If a launcher pins a rank to a single CPU core, or to an overly narrow mask, set **`NCCL_IGNORE_CPU_AFFINITY=1`**. That lets NCCL's background proxy threads spread across cores within the GPU's local NUMA domain.
</details>

<details>
<summary>15. Compare the time to all-reduce a `400 MB` (`100M` `fp32`) buffer across 8 GPUs using CPU `gloo` over `2 GB/s` TCP versus GPU `nccl` over `800 Gb/s` (`100 GB/s`) InfiniBand.</summary>

- **`gloo` over `2 GB/s` TCP:** about **200 ms**. The data is copied from the GPU to host RAM, sent over TCP sockets, and copied back from host RAM to the GPU.
- **`nccl` over `100 GB/s` InfiniBand (GPUDirect RDMA):** about **4 ms**. That is a **50 times speedup**.
</details>

<details>
<summary>16. Why does PyTorch's CUDA caching allocator cause UCX/RDMA memory pressure across iterations, and which `PYTORCH_ALLOC_CONF` setting fixes it?</summary>

PyTorch's caching allocator keeps freed blocks in its pool. It does not return them to the OS or to the UCX registration pool, and that causes memory pressure across iterations. In a 10-iteration test, the code makes a `0.800 GB` initial allocation, then alternates `40 MB` and `200 MB` temporaries. After each free, `memory_allocated()` reads `0.000 GB`. But `memory_reserved()` ratchets up from `0.800 GB` to `1.040 GB`, and then to **`1.240 GB`**. Setting **`PYTORCH_ALLOC_CONF="max_split_size_mb:128,expandable_segments:True"`** prevents large blocks from being split, and it enables expandable virtual-memory segments.
</details>

<details>
<summary>17. How much overhead does calling `dist.init_process_group("nccl")` inside the training loop add, and how should TP/PP subcommunicators be managed?</summary>

In a measured example, initializing and destroying the `nccl` process group inside the step loop costs **`48.0 ms` per iteration**. The `all_reduce` itself takes just **`0.5 ms`**. So the total is `48.5 ms` against `0.5 ms`, which wastes **`>98%`** of the step time. Initialize the global process group once before the training loop. Do the same for any `torch.distributed.new_group()` TP or PP subcommunicators. You can also batch C++ `ncclCommInitRank` calls inside `ncclGroupStart()` and `ncclGroupEnd()`.
</details>

<details>
<summary>18. What did Meta's 54-day Llama 3 405B pretraining run on `16,384` H100 GPUs reveal about hardware failure rates at scale?</summary>

The run saw **`419` unexpected interruptions, or about `~7.8` per day**, while it kept `>90%` effective training time. The causes were:
- **Faulty GPUs / NVLink:** `148` (`35.3%`)
- **GPU HBM3 memory:** `72` (`17.2%`)
- **Software bugs:** `54` (`12.9%`)
- **Network switch / cable:** `35` (`8.4%`)
- **Unplanned host maintenance:** `32` (`7.6%`)
- **GPU SRAM (`19`, `4.5%`), GPU GSP (`17`, `4.1%`), NIC (`7`, `1.7%`), and `NCCL` watchdog (`7`, `1.7%`).**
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

### Why this matters for AI infrastructure

Suppose one node in a job that spans hundreds of GPUs starts to fail. A GPU falls off the bus, a link flaps, a mount goes stale, or the node runs out of `/tmp`. None of these failures announces itself with a clear error at the top of the job log. The job just slows down, hangs or dies in a strange way, and everyone waits to find out why.

In a large GPU cluster something is always broken somewhere, so the real question is how you respond. A well-run cluster removes bad nodes from the pool quickly, cleans up after every job, and lets an operator say exactly why a job failed. One sick node wastes the whole job, which is why these habits matter so much at scale. A job that holds four hundred GPUs for a day has a lot to lose if one of them is quietly wrong.

Think about what the on-call engineer sees when the habits are missing. A page arrives saying a training run failed. Nobody knows whether the fault is in the code, the network or one card in one box. The engineer spends an hour reading logs on every node. When the habits are in place, the bad node has already drained itself, its reason names the check that caught the fault, and the job has been requeued to healthy hardware.

The tools for this work are prolog and epilog scripts, a periodic health check, automatic draining with a reason, and disciplined diagnosis from logs. Each one is small. Together they turn a confusing failure into a short, clear action.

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

#### What to put in them

Picture a team that adds one more check to the prolog every month. A year later, every job waits a long time before its first line of code runs, and nobody remembers which check is the slow one. The prolog grew by accident, and the fix is to decide on purpose what it is for.

The prolog should be fast, idempotent and safe, because a failing prolog drains the node. Idempotent means that running it twice gives the same result as running it once, so a retry does no harm. Good work here includes quick sanity checks, such as a visible GPU count and a mounted file system. It also covers per-job temp directories such as `/tmp/slurm-$SLURM_JOB_ID`, clearing leftover state from a previous job, setting GPU modes such as persistence and clocks if your policy calls for them, and logging the job start. Each of these is a small job with a clear pass or fail result.

Keep long checks out of the prolog. A 30-second DCGM diagnostic in every prolog would slow every job start. DCGM here means NVIDIA's Data Center GPU Manager, the tool that runs deep health tests on GPUs. Put deep tests in the periodic health check instead, where they run on a schedule and do not hold up a user's job.

The epilog is your cleanup guarantee. It runs on every node when the allocation ends, so it is the right place to catch leaked processes, temp directories and GPU state. Kill leftover processes of the job's user with `pkill -u $SLURM_JOB_USER`, but only if that user has no other job on the node. Check with `squeue` first. Then remove the per-job temp directories, and drop the page cache if policy demands it. The page cache is the memory Linux uses to keep recently read file data, and dropping it is a blunt tool that only some sites want.

Reset GPU state, such as compute mode, and run `nvidia-smi --gpu-reset` only when no process uses the GPU. Unmount any job-specific mounts and flush logs. Sample GPU Xid errors from `dmesg` since job start, drain the node on hardware errors, and record a per-job GPU usage summary. An Xid is the code NVIDIA's driver writes to the kernel log when a GPU reports a fault. You will meet the list of critical codes later in this chapter.

An epilog that fails drains the node, so make it tolerant. Use `|| true` for best-effort steps, and exit non-zero only when you want the node drained. The `|| true` suffix tells the shell to treat a failed command as a success, so one optional cleanup step cannot take a healthy node out of service. Reserve a non-zero exit for the failures that really do need a human.

Watch out for shared nodes. An epilog that kills all user processes can harm the same user's other job on that node. Use cgroups instead, because the job's cgroup cleans itself up under `proctrack/cgroup`, and make the epilog check for other jobs first. A cgroup is the kernel's grouping of processes for resource control, and it lets Slurm track every process a job started, even the ones that tried to hide.

On a shared node, make the epilog check for other jobs before it kills anything.

### 2. Health checks

Picture a GPU that is quietly losing its link to the rest of the node. Nothing has crashed yet, but the next job that uses it will fail in a confusing way, and the user will blame the code. A health check is how the cluster notices this on its own, before a user does.

A health check is a script that Slurm runs on a schedule, as root, on compute nodes. Slurm runs the script but does not judge its output. The program decides what counts as a failure and what to do about it. `HealthCheckProgram` names the script, and `HealthCheckInterval` sets how often it runs. The default interval is 0, which leaves the check disabled. `HealthCheckNodeState` chooses which node states get checked, and its default is `ANY`. Other values include `ALLOC`, `IDLE`, `MIXED` and `CYCLE`. With `CYCLE`, the runs are spread across the interval instead of hitting every node at once. That avoids a thundering herd against shared storage, which is what happens when thousands of nodes all check the same mount in the same second.

The man page is blunt on one point: "Any action to be taken must be explicitly performed by the program." If the script finds a bad node, it has to run something like `scontrol update NodeName=foo State=drain Reason=tmp_file_system_full` itself. Slurm will not drain the node just because the script exited with an error. Many sites use the open-source LBNL NHC (Node Health Check), vendor tools such as DCGM-based or BCM health checks, or custom scripts. LBNL is Lawrence Berkeley National Laboratory, which publishes NHC. BCM is Base Command Manager, NVIDIA's cluster manager.

#### Design rules

1. Keep the basic checks cheap and frequent, and save the deep tests for rare runs. Every 1 to 5 minutes, check the GPU count, mounts, free space, time sync, fabric port state, service daemons such as slurmd and munge, memory and swap, and kernel errors. Hourly, or between jobs on idle nodes, run DCGM level 2 diagnostics, an NCCL bandwidth test between neighbours, and disk and memory stress. The cheap checks catch the common faults fast. The deep tests catch the subtle ones, and they cost too much time to run on every pass.
2. Drain the node instead of killing its work. Draining lets running jobs finish, unless the failure is severe. In that case you also run `scancel` or set `State=down`. A user who loses a job to a drain has a better day than a user whose job was killed by an overreaction.
3. Write clear reasons. When you drain a node, the Reason string is the first clue your colleagues will read. Include the check name, the evidence and the time, and keep the string under the allowed length. Operators see these reasons with `sinfo -R`. A reason like "gpu_count: found 7, expected 8" tells the next engineer what to do. A reason like "bad node" does not.
4. Avoid false positives at scale. A check that flaps 1 percent of the time drains many nodes in a 5,000-node cluster. Require two consecutive failures, or classify each failure as transient or persistent. A transient failure goes away on its own, and a persistent one stays. Only the persistent ones deserve a drain.
5. Never let a check block forever. Wrap external commands with `timeout`. A hung `nvidia-smi` is itself a signal that the GPU is wedged, so you want it reported as a failure, not as a hang. A check that never returns is worse than a check that fails, because nobody gets the signal.
6. Keep the check idempotent and silent when things are fine. Print output only on failure, or log to syslog, and keep logs per node. Silence on a healthy node makes the failures easy to see in the log.
7. Set a return-to-service policy alongside `ReturnToService` (part 6.13). Nodes drained by an operator or by the health check stay drained until someone resumes them. Only nodes that went DOWN because they stopped responding return on their own, and only with `ReturnToService=1`. A safer pattern is an explicit auto-heal path that reruns the check and resumes the node only when it passes.

#### A worked example

A degraded node is easiest to understand when you can watch it fail. The chapter's script, `code/part06/node_health.sh`, implements six checks. It looks at the GPU count (`nvidia-smi -L`), serious GPU Xid errors in `dmesg`, free space in `/tmp`, required mounts, clock synchronisation (`chronyc`), and InfiniBand port state (`ibstat`). InfiniBand is the high-speed network that links the nodes in many GPU clusters. The critical Xid codes it checks are 48, 63, 64, 74, 79, 94 and 95. They cover double-bit ECC errors, row-remap failures, and a GPU that fell off the bus. Treat that list as a starting point, and verify it against NVIDIA's Xid documentation for your driver. On any failure, the script drains the node with a combined reason. With `DRY_RUN=1`, it only prints what it would do.

The output below comes from a degraded node, simulated with stub commands. A stub is a fake program that prints a fixed answer, so you can test the script without real hardware. The stubs report seven GPUs, an Xid 79 in the kernel log, `/scratch` unmounted and one IB port down.

```text
FAIL gpu_count: found 7 GPUs, expected 8
FAIL gpu_xid: [1234.5] NVRM: Xid (PCI:0000:3b:00): 79, pid=1, GPU has fallen off the bus.
FAIL tmp_space: only 14462 MB free in /tmp
FAIL mounts: /scratch not mounted
OK   time_sync
FAIL ib_links: 1 IB ports down
DRY_RUN would drain gpu07: health: gpu_count: found 7 GPUs, expected 8; gpu_xid: ...
```

Read the output from top to bottom. Each line names one check and says whether it passed, so you can see at a glance which part of the node failed. The last line shows the single drain command the script would run, with every failure joined into one reason. That combined reason is what an operator reads later with `sinfo -R`.

A healthy node, with eight GPUs, a quiet kernel log, the mounts present and one active IB port, passes every check and exits 0. The `/tmp` check failed on the first healthy run, because the laptop used for the test had only 14 GB free. Lowering `MIN_TMP_MB` for that test made the check pass. That is a fair way to test the script, but it is not a fix for production, where the threshold should match what the jobs really need.

Fix these limitations before you run the script in production. Wrap each command in `timeout`, and give `nvidia-smi` a deadline. Check `dmesg` only since the last check, using an offset file, so an old fixed error does not drain a healed node. Add DCGM checks, ECC counters from `nvidia-smi --query-gpu`, NVLink status, and PCIe link speed and width, because downtrained links are a classic silent slowdown. Also add temperature and throttle reasons, and move thresholds into configuration instead of code. A threshold in configuration can be changed by an operator in one place, without editing and re-testing the script.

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

### 4. Unkillable steps and stuck jobs

Imagine a user cancels a job, and `squeue` keeps showing it in a state that never ends. On the node, `ps` shows a process that ignores even the strongest signal. This is the unkillable step, and it is one of the most frustrating problems on a shared cluster, because the cancel did nothing and the node is now holding resources that other jobs need.

Sometimes a job step's processes ignore SIGKILL, the signal that forces a process to exit. You will see them stuck in the `D` state, which means they are blocked in uninterruptible I/O. Uninterruptible I/O means the process is waiting on a disk or network operation, and the kernel will not let a signal interrupt that wait. The usual causes are a hung network file system or a GPU in a bad state. Slurm waits `UnkillableStepTimeout` before it acts. That defaults to 60 seconds or five times `MessageTimeout`, whichever is larger. Then it runs `UnkillableStepProgram` if you set one, and it drains the node "to prevent future jobs from being scheduled on the node."

That program runs as root on the node. It can collect stack traces from `/proc/PID/stack`, `lsof` output, `nvidia-smi` output and hung mount information, and it can send an alert. A stack trace shows the kernel code path that a stuck process is sitting in, which is the best clue to the cause. Common causes include an NFS or Lustre server problem, a dead NIC with outstanding RDMA operations, or a GPU Xid error. Fix the underlying cause, and expect the node to need a reboot. Rebooting clears the stuck kernel state, and draining first keeps other jobs off the node while you do it.

Stuck jobs show up in other states too. A job that sits in `COMPLETING` for a long time has an epilog that is running or hung, an unkillable step, or an unreachable node. Check `scontrol show job` and `sinfo` for the nodes involved. A job that stays `PENDING` forever is covered in the scheduling policy notes, section 8. A job that is `RUNNING` but makes no progress usually means a hang on the user's side. Check GPU utilisation with `srun --overlap --jobid=ID nvidia-smi`, read the NCCL logs, or dump the Python stacks with `py-spy dump`. The first question is always which state the job is in, because each state points to a different owner, either the cluster or the user.

Fix the underlying cause, and plan on rebooting the node.

### 5. Logs and diagnostics

Picture a user who writes in the morning to say their job died overnight and asks why. Your first move is to open the right log, not to guess. The answer is almost always in one of a handful of places, and knowing which place to check saves an hour of searching.

When a job or a node fails, the answer is usually in a log. Slurm writes logs on the controller, on every compute node, and in the accounting database. The accounting database is where Slurm keeps the permanent record of every job, including who ran it and how it ended. The table shows where each one lives and what it tells you.

| Source | Use |
|---|---|
| `slurmctld.log` (controller) | Scheduling decisions, node state changes, RPC problems, accounting errors. Increase with `scontrol setdebug debug2` temporarily (and back: verbose logs are huge) |
| `slurmd.log` (each node) | Launch failures, cgroup problems, prolog/epilog results, configuration mismatch on registration |
| `slurmdbd.log` | Accounting writes, database problems |
| `journalctl -u slurmd`, `dmesg -T` | systemd start failures, kernel messages (OOM kills, Xid, IB errors, I/O errors) |
| `sacct -j ID --format=JobID,State,ExitCode,DerivedExitCode,NodeList,Reason` | Final state and exit code (`ExitCode=0:9` means exit code 0, signal 9) |
| `scontrol show job/node/partition/config` | Live state and effective configuration |
| `sdiag` | Scheduler statistics: server thread count, RPC counts and durations by type and user, main scheduler and backfill cycle times, queue lengths, jobs started per cycle |
| `squeue -o ... --start`, `sprio`, `sshare` | Pending analysis (scheduling policy notes) |
| `sinfo -R`, `sinfo -N -l` | Node reasons and states |
| `strigger` | Event hooks: run a program when a node goes down/up, a job finishes, etc. |

Each source answers a different question, so match the log to the question you have. A job that never started is usually explained by the controller log. A job that started and then failed on one node is usually explained by that node's `slurmd.log` and by `dmesg`. A job whose final state looks wrong is usually explained by `sacct`. Note that `sacct` reports the exit code and the signal together, which is why `ExitCode=0:9` means the job was killed by signal 9 rather than failing with exit code 0.

The `sdiag` command is the first place to look when the controller itself feels slow. The book *Supercomputers for Linux SysAdmins* covers this, "Troubleshooting." Start with `Agent queue size` and `Server thread count`. High values mean `slurmctld` cannot keep up with incoming requests or with the messages it sends out to nodes. Next, check `Remote Procedure Call statistics by message type` to see which request kinds take the most time. A remote procedure call, or RPC, is one request that a Slurm command or daemon sends to the controller. A sample line reads `REQUEST_PARTITION_INFO (2009) count:325127 ave_time:183 total_time:5978485`.

The `Remote Procedure Call statistics by user` section shows who is sending those requests. In the sample, `root (0) count:728986 ave_time:10228 total_time:456422703` appears next to `user1 (25002) count:29784 ave_time:13439 total_time:269036`. A single user running `squeue` in a tight loop is the classic cause of a sluggish controller under a request storm. Check the backfill cycle mean and maximum times and depth as well, as covered in the scheduling policy notes. Then use `max_rpc_cnt`, and the `defer` options `salloc_wait_nodes` and `sbatch_wait_nodes`, in `SchedulerParameters` to protect the controller. Teach your users not to run `watch -n1 squeue`. Offer `squeue` caching or a read-only web dashboard instead. A dashboard gives people the status they want without asking the controller a thousand times a minute.

When the default logs are too terse for a live incident, you can raise the debug level and toggle `DebugFlags` on the fly, without restarting any daemon. Use `scontrol setdebug LEVEL`, such as `debug2`, and add `nodes=<nodelist>` to target only specific `slurmd` nodes. Use `scontrol setdebugflags {+|-}FLAG [{+|-}FLAG...]` to switch individual flags on or off. Turn the debug level back down as soon as the incident is over, because verbose logs fill disks quickly. The accounting database has its own checks. `sacctmgr show stats` gives accounting database statistics. `sacctmgr show problem` lists potential association or configuration problems. `sacctmgr show runawayjobs` finds orphaned jobs that the database still lists as running after a controller crash, and it offers to fix them.

*Supercomputers for Linux SysAdmins* also includes sample `sacct` and `sreport` outputs from a `superhpc` cluster. Read the samples as examples of what the output looks like, and then run the same kind of query against your own cluster.

- *Which jobs ended badly on a given day?* Run `sacct -S 2024-01-01 -E 2024-01-02 -o JobID,Partition,User%16,CPUTimeRAW,State%20 -X`. It shows `522783 test user_12345 7168 COMPLETED`, `523455 compute user_23456 0 CANCELLED by 0` (cancelled by root), `526258 compute user_55436 0 CANCELLED by 10107` (cancelled by UID `10107`), `527646 compute user_11231 1624 FAILED`, `528244 compute user_43546 46125352 NODE_FAIL`, `528479 compute user_12345 10526502 COMPLETED`, and `528480 compute user_12345 15060654 COMPLETED`. The `NODE_FAIL` line is the one to chase, because the node failed under the job and the user did nothing wrong.
- *Which accounts used the most CPUs in a week?* Run `sreport job SizesByAccount grouping=0-16,17-1024 start=2024-01-01 end=2024-01-07`. It reports `518400 secs` in minutes for account `userst500` (`0-4294967295`: `6678604725`, `0-16 cpus`: `1000612`, `>= 17 cpus`: `6677604113`, `100.00%` of cluster). The grouping splits small jobs from large ones, so you can see where the time went.
- *How busy was the whole cluster last month?* Run `sreport cluster utilization Start=2024-11-01 End=2024-12-01 -t percent`. It reports `superhpc` `Allocated 85.08%`, `Down 8.59%`, `PLND Down 0.00%`, `Idle 2.10%`, `Planned 4.23%`, and `Reported 100.00%`. A high Down figure points to hardware trouble, while a high Idle figure points to a scheduling or demand problem.
- *Who used the most time this month?* Run `sreport user topusage topcount=5 start=2024-01-10 end=2024-02-10`. It reports the top users in TRES Minutes, with `user_12` at `43466331`, `user_25` at `35227321`, `user_11` at `35104234`, `user_32` at `30548681`, and `user_47` at `27162101`, all under account `usert500`. TRES is Slurm's name for a trackable resource, such as CPU time or GPU time.

Size the controller with its state in mind. Keep `StateSaveLocation` on fast local storage or on shared high-availability storage (part 6.13), with enough inodes. Inodes are the file records the file system uses, and running out of them stops a disk from accepting new files even when space remains. Set a large `MaxJobCount`. Run slurmdbd on a capable database host with regular purging and archiving, using options such as `PurgeJobAfter` in `slurmdbd.conf`.

Time and identity cause many hidden failures. Munge failures caused by clock skew show up as `Invalid credential`. Munge is the authentication service that Slurm uses between its daemons, and it rejects messages whose timestamps are too far apart. Missing users on a node produce `Invalid user id`. DNS and `/etc/hosts` inconsistencies cause `getaddrinfo` errors. Firewalls that block ports 6817 to 6819, or the ephemeral `srun` ports, are another hidden cause. Ephemeral ports are the temporary port numbers that `srun` opens for each job.

When a failure looks strange, check the clock, the user database and DNS before you blame Slurm.

### 6. Troubleshooting playbook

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

#### 6.1 GPU hardware and cross-layer failure catalog

A job that slows down or hangs can have a hardware fault underneath it, and the job log will rarely say so. On GPU clusters, health checks and epilog scripts have to turn a job-level symptom into a specific hardware or firmware fault. The catalog below lists the GPU and node faults that most often show up as slow or stuck jobs. Read each row from left to right. You will see the evidence that points to the fault, and the action tells Slurm what to do with the node.

| Failure Domain | Signature / Evidence | Automated Slurm Action |
|---|---|---|
| **1. GPU Memory Not Detected / Missing GPU** | `slurmd -G` or `nvidia-smi -L` sees fewer GPUs than `EXPECT_GPUS=8`, or `lspci` shows a missing PCIe endpoint | Drain node immediately (`State=drain Reason="gpu_count < 8"`); require cold power cycle / PCIe reseat |
| **2. GPU Driver Crash & Xid Errors** | `dmesg` logs `NVRM: Xid`: `48` (DBE ECC), `63`/`64` (row-remap), `74` (NVLink), `79` (fallen off bus), `94`/`95` (contained/uncontained ECC) | Drain node in `Epilog` / `HealthCheckProgram` with exact `Xid` code and PCI BDF |
| **3. NCCL Timeout & Collective Failures** | `Watchdog caught collective operation timeout` | Check `srun -K`, `dmesg` Xids, IB port counters, and bisect node list |
| **4. NVLink Errors & Topology Issues** | `nvidia-smi nvlink -s` shows inactive links or `nvidia-smi nvlink -e` shows CRC/replay errors (`Xid 74`) | Drain node; run `dcgmi diag -r 3` and fabric link test |
| **5. ECC Errors & Memory Bit Flips** | Uncorrectable double-bit (`DBE`) counters above 0 or pending row-remap failure in `nvidia-smi -q -d ECC,REMAPPED_ROWS` | Drain node and trigger GPU reset or reboot so pending row remapping takes effect (or RMA if row-remap table is full) |
| **6. Thermal Throttling & Cooling Degradation** | `nvidia-smi -q -d PERFORMANCE` shows `HW Thermal Slowdown: Active` or GPU temp at least 83 degreesC | Alert facility cooling / CDU loop; drain node if thermal slowdown persists |
| **7. DMA Engine Failures & PCIe Issues** | `lspci -vv` shows `LnkSta: Speed 16GT/s (downgraded), Width x8 (downgraded)` or AER errors | Drain node; downtrained PCIe Gen5 → Gen3/x8 silently halves H2D/D2H and GPUDirect RDMA bandwidth |
| **8. Fan Failure & Cooling Degradation** | BMC / Redfish IPMI sensor or `nvidia-smi` fan speed fault | Drain node and dispatch DC technician before thermal trip |
| **9. Power Supply & Brownout Scenarios** | `HW Power Brake Slowdown: Active` or PSU redundancy lost in BMC SEL | Drain or cap power (`nvidia-smi -pl`); replace failed PSU |
| **10. Clock Instability & Frequency Scaling** | SM clocks stuck at base/idle frequency on one GPU across a multi-node job | Lock application clocks in `Prolog` (`nvidia-smi -lgc`) or reset GPU in `Epilog` |
| **11. Multi-GPU Imbalance & Stragglers** | One rank consistently lags step time by 20–40% | Check CPU NUMA pinning (`--gpu-bind=closest`), PCIe/NVLink downgrade, and thermal throttling on the slow rank's node |
| **12. Cross-Layer Diagnosis (When Metrics Lie)** | `nvidia-smi` reports `100%` `utilization.gpu` while training step progress is zero | `NCCL` spin-wait kernel is pegging SM utilization while waiting on a dead remote rank or dropped IB packet; inspect power draw (low watts at 100% util = spin wait) and `py-spy` / `torch.profiler` |

Match what you see to a row first. For most of these rows, you should drain the node before you touch the hardware. Draining first keeps the next job off a suspect GPU while you read the evidence. Then the hardware work can happen calmly, without a job waiting on the same card.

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

### 7. Operational practices

Picture a maintenance window booked for Saturday. A batch of nodes needs a new kernel, the firmware team wants a look at a few GPUs, and users have jobs due on Monday. Good operations means the work happens on schedule, with the jobs protected and the users told in advance. The habits below make that possible.

Keep config changes in Git and automation, and test them in a staging cluster first. Prefer `scontrol reconfigure` to a restart when you can. Never restart `slurmctld` during peak load unless you have to. A restart drops the controller's view of the cluster for a short time, and a busy queue makes that gap more painful.

Maintenance windows need reservations, so that no job starts that cannot finish before the work begins. A command such as `scontrol create reservation StartTime=... Duration=... Nodes=... Flags=MAINT,IGNORE_JOBS` sets one up. For rolling patches, use `scontrol reboot`. Slurm also has strict rules for upgrade order and version skew. Version skew means the controller and the nodes run different Slurm releases. Upgrade slurmdbd first, then slurmctld, then slurmd. The versions usually stay at most two major releases apart. See part 6.15 for details.

Tell users what is happening. A status page, a message of the day with maintenance notices, clear reason strings and documentation for common errors all help. A user who knows the window is on Saturday plans around it. A user who finds out from a failed job does not. For each alert, write a runbook with commands and an escalation path. A runbook is a short written procedure that the on-call person can follow at night without guessing. Practise failure drills, such as killing slurmd, filling a disk or unplugging a node, so the runbook is checked before a real incident uses it.

Track node availability, the percentage of nodes drained, the mean time to drain and to repair, and the job failure rate by cause, such as `NODE_FAIL`, OOM and timeout. Also track prolog and epilog durations, queue wait times, controller RPC rates and utilisation per partition, as covered in the monitoring notes. These numbers tell you whether the cluster is getting healthier or quietly getting worse.

You also need to protect the cluster from the inside. Restrict who can run `scontrol update`, and log admin actions. Keep the prolog, epilog and health scripts root-owned and not world-writable. Use `pam_slurm_adopt` to stop SSH access to nodes that have no job on them. A script that any user can edit is a script that any user can use to run code as root on every node.

Restrict `scontrol update` to the people who need it, because it can change the state of any node.

#### Maintenance and user reservations (`scontrol` reservation lifecycle and flags)

Picture a research team that needs 100 nodes for a deadline on a fixed day. The same nodes also need a quiet window so the cluster team can check firmware. A reservation is the tool that gives each side what it needs, without the two fighting over the same hardware.

A **reservation** sets aside a specific node count (`NodeCnt=...`) or an explicit node list (`Nodes=...`) for chosen users or accounts (`Users=...`, `Accounts=...`). It does this for a future time window (`StartTime=...`, `EndTime=...` or `Duration=...`). Other users' jobs cannot take those nodes during the window. They also cannot start before the window if their wall time would run into it. Wall time is the clock time a job is allowed to run, as opposed to the CPU time it uses. That makes reservations the standard tool for two jobs. One is a guaranteed run for particular users. The other is a cluster maintenance window, where admins run verification jobs on the reserved nodes while regular jobs wait in the queue.

*Supercomputers for Linux SysAdmins*, walks through the reservation lifecycle. Creating, using, inspecting, modifying and deleting a reservation all use `scontrol`. Read the five steps as one life cycle, from creation to deletion. The commands below were not run on a live cluster.

```bash
# (untested here) — 1. Create a 5-hour reservation of 100 nodes for user1 and user2
scontrol create reservation name=important \
  StartTime=2100-06-01T08:00:00 Duration=5:00:00 \
  Users=user1,user2 NodeCnt=100 Flags=IGNORE_JOBS

# (untested here) — 2. Submit a job into the reservation
sbatch --reservation=important -N100 ./my_task

# (untested here) — 3. Inspect existing reservations (or view nodes in a reservation via sinfo -T important)
scontrol show reservation
scontrol show reservation important

# (untested here) — 4. Update a reservation (note 'reservationname=' with no space, and '+=' / '-=' on flags, users, or accounts)
scontrol update reservationname=important \
  duration=14-00:00:00 flags+=STATIC_ALLOC

# (untested here) — 5. Delete a reservation when no longer needed
scontrol delete reservationname=important
```

The first command creates the reservation, and the second sends a job into it. The third command lets you check that the reservation exists and see its nodes. The fourth changes the reservation while it is live, which is useful when a maintenance window runs longer than planned. The fifth removes it once the work is done, so the nodes return to the normal pool.

The flags change how a reservation behaves when a node fails or when a job runs past the end of the window. The table defines each one.

| Reservation flag | Meaning |
|---|---|
| `IGNORE_JOBS` | Ignore currently running jobs when creating the reservation; if the requested nodes have not finished their running jobs by `StartTime`, the reservation starts with fewer available nodes than requested rather than failing creation |
| `OVERLAP` | Allow the reservation's nodes to overlap with another existing reservation |
| `NO_HOLD_JOBS_AFTER` | By default, jobs submitted to a reservation that have not finished when the reservation ends are placed on hold; this flag leaves them in `PENDING` state instead (note: this flag cannot be removed with `-=`) |
| `DAILY`, `HOURLY`, `WEEKLY` | Automatically repeat the reservation every day, hour, or week (similarly `WEEKDAY` and `WEEKEND` repeat on weekdays or weekends) |
| `STATIC_ALLOC` | When a reservation is created by node count (`NodeCnt`), Slurm normally replaces any reserved node that goes `DOWN` with a healthy spare node; `STATIC_ALLOC` disables automatic node replacement |
| `MAINT` | Maintenance mode shorthand: combines `OVERLAP` and `STATIC_ALLOC` together (and marks nodes with the `$` maintenance state indicator in `sinfo`) |

Two of these flags decide most maintenance outcomes. `IGNORE_JOBS` lets you book the window even when work is still running on those nodes. `STATIC_ALLOC` stops Slurm from swapping in a spare when a reserved node fails, which matters when the work depends on that exact set of hardware.

`MAINT` is the flag to reach for during maintenance, because it bundles `OVERLAP` and `STATIC_ALLOC` for you.

### 8. Lab (self-checking stub test run; live cluster parts not verified)

Before you touch a real node, you want to see the health check fail on purpose. This lab does that with fake commands. You will see a healthy node pass and a degraded node fail, and you can read the reason string the script produces.

Start with the self-checking Python lab. It runs `code/part06/node_health.sh` against temporary mock binaries (`nvidia-smi`, `dmesg`, `df`, `mountpoint`, `chronyc`, `ibstat`) in `DRY_RUN=1` mode. It tests two nodes. A healthy 8-GPU node should exit 0. A degraded node, with 7 GPUs, an Xid 79, 14462 MB free in `/tmp`, `/scratch` unmounted and one IB port down, should exit 1 with a combined `DRY_RUN would drain gpu07:` reason. The lab also checks the `sdiag` RPC storm counters, the `sreport` utilization percentages from *Supercomputers for Linux SysAdmins*, and the critical GPU Xid set (`48, 63, 64, 74, 79, 94, 95`).

```bash
python3 code/part06/node_health_lab.py
```

Run the lab from the repository root, so the relative path resolves. A pass on the stub run means the script logic is sound. It does not prove that the real `nvidia-smi` or `scontrol` behaves the same way on your hardware.

Once the lab passes, move to a test cluster and work through these steps. Each step builds on the one before it, and each one adds a little more real Slurm behaviour.

1. Run `node_health.sh` with `DRY_RUN=1` against stub commands, as in the status box above. Change one stub at a time to produce each failure, and watch the reason string change.
2. Set `HealthCheckProgram`, `HealthCheckInterval=300` and `HealthCheckNodeState=ANY,CYCLE`. Break a mount on one node, and confirm that the node drains with your reason.
3. Write a prolog that fails when `/scratch` is missing. Watch the node drain and the job requeue. Then tune `nohold_on_prolog_fail`.
4. Write an epilog that cleans up `/tmp/slurm-$SLURM_JOB_ID`. It should kill stray user processes only when that user has no other job on the node.
5. Create an unkillable step. A process in `D` state is hard to fake, so read the code path instead. Then configure `UnkillableStepProgram` to collect diagnostics.
6. Run `scontrol reboot ASAP nextstate=resume` on one node, and watch its states change.
7. Run `sdiag` before and after a loop of `squeue` calls from a user, and compare the two outputs.
8. Write the on-call runbook for "node drained: GPU Xid". Write it last, once the other steps have shown you what the alert looks like.

### Common mistakes (part 6.17)

- Draining a node without a reason. Nobody can tell later why it stopped, and the next operator repeats the diagnosis.
- Resuming a node before the cause is fixed. The next job then fails on the same fault.
- Writing a prolog that exits with an error and no log line. The node drains with a vague reason, and the job waits in the queue.
- Writing a health check that is slow or flaky. Nodes move in and out of service, and users see jobs start and fail.
- Rebooting a node with unkillable processes without checking why. A stuck network mount often causes it, and the same mount then hangs the next node.
- Leaving a maintenance reservation in place after the work is done. Nodes stay idle while jobs wait for them.

### 9. Interview angles

A hiring panel often asks you to walk through a bad week on a large cluster, and the questions below come from that kind of story. Answer each one from the situation first, then give the mechanism. A good answer shows that you know what Slurm will do and what you would do about it.

- When do the prolog and epilog run, and what happens if they fail?
- Design a health-check strategy for a 2,000-GPU cluster. What do you check, how often, and what do you do on failure?
- What does `HealthCheckNodeState=CYCLE` avoid?
- How do you patch all nodes without disrupting jobs?
- What is an unkillable step, and how does Slurm react?
- A user says the cluster is slow. What do you check on the controller?
- What is the difference between drain and down?
- How do you avoid false-positive drains at scale?
- How do you find which node killed a multi-node job?

### Exercises

1. Automate node health gating with stub binaries. Run `python3 code/part06/node_health_lab.py` first. Then read `code/part06/node_health.sh` and `node_health_lab.py`. Look at how `run_node_health_with_stubs(healthy=False)` injects a mock `nvidia-smi` that reports `7` GPUs against `EXPECT_GPUS=8`. Find the mock `dmesg` that shows `Xid 79`. Find the mock `df` that reports `14462 MB` against `MIN_TMP_MB=20480`. Find the mock `mountpoint` that reports `/scratch` as unmounted. Finally, find the mock `ibstat` that shows `State: Down`. Does `node_health.sh` build a single truncated `Reason` string (`cut -c1-200`) and exit non-zero?
2. Decide where each task belongs, in `Prolog`, `Epilog`, or `HealthCheckProgram` (`ANY,CYCLE`), and explain why. The first task is creating `/tmp/slurm-$SLURM_JOB_ID`. Where does it go? The second task is checking `dmesg` for new `Xid` errors after a job finishes, then removing `/tmp/slurm-$SLURM_JOB_ID`. Where does it go? The third task is running a 2-minute DCGM level-2 diagnostic. Where does it go? The fourth task is verifying that `/scratch` is mounted every 5 minutes across idle and allocated nodes. Where does it go?
3. Decode the `Xid` hardware errors and the PCIe and NVLink degradation. Suppose the kernel logs and `nvidia-smi` outputs show `Xid 48`, `Xid 63`, `Xid 74` and `Xid 79`. Also suppose they show `HW Power Brake Slowdown: Active` and `LnkSta: Speed 16GT/s (downgraded), Width x8 (downgraded)`. Map each signature to its root hardware subsystem: HBM ECC, row remapper, NVLink, PCIe bus drop, PSU or power brake, and PCIe lane downtraining. Then state the remediation required before you run `scontrol update NodeName=... State=resume`.
4. Diagnose a job where the metrics lie. A 64-GPU training job shows `100%` `utilization.gpu` in `nvidia-smi` on all 64 GPUs. The training log has not printed a step for 2 hours. Why does `nvidia-smi` report `100%` utilization during an `NCCL` collective hang? Which secondary `nvidia-smi` metric exposes a spin-waiting GPU straight away? Name the metric, which is power draw in watts. Then explain how `UnkillableStepTimeout` handles processes wedged in kernel `D` state.
5. Analyze `sdiag` RPC storms and `sacctmgr` database health, using *Supercomputers for Linux SysAdmins*. Suppose `sdiag` shows `REQUEST_PARTITION_INFO (2009) count:325127 ave_time:183 total_time:5978485`. Suppose it also shows `user1 (25002) count:29784 ave_time:13439 total_time:269036`. How would you identify a user script that hammers `slurmctld`? Which `SchedulerParameters` flags (`max_rpc_cnt`, `defer`, `batch_sched_delay`) protect the controller? What do `sacctmgr show problem` and `sacctmgr show runawayjobs` fix?
6. Manage a maintenance window with `scontrol` reservations and rolling reboots, using *Supercomputers for Linux SysAdmins*. Write the exact `scontrol create reservation`, `scontrol update reservationname=...`, `scontrol reboot ASAP nextstate=resume` and `scontrol delete reservationname=...` commands to drain and patch a 100-node subcluster. Then explain the difference between `IGNORE_JOBS`, `STATIC_ALLOC`, `NO_HOLD_JOBS_AFTER` and `MAINT`.

### Checkpoint questions (20)

<details>
<summary>1. Compare when `Prolog`, `Epilog`, `PrologSlurmctld`, `EpilogSlurmctld`, and `TaskProlog` execute, and under which user account (`slurm.conf(5)` and *Supercomputers for Linux SysAdmins*).</summary>

`Prolog` runs as root on each allocated compute node before the first job step launches, or at allocation time if `PrologFlags=Alloc` is set. `Epilog` runs as root on every allocated compute node when the allocation is released. `PrologSlurmctld` and `EpilogSlurmctld` run once per job on the controller host, as `SlurmUser`. `TaskProlog` and `TaskEpilog` run as the job's user, before and after each task. `TaskProlog` can print `export VAR=val` lines to change the task's environment.
</details>

<details>
<summary>2. What happens to the compute node and the job when `Prolog`, `Epilog`, or `PrologSlurmctld` exits with a non-zero status?</summary>

If `Prolog` fails, `slurmctld` sets the compute node to **`DRAIN`** and requeues the job. The job is held unless `SchedulerParameters=nohold_on_prolog_fail` is set. If `Epilog` fails, `slurmctld` sets the node to `DRAIN`. If `PrologSlurmctld` fails, batch jobs are requeued and interactive jobs (`salloc` or `srun`) are cancelled.
</details>

<details>
<summary>3. What do `PrologFlags=Alloc`, `Contain`, and `DeferBatch` do (*Supercomputers for Linux SysAdmins*)?</summary>

`Alloc` runs `Prolog` as soon as the allocation is granted, while the job is in `CONFIGURING` state, instead of waiting for the first step. `Contain` uses `proctrack/cgroup` at allocation time to create the `extern` step cgroup on every allocated node. That lets `pam_slurm_adopt` place direct user `ssh` sessions inside the job's cgroup. `DeferBatch` waits until `Prolog` finishes on all allocated nodes before it starts the batch script on Node 0.
</details>

<details>
<summary>4. Why is running `pkill -u $SLURM_JOB_USER` unconditionally in an `Epilog` script dangerous, and how do you make process cleanup safe?</summary>

Consider a shared node, where `OverSubscribe=No` with partial-node allocations is in place, and the user has a second job still running there. An unconditional `pkill` would kill that job too. Use `ProctrackType=proctrack/cgroup` so Slurm reaps the finished job's cgroup tree automatically. Or check that the user has no remaining active jobs on the node before you run user-level cleanup.
</details>

<details>
<summary>5. How does `HealthCheckProgram` work in Slurm, what does `HealthCheckNodeState=ANY,CYCLE` do, and does Slurm automatically drain a node when `HealthCheckProgram` exits non-zero?</summary>

`slurmd` runs `HealthCheckProgram` as `root` every `HealthCheckInterval` seconds, on nodes that match `HealthCheckNodeState`. Adding `CYCLE` spreads the runs evenly across the interval, so they do not all hit at the same second and cause a thundering-herd spike against shared storage. Slurm takes no automatic action on the exit code alone. The script itself must explicitly invoke `scontrol update NodeName=... State=drain Reason="..."`.
</details>

<details>
<summary>6. What six node health checks does `code/part06/node_health.sh` perform, and why should external commands inside a health check always be wrapped in `timeout`?</summary>

The script checks six things. It counts GPUs with `nvidia-smi -L`, and the count must equal `EXPECT_GPUS`. It looks for critical GPU `Xid` errors in `dmesg` (`48, 63, 64, 74, 79, 94, 95`). It checks free space in `/tmp` with `df -Pm /tmp`, which must be at least `MIN_TMP_MB`. It confirms the required shared mounts (`/scratch` and `/home`) with `mountpoint -q`. It checks NTP clock synchronization with `chronyc tracking`, which must show `Leap status: Normal`. Last, it checks InfiniBand port state with `ibstat`, which must show zero ports with `State: Down`.

External commands must be wrapped in `timeout`. A wedged GPU driver or a hung NFS or Lustre mount can leave `nvidia-smi` or `df` blocked in kernel `D` state, and that would hang the health check itself.
</details>

<details>
<summary>7. Decode the seven critical NVIDIA `Xid` errors (`48`, `63`, `64`, `74`, `79`, `94`, `95`) checked by `node_health.sh` .</summary>

- **`Xid 48`:** a double-bit ECC error (`DBE`) in GPU HBM memory.
- **`Xid 63` and `Xid 64`:** `63` records a dynamic page retirement or HBM row-remapping event. `64` means the row-remapping table is exhausted or has failed.
- **`Xid 74`:** an NVLink hardware or link error.
- **`Xid 79`:** the GPU has fallen off the PCIe bus. This is a fatal hardware, power or PCIe loss, and it needs a cold reboot or hardware service.
- **`Xid 94` and `Xid 95`:** `94` is a contained memory ECC error. `95` is an uncontained one.
</details>

<details>
<summary>8. Compare the Slurm node states `DRAINING`, `DRAINED`, and `DOWN`, and when should an operator use `State=drain` vs `State=down`?</summary>

`DRAINING` means the node is marked for drain, refuses new jobs, and waits for its running jobs to finish normally. `DRAINED` means all running jobs have finished, the node is empty, and it stays offline for scheduling until `State=resume`. `DOWN` means the node is unusable at once, and every job running on it is killed or requeued right away. Use `drain` whenever the running jobs can finish safely. Use `down` only when the node has already crashed or suffered a fatal hardware fault.
</details>

<details>
<summary>9. How does `scontrol reboot ASAP nextstate=resume reason="kernel update" gpu[01-16]` orchestrate a rolling maintenance reboot (*Supercomputers for Linux SysAdmins*)?</summary>

`ASAP` drains `gpu[01-16]` right away, so no new job can start on them. As each node's running jobs finish, `slurmctld` calls `RebootProgram` on that node. It then waits for `slurmd` to register again after the reboot. Because of `nextstate=resume`, the node returns to `IDLE` service on its own.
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
<summary>13. How do you use `sdiag` to diagnose a sluggish `slurmctld` controller (*Supercomputers for Linux SysAdmins*)?</summary>

Check these four things in the `sdiag` output:
1. `Agent queue size` and `Server thread count`. High values mean `slurmctld` cannot keep up with incoming RPCs or with outbound node communication.
2. `Remote Procedure Call statistics by message type`. Look for a type such as `REQUEST_PARTITION_INFO` or `REQUEST_JOB_INFO` that dominates the total time.
3. `Remote Procedure Call statistics by user`. This identifies specific UIDs, such as `user1 (25002) count:29784`, that run tight `while true; do squeue; done` loops.
4. The main and backfill scheduler cycle times. Long cycles mean you need to tune `bf_max_job_test`, `bf_max_job_user`, `defer` or `max_rpc_cnt`.
</details>

<details>
<summary>14. How do you temporarily change `slurmctld` or `slurmd` log verbosity on the fly, and what do `sacctmgr show problem` and `sacctmgr show runawayjobs` check (*Supercomputers for Linux SysAdmins*)?</summary>

To change log verbosity live, run `scontrol setdebug debug2`. Add `nodes=gpu07` to target specific compute nodes. You can also run `scontrol setdebugflags +Backfill`. `sacctmgr show problem` lists inconsistencies in associations, accounts or clusters. `sacctmgr show runawayjobs` finds orphaned jobs that `slurmdbd` still lists as `RUNNING` even though `slurmctld` no longer has them. It lets you reconcile their end state.
</details>

<details>
<summary>15. How do you create, update, inspect, and delete a Slurm reservation with `scontrol` (*Supercomputers for Linux SysAdmins*)?</summary>

To create one, run `scontrol create reservation name=important StartTime=2100-06-01T08:00:00 Duration=5:00:00 Users=user1,user2 NodeCnt=100 Flags=IGNORE_JOBS`. To inspect it, run `scontrol show reservation important`, or `sinfo -T important`. To update it, run `scontrol update reservationname=important duration=14-00:00:00 flags+=STATIC_ALLOC`. Note that `reservationname=` has no space. To delete it, run `scontrol delete reservationname=important`. Users submit jobs into the reservation with `sbatch --reservation=important`.
</details>

<details>
<summary>16. Define the Slurm reservation flags `IGNORE_JOBS`, `OVERLAP`, `NO_HOLD_JOBS_AFTER`, `STATIC_ALLOC`, and `MAINT` (*Supercomputers for Linux SysAdmins*).</summary>

`IGNORE_JOBS` lets you create the reservation even when running jobs on those nodes will not finish before `StartTime`. `OVERLAP` allows the reservation's nodes to overlap another reservation. `NO_HOLD_JOBS_AFTER` leaves unfinished reservation jobs in `PENDING` state instead of `HELD` when the reservation expires. You cannot remove it with `-=`. `STATIC_ALLOC` stops Slurm from replacing a reserved node that goes `DOWN` with another healthy node. `MAINT` combines `OVERLAP` and `STATIC_ALLOC` for maintenance windows, and it marks the nodes with `$` in `sinfo`.
</details>

<details>
<summary>17. Why can a multi-node job run 40% slower after a hardware hiccup without logging any `Xid` error, and what check catches it ?</summary>

A transient PCIe signal integrity error can make a GPU or ConnectX NIC downtrain its PCIe link. For example, a link can drop from PCIe Gen5 at `32 GT/s` x16 to Gen3 at `8 GT/s` x8. That silently cuts host-to-device and GPUDirect RDMA bandwidth, and the job never crashes. Check `lspci -vv | grep -E "LnkCap|LnkSta"`, or `nvidia-smi -q -d PCIE`, in `HealthCheckProgram` and in `Epilog`. Look for `(downgraded)` in the speed or width.
</details>

<details>
<summary>18. How do you distinguish single-bit ECC errors (`SBE`) from double-bit ECC errors (`DBE`) and row-remapping failures on A100/H100 GPUs ?</summary>

Single-bit errors (`SBE`) are correctable. The hardware fixes them without crashing the kernel, and a high rate triggers dynamic row remapping. Double-bit errors (`DBE`, `Xid 48`, `94` or `95`) are uncorrectable. They corrupt memory data and end the CUDA context. Drain the node and reset or reboot the GPU, so HBM row remapping can replace the bad row. If `nvidia-smi -q -d REMAPPED_ROWS` shows `Remapping Failure Occurred: Yes`, the GPU must go through RMA.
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

#### Items in this section not verified on live hardware

- The `sprio`, `scontrol release`, and `scontrol show job -d` commands, and the `journalctl`, `dmesg` and `nc` checks in the cases above, were written from the Slurm and Linux man pages. They were not run on a live GPU cluster.
- The exact `gres.conf` path, and whether a GRES change needs a `slurmd` restart or a reconfigure, depend on the Slurm version. Check the release notes for your version.
- The reason text used in the cases, such as `gres/gpu count too low`, can change between versions. Match the wording you see on your system.
