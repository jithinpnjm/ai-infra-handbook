---
id: "tr-linux-07"
title: "Namespaces and containers"
sidebar_label: "7. Namespaces and containers"
sidebar_position: 7
description: "Namespaces, cgroups, capabilities, seccomp and OverlayFS: how a container is built, how the runtimes fit together, the container failures an SRE meets, and console practice cases."
---

# Namespaces and containers

It is three in the morning. A pod keeps restarting with exit code 137, and nobody can say why. Or a training job ignores the stop signal, so the cluster kills it and the last checkpoint is gone. Both problems come from the same place. A container is not a special object in Linux. It is an ordinary process with walls and limits built around it.

This chapter shows how those walls are built. The first part explains the kernel features: namespaces, cgroups, capabilities, seccomp and the layered root filesystem. It then shows how the container runtimes fit together, and which failures an SRE meets most often. The second part is a set of console practice cases.

## 1.19 Namespaces: the kernel feature behind containers

### Basics before you start

In simple words, a container is a normal Linux process that the kernel has been told to keep inside a smaller world. The kernel does not treat it in any special way. The words below appear on almost every page of this part.

- **Process.** A running program. Each process has a number, its PID (process ID).
- **Kernel.** The core of Linux. It shares the CPU, memory, disks and network among all the processes.
- **Namespace.** A private view of one kind of system resource, such as the list of processes or the network. Processes inside a namespace see their own copy. Processes outside it do not see that copy.
- **cgroup (control group).** A group of processes with limits on what they may use, such as CPU time, memory and the number of processes.
- **Capability.** One small piece of root's power, such as the right to change network settings. Root has many of these pieces. A container can be given fewer.
- **seccomp.** A filter that decides which system calls a process is allowed to make. A system call is the request a program sends to the kernel, such as "open this file".
- **Root filesystem (rootfs).** The directory tree that a process sees as `/`.
- **Image and layer.** A container image is a stack of read-only layers. Each layer holds a set of file changes. The runtime stacks the layers into one tree.
- **Container runtime.** The programs that build the walls and start the process. Examples are runc, containerd and Docker.

Here is a tiny example you can run in any shell.

```bash
ls -l /proc/$$/ns/
```

The output has one line for each namespace your shell is in, such as `net -> net:[4026531992]`. The number in brackets is the namespace's ID. Two processes that show the same number share that namespace.

### 1. A container is not a kernel object

In simple words, Linux has no switch called "container". A container is a set of kernel features that tools such as Docker, containerd with runc, Podman, LXC and Enroot combine for you.

| Feature | What it controls | Where this chapter explains it |
|---|---|---|
| **Namespaces** | What the process *sees*: processes, mounts, network, hostname, IPC, users, the cgroup view, clocks | Sections 2 to 7 |
| **cgroups** | What the process may *use*: CPU, memory, I/O, PIDs, devices | Section 8 |
| **Root filesystem** | Its own `/`, an image unpacked or overlaid, entered with `pivot_root` | Sections 4 and 9 |
| **Capabilities, seccomp, LSMs** | What the process may *do*: privileged operations, system calls, files by label or profile | Section 8 |

The short form for this whole chapter is this. A container equals namespaces plus cgroups plus capabilities plus seccomp plus an OverlayFS root filesystem. Each part of that sum has its own section below.

The closest thing the kernel has to a "container" is `struct nsproxy`, the pointer from each task to its namespaces. Because the kernel is shared, a container starts in milliseconds, uses no guest-kernel memory, has no virtualisation overhead on CPU or memory, and calls the GPU driver natively. The price is real. All containers contend for the same kernel locks, caches and queues, which is the noisy-neighbour problem. A kernel bug or panic affects every container on the node. Guests cannot load their own kernel modules or run a different kernel. Isolation is weaker than hardware virtualisation, because the attack surface is the whole system-call interface.

Before you debug a container, decide which of those four pieces is the likely cause.

### 2. The namespace types

![Namespace types](/img/tr/linux-07/01-namespace-types.jpg)

*Figure 1.19.1. The eight namespace types, what a container is made of and the inspection tools.*

In simple words, a namespace is a wall around one kind of resource. Two services on one host can both listen on port 80 without noticing each other, because each one lives in its own network namespace.

Linux has seven namespace types that matter for containers: mnt, pid, net, uts, ipc, user and cgroup. An eighth type, time, was added later and is rarely used. Every process belongs to exactly one namespace of each type. At boot, every process starts in the host's initial namespaces.

| Namespace | Clone flag | Isolates | Notes |
|---|---|---|---|
| **mnt** | `CLONE_NEWNS` | Mount points, meaning the filesystem tree as seen | The first namespace type (2002), hence the odd flag name |
| **pid** | `CLONE_NEWPID` | Process ID numbering and visibility (the `/proc` content) | The first process inside is PID 1. Namespaces nest in a tree |
| **net** | `CLONE_NEWNET` | Network devices, IP addresses, routes, firewall rules, sockets, ports, `/proc/net` | A new one has only a `lo` interface, and it is down |
| **uts** | `CLONE_NEWUTS` | Hostname and NIS domain name | |
| **ipc** | `CLONE_NEWIPC` | System V IPC objects and POSIX message queues | Shared memory segments (`shmget`) |
| **user** | `CLONE_NEWUSER` | UID and GID number space, and capabilities | Root inside can be an unprivileged user outside |
| **cgroup** | `CLONE_NEWCGROUP` | The view of the cgroup hierarchy root | The container sees its own cgroup as `/` |
| **time** | `CLONE_NEWTIME` | Offsets for `CLOCK_MONOTONIC` and `CLOCK_BOOTTIME` | Linux 5.6 and later. Rarely used |

Three system calls do all the work.

- **`clone(2)`** (and `clone3`) creates a new process. With `CLONE_NEW*` flags, the new process starts inside new namespaces. Runtimes use it to start a container's first process.
- **`unshare(2)`** moves the calling process into new namespaces. For PID namespaces, only the calling process's future children enter the new one. The `unshare(1)` command wraps this call.
- **`setns(2)`** joins an existing namespace through a file descriptor from `/proc/PID/ns/*`. `nsenter(1)` wraps it. `docker exec` and `kubectl exec` are, in effect, "join the container's namespaces and run a program".

A namespace stays alive as long as something refers to it. That can be a process inside it, an open file descriptor to `/proc/PID/ns/xxx`, or a bind mount of that file. The last case is how `ip netns` keeps named namespaces under `/run/netns` alive with no process running.

#### Inspecting namespaces

Each `ns` symlink carries an inode number. Two processes that show the same number share a namespace.

```bash
ls -l /proc/$$/ns/                     # symlinks like net:[4026531992]; the number is the namespace inode
lsns                                   # list all namespaces, number of processes, first process
lsns -t net                            # only network namespaces
sudo nsenter -t 1234 -n ip addr        # run `ip addr` in PID 1234's network namespace
sudo nsenter -t 1234 -m -u -i -n -p /bin/sh   # approximately what `docker exec` does
cat /proc/self/uid_map /proc/self/gid_map     # user namespace mappings (section 6)
cat /proc/sys/user/max_user_namespaces        # per-user limits
```

The first line lists the links for your shell. The second line lists every namespace on the machine, with the number of processes in each and the first process. The third line filters to network namespaces only. The fourth line runs one command inside another process's network namespace, using the host's tools. The fifth line opens a shell that joins several namespaces at once, which is close to what `docker exec` does. The last two lines show user namespace mappings and the limits that apply to them.

### 3. PID namespaces

![PID namespaces](/img/tr/linux-07/02-pid-namespace.jpg)

*Figure 1.19.2. One process, two PIDs, and why PID 1 matters.*

In simple words, a PID namespace gives a group of processes their own list of numbers. The first process in the group is always number 1, even though the host calls that process something else.

Run `ps` inside a container and the list starts at PID 1. A PID namespace gives its members a private PID numbering, and the first process is always PID 1. Inside, the process sees only itself and its descendants in `/proc`, once `/proc` is mounted from inside. The same process can have a different PID in each namespace. PID 1 in a container may be PID 45982 on the host. A parent namespace sees all of its descendants, and a child sees nothing above it.

PID 1 is the init of its namespace, and it follows three special rules.

1. **No default signal actions.** A signal sent from inside reaches PID 1 only if PID 1 installed a handler for it. `SIGKILL` and `SIGSTOP` sent from inside are ignored. From the parent namespace they still work, which is how `docker stop`, `kubectl delete pod` and the kubelet's `SIGTERM` followed by `SIGKILL` reach the process. The trap is this. A shell script as PID 1 with no `SIGTERM` handler ignores the request. The runtime waits out the grace period (30 seconds in Kubernetes by default), then sends `SIGKILL`, and a training job loses its chance to checkpoint. The fix is to end the script with `exec python train.py`, so that the program itself becomes PID 1 and installs its own handler. Another fix is a tiny init, such as `tini`, `docker run --init` or `dumb-init`.
2. **Reap zombies.** Orphans are re-parented to PID 1, and PID 1 must call `wait()` on them. If it does not, zombies accumulate and can exhaust `pids.max`, the process limit in the cgroup (section 8).
3. **When PID 1 exits, the kernel kills every other process in the namespace with `SIGKILL`.** That is why a container stops when its main process stops.

`unshare --pid` affects only children, so add `--fork` if you want the shell itself to be PID 1. `/proc` is a mount too, so mount a fresh one with `unshare --mount-proc`. Without it, `ps` still shows the host's view.

In Kubernetes, each pod has a `pause` (infra) container. It holds the pod's shared namespaces. With `shareProcessNamespace: true`, all containers in the pod share one PID namespace, and `pause` runs as PID 1 and reaps zombies. `hostPID: true` puts the pod in the **host** PID namespace. Some profilers need that, but it is a strong security exposure, so check that the workload truly needs to see host processes first.

From the host, the same container shell that is PID 1 inside shows up with a much larger real PID. When you debug a container, look at it from the host as well as from inside.

### 4. Mount namespaces, root changes and OverlayFS

![OverlayFS](/img/tr/linux-07/03-overlayfs.jpg)

*Figure 1.19.3. Image layers, the writable layer, copy-up, whiteouts and the mount command.*

In simple words, a mount namespace gives a process its own list of mounted filesystems. OverlayFS then builds the container's `/` from a stack of image layers plus one writable layer on top.

#### Mount namespaces and propagation

A new mount namespace begins with a **copy** of its parent's mount table. Later mounts inside it do not affect the other namespace. Propagation flags on each mount point decide what may cross between namespaces.

| Flag | Meaning |
|---|---|
| `shared` | Mount and unmount events propagate to and from peer mounts |
| `slave` | Receives events from the master, and sends none |
| `private` | No propagation in either direction |
| `unbindable` | Private, and cannot be bind-mounted |

`systemd` makes `/` shared by default. A naive new mount namespace can therefore leak mounts back to the host. Runtimes avoid this by remounting the root as `rslave` or `rprivate` first, with `unshare --propagation private` or `mount --make-rprivate /`. Kubernetes exposes the choice as `mountPropagation`. `HostToContainer` (rslave) lets a pod see mounts created later on the host, and CSI drivers rely on it. `Bidirectional` (rshared) lets the container create mounts that are visible on the host, and it needs privileged mode. Inspect the setting with `findmnt -o TARGET,PROPAGATION` or `/proc/self/mountinfo`.

### 5. Network namespaces

![Network namespaces](/img/tr/linux-07/04-network-namespace.jpg)

*Figure 1.19.4. A veth pair, the bridge, NAT and port publishing.*

In simple words, a network namespace is a private network stack. A new one has its own interfaces, routes and firewall rules, and it starts with almost nothing in it.

When a pod's network misbehaves, start in its network namespace. A new one contains only a loopback interface, and that interface is down. It has no other devices, routes or firewall rules. Each namespace has its own IP addresses, routing table, ARP table, `iptables` or `nftables` rules, sockets, port space and `/proc/net`. That is why two containers can both listen on port 80. Moving an interface into a namespace removes it from the original namespace.

The standard way to connect a namespace is a **veth pair**. A veth pair is a virtual Ethernet cable with two ends. One end stays in the host namespace and attaches to a **bridge**, such as `docker0` or `cni0`, or it is routed. The other end moves into the container's namespace, is renamed `eth0`, and gets an address. Traffic leaving the host is usually **NAT**ed (network address translation, or masquerading). Published ports use DNAT (destination NAT) rules. Here is how to wire one by hand on a disposable host.

```bash
sudo ip netns add demo                              # named network namespace (bind-mounted under /run/netns)
sudo ip link add vethH type veth peer name vethC    # a veth pair in the host namespace
sudo ip link set vethC netns demo                   # move one end in
sudo ip addr add 10.9.0.1/24 dev vethH && sudo ip link set vethH up
sudo ip netns exec demo ip addr add 10.9.0.2/24 dev vethC
sudo ip netns exec demo ip link set vethC up ; sudo ip netns exec demo ip link set lo up
sudo ip netns exec demo ping -c2 10.9.0.1
sudo ip netns exec demo ip route add default via 10.9.0.1        # then enable forwarding + NAT on the host
sudo ip netns del demo
```

Read the commands in order. The first makes the namespace. The next three create the cable, move one end into the namespace and give the host end an address. The following lines bring up the container end and its loopback, and then test the link. The route line sends outside traffic back through the host. The last line removes the namespace.

Variants you will meet on a cluster or a GPU node:

- **Kubernetes pod networking.** All containers in a pod share one network namespace, created by the pause container. A CNI plugin, such as Calico, Cilium or Flannel, creates the veth, assigns the pod IP and installs routes or tunnels. `hostNetwork: true` puts the pod in the host's namespace. That means no isolation. Node agents and some performance-sensitive jobs use it.
- **Docker modes.** `bridge` is the default. `host` shares the host's stack. `none` gives no network. `container:<id>` joins another container's namespace. `macvlan` and `ipvlan` give the container an address directly on the physical network.
- **Rootless Podman** cannot create veth pairs without privilege. It uses a user-space TCP/IP stack, such as `slirp4netns` or `pasta`, which has lower throughput.
- **High-performance fabrics.** SR-IOV virtual functions and RDMA devices can move into a container's namespace, through Multus, the SR-IOV CNI plugin or the `rdma-shared-device-plugin`. `hostNetwork` is often used with NCCL over InfiniBand, to avoid NAT and the CNI path.
- **Tracing.** Run `ss`, `tcpdump` and `ethtool` from the host, with `nsenter -t PID -n` or `ip netns exec`.

### 6. User namespaces, UID mapping and rootless containers

![User namespaces](/img/tr/linux-07/05-user-namespace.jpg)

*Figure 1.19.5. UID mapping, subordinate ID ranges and the volume ownership problem.*

In simple words, a user namespace lets a process be root inside a box while it is an ordinary user outside. The mapping between the two sets of numbers is the key.

A user namespace has its own UID and GID number space, and its own set of capabilities. The kernel keeps the mapping in `/proc/PID/uid_map` and `gid_map`, as triplets of the form `inside_start outside_start length`. Root (UID 0) inside can be UID 100000 on the host. So even if a process escapes, it is an unprivileged user outside. Inside, root has capabilities only over resources that the namespace owns. It can mount inside its own mount namespace and configure its own network namespace. It has no real power over the host. An unprivileged user can therefore create a user namespace and, inside it, other namespaces. This is the basis of **rootless containers**, which Podman, rootless Docker, Enroot and Apptainer in user-namespace mode all use.

```bash
unshare --user --map-root-user bash        # become "root" inside, mapped to your UID outside
id; cat /proc/self/uid_map                 # uid 0 inside = your uid outside
touch /root-owned 2>&1                     # no real privilege: fails on host-owned paths
exit
cat /etc/subuid /etc/subgid                # subordinate ID ranges allotted to each user (newuidmap/newgidmap)
```

The first line starts a shell that is root inside and your user outside. The second line shows that the mapping works. The third line fails, because the host-owned path is not in the namespace. The last line shows the ranges of extra IDs that each user is allowed to map.

The trade-off on HPC and AI clusters is storage. Files on shared storage, such as NFS, Lustre, GPFS or BeeGFS, are owned by real UIDs. ID-mapped access can break ownership, permissions and quotas in ways that are hard to spot from inside the container. Support for ID-mapped mounts, which arrived in kernel 5.12, varies. That is why many clusters run containers as the real user, with Enroot and Pyxis, or Apptainer's setuid or fakeroot modes. Others run privileged containers with AppArmor, SELinux and seccomp (section 8) instead of remapping. Kubernetes support, through `hostUsers: false`, is newer and sits behind a feature gate. User namespaces also enlarge the kernel's attack surface. Some distributions restrict unprivileged creation, with `kernel.unprivileged_userns_clone` or with an AppArmor restriction on recent Ubuntu releases. Before you move a workload to rootless mode, check who owns its data on shared storage.

### 8. cgroups, capabilities, seccomp and LSMs: the rest of the container

In simple words, namespaces decide what a process can see. This section covers the other three walls. cgroups limit how much the process may use. Capabilities, seccomp and LSMs limit what it may do.

![Capabilities, seccomp and LSMs](/img/tr/linux-07/08-caps-seccomp-lsm.jpg)

*Figure 1.19.8. The three walls that limit what a container process may do, and how to read each.*

#### cgroups in one paragraph

![cgroup limits](/img/tr/linux-07/07-cgroup-limits.jpg)

*Figure 1.19.7. The cgroup v2 files that matter and what happens when each limit is hit.*

A cgroup is a directory in the cgroup file tree. On cgroup v2 that tree is mounted at `/sys/fs/cgroup`. You write limits into files in the directory, and the kernel enforces them. Each process belongs to exactly one cgroup. Child processes start in their parent's cgroup. That is why a limit set on the group covers everything the group starts.

These are the files you read most often on a container's cgroup.

| File | Meaning | Example |
|---|---|---|
| `cpu.max` | CPU quota as "quota period", in microseconds | `50000 100000` is half a CPU |
| `memory.max` | Hard memory limit. Going over it triggers the cgroup OOM killer | `134217728` is 128 MiB |
| `memory.current` | Memory in use now, including page cache | Read it instead of guessing |
| `memory.events` | Counters for `oom` and `oom_kill` | `oom_kill 1` means a process was killed |
| `cpu.stat` | Usage, and `nr_throttled` when the quota bites | Rising throttling means the limit is too tight |
| `pids.max` and `pids.current` | Limit on processes and threads | A fork bomb stops at this limit |
| `io.stat` | Bytes read and written, per device | Disk use by the group |

#### Checking a live container's protections

Run these on the node, with the container's host PID in `P`.

```bash
P=<PID>
grep -E 'CapEff|CapBnd' /proc/$P/status
grep -E 'Seccomp|NoNewPrivs' /proc/$P/status
cat /proc/$P/attr/current
```

The first line reads the active and maximum capability sets. The second reads the seccomp filter state and the `no_new_privs` flag. The third reads the LSM label. Together they answer the question "what is this container allowed to do?"

| Piece | What it stops the container from doing | Where you read it |
|---|---|---|
| Namespaces | Seeing other processes, mounts and networks | `/proc/PID/ns` |
| cgroups | Using more than its limits | The cgroup files, such as `memory.max` |
| Capabilities | Using root powers it was not given | `CapEff` and `CapBnd` in `/proc/PID/status` |
| seccomp | Making blocked system calls | `Seccomp` in `/proc/PID/status` |
| OverlayFS root | Seeing the host filesystem | The mount table, with `findmnt` |

### 9. Putting it together: what a runtime does

![Runtime chain](/img/tr/linux-07/06-runtime-chain.jpg)

*Figure 1.19.6. From kubelet to the entrypoint: who does what, and the setup order inside runc.*

In simple words, many programs take part in starting a container, and each one does one job. The rest of this section names them in order.

The chain runs like this. `kubelet` calls `containerd` through CRI (the Container Runtime Interface, a gRPC API). `containerd` unpacks the image layers into an OverlayFS snapshot and starts `containerd-shim`. The shim runs `runc` with the OCI bundle, which is `config.json` plus `rootfs`. `runc` calls `clone(CLONE_NEW*)`, sets up cgroups, mounts, `pivot_root`, capabilities and seccomp. Then it `execve()`s the entrypoint as PID 1 and exits. The shim stays as parent, keeping stdio and the exit status, so containerd can restart without killing the containers.

#### Who does what

| Component | Role | Notes |
|---|---|---|
| kubelet | The node agent. It asks the runtime for pods and containers through CRI | It talks gRPC to the CRI socket |
| containerd | The long-running runtime daemon. It pulls images, unpacks layers into snapshots and manages containers | Its socket is usually `/run/containerd/containerd.sock` |
| containerd-shim | One small process per container. It holds stdio and the exit status | Lets containerd restart without stopping the containers |
| runc | The OCI runtime. It creates namespaces, cgroups and mounts, starts the process, and then exits | The reference implementation of the OCI runtime spec |
| Docker (dockerd) | Docker's daemon. It hands the same work to containerd | The same chain runs underneath Docker |

OCI stands for Open Container Initiative. Its runtime specification says what a bundle looks like. A bundle is a `config.json` file, which lists every namespace, mount, capability, cgroup path and hook, and a `rootfs` directory. `runc spec` generates a template. Reading a real container's `config.json` is the best way to learn what your platform configures. When a container fails at start, look at the step that failed, not only at the final error.

### 11. Debugging a container from the host

![Debug from the host](/img/tr/linux-07/10-debug-from-host.jpg)

*Figure 1.19.10. A six-step ladder from container to PID, namespaces, limits, network and DNS.*

In simple words, when a container is sick, you can often fix it faster from the host than from inside. The host sees the real PID, the real cgroup and the real network. The container image may have none of the tools you need.

Work through these steps in order. Each step gives you one more fact.

```bash
crictl ps                                         # running containers on this node
crictl ps -a                                      # including exited ones (for crash loops)
crictl inspect <CONTAINER_ID> | grep -m1 '"pid"'  # host PID of the container's main process
docker inspect -f '{{.State.Pid}}' <name>         # the same on a Docker node
ctr -n k8s.io tasks ls                            # containerd's own view: task, PID and status
P=<PID>
ls -l /proc/$P/ns ; lsns -p $P                    # its namespaces
cat /proc/$P/cgroup                               # its cgroup path, for example 0::/kubepods.slice/...
cat /sys/fs/cgroup<that-path>/memory.max         # the memory limit (path starts with /)
cat /sys/fs/cgroup<that-path>/memory.events       # OOM counters for this container's cgroup
sudo nsenter -t $P -n ss -tlnp                    # listening sockets inside the pod's network
sudo nsenter -t $P -n ip route                    # routes inside the pod's network
sudo nsenter -t $P -m -u -i -n -p cat /etc/resolv.conf   # DNS settings the pod sees
ctr -n k8s.io containers info <CONTAINER_ID>      # the OCI spec containerd is running
```

The first two commands find the container. The third and fourth get its host PID. The namespace line shows which walls it has. The cgroup lines show the path and the limits, and the `memory.events` counters show whether the kernel has killed something. The `nsenter` lines use host tools inside the pod's network and mount views. The last line shows the full runtime spec.

On a Docker node, `docker inspect` shows the same settings in a different form, such as `HostConfig.Memory`. Use `docker inspect` for Docker and `crictl inspect` for containerd. Both show the cgroup path and the mounts.

### 12. Container failure modes an SRE meets

In simple words, most container incidents come down to a small list of causes. This section walks through the ones you meet most, with the commands to confirm each one.

#### 12.1 OOMKilled and exit codes 137, 139 and 143

![Exit codes](/img/tr/linux-07/09-exit-codes.jpg)

*Figure 1.19.9. Common container exit codes and a decision flow for a restarted pod.*

When a process dies from a signal, its exit code is 128 plus the signal number. That is why the codes below look odd.

| Exit code | Signal | Usual meaning in a container |
|---|---|---|
| 137 | SIGKILL (9) | An OOM kill, or a SIGKILL sent by the kubelet or runtime after the grace period ended |
| 139 | SIGSEGV (11) | A segmentation fault. The program or a native library accessed memory it should not touch |
| 143 | SIGTERM (15) | The process was asked to stop and exited on SIGTERM. This is normal during a rolling update |
| 134 | SIGABRT (6) | The program aborted, often after a failed assertion |
| 126 or 127 | None | The command could not run (126) or was not found (127). See section 12.5 |

Exit code 137 has two common causes, and they need different fixes. The first is an out-of-memory kill. The container's cgroup, or the whole node, ran out of memory, and the kernel killed a process. Kubernetes then reports the reason `OOMKilled`. The second is a forced stop. The process ignored SIGTERM, the grace period ran out, and the kubelet sent SIGKILL. The reason in that case is usually `Error`, not `OOMKilled`. Check the reason before you change the memory limit.

```bash
kubectl describe pod <pod> | grep -A4 "Last State"   # Reason and Exit Code of the last run
kubectl get pod <pod> -o jsonpath='{.status.containerStatuses[0].lastState.terminated.reason}'
sudo dmesg -T | grep -i "oom-kill\|killed process" | tail
```

The first command shows the last run's reason and exit code. The second prints just the reason. The third reads the kernel log for OOM events. The kernel line tells you where the limit came from. `CONSTRAINT_MEMCG` means the cgroup's own limit killed the process. `CONSTRAINT_NONE` means the whole node ran out of memory. The `memory.events` counter `oom_kill` on the container's cgroup confirms the first case.

Page cache counts toward `memory.current`, but the kernel reclaims clean cache before it kills anything. A high `memory.current` on its own is therefore not proof of a leak. Look at the anonymous memory in `memory.stat` and at the OOM counters.

Exit code 139 is different. It is a crash in the program or in a native library. On GPU pods it often comes from a CUDA library or a driver mismatch. Check `dmesg` for lines containing `segfault at`, and look at the library named in that line.

#### 12.2 PID 1, signals and zombies

Section 3 explains the rules. In an incident, the symptom is an exit code of 137 after a 30-second wait, instead of 143 right after the stop request. That pattern means PID 1 ignored SIGTERM. Look at what PID 1 is.

```bash
kubectl exec <pod> -- ps -o pid,stat,comm     # on busybox images, ps may need other flags
```

If PID 1 is `sh`, `bash` or a wrapper script, the program underneath never got the signal. The fix is to use `exec` in the entrypoint, use the exec form in the Dockerfile, or add `tini`. Zombies appear as `Z` in the `stat` column. A growing number of them points to a PID 1 that does not reap.

#### 12.3 DNS inside containers

![DNS inside a pod](/img/tr/linux-07/11-pod-dns.jpg)

*Figure 1.19.11. The pod resolver, how names are looked up and where it breaks.*

In simple words, a pod's DNS settings come from a file called `/etc/resolv.conf`. The kubelet writes that file for each pod, and it tells the pod where to send name lookups. A pod that cannot resolve names often has a broken file, a broken DNS service or a setting that makes each lookup slow.

A typical pod file looks like this. Your cluster's values will differ.

```text
nameserver 10.96.0.10
search default.svc.cluster.local svc.cluster.local cluster.local
options ndots:5
```

The `nameserver` is the cluster DNS service IP. The `search` line lists the suffixes the resolver appends. The `ndots:5` option means that any name with fewer than five dots is tried with every search suffix first. So one lookup for `api.example.com` can become four or five lookups before the real one. Each lookup can time out, and that makes an external call look slow or broken.

```bash
kubectl exec <pod> -- cat /etc/resolv.conf
kubectl exec <pod> -- getent hosts kubernetes.default.svc.cluster.local
kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide
```

The first command checks the file. The second tests a name that must resolve inside the cluster. The third checks that the DNS pods are running. A timeout on the second command with healthy DNS pods points to a network path or a policy problem. Failures on every name point to the DNS pods.

Two more facts help here. Pods with `hostNetwork: true` use the node's resolver by default, so set `dnsPolicy: ClusterFirstWithHostNet` if they must reach cluster names. A user-defined Docker network runs its own DNS at `127.0.0.11`, while the default bridge copies the host's file.

Fixes include a trailing dot on external names, such as `api.example.com.`, which skips the search list. Another fix is a `dnsConfig` with a lower `ndots` option in the pod spec. The third is to fix CoreDNS itself.

#### 12.4 Disk growth under /var/lib/containerd

In simple words, containerd keeps every image it has pulled and every writable layer it has created. When the node's disk fills, the kubelet reports `DiskPressure` and starts evicting pods. The cause is nearly always one of three things: unused images, writes into the container's root filesystem, or logs.

```bash
df -h /var/lib/containerd
sudo du -sh /var/lib/containerd/* 2>/dev/null | sort -h
crictl imagefsinfo                 # bytes used by image storage, as containerd reports it
crictl images | wc -l              # how many images the node holds
sudo du -sh /var/log/pods 2>/dev/null
```

The first command checks the filesystem. The second shows which part of the containerd directory is big. The snapshotter directory holds writable and read-only layers. The content directory holds image blobs. The third command shows containerd's own accounting. The last two check the image count and the log size.

A large snapshotter directory usually means that a container writes a lot into its own root filesystem. A training job that writes checkpoints to `/` instead of a volume does this. A large content directory means many images, often old tags that no pod uses.

Fixes come in this order. First, move writes to a volume, such as an `emptyDir`, hostPath or PVC. Second, remove images that no container uses. Check first with `crictl images`, and then run `sudo crictl rmi --prune`, which removes images that no container uses. Third, tune the kubelet's image garbage collection. The defaults start cleaning at 85 percent disk use and stop at 80 percent. Fourth, check log rotation. The kubelet's default `containerLogMaxSize` is 10Mi per file.

#### 12.5 Crash loops

In simple words, a crash loop means a container starts, fails, and starts again. The kubelet restarts it with a growing delay, and the pod shows `CrashLoopBackOff`. The delay starts at about 10 seconds, doubles each time, and stops at about 5 minutes.

A container that exits with code 0 also loops when the pod's `restartPolicy` is `Always`, which is the default for most workloads. The restart is not a failure. The workload is simply not meant to end.

```bash
kubectl get pod <pod>                         # RESTARTS and STATUS columns
kubectl logs <pod> --previous                 # output of the last run that crashed
kubectl describe pod <pod> | grep -A6 "Last State"
sudo crictl ps -a | grep <name>               # on the node: every exited attempt
```

The first command shows the restart count. The second shows the log of the previous run, which is where the error message usually sits. The third shows the exit code and reason of the last run. The fourth lists every attempt on the node.

Read the exit code first. Code 126 means the command was found but could not run, often because the file is not executable or the architecture is wrong. Code 127 means the command was not found, often because the path in the entrypoint is wrong. Code 1 is an error inside the program, and the log says what. Code 0 with `restartPolicy: Always` means the program finished, and you need a job or a different program.

#### 12.6 cgroup memory limit versus node memory

In simple words, a pod's memory limit is a wall around the pod, not a share of the node. The node has its own memory, which the kubelet must protect for system processes. A node can therefore run out of memory even when every pod stays under its limit, if the limits add up to more than the node has.

Three numbers matter. The first is the pod's `memory.max` in its cgroup. The second is the node's allocatable memory, which is the total minus what the kubelet reserves. The third is the eviction threshold. The kubelet's default hard threshold is `memory.available<100Mi`. When the node drops below it, the kubelet evicts pods, starting with the lowest priority. Pods with no limit can use as much of the node as they can reach, until the node's own OOM killer steps in.

```bash
kubectl describe node <node> | grep -A6 "Allocatable"     # what the node can give to pods
kubectl top pod <pod> --containers                          # current usage (needs metrics-server)
cat /sys/fs/cgroup/<pod-cgroup-path>/memory.current         # on the node: real usage of this pod
grep -E 'MemTotal|MemAvailable' /proc/meminfo               # on the node: whole-machine memory
```

Read the output this way. If the sum of pod limits is far above the allocatable memory, the node can run out even when no single pod breaks its limit. If `MemAvailable` falls toward zero while every pod is under its limit, the pressure is on the node. If one pod's `memory.current` sits at its `memory.max` and its `oom_kill` counter climbs, the limit is the problem.

Remember that, inside a container, `free` reports the host's memory, so a container never shows its own limit there. Read the cgroup files instead.

#### 12.7 GPU containers

In simple words, a GPU container needs three things. It needs the device files, such as `/dev/nvidia0`. It needs the host's driver libraries, such as `libcuda.so.1`. And its cgroup must allow access to the devices. The NVIDIA container toolkit, through the Container Device Interface (CDI) or the runtime hook, provides all three. The Kubernetes device plugin tells the scheduler how many GPUs each node has.

The failure looks the same in every case. The pod starts, and `nvidia-smi` fails or finds nothing. Work outward from the node. Check the host driver first, then the device files, then the runtime, then the pod.

```bash
nvidia-smi                                                  # on the node: is the host driver healthy?
ls -l /dev/nvidia*                                          # on the node: device nodes exist?
kubectl describe node <node> | grep -i "nvidia.com/gpu"     # what the device plugin advertises
grep -n -i nvidia /etc/containerd/config.toml               # the NVIDIA runtime wired into containerd
kubectl exec <pod> -- nvidia-smi -L                         # inside the pod: which GPUs it sees
kubectl exec <pod> -- ls -l /dev/nvidia*                    # inside the pod: device nodes present?
```

Read the results in order. If `nvidia-smi` fails on the node, fix the host driver before anything else. If the node is healthy but `/dev/nvidia*` is missing in the pod, the runtime or the device request is the problem. Check that the pod asks for `nvidia.com/gpu` in its resource limits, and that the device plugin pod is running. If the device nodes exist but the library fails, the image probably ships its own `libcuda.so.1`, which does not match the host driver.

These messages are common, and each one points at a layer.

- `could not select device driver "" with capabilities: [[gpu]]` means the NVIDIA runtime is not registered with the container engine.
- `NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver` means the driver is missing, or the device nodes did not reach the container.
- `driver/library version mismatch` means the image carries its own CUDA libraries.
- `Failed to initialize NVML: Unknown Error` often means the device files are missing in the container.

The fixes follow the layer. Register the runtime with `sudo nvidia-ctk runtime configure --runtime=containerd`, and then restart containerd with `sudo systemctl restart containerd`. On newer setups, generate a CDI spec with `sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`. Keep the device plugin healthy. Never bake the driver libraries into the image. The runtime should inject them from the host.

### Common mistakes

- Believing a container has its own kernel, or that it is a security boundary equal to a VM.
- Trusting `top`, `free`, `/proc/cpuinfo` or `nproc` inside a container. They show the host.
- Running a shell script as PID 1 without `exec` or an init, which loses signals and zombie reaping.
- Writing datasets, checkpoints or caches into the image layer. Deleting a file in a later layer does not remove a secret or shrink the image.
- Running `--privileged`, `hostPID`, `hostNetwork` or `hostIPC` casually to make something work.
- Expecting two cooperating MPI or NCCL workers in different pods to share memory.
- Remapping user namespaces without considering ownership on shared storage.
- Baking driver libraries into images, when the runtime should inject them from the host.
- Treating every exit code 137 as an OOM kill. Check the reason field first.
- Raising a memory limit before you have checked whether the node is short of memory, or whether the pod is leaking.

### How it fails

In simple words, these are the container failures seen most often, with the first check for each. The table comes first, and the numbered list after it covers the SRE cases in more detail.

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Pod ignores `SIGTERM`, killed after 30 s, no checkpoint | Shell wrapper or non-handling program is PID 1 | `exec` in the entrypoint, `tini` or `--init`, handle `SIGTERM` in the program; raise `terminationGracePeriodSeconds` for large checkpoints |
| Zombie processes pile up, `fork: retry` | PID 1 does not reap; `pids.max` reached | Use an init; check `ps -eo stat` for `Z` entries and the cgroup `pids.current` |
| `free` or `nproc` show host values, app oversizes thread pools | `/proc` is not namespaced | Read cgroup limits; set thread counts explicitly; `lxcfs` |
| PyTorch "bus error" or DataLoader hangs in container | `/dev/shm` too small (64 MiB default in Docker) | `--shm-size`, `--ipc=host`, memory-backed `emptyDir` |
| Cannot see new host mounts inside container | Mount propagation is `private` | Use `HostToContainer` (`rslave`) |
| Node disk full under `/var/lib/containerd` | Large writes to the writable layer, stopped containers, unused images, logs | `crictl images`, `du`, move data to volumes, image GC thresholds, log rotation |
| Same image works as root, fails as non-root | UID mapping, file ownership of volumes | `id` inside and `ls -ln` on the volume, `fsGroup`, user namespace mappings, `/etc/subuid` |
| `Operation not permitted` for `mount`, `ip`, `sysctl` | Missing capability, or a seccomp or LSM block | Check `CapEff`, the seccomp line and the LSM label; do not "fix" it with `--privileged` without review |
| `nvidia-smi` fails inside container: "driver/library version mismatch" | Container has its own libcuda not matching the host driver, or the toolkit hook is missing | Let the toolkit inject host driver libs; do not bake driver libs into images |
| GPU visible on host, not in container | Device nodes missing, devices cgroup denies access, or runtime not configured | `ls -l /dev/nvidia*` in the container, runtime class, CDI spec, cgroup driver match |
| Pod-to-pod traffic works across nodes but not on the same node (or vice versa) | CNI, bridge netfilter, MTU, hairpin | `nsenter -t PID -n ip route`, `ss`, `tcpdump`; check `br_netfilter` sysctls |
| `Cannot create user namespace` | Disabled by policy or sysctl, `user.max_user_namespaces=0` | Distribution policy; AppArmor restriction on Ubuntu |
| Mount leaks onto the host | Shared propagation on root | `--make-rprivate`; verify with `findmnt -o PROPAGATION` |

When you cannot tell where to start, work through five questions from the top down. Stop at the first question that explains the symptom.

1. Can the process start at all? Check the image pull, the rootfs, the entrypoint exit code, `crictl ps -a`, `kubectl describe pod` and the events.
2. Are any limits hit? Check the cgroup `memory.events`, the `cpu.stat` throttling and the `pids` counters.
3. What does the container see? Check its mounts, network, user and devices.
4. What does the host see for the same PID? Use `nsenter`, and host-side `strace` and `perf`.
5. What does the container share with its neighbours? Check the kernel, devices, NIC and disks.

The numbered list below adds the SRE cases that the table does not cover in full.

1. **OOMKilled with exit code 137.** The cgroup limit or the node ran out of memory. Read the reason field and the kernel constraint. Raise the limit only after you confirm the real usage.
2. **Exit code 137 with reason `Error`.** The grace period ended and the kubelet sent SIGKILL. The process ignored SIGTERM. Look at PID 1.
3. **`CrashLoopBackOff` with rising restart counts.** The program exits, and the kubelet waits longer each time. Read `kubectl logs --previous`, and check exit codes 126 and 127.
4. **Names fail inside the pod, but the node resolves them.** Check `/etc/resolv.conf`, the `ndots` setting, the DNS pods and the `dnsPolicy`.
5. **`/var/lib/containerd` fills the disk.** Writes land in the writable layer, or old images pile up. Move writes to volumes and tune image garbage collection.
6. **Permission denied on a mounted volume only inside the container.** The numeric UID or GID on the volume does not match the process. Compare `id` with `ls -ln`.
7. **A GPU pod sees no GPU.** The host driver, the device nodes, the runtime registration or the device plugin is broken. Work outward from the node.
8. **`free` inside the pod shows plenty of memory, but the pod is killed early.** The cgroup limit is the real wall. Read `memory.max` and `memory.events`.

### Checkpoint questions (24)

<details>
<summary>1. Is there a "container" object in the Linux kernel, and how do namespaces and cgroups divide the work?</summary>

No. The closest structure is `struct nsproxy`, which points to a task's namespaces. A container is an ordinary process tree. Namespaces limit what it can see, cgroups limit what it can use, a root filesystem (`OverlayFS` plus `pivot_root`) gives it its own `/`, and capabilities, seccomp and LSMs limit what it can do. All of it runs on the one host kernel.
</details>

<details>
<summary>6. Why does a training container started with `ENTRYPOINT ["/bin/sh", "-c", "python train.py"]` ignore `SIGTERM` on `kubectl delete pod`, and how do you fix it?</summary>

`/bin/sh` becomes PID 1 and does not forward `SIGTERM` to its child, and it does not exit on the signal either. After `terminationGracePeriodSeconds` (default `30 s`) the kubelet sends `SIGKILL`, and the job dies without a checkpoint. Use the exec form `ENTRYPOINT ["python", "train.py"]`, or end a wrapper script with `exec python train.py`, or run `tini` or `--init` as PID 1.
</details>

<details>
<summary>12. How does a `veth` pair and host bridge wire up a container's network namespace, and how do you run host `tcpdump` or `ss` inside a minimal container that lacks networking tools?</summary>

A `veth` pair is a virtual patch cable. One end (`eth0`) moves into the container's network namespace with `ip link set ... netns`. The host end attaches to a bridge (`docker0`, `cni0`), with NAT rules from `iptables` or `nftables`. For a minimal container, find its host PID with `crictl inspect` or `docker inspect -f '{{.State.Pid}}'`, then run `sudo nsenter -t <PID> -n tcpdump -ni eth0` or `ss -tlnp`.
</details>

<details>
<summary>13. Which namespaces do containers inside the same Kubernetes Pod share, and what do `hostNetwork: true`, `hostPID: true`, and `hostIPC: true` do?</summary>

By default they share the `pause` (sandbox) container's `net`, `ipc` and `uts` namespaces. The `pid` namespace is shared only with `shareProcessNamespace: true`. Each container keeps its own `mnt` namespace for its image rootfs. The three `host*` settings place the pod in the host's matching namespace.
</details>

<details>
<summary>18. Why do `top`, `free`, `vmstat`, `iostat`, and `nproc` lie when run inside a container, and what should you read instead?</summary>

`/proc/meminfo`, `/proc/cpuinfo`, `/proc/stat` and `/proc/diskstats` are not namespaced. So these tools show the whole host: its CPUs, RAM, load and disk I/O. Read the container's cgroup files instead (`/sys/fs/cgroup/cpu.max`, `cpu.stat`, `memory.current`, `memory.max`, `memory.events`, `io.stat` and the `*.pressure` files), or mount `lxcfs`.
</details>

<details>
<summary>21. What does exit code 137 mean, and how do you tell an OOM kill from a kubelet SIGKILL?</summary>

Exit code 137 is 128 plus 9, so the process died from SIGKILL. Read the pod's last-state reason first. `OOMKilled` means the kernel's OOM killer acted. A reason of `Error` with code 137 usually means the kubelet or runtime sent SIGKILL after the grace period, which points to a process that ignored SIGTERM. Confirm an OOM kill with the kernel log (`CONSTRAINT_MEMCG` for the cgroup limit, `CONSTRAINT_NONE` for the whole node) and with the cgroup's `oom_kill` counter in `memory.events`.
</details>

<details>
<summary>22. A pod cannot resolve external names, but the node can. What do `/etc/resolv.conf`, `ndots` and the CoreDNS pods tell you, in that order?</summary>

First, `/etc/resolv.conf` shows which nameserver the pod uses and which search suffixes it tries. The kubelet writes it, so a wrong value there comes from the pod's `dnsPolicy` or `dnsConfig`. Second, `ndots:5` means names with fewer than five dots go through every search suffix first, so one lookup becomes several and can time out. Third, if the nameserver is the cluster DNS IP, check the CoreDNS pods in `kube-system`. If they are not ready, every pod in the cluster fails the same way.
</details>

<details>
<summary>24. A pod has no memory limit. What stops it from using all of its node's memory, and what should you check when the node shows `MemoryPressure`?</summary>

Nothing in the pod's own cgroup stops it, because there is no `memory.max` to reach. The kubelet protects the node with eviction thresholds (the default hard threshold is `memory.available<100Mi`), and it evicts pods starting with the lowest priority. If it cannot keep up, the node's OOM killer acts. On a `MemoryPressure` node, check `kubectl describe node` for the allocatable total and the conditions, then read `MemAvailable` in `/proc/meminfo`. Sum the limits of the pods on the node, and find the pods with no limit and high usage.
</details>

## 1.20 Console practice: containers

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, a short list of checks in order, and a fix. Work through the checks before you touch anything. Use the method: say the symptom, look wide, pick the layer, get evidence, fix the smallest thing, then check that the symptom is gone.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: a pod is OOMKilled again and again

Situation: a pod shows `OOMKilled` and exit code 137 in every restart. The restart count is 14, and it climbs at each crash.

What you check first:

1. `kubectl describe pod <pod> | grep -A4 "Last State"` to confirm the reason and the exit code, and the `Limits` section for the memory limit.
2. On the node, find the pod's cgroup with `cat /proc/<PID>/cgroup`, then read `memory.max`, `memory.current` and `memory.events` under that path.
3. `sudo dmesg -T | grep -i "oom-kill" | tail` to read the constraint of the last kill.

What the output tells you: the reason `OOMKilled` with an `oom_kill` count that rises in `memory.events` means the pod's own cgroup limit killed it. A kernel line with `CONSTRAINT_MEMCG` says the same thing. If the kernel line says `CONSTRAINT_NONE`, the whole node ran out of memory, and the pod was the victim of node pressure. In that case, check `MemAvailable` in `/proc/meminfo` and the sum of limits on the node.

The fix: when the limit is the cause, confirm the real usage over a few hours, and then raise the limit to a value that covers the peak, or fix the leak. When the node is the cause, reduce the pod density on that node, set realistic requests, or move the pod. Do not raise the limit first, because a higher limit on a full node only moves the kill to a different pod.

#### Case 2: names do not resolve inside the pod

Situation: an application logs `Temporary failure in name resolution` for an external API. The same name resolves on the node, and other pods on the same node can reach it.

What you check first:

1. `kubectl exec <pod> -- cat /etc/resolv.conf` to see the nameserver, the search list and `ndots`.
2. `kubectl exec <pod> -- getent hosts kubernetes.default.svc.cluster.local` to test a cluster name.
3. `kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide` to see whether the DNS pods are ready and where they run.
4. `kubectl get pod <pod> -o jsonpath='{.spec.dnsPolicy}'` to check the DNS policy of the pod.

What the output tells you: if the cluster name fails and the DNS pods are not ready, CoreDNS is the failure, and every pod in the cluster will show the same symptom. If the cluster name works but the external name fails only from this pod, the search list and `ndots:5` are the likely cause, because each external lookup runs through several suffixes first. If `dnsPolicy` is `Default`, the pod uses the node's resolver, so compare the node's own `/etc/resolv.conf` with the pod's.

The fix: restore the CoreDNS pods and their service when they are the cause. For an external name, use a trailing dot in the application's configuration, or set `dnsConfig` with a lower `ndots` in the pod spec. For a pod that uses host networking, set `dnsPolicy: ClusterFirstWithHostNet` so that it can reach cluster names.

#### Case 3: the node reports DiskPressure, and /var/lib/containerd is full

Situation: a GPU node shows the `DiskPressure` condition, and the kubelet has started evicting pods. The root filesystem is at 97 percent.

What you check first:

1. `df -h /var/lib/containerd` to confirm that the containerd directory is on the full filesystem.
2. `sudo du -sh /var/lib/containerd/* 2>/dev/null | sort -h` to see which part of the directory is large.
3. `crictl imagefsinfo` and `crictl images | wc -l` to see how much image storage is in use, and how many images the node holds.
4. `sudo du -sh /var/log/pods 2>/dev/null` to check the container logs, which live outside containerd.

What the output tells you: a large snapshotter directory means that containers write heavy data into their own root filesystem, instead of into a volume. A large content directory, with a high image count, means that old images are piling up. Large logs under `/var/log/pods` mean that log rotation is not keeping up with a chatty container.

The fix: move the heavy writes to a volume, such as an `emptyDir`, hostPath or PVC, and restart the workload. Remove images that no container uses, by checking with `crictl images` first and then running `sudo crictl rmi --prune`. Tune the kubelet's image garbage collection, whose defaults start cleaning at 85 percent disk use and stop at 80 percent. Check the log rotation settings as well. Do not delete files under `/var/lib/containerd` by hand, because containerd tracks them, and manual deletion breaks its state.

#### Case 4: a GPU pod cannot see the GPU

Situation: a training pod requests one GPU and starts. Inside it, `nvidia-smi` prints `NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver`. The same image works on another node.

What you check first:

1. On the node, run `nvidia-smi` to see whether the host driver is healthy.
2. On the node, run `ls -l /dev/nvidia*` to see whether the device nodes exist.
3. `kubectl describe node <node> | grep -i "nvidia.com/gpu"` to see what the device plugin advertises, and `kubectl exec <pod> -- ls -l /dev/nvidia*` to see what the pod gets.
4. `grep -n -i nvidia /etc/containerd/config.toml` on the node to see whether the NVIDIA runtime is wired into containerd.

What the output tells you: if `nvidia-smi` fails on the node, the host driver is the problem, and nothing inside the pod can fix it. If the node is healthy but the pod has no `/dev/nvidia*` files, the runtime or the device request is wrong. Check the pod's resource limits for `nvidia.com/gpu`, and check that the device plugin pod is running. If the device nodes exist but the library fails with a version mismatch, the image is probably carrying its own copy of `libcuda.so.1`.

The fix: on the node, register the runtime with `sudo nvidia-ctk runtime configure --runtime=containerd` and restart containerd with `sudo systemctl restart containerd`. On newer setups, generate the CDI spec with `sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`. Make sure the pod asks for `nvidia.com/gpu` in its limits, and that the device plugin is healthy. Remove the driver libraries from the image, so that the runtime injects the host's copies.
