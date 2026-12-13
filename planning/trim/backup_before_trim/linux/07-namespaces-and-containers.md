---
id: "tr-linux-07"
title: "Namespaces and containers"
sidebar_label: "7. Namespaces and containers"
sidebar_position: 7
description: "Namespaces, cgroups, capabilities, seccomp and OverlayFS: how a container is built, how the runtimes fit together, the container failures an SRE meets, and a hands-on lab that builds a container by hand."
---

# Namespaces and containers

It is three in the morning. A pod keeps restarting with exit code 137, and nobody can say why. Or a training job ignores the stop signal, so the cluster kills it and the last checkpoint is gone. Both problems come from the same place. A container is not a special object in Linux. It is an ordinary process with walls and limits built around it.

This chapter shows how those walls are built. The first part explains the kernel features: namespaces, cgroups, capabilities, seccomp and the layered root filesystem. It then shows how the container runtimes fit together, and which failures an SRE meets most often. The second part is a lab. You build a small container by hand, so that the parts stop being magic.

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

#### The tools at a glance

Five tools handle nearly every namespace task.

| Tool | What it does | When you use it |
|---|---|---|
| `unshare` | Starts a program in new namespaces | Building a container by hand, as in the lab in part 1.20 |
| `nsenter` | Starts a program inside the namespaces of an existing PID | Debugging a running container from the host |
| `lsns` | Lists namespaces on the machine, with their processes | Finding which PID owns a namespace |
| `ip netns` | Creates named network namespaces under `/run/netns` | Quick network tests with no container |
| `/proc/PID/ns` | One link per namespace type, for each process | Comparing two processes to see whether they share a namespace |

A practical Kubernetes debugging recipe follows from these tools. Find the container's host PID, then run `nsenter -t PID -n` to use host tools such as `tcpdump`, `ss` and `ethtool` inside the pod's network namespace. That works even when the container image has none of those tools. Learn to read `/proc/PID/ns` links before you need them in an incident.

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

#### OverlayFS: images as layers

A container image is an ordered stack of **read-only layers**. Each layer is a tar file of filesystem changes, named by a hash. The runtime mounts them with **OverlayFS**, a union filesystem built into the kernel. A union filesystem shows several directories as one tree.

- `lowerdir=` is one or more read-only directories, the image layers. They are colon-separated, with the leftmost as the topmost layer.
- `upperdir=` is the read-write layer. It starts empty, and every change lands there.
- `workdir=` is an empty scratch directory on the same filesystem as `upperdir`. OverlayFS uses it for atomic operations.
- The **merged** view is what the container sees as `/`.

```bash
mkdir -p lower1 lower2 upper work merged
echo "from layer 1" > lower1/a.txt ; echo "from layer 2" > lower2/a.txt ; echo only-in-2 > lower2/b.txt
sudo mount -t overlay overlay -o lowerdir=lower2:lower1,upperdir=upper,workdir=work merged
cat merged/a.txt                  # "from layer 2": upper layers hide lower ones
echo changed > merged/a.txt       # copy-up: file copied to upper, then modified
ls upper                          # a.txt now exists in upper; lower1/lower2 unchanged
rm merged/b.txt ; ls -l upper/b.txt   # a whiteout: a character device 0/0 hides the lower file
```

The first line makes four directories. The second line writes files into two layers, so that you can see how they stack. The mount line combines them into `merged`. The `cat` shows that the upper layer hides the lower one. The `echo` triggers copy-up, which is explained below. The `ls upper` line shows where the write went. The last line deletes a file from a lower layer, which creates a whiteout marker.

Four behaviours matter in practice.

1. **Copy-up.** The first write to a file in a lower layer copies the *entire file* into the upper layer. A metadata-only change copies just the metadata when the `metacopy` option is on. A job that appends to a multi-gigabyte file baked into an image triggers a huge copy. That doubles disk use and can fill the node's image storage, `/var/lib/containerd` or `/var/lib/docker`. The result is evictions and `NodeNotReady`. Mutable and large data belongs in volumes, such as bind mounts, `emptyDir`, hostPath or PVCs (PersistentVolumeClaims). Volumes bypass overlay.
2. **Whiteouts.** Deleting a lower file creates a 0/0 character device, or an opaque-directory extended attribute, in the upper layer. The marker hides the file, but the lower data stay on disk. So deleting a file in a later Dockerfile layer does not shrink the image. A secret baked into a layer and "deleted" later can still be extracted.
3. **Performance.** Metadata-heavy operations, such as `stat` and `readdir`, cost more through overlay. Random I/O on the image layer is slower than on a raw filesystem. Put package caches in volumes, and mount model weights and datasets instead of copying them into images. The filesystem under overlay matters too. OverlayFS needs `d_type` support, and XFS needs `ftype=1`.
4. **Sharing.** Containers from the same image share their lower-layer files and their page cache. That saves memory compared with VMs. Rootless mode uses `fuse-overlayfs` on older kernels, which is slower. Kernel 5.11 and later allow unprivileged overlay mounts inside user namespaces.

Image builds add a layer for each `RUN` or `COPY` step. That leads to four habits. Combine Dockerfile steps where it makes sense. Use multi-stage builds to keep build tools out of the final image. Pin base image tags or digests, because `latest` is not reproducible. Use the exec form `["python","train.py"]` for `ENTRYPOINT` and `CMD`, because they define PID 1. Docker also keeps stopped containers and old images by default. Check with `docker ps -a`, `docker images` and `docker system df`, and clean up with care. Before you size a node's disk, check whether writes land in a volume or in the image layer.

#### Image layers and the overlay words

Runtime documents use one set of words, and OverlayFS uses another. This table links them.

| Image or runtime term | OverlayFS term | What it means |
|---|---|---|
| Read-only image layer | `lowerdir` | One read-only directory per layer, stacked in order |
| Writable container layer | `upperdir` | Where all the container's writes and deletes land |
| Scratch area | `workdir` | An empty helper directory on the same filesystem as `upperdir` |
| The container's `/` | The merged mount | What the process sees |

#### Reading an overlay mount on the host

Inside a container, `mount` shows the root as an overlay.

```
overlay on / type overlay (rw,relatime,lowerdir=/var/lib/docker/overlay2/l/C3D66CQYRP4SCXWFFY6HHF6X5Z:/var/lib/docker/overlay2/l/K4BLIOMNRROX3SS5GFPB7SFISL,upperdir=/var/lib/docker/overlay2/d064be66.../diff,workdir=/var/lib/docker/overlay2/d064be66.../work)
```

`lowerdir` holds several colon-separated paths, one per build layer, with the base distribution last. `upperdir` sits on top and receives every change the container makes. `workdir` is scratch space the driver uses before it writes to the upper directory. It must be empty when the mount happens. Rootless Podman uses the FUSE version of overlay, so `mount` shows less detail. In that case, inspect the `fuse-overlayfs` processes on the host instead.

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

#### UID mismatch on volumes

In simple words, file permissions use numbers, not names. A process with UID 1000 cannot write to a directory owned by UID 0 unless the directory's mode allows it. The image may say the user is called `app`, but the kernel compares only numbers.

This is one of the most common reasons that a container works as root but fails as a non-root user. Check the numbers on both sides.

```bash
kubectl exec <pod> -- id                       # the UID and GID the process runs as
kubectl exec <pod> -- ls -ln /data             # numeric owners of the mounted volume (-n shows numbers)
stat -c '%u:%g %n' /host/path/to/volume        # on the node: numeric owner of the host directory
```

Fix it in the pod spec, not by making the directory world-writable. Set `securityContext.runAsUser` and `runAsGroup` to match the owner. Set `fsGroup` so that the kubelet gives the volume's files that group. Behaviour of `fsGroup` depends on the volume driver, so check it on your storage. An init container can run `chown` once, as a last resort.

### 7. UTS, IPC, cgroup and time namespaces

In simple words, these four namespaces hide smaller parts of the system. The hostname, the shared memory, the cgroup path and the clocks each get a private view. Two of them can cause real outages, so they get the most attention here.

A PyTorch job crashes with a bus error, and its logs say nothing about memory. A common cause is the IPC namespace and the size of `/dev/shm`.

- **UTS.** The container has its own hostname. Kubernetes sets it to the pod name. BPF tools can use the UTS nodename as a convenient container identifier.
- **IPC.** System V shared memory, semaphores and message queues are namespaced, and so are POSIX message queues. All containers in a pod share the IPC namespace by default. `hostIPC: true` joins the host's. NCCL, MPI and PyTorch `DataLoader` workers use shared memory heavily, through `/dev/shm`. That is a tmpfs (memory-backed filesystem), and Docker defaults it to 64 MiB. That default is a classic cause of "bus error" crashes. Raise it with `--shm-size`, `--ipc=host`, or an `emptyDir` with `medium: Memory`. MPI ranks in separate pods on the same node fall back to network paths, because they do not share IPC.
- **Cgroup namespace.** `/proc/self/cgroup` and `/sys/fs/cgroup` show the container's cgroup as the root, `0::/`, which hides the host layout. It changes the *view*, not the limits. Section 8 explains the limits.
- **Time namespace.** Per-container offsets for the monotonic and boot clocks. Wall-clock time is not changed. CRIU checkpoint and restore use it.

Check the size of shared memory before you change the code.

```bash
kubectl exec <pod> -- df -h /dev/shm          # the size of shared memory inside the pod
docker run --rm alpine df -h /dev/shm         # Docker's default is 64M
```

### 8. cgroups, capabilities, seccomp and LSMs: the rest of the container

In simple words, namespaces decide what a process can see. This section covers the other three walls. cgroups limit how much the process may use. Capabilities, seccomp and LSMs limit what it may do.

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

#### Capabilities

![Capabilities, seccomp and LSMs](/img/tr/linux-07/08-caps-seccomp-lsm.jpg)

*Figure 1.19.8. The three walls that limit what a container process may do, and how to read each.*

In simple words, root in Linux is not one all-powerful switch. It is a set of separate powers, called capabilities. A process can keep some and lose others. Some examples follow.

- `CAP_NET_ADMIN` changes network configuration.
- `CAP_SYS_ADMIN` is a broad set of powers. Mounting filesystems is among them, so the kernel treats it as very sensitive.
- `CAP_NET_RAW` opens raw sockets, which `ping` uses.
- `CAP_SYS_PTRACE` traces other processes, as `strace` and `gdb` do.
- `CAP_SYS_MODULE` loads kernel modules.
- `CAP_NET_BIND_SERVICE` binds ports below 1024.
- `CAP_CHOWN` changes file owners.

Docker and containerd start a container with a shorter list than root has. They drop the powerful ones by default. You can read the sets of a live process.

```bash
grep Cap /proc/<PID>/status       # CapInh, CapPrm, CapEff, CapBnd, CapAmb as hex masks
capsh --decode=<hex-from-CapEff>  # turns a hex mask into capability names (libcap tools)
```

`CapEff` is the set that is active now. `CapBnd` is the upper limit, the set the process can never gain beyond. Compare the two on a privileged pod and on a normal pod, and you will see the difference at once.

#### seccomp and no_new_privs

In simple words, seccomp is a filter on system calls. It is the kernel's way of saying "this program may ask for these requests, and no others". A container runtime installs a filter when it starts the container.

The status line in `/proc/PID/status` shows the state. `Seccomp: 0` means no filter. `Seccomp: 1` means strict mode, which is rare. `Seccomp: 2` means filter mode, which is what Docker and Kubernetes use by default. The default Docker profile is an allowlist that blocks a set of risky calls, such as some used by `bpf`, `perf_event_open` and `mount`.

`NoNewPrivs: 1` means that `execve` cannot grant more privilege. A setuid binary inside the container then cannot raise the process's privileges.

#### LSMs: AppArmor and SELinux

An LSM is a Linux Security Module. AppArmor and SELinux attach a label to each process and a policy to each file. The label decides what the process may touch, even if its capabilities would allow it. Ubuntu usually uses AppArmor. RHEL and Fedora usually use SELinux.

A container running under AppArmor shows a profile name. The usual Docker profile is `docker-default`. Read it with `cat /proc/<PID>/attr/current`.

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

#### Where the files live on disk

| Path | What it holds |
|---|---|
| `/var/lib/containerd` | Image content (blobs), the layer snapshots and runtime metadata |
| `/run/containerd` | Sockets and live runtime state. This is a tmpfs, so it clears at reboot |
| `/var/lib/docker` | On Docker nodes, the image layers (`overlay2`) and container directories |
| `/var/log/pods` and `/var/log/containers` | Container log files that the kubelet and runtime write. They are not inside `/var/lib/containerd` |

### 10. Observing containers (and the traps)

In simple words, a container shows you some things and hides others. Some tools report the whole machine, while others report only the container. Knowing which is which keeps you from blaming the wrong thing.

- **Tools inside a container often show host data.** `top`, `uptime`, load average, `mpstat`, `vmstat`, `free` and `iostat` all report the host. `/proc` and `/sys` statistics are not namespaced. `/proc/cpuinfo`, `/proc/meminfo` and `/proc/stat` describe the whole machine. Per-process tools, such as `ps` and `pidstat`, are filtered by the PID namespace. For a container's true usage and limits, read its cgroup files: `cpu.stat`, `memory.current`, `memory.events`, `io.stat` and pressure stall information (PSI). `lxcfs` can present cgroup-aware `/proc` files.
- **Limits are hit first.** Software resource-control limits are reached long before hardware limits, and tools like `top` and `iostat` are blind to them. Check the cgroup limits and the throttling before you blame the hardware.
- **From the host, everything is visible.** Container processes appear in the host's `ps` with host PIDs. Map a PID to its container through `/proc/PID/cgroup`, because the container ID appears in the path. You can also use `crictl ps`, `docker ps` or `nsenter`. The kernel has no container ID of its own. BPF tools use the cgroup ID or the UTS nodename instead.
- **Tracing from inside is mostly blocked.** `perf`, `bpftrace` and `strace` need capabilities such as `SYS_ADMIN`, `PERFMON`, `BPF` and `SYS_PTRACE`. Container seccomp profiles block `perf_event_open`, `bpf` and `ptrace` by default. Trace from the host instead, or use ephemeral debug containers (`kubectl debug`) that share the target's PID namespace.
- **Noisy neighbours.** Contention on shared kernel resources, such as the dentry cache, locks, interrupts and CPU caches, can slow a container with no limit hit. Diagnosing that needs host-side tools.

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

Remember what section 10 said about `free`. Inside a container, `free` reports the host's memory, so a container never shows its own limit there. Read the cgroup files instead.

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

### Interview angles

- "What is a container, at the kernel level?" Namespaces plus cgroups, a rootfs, and capabilities and seccomp, all on a shared kernel. There is no kernel object.
- "How does `kubectl exec` work?" A CRI call goes to the runtime, which uses `setns` to enter the container's namespaces, then execs the program.
- "Why does my container ignore SIGTERM?" PID 1 semantics.
- "Explain container networking on a node." A namespace, a veth pair, a bridge, and NAT or CNI. A pod shares one network namespace.
- "Containers versus VMs for multi-tenant GPU cloud?" Isolation, GPU passthrough, noisy neighbours, Kata or KubeVirt, and MIG.
- "What does OverlayFS do, and what is copy-up?"
- "What does `hostNetwork: true` change for NCCL over InfiniBand?"
- "What are user namespaces good for, and why are they hard on HPC storage?"
- "How do you tell an OOM kill from a kubelet kill when a pod shows exit code 137?" Read the reason field, then the kernel log constraint, then the cgroup `oom_kill` counter.
- "A pod's DNS fails, but the node resolves names. Where do you look?" The pod's `resolv.conf`, the `ndots` setting, the DNS pods, and the `dnsPolicy`.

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
<summary>2. Name the eight Linux namespace types, their `CLONE_NEW*` flags, and what each isolates.</summary>

`mnt` (`CLONE_NEWNS`): mount table. `pid` (`CLONE_NEWPID`): process ID numbering. `net` (`CLONE_NEWNET`): devices, IPs, routes, firewall rules, sockets. `uts` (`CLONE_NEWUTS`): hostname and NIS domain. `ipc` (`CLONE_NEWIPC`): SysV IPC and POSIX message queues. `user` (`CLONE_NEWUSER`): UID and GID space, and capabilities. `cgroup` (`CLONE_NEWCGROUP`): root view of `/sys/fs/cgroup`. `time` (`CLONE_NEWTIME`, Linux 5.6 and later): `CLOCK_MONOTONIC` and `CLOCK_BOOTTIME` offsets.
</details>

<details>
<summary>3. Contrast the three namespace system calls `clone(2)`, `unshare(2)`, and `setns(2)`.</summary>

`clone(2)` creates a child directly in new namespaces (`CLONE_NEW*`). `unshare(2)` moves the calling process into new namespaces, except for `CLONE_NEWPID`, where only later children enter. `setns(2)` joins an existing namespace through an open file descriptor to `/proc/PID/ns/*`. `nsenter`, `docker exec` and `kubectl exec` use it.
</details>

<details>
<summary>4. How do you inspect which namespaces a process belongs to, and what keeps a namespace alive when all its processes exit?</summary>

Read the `/proc/PID/ns/*` symlinks (`net:[4026531992]`, where matching inodes mean the same namespace), or run `lsns -p PID`. A namespace stays alive while a process is in it, while a process holds an open descriptor to `/proc/PID/ns/*`, or while the namespace file is bind-mounted, as `ip netns add` does under `/run/netns/`.
</details>

<details>
<summary>5. What three special rules apply to `PID 1` inside a PID namespace?</summary>

First, PID 1 has no default signal actions. Signals are ignored unless it installs a handler, and `SIGKILL` and `SIGSTOP` from inside are ignored. From the parent or host namespace, `SIGKILL` still works. Second, it must reap orphans, which are re-parented to it, or zombies pile up. Third, when PID 1 exits, the kernel sends `SIGKILL` to every remaining process in the namespace.
</details>

<details>
<summary>6. Why does a training container started with `ENTRYPOINT ["/bin/sh", "-c", "python train.py"]` ignore `SIGTERM` on `kubectl delete pod`, and how do you fix it?</summary>

`/bin/sh` becomes PID 1 and does not forward `SIGTERM` to its child, and it does not exit on the signal either. After `terminationGracePeriodSeconds` (default `30 s`) the kubelet sends `SIGKILL`, and the job dies without a checkpoint. Use the exec form `ENTRYPOINT ["python", "train.py"]`, or end a wrapper script with `exec python train.py`, or run `tini` or `--init` as PID 1.
</details>

<details>
<summary>7. Why must `unshare --pid` be combined with `--fork` and `--mount-proc`?</summary>

`unshare(CLONE_NEWPID)` places only future children in the new PID namespace, so `--fork` makes a child shell that becomes PID 1. `ps` and `top` read `/proc`, so you also need a fresh `proc` mount (`--mount-proc`, which implies a new mount namespace). Without it, `ps` still lists the host.
</details>

<details>
<summary>8. Explain mount propagation modes (`shared`, `slave`, `private`, `unbindable`) and when Kubernetes needs `HostToContainer` (`rslave`).</summary>

`shared` propagates events both ways between peers. `slave` only receives from its master. `private` isolates in both directions. `unbindable` is private and cannot be bind-mounted. Runtimes default container mounts to `rprivate` or `rslave`, so they never leak to the host. Kubernetes CSI plugins use `HostToContainer` (`rslave`), so that volumes mounted on the host later appear inside running containers.
</details>

<details>
<summary>9. Why do container runtimes use `pivot_root(2)` instead of `chroot(2)`?</summary>

`chroot(2)` only changes the root for path lookups, so the host filesystem stays mounted and reachable through open directory descriptors or `fchdir` tricks. `pivot_root(2)`, inside a private mount namespace, swaps the root mount to the container's rootfs. The old host root can then be unmounted and detached completely.
</details>

<details>
<summary>10. How does `OverlayFS` combine `lowerdir`, `upperdir`, and `workdir` into `merged`, and in what order are multiple `lowerdir` layers stacked?</summary>

`lowerdir` holds read-only image layers separated by colons, with the leftmost topmost (`lowerdir=layer3:layer2:layer1`). `upperdir` is the writable container layer where every change goes. `workdir` is an empty directory on the same filesystem as `upperdir`, used for atomic staging. `merged` presents the unified `/`.
</details>

<details>
<summary>11. What are `OverlayFS` copy-up and whiteouts, and why does deleting a file in a later `Dockerfile` `RUN` step not reduce image size or remove secrets?</summary>

Copy-up: the first write to a lower-layer file copies the entire file into `upperdir`. So modifying a multi-GB file baked into an image doubles disk use and stalls I/O. A whiteout: deleting a lower-layer file creates a `0, 0` character device in `upperdir` that hides the name in `merged`. The bytes stay in the read-only lower layer. So deleting in a later step neither shrinks the image nor removes a secret.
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
<summary>14. How do user namespaces (`CLONE_NEWUSER`) and `/proc/PID/uid_map` enable rootless containers, and why are they problematic on shared HPC filesystems?</summary>

`/proc/PID/uid_map` maps container UIDs to unprivileged host UIDs. For example, `0 100000 65536` sends container root to host UID 100000. The process holds capabilities only over resources its user namespace owns. On shared HPC filesystems (`NFS`, `Lustre`, `GPFS`, `BeeGFS`), files carry the user's real cluster UID, so remapped subordinate UIDs fail permission and quota checks. That is why `Enroot`/`Pyxis` and `Apptainer` map the user's real UID instead.
</details>

<details>
<summary>15. Why do PyTorch `DataLoader` workers and `NCCL` often crash with `Bus error` (`SIGBUS`) inside Docker containers, and how do you fix it?</summary>

`DataLoader` queues and NCCL intra-node shared-memory channels put data in `/dev/shm`, a `tmpfs` that Docker caps at `64 MiB` by default. When a batch is larger, writes into the `mmap`ed file hit `SIGBUS`. Fix it with `--shm-size=16g` or `--ipc=host`. In Kubernetes, mount an `emptyDir` with `medium: Memory` at `/dev/shm`.
</details>

<details>
<summary>16. Trace the hand-off between `kubelet`/`docker`, `containerd`, `containerd-shim`, and `runc` when starting a container.</summary>

`kubelet` calls `containerd` through CRI. `containerd` unpacks the image layers into an OverlayFS snapshot and starts `containerd-shim`, which runs `runc` with the OCI bundle (`config.json` plus `rootfs`). `runc` calls `clone(CLONE_NEW*)`, sets up cgroups, mounts, `pivot_root`, capabilities and seccomp, then `execve()`s the entrypoint as PID 1 and exits. The shim stays as parent, supervising stdio and the exit status.
</details>

<details>
<summary>17. Compare hardware VMs (`KVM`/`QEMU`), OS containers (`runc`), MicroVMs (`Firecracker`/`Kata`), and user-space kernels (`gVisor`).</summary>

Hardware VMs run a full guest kernel with strong hardware isolation (VT-x and EPT) and support VFIO GPU passthrough. The cost is seconds of boot time and hundreds of MiB of RAM. OS containers share the host kernel, start in milliseconds, add near-zero memory overhead and reach `/dev/nvidia*` at native speed. But they expose the host's system-call surface. MicroVMs (Firecracker, Kata) boot a minimal guest kernel in roughly 100 to 200 ms, with hardware isolation. gVisor intercepts container system calls in a user-space Go kernel.
</details>

<details>
<summary>18. Why do `top`, `free`, `vmstat`, `iostat`, and `nproc` lie when run inside a container, and what should you read instead?</summary>

`/proc/meminfo`, `/proc/cpuinfo`, `/proc/stat` and `/proc/diskstats` are not namespaced. So these tools show the whole host: its CPUs, RAM, load and disk I/O. Read the container's cgroup files instead (`/sys/fs/cgroup/cpu.max`, `cpu.stat`, `memory.current`, `memory.max`, `memory.events`, `io.stat` and the `*.pressure` files), or mount `lxcfs`.
</details>

<details>
<summary>19. What three actions must a container runtime (`nvidia-container-toolkit` or CDI) take to give a container access to a GPU, and why must you never bake `libcuda.so.1` into an image?</summary>

It exposes `/dev/nvidia0..N`, `/dev/nvidiactl`, `/dev/nvidia-uvm` and `/dev/nvidia-caps/*` in the container's mount namespace. It allows those major and minor numbers in the container's devices cgroup. It bind-mounts the host's user-space driver libraries (`libcuda.so.1`, `libnvidia-ml.so.1`) and `nvidia-smi`. An image with its own `libcuda.so.1` causes a `driver/library version mismatch` on any host whose kernel driver differs.
</details>

<details>
<summary>20. How do Python `venv` or `conda` environments (`test-venv/bin/activate`) and HPC runtimes (`Enroot` plus `Pyxis`) differ from Docker?</summary>

A `venv` only changes user-space paths (`PATH`, `VIRTUAL_ENV`, `sys.path`), with no namespace or cgroup isolation. Enroot with Pyxis (`srun --container-image=...`) is NVIDIA's daemonless HPC container runtime. It unpacks OCI images into squashfs trees and uses unprivileged user and mount namespaces. It runs as the job's real UID inside Slurm's job cgroup.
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
<summary>23. Why is `$$` the wrong PID to use for `nsenter` when you run a command inside a new PID namespace from the host, and how do you find the host PID of a running container?</summary>

Inside a new PID namespace, the first process is PID 1, so `$$` gives the namespace-local number, not the host number. Use the host's view instead. `crictl inspect <CONTAINER_ID>` gives the host PID under `"pid"`, `docker inspect -f '{{.State.Pid}}'` does the same on Docker, and `ctr -n k8s.io tasks ls` lists the PID of every task. Pass that host PID to `nsenter -t`.
</details>

<details>
<summary>24. A pod has no memory limit. What stops it from using all of its node's memory, and what should you check when the node shows `MemoryPressure`?</summary>

Nothing in the pod's own cgroup stops it, because there is no `memory.max` to reach. The kubelet protects the node with eviction thresholds (the default hard threshold is `memory.available<100Mi`), and it evicts pods starting with the lowest priority. If it cannot keep up, the node's OOM killer acts. On a `MemoryPressure` node, check `kubectl describe node` for the allocatable total and the conditions, then read `MemAvailable` in `/proc/meminfo`. Sum the limits of the pods on the node, and find the pods with no limit and high usage.
</details>

## 1.20 Lab: build a container by hand with unshare, chroot, cgroups and OverlayFS

### Basics before you start

In simple words, this lab builds a container with the same kernel tools that Docker uses, one tool at a time. You will not need Docker for the build itself. You will need a few words first.

- **Root filesystem (rootfs).** A directory tree that holds `bin`, `etc`, `lib` and the other folders a Linux system needs. A process that sees this tree as `/` cannot see the rest of the host's files.
- **chroot.** A command that changes what `/` means for one process. It is an old and weak wall, and the first step of the lab shows why.
- **unshare.** A command that starts a program in new namespaces, such as a new PID list or a new network stack. Part 1.19 section 2 explains namespaces.
- **cgroup.** A group of processes with limits. You create one by making a directory under `/sys/fs/cgroup`, then writing numbers into its files.
- **veth pair and bridge.** A veth pair is a virtual cable with two ends. A bridge is a virtual switch on the host. Together they connect a namespace to the host's network.
- **nsenter.** A command that runs a program inside the namespaces of a running process.

Here is a tiny example that you can run now. It shows the UTS namespace, which holds the hostname.

```bash
sudo unshare --uts sh -c 'hostname demo; hostname'   # prints "demo"
hostname                                             # still your normal hostname
```

The first line changes the hostname inside a private namespace. The second line shows that the host name did not change.

### Why this lab

Every engineer who runs containers eventually meets a puzzle that the documentation cannot explain. A container will not start, a log file is missing, a process disappears, and the only honest answer left is, "I don't know what Docker is actually doing." This lab takes that answer away from you. Part 1.19 explained the parts of a container one at a time. Here you pick those parts up and assemble them with your own hands.

By the end, you will stand your hand-made container next to a real one. Start the real one with `docker run`, and look at both side by side. They show the same namespaces, the same cgroup and the same overlay mount. Once you have seen that with your own eyes, a container stops being magic. You will also be ready for the classic interview question, "what happens when a pod starts?"

Here is the shape of the build. First you create a root filesystem. Then you give a process its own PID, mount, UTS, IPC and network namespaces. You switch its root with `pivot_root` and stack layers with OverlayFS. A cgroup confines its CPU, memory and PIDs. A veth pair, a bridge and NAT wire its network. At the end you drop privileges, then break and fix the setup on purpose.

### What you build

![Lab roadmap](/img/tr/linux-07/12-lab-roadmap.jpg)

*Figure 1.20.1. The ten lab steps, each adding one layer of isolation.*

Imagine the finished machine as a stack of boxes, read from the host outward. The host runs a bridge called `br-lab` with the address `10.77.0.1`. A NAT rule lets the lab's traffic leave the host. One end of a veth pair stays on the bridge. The other end moves into the container's network namespace, where it becomes `eth0` with the address `10.77.0.2`. The container's processes run in their own PID, mount, UTS and IPC namespaces. Their root is an OverlayFS mount, with a read-only base and a private writable layer. A cgroup named `lab-ctr` limits their CPU, memory and process count. Each step below adds one of these boxes.

### Safety

Start on a throwaway VM, one you can rebuild at any time without losing anything you care about. Everything in this lab needs root, and it changes mounts, networking and cgroups on the machine under your hands. A single mistake can cut your own SSH session, so keep a second session open as a lifeline. Never run this on a GPU production node. Do all your work under `/lab`, so that cleanup becomes one command at the end.

### Step 0. Preconditions and local Python verification

Before you touch a VM, run the self-checking Python lab on your laptop. It takes a moment, and it shows you what the later steps must get right. The lab lives in `code/part01/build_container_hand_lab.py`, and it walks the ground you are about to cover.

The script checks the six-stage `enter.sh` assembly order. It checks the `pivot_root(2)` preconditions, which fail with `EINVAL` when `/` is shared or when `merged` is not a mount point. It checks the four minimal `/dev` character device nodes: `null` `1:3`, `zero` `1:5`, `urandom` `1:9` and `tty` `5:0`. It also checks the `lab-ctr` cgroup limits of `0.5` CPU, `128 MiB` and `64` PIDs, along with the `veth`, `br-lab` and `MASQUERADE` connectivity.

```bash
python3 code/part01/build_container_hand_lab.py
```

Then move to your disposable Ubuntu 22.04 or later VM. The commands from Step 1 onward are real Linux commands. Run each one yourself, and write down what you really see. Your own output is the record that matters.

```bash
sudo -i
stat -fc %T /sys/fs/cgroup              # expect cgroup2fs
uname -r; unshare --version; ip -V
mkdir -p /lab && cd /lab
```

The first line checks that the cgroup tree is version 2. The second prints the kernel version and the tool versions. The third creates the lab folder. Every later step assumes you are in `/lab`.

### Step 1. Root filesystem

Every container needs a filesystem to live in, the way a house needs a floor. The smallest useful one is only a few megabytes, and almost any minimal tree will do. Pick whichever of the two options suits you.

```bash
# Option A: Alpine mini root filesystem
mkdir -p base && cd base
curl -fLO https://dl-cdn.alpinelinux.org/alpine/v3.20/releases/x86_64/alpine-minirootfs-3.20.3-x86_64.tar.gz
curl -fLO https://dl-cdn.alpinelinux.org/alpine/v3.20/releases/x86_64/alpine-minirootfs-3.20.3-x86_64.tar.gz.sha256
sha256sum -c alpine-minirootfs-3.20.3-x86_64.tar.gz.sha256
tar -xzf alpine-minirootfs-*.tar.gz && cd ..

# Option B: export from an image you trust
docker create --name seed alpine:3.20 && docker export seed | tar -x -C base && docker rm seed
```

Option A downloads the tarball and its checksum file, checks the hash, and then unpacks the tarball into `base`. Option B asks Docker for a container, exports its whole filesystem, unpacks it into `base`, and removes the temporary container.

Alpine 3.20 was released in 2024. By the time you read this, it is probably past its support window, and the download path may have moved. Check the Alpine release page for the current stable version. Then change every `3.20` in this lab to that version, including the Docker image name in Step 8.

Verify the checksum before you trust any download. When the tree is in place, `ls base` should show `bin etc lib usr ...`. That short list is your first sign that you have a real root filesystem and not an empty directory.

### Step 2. Plain chroot, and why it is not enough

The oldest trick for isolation is `chroot`. It changes what one process sees as `/`, so the process looks around and finds a smaller world. Try it first, because it shows you exactly what is still missing.

```bash
chroot base /bin/sh -c 'ls /; cat /etc/os-release; ps aux | head -3'
```

After the `chroot`, you see a different filesystem. The `ls` and `cat` lines work because the files exist in `base`. Everything else still belongs to the host, though: the hostname, the network and the processes. `ps` fails or shows nothing, because `/proc` is absent inside `base`. If you mount `/proc` from the host, you see every host process. So write down everything that is still shared. Remember, too, that a root process can escape a `chroot`. Treat `chroot` as a convenience, not as isolation. A different `/` is not the same thing as a container.

### Step 3. Namespaces with unshare

Now you give the shell a private view of the machine. This one command starts a shell inside its own PID, mount, UTS, IPC and network namespaces. A namespace is a walled-off view of one kind of system resource, and each flag below asks the kernel for one more wall. Run it, then look around.

```bash
unshare --pid --fork --mount --uts --ipc --net --mount-proc=/lab/base/proc \
        chroot base /bin/sh
# inside:
hostname container1 ; hostname
echo $$ ; ps aux
ip link
mount | head
exit
```

Now the container starts to feel real. The shell has its own process space, its own hostname and its own interfaces. Before you leave this step, write down answers to four questions. What PID does the shell have? Which network interfaces exist? Can the host see the hostname change? And why did `--mount-proc` need a path under the new root?

Here are the answers. The shell is PID 1, because `--fork` makes it the first process in the new PID namespace. The only interface is `lo`, and it is down. The host cannot see the new hostname, because the UTS namespace is private. The `--mount-proc` path is a host path, because the mount happens before `chroot` runs. The directory `/lab/base/proc` becomes `/proc` once the `chroot` takes effect, so it must sit inside `base`.

### Step 4. Layers with OverlayFS and a proper root switch

Two problems remain after Step 3. First, every container would write into the same base directory, so one container's changes would show up in the next. Second, `chroot` can be escaped. OverlayFS solves the first problem. It gives you a read-only base with a private writable layer on top, so the base stays clean. `pivot_root` solves the second problem, because it swaps the root and lets you detach the old one completely.

```bash
mkdir -p upper work merged
mount -t overlay overlay -o lowerdir=/lab/base,upperdir=/lab/upper,workdir=/lab/work /lab/merged

cat > /lab/enter.sh <<'EOF'
#!/bin/sh
# runs inside the new namespaces
set -e
mount --make-rprivate /
mount --bind /lab/merged /lab/merged
cd /lab/merged
mkdir -p proc sys dev tmp oldroot
mount -t proc proc proc
mount -t sysfs -o ro sysfs sys
mount -t tmpfs -o size=64m tmpfs dev
mknod -m 666 dev/null c 1 3 ; mknod -m 666 dev/zero c 1 5
mknod -m 666 dev/urandom c 1 9 ; mknod -m 666 dev/tty c 5 0
mount -t tmpfs tmpfs tmp
pivot_root . oldroot
cd /
umount -l /oldroot ; rmdir /oldroot
hostname container1
exec /bin/sh
EOF
chmod +x enter.sh
unshare --pid --fork --mount --uts --ipc --net /lab/enter.sh
```

The first two lines mount the overlay. The `enter.sh` script runs inside the new namespaces. It makes its mounts private, so they do not leak to the host. It builds the `proc`, `sys`, `dev` and `tmp` folders, and it creates the four device nodes. Then `pivot_root` swaps the root, and the script detaches the old root. Last, it sets the hostname and starts the shell as PID 1.

Now poke around inside. Run `cat /proc/1/cmdline`, `mount | head`, `touch /newfile` and `rm /etc/hostname`. Then exit and inspect the result from the host, where you can run `ls /lab/upper` and `ls -l /lab/upper/etc` to find the whiteout character device. A whiteout is a small marker that hides a file from the read-only base. A deleted file therefore looks gone inside the container, while the base stays as it was. Confirm that `/lab/base` is untouched.

The `upper` folder also collects the folders that `enter.sh` made, namely `proc`, `sys`, `dev`, `tmp` and `oldroot`. They are empty, but they exist in the writable layer. Finally, run two containers with separate `upper` and `work` directories on the same `base` to see how the layers are shared. When a container's files look wrong, check the upper layer first, because that is where its writes land.

### Step 5. Put it in a cgroup (CPU, memory, PIDs)

So far the container can see very little, but it can still use up the whole machine. A cgroup is the kernel's tool for putting a ceiling on that use. You want one in place before a job lands on a shared node. Picture a noisy neighbour that runs a fork bomb on a shared GPU node. Without a limit, it takes the machine down for everyone. The order matters. Create the group first, then move the starting shell into it. Every child then inherits the membership.

```bash
echo "+cpu +memory +pids" > /sys/fs/cgroup/cgroup.subtree_control
mkdir /sys/fs/cgroup/lab-ctr
echo "50000 100000" > /sys/fs/cgroup/lab-ctr/cpu.max       # half a CPU
echo 128M            > /sys/fs/cgroup/lab-ctr/memory.max
echo 64              > /sys/fs/cgroup/lab-ctr/pids.max
sh -c 'echo $$ > /sys/fs/cgroup/lab-ctr/cgroup.procs; exec unshare --pid --fork --mount --uts --ipc --net /lab/enter.sh'
```

The first line lets the three controllers, CPU, memory and PIDs, work in child cgroups. The next line creates the group. The last three lines set the limits: half a CPU, 128 MiB of memory and 64 processes or threads. The final line moves the shell into the group, and then replaces the shell with `unshare`, which starts `enter.sh`.

Next, run the tests inside the container, and keep one eye on the host. You can also use `stress-ng`, which is a good load tool, but it needs the network from Step 6 to install. Shell loops work too.

```bash
while :; do :; done &            # see ~50% CPU on the host with top
cat /proc/self/cgroup            # with no cgroup namespace this shows the full path
:(){ :|:& };:                    # fork bomb: stopped by pids.max (do this ONLY with pids.max set)
awk 'BEGIN { s = sprintf("%*s", 300*1024*1024, ""); print length(s) }'   # memory pressure: allocates about 300 MiB, so memory.max should cause an OOM kill
```

The busy loop uses at most half a CPU, so `top` on the host shows about 50 percent for it. The `cat` line shows the cgroup path. The fork bomb spawns processes until the limit of 64 stops it. Do not run it unless `pids.max` is set. The `awk` line is the memory test. It builds a string of about 300 MiB, which is more than the 128 MiB limit, so the kernel should kill it.

Do not use `head -c 300M /dev/zero | tail -c 1` as a memory test. That pipeline only streams bytes through a pipe, and `tail` keeps just one byte at a time. It never holds 300 MiB in memory, so it never reaches the limit. The `awk` line is untested on every Alpine and busybox build, so check its output on your VM. If `awk` cannot allocate the string, run the memory test again after Step 6, using `apk add stress-ng` and `stress-ng --vm 1 --vm-bytes 300M --vm-keep -t 30s`.

Back on the host, read the limit's own files with `cat /sys/fs/cgroup/lab-ctr/{cpu.stat,memory.events,pids.current}`, and check `dmesg | tail`. The `cpu.stat` file shows throttling, `memory.events` shows `oom_kill` after the memory test, and `pids.current` shows the live count. Then add `--cgroup` to `unshare` and watch how `/proc/self/cgroup` changes. The first run shows the full host path. The second shows a short one, because the container now has its own cgroup namespace.

### Step 6. Networking

A container with no network is a sealed box. It can compute, and that is all. Set up the host side once, with a bridge and NAT. Then give each container one end of a veth pair. A veth pair is two virtual cable ends: one stays on the host, and the other appears inside the container. Because `unshare --net` creates the container's network namespace, you reach that namespace through a host PID that belongs to it.

```bash
ip link add br-lab type bridge && ip addr add 10.77.0.1/24 dev br-lab && ip link set br-lab up
sysctl -w net.ipv4.ip_forward=1
iptables -t nat -A POSTROUTING -s 10.77.0.0/24 ! -o br-lab -j MASQUERADE

# start the container in the background (a sleeping shell) and keep the host PID of the unshare process
unshare --pid --fork --mount --uts --ipc --net sh -c 'sleep 3600' &
PID=$!                               # host PID of the unshare process, which shares the new network namespace
sleep 1

ip link add vethh0 type veth peer name vethc0
ip link set vethh0 master br-lab up
ip link set vethc0 netns $PID
nsenter -t $PID -n ip link set vethc0 name eth0
nsenter -t $PID -n ip addr add 10.77.0.2/24 dev eth0
nsenter -t $PID -n ip link set eth0 up
nsenter -t $PID -n ip link set lo up
nsenter -t $PID -n ip route add default via 10.77.0.1
nsenter -t $PID -n ping -c2 10.77.0.1
nsenter -t $PID -n ping -c2 8.8.8.8       # works only with NAT and a reachable Internet
```

The first three lines build the host side. The bridge gets the gateway address, forwarding lets the host route packets, and the NAT rule hides the lab's addresses behind the host's own. The next lines start the sleeping container and save a PID. Then the veth pair is created, one end goes on the bridge, and the other end moves into the container. The `nsenter` lines configure that end from inside. They rename it to `eth0`, give it an address, bring up `eth0` and `lo`, and add a default route. The two `ping` lines test the local gateway and then the Internet.

The PID needs care. Inside the new PID namespace, the sleeping shell is PID 1, so `$$` returns 1 there. On the host, PID 1 is systemd, so saving `$$` would point `nsenter` at the wrong process entirely. Saving `$!` avoids the problem. It is the host PID of the `unshare` process, and that process shares the new network namespace, because `unshare` applied the network flag to itself. If `nsenter` still fails, run `pgrep -f 'sleep 3600'` on the host, and use `lsns -t net` to find which process owns the new namespace.

To clean up, stop the process and remove the network pieces with `kill`, `ip link del br-lab` and `iptables -t nat -D POSTROUTING ...`. To run `enter.sh` inside this same network namespace, join the sleeping process, which is PID 1 of the new PID namespace. Use `pgrep -f 'sleep 3600'` to find its host PID, and then run `nsenter -t <that PID> -p -m -u -i -n` to join its namespaces.

### Step 7. Reduce privilege

Your container still runs as full root inside its namespaces. That is far more power than any real workload needs, and it is the gap between a lab toy and something you would trust on a shared node. Real runtimes drop most capabilities and filter system calls. A capability is a single privileged power, such as the right to mount a filesystem or load a kernel module, and it can be taken away on its own. Try the same ideas yourself with the commands below.

```bash
capsh --print                                                               # current bounding set (install libcap2-bin)
capsh --drop=cap_sys_admin,cap_net_raw,cap_sys_module -- -c 'capsh --print' # a child shell with fewer powers; then try mount, ping and modprobe
setpriv --bounding-set=-sys_admin,-net_admin --no-new-privs sh               # alternative
unshare --user --map-root-user --mount --pid --fork /lab/enter.sh            # rootless attempt; expect some steps to fail
```

The first line prints the powers your shell holds. The second starts a shell with three of them removed, and asks that shell to print its own list. The third is an alternative that drops two capabilities and sets `no_new_privs`. The last line tries the whole build as an unprivileged user. Some steps fail, and the failures are the lesson. Creating device nodes with `mknod` needs real privilege, so those lines of `enter.sh` fail. Mounts and the overlay may also refuse, depending on your kernel.

Here is a concept check before you move on. The lab does not show every layer that Docker adds. `no_new_privs`, the capability sets, seccomp filters and LSM profiles are the layers that Docker places on top of what you built. Part 1.19 section 8 explains each one, and Step 8 shows you where to find them on a real container.

### Step 8. Compare with a real container

Time to hold your work up against the real thing. Start a real container with the same limits you set by hand, and then look at the kernel's own records for it.

```bash
docker info --format '{{.CgroupDriver}}'      # "systemd" or "cgroupfs" decides where the cgroup folder is
docker run -d --name real --cpus 0.5 --memory 128m --pids-limit 64 alpine:3.20 sleep 3600
P=$(docker inspect -f '{{.State.Pid}}' real)
ls -l /proc/$P/ns ; lsns -p $P
cat /proc/$P/cgroup ; cat /sys/fs/cgroup/system.slice/docker-*.scope/{cpu.max,memory.max,pids.max}
nsenter -t $P -m cat /proc/mounts | head -5
ip -br link | grep veth ; bridge link
docker rm -f real
```

The first line tells you the cgroup driver. With the `systemd` driver, the container's cgroup is under `system.slice` as a `docker-<id>.scope` folder, which is what the `cat` line expects. With the `cgroupfs` driver, it sits under `/sys/fs/cgroup/docker/<id>/` instead, so change the path to match. The other lines start the container, find its host PID, and read its namespaces, cgroup limits, mounts and network links. The last line removes it.

Now comes the payoff. Use the output above to line the real container up against yours. Make a table with one row for each property. The rows are namespaces, cgroup limits, the rootfs mount, the veth and bridge setup, capabilities from `grep Cap /proc/$P/status`, and seccomp from `grep Seccomp /proc/$P/status`. In each row, record what your hand-built container has and what Docker adds. The typical gaps you will find are masked `/proc` paths, a read-only `/sys`, the default seccomp profile, the capability drop list, a user-defined bridge with DNS, and port-publishing rules. Each gap is a feature that someone had to build, and now you know where it lives.

### Step 9. Break it on purpose

Suppose an on-call page reports that a container has eaten the machine's memory. That page is easier to answer once you have broken the same setup yourself in daylight, with nobody waiting on you. Breaking the setup on purpose teaches you more than a clean run does. Try each of these seven experiments in turn, and note what changes.

1. Remove the `mount --make-rprivate /` line from `enter.sh`, mount something inside, and look for a leak on the host with `findmnt -o TARGET,PROPAGATION`.
2. Make PID 1 a shell script without `exec`, then send `SIGTERM` from the host (the host PID) and from inside.
3. Skip mounting `/proc` and run `ps` and `free`. Then mount it and compare `free` with the cgroup's `memory.max`.
4. Write 200 MB into the container's `/` and see where the bytes land with `du -sh /lab/upper`.
5. Set `memory.max` very low and watch `memory.events` count `oom_kill`. Use the `awk` memory test from Step 5 to trigger it.
6. Create a file in `/lab/merged` while the container runs, and see when the container sees it.
7. Delete the cgroup directory while processes remain, and note which error you get.

When an experiment surprises you, find the layer that caused it before you change anything. That habit is the real lesson of this step, and it is the one you will use at three in the morning.

### Step 10. Clean up

When you finish, clean up in one pass. These commands stop the sleeping process, unmount the overlay, remove the network and cgroup, and delete `/lab`. Run them even if a step failed, so that your next attempt starts from a known state.

```bash
pkill -f 'sleep 3600' ; umount -l /lab/merged 2>/dev/null
ip link del vethh0 2>/dev/null ; ip link del br-lab 2>/dev/null
iptables -t nat -D POSTROUTING -s 10.77.0.0/24 ! -o br-lab -j MASQUERADE 2>/dev/null
rmdir /sys/fs/cgroup/lab-ctr 2>/dev/null ; rm -rf /lab
```

The first line stops the sleeping container and unmounts the overlay. The next line removes the veth and the bridge. The third removes the NAT rule, and the last removes the cgroup and the lab folder. The `2>/dev/null` parts hide errors for pieces that a failed step never created.

### How it fails

In simple words, when a lab step breaks, start with the first column and find your symptom. The likely cause and the fix sit beside it in the same row. Read the cause before you type the fix, because the cause is the part you will meet again on another machine.

| Symptom | Cause | Fix |
|---|---|---|
| `unshare: unshare failed: Operation not permitted` | Not root, or restricted | Use `sudo -i`; check LSM and sysctl restrictions |
| `unshare: failed to mount proc` or "mount point does not exist" | `base/proc` folder is missing | `mkdir -p /lab/base/proc`, then run Step 3 again |
| `ps` shows host processes | `/proc` not remounted in the new mount namespace | `--mount-proc`, or `mount -t proc proc /proc` after making mounts private |
| `pivot_root: Invalid argument` | New root is not a mount point, or the parent mount is shared | Bind-mount it onto itself, and run `mount --make-rprivate /` |
| `mount: wrong fs type` for overlay | Overlay module missing, or workdir on a different filesystem | `modprobe overlay`; keep `upper` and `work` on one filesystem |
| No network inside | veth not moved, renamed or up; no route; no NAT; forwarding off | Re-check each `ip` command; `sysctl net.ipv4.ip_forward`; `iptables -t nat -S` |
| `nsenter: cannot open /proc/N/ns/net` | The PID is wrong or the process has exited | Use `$!` or `pgrep`, then check with `lsns -t net` |
| `echo +memory > cgroup.subtree_control: Device or resource busy` | The parent cgroup still holds processes, so the no-internal-process rule blocks the change | Move the processes into a leaf cgroup, then enable the controllers on the parent |
| `memory.max` file missing | Controller not enabled in `cgroup.subtree_control` | Enable `+memory` at the parent |
| Memory test does nothing | `head -c 300M /dev/zero \| tail -c 1` only streams data, and allocates almost nothing | Use the `awk` line in Step 5, or `stress-ng` |
| `ip link add` says "File exists" | A veth or bridge is left over from an earlier run | Run the Step 10 cleanup, then start again |
| `rm -rf /lab` fails with "Device or resource busy" | The overlay is still mounted at `/lab/merged` | Run `umount -l /lab/merged`, then remove the folder |
| Container cannot write | Read-only mount or tmpfs size | Check mount options and `df` |
| `apk add` fails inside the container | There is no network until Step 6 works | Finish Step 6 first, or copy the tool in |
| Alpine download returns 404 | The release has moved off the mirror | Use the current release, and change every reference in the lab |

### Exercises

Answer these on paper before you rerun any step. Writing an answer forces you to commit, and a wrong answer is easy to repair once it is visible. If you get stuck, go back to the step each question names.

1. **`chroot` versus `pivot_root`, and the `enter.sh` preconditions.** (a) Why is `chroot base /bin/sh` not a container? Which host resources stay visible or escapable? (b) In Step 4's `enter.sh`, why must you run `mount --make-rprivate /` and `mount --bind /lab/merged /lab/merged` before `pivot_root . oldroot`? Check your answer with `validate_pivot_root_preconditions()` in `code/part01/build_container_hand.py`.
2. **Minimal `/dev` character nodes and the read-only `/sys`.** For each of the four device nodes created in `enter.sh` (`dev/null`, `dev/zero`, `dev/urandom` and `dev/tty`), state the type (`b` or `c`), the major number, the minor number and the file mode. Then explain why `/dev` is mounted as a `64m` tmpfs, and why `/sys` is mounted read-only (`-o ro`).
3. **OverlayFS layer sharing, the `upperdir` inspection, and whiteouts.** Suppose you run `enter.sh` over `/lab/merged` (`lowerdir=/lab/base,upperdir=/lab/upper,workdir=/lab/work`), create `/newfile` and remove `/etc/hostname`. (a) What appears inside `/lab/upper` and `/lab/upper/etc`? Besides the whiteout, which folders from `enter.sh` also appear in the upper layer? What are the major and minor numbers of the `/lab/upper/etc/hostname` whiteout node? (b) How would you launch a second container that shares `/lab/base` without colliding with the first container's writes?
4. **Confining the container in `/sys/fs/cgroup/lab-ctr`.** In Step 5, explain why `echo $$ > /sys/fs/cgroup/lab-ctr/cgroup.procs` runs inside `sh -c` before `exec unshare ... /lab/enter.sh`. Then predict what happens inside the container for each of these. (a) An infinite busy loop with `cpu.max = "50000 100000"`. (b) `:(){ :|:& };:` with `pids.max = 64`. (c) The `awk` allocation of about 300 MiB with `memory.max = 128M`.
5. **Wiring container networking (`veth`, `br-lab`, `ip_forward` and `MASQUERADE`).** Trace each packet hop when PID 1 inside the container, with `eth0 = 10.77.0.2/24`, pings `10.77.0.1` on `br-lab` and then `8.8.8.8`. Next, use `validate_container_veth_nat_config()` to decide which pings succeed in two cases. In the first, `net.ipv4.ip_forward=0`. In the second, the `iptables -t nat -A POSTROUTING ... -j MASQUERADE` rule is missing.
6. **Privilege reduction (`capsh`, `setpriv`) and comparison with `docker run`.** Compare the hand-built container from Steps 4 to 7 with `docker run -d --name real --cpus 0.5 --memory 128m --pids-limit 64 alpine:3.20 sleep 3600`. Cover five dimensions: `CapEff` and `CapBnd`, `Seccomp`, masked `/proc` and `/sys` paths, DNS and port publishing, and rootless user namespaces.

### Checkpoint questions (24)

<details>
<summary>1. What is the minimum set of Linux kernel mechanisms that together form a container?</summary>

A container needs four kernel mechanisms working together. The first is **namespaces**: `mnt`, `pid`, `uts`, `ipc`, `net`, `cgroup` and `user`. The second is **cgroups**: `cpu`, `memory`, `pids`, `io` and `devices`. The third is an isolated **root filesystem**, built from `OverlayFS` and `pivot_root`. The fourth is **privilege restrictions**, which include dropped capabilities, `no_new_privs`, `seccomp`, and AppArmor or SELinux. All four run on one shared host kernel.
</details>

<details>
<summary>2. Why is `chroot base /bin/sh` not enough to isolate a container?</summary>

`chroot` changes only how `/` is resolved for the process. The process still shares the host's PID table, network interfaces, IPC objects, hostname and cgroup limits. A root process inside a `chroot` can also escape back to the host root filesystem.
</details>

<details>
<summary>3. Why does `unshare --pid` require `--fork` and a fresh `/proc` mount (`--mount-proc`)?</summary>

A process cannot change its PID after `fork()`. So `unshare --pid` places only subsequent children into the new PID namespace. The `--fork` flag forks the shell, and that child becomes PID 1. Tools such as `ps` and `top` read `/proc`, so you must also mount a fresh `proc` filesystem inside the new mount namespace with `--mount-proc`. Without it, `ps` still shows the host's processes.
</details>

<details>
<summary>4. Why must `enter.sh` run `mount --make-rprivate /` before mounting container filesystems or calling `pivot_root`?</summary>

`systemd` mounts `/` as `shared` by default. Any mount you make in the new namespace would then leak back into the host's mount table. The kernel also refuses `pivot_root(2)` with `EINVAL` while the current root is shared. Running `mount --make-rprivate /` first cuts that link, so your mounts stay private.
</details>

<details>
<summary>5. Why does `enter.sh` bind-mount `/lab/merged` onto itself (`mount --bind /lab/merged /lab/merged`) before calling `pivot_root . oldroot`?</summary>

The `pivot_root(new_root, put_old)` call needs `new_root` to be a mount point, and `put_old` must sit inside `new_root`. In Step 4, `/lab/merged` is already an OverlayFS mount point. Even so, bind-mounting a directory onto itself is the standard defensive idiom. It guarantees that `new_root` is a distinct mount point, even when you use a plain directory tree.
</details>

<details>
<summary>6. After `pivot_root . oldroot` and `cd /`, why do we run `umount -l /oldroot && rmdir /oldroot`?</summary>

After `pivot_root`, the old host root is still mounted at `/oldroot`. Left alone, that would hand the container the whole host. Unmounting it detaches the host filesystem from the container's mount namespace. Nothing inside can then reach host files or climb back to the old root.
</details>

<details>
<summary>7. How do `lowerdir`, `upperdir`, and `workdir` work in Step 4, and how can two containers share `/lab/base` safely?</summary>

`lowerdir=/lab/base` is read-only. `upperdir=/lab/upper` captures every write and whiteout the container makes. `workdir=/lab/work` is an internal staging directory, and it must sit on the same filesystem as `upperdir`. Two containers can share `/lab/base` safely. Both pass the same `lowerdir=/lab/base`, and each gets its own separate directories, such as `upper1` and `work1` for one and `upper2` and `work2` for the other.
</details>

<details>
<summary>8. When you run `touch /newfile` and `rm /etc/hostname` inside the container, what appears on the host under `/lab/upper` and `/lab/base`?</summary>

`/lab/base` stays completely untouched. `/lab/upper/newfile` holds the new file. `/lab/upper/etc/hostname` is a character device with major `0` and minor `0`, shown as `c--------- 1 root root 0, 0`. That device is the OverlayFS **whiteout**, and it hides `/lab/base/etc/hostname`.
</details>

<details>
<summary>9. Why does `enter.sh` mount a `tmpfs` on `dev` and run `mknod` for `null`, `zero`, `urandom`, and `tty` instead of bind-mounting the host's `/dev`?</summary>

A bind mount of the host's `/dev` would expose raw host disks, such as `/dev/sda` and `/dev/nvme0n1`. It would also expose `/dev/mem` and every other host hardware device. Instead, `enter.sh` mounts a small `64m` tmpfs and creates only the four safe standard character nodes: `null` `1:3`, `zero` `1:5`, `urandom` `1:9` and `tty` `5:0`. That follows the principle of least privilege.
</details>

<details>
<summary>10. Why does `enter.sh` mount `sysfs` read-only (`mount -t sysfs -o ro sysfs sys`)?</summary>

`/sys` is not namespaced, apart from `/sys/class/net`. If `/sys` were writable, root inside the container could change host kernel and driver parameters. It could also unbind PCI devices or trigger uevents.
</details>

<details>
<summary>11. Why does Step 5 write `echo $$ > /sys/fs/cgroup/lab-ctr/cgroup.procs` before `exec unshare ...`?</summary>

Think of it as getting the person into the room before the work starts. `exec` replaces the shell's program, but it keeps the same PID and the same cgroup. So when you move the shell's `$$` into `lab-ctr` first, `unshare` and every process it forks inside the container are born into `/sys/fs/cgroup/lab-ctr`.
</details>

<details>
<summary>12. What do `cpu.max = "50000 100000"`, `memory.max = 128M`, and `pids.max = 64` enforce on `lab-ctr`, and which files record hits?</summary>

`cpu.max = "50000 100000"` caps the container at `50 ms` of CPU time in each `100 ms` period. That works out to `0.5` CPU, and throttling shows up in `cpu.stat` as `nr_throttled`. `memory.max = 128M` sets the limit at `128 MiB`. When usage goes over it, the cgroup OOM killer steps in, and you can see the hit in `memory.events` as `oom_kill`. `pids.max = 64` blocks `fork()` and `clone()` once `64` processes or threads exist in the cgroup. Those hits are recorded in `pids.events` as `max`.
</details>

<details>
<summary>13. In Step 6, how do you resolve the container's host PID for `ip link set vethc0 netns $PID` and `nsenter -t $PID`?</summary>

Inside `unshare --pid --fork`, `$$` in the child shell evaluates to `1`. That is its PID inside the new PID namespace, not its host PID. Step 6 therefore saves `PID=$!`, the host PID of the `unshare` process. That process shares the new network namespace, so `nsenter -t $PID -n` and `ip link set vethc0 netns $PID` both work. If you need the PID namespace too, use `pgrep -f 'sleep 3600'` on the host to get the host PID of the sleeping process, which is PID 1 inside.
</details>

<details>
<summary>14. Trace the host and container commands that give the container IP `10.77.0.2/24` and outbound internet access.</summary>

On the host, you create the bridge `br-lab` at `10.77.0.1/24` and the pair `vethh0` and `vethc0`. Then you attach `vethh0` to `br-lab`, and move `vethc0` into the container's network namespace with `ip link set vethc0 netns $PID`. Next, enable `net.ipv4.ip_forward=1` and add `iptables -t nat -A POSTROUTING -s 10.77.0.0/24 ! -o br-lab -j MASQUERADE`. Inside the container namespace, reached with `nsenter -t $PID -n`, you rename `vethc0` to `eth0` and give it `10.77.0.2/24`. Then bring up `eth0` and `lo`, and add `ip route add default via 10.77.0.1`.
</details>

<details>
<summary>15. What happens in Step 9 when you make PID 1 a shell script without `exec` and send `SIGTERM` from the host?</summary>

PID 1 in a PID namespace gets no default signal handlers. So a plain `/bin/sh` simply ignores `SIGTERM`, and only `SIGKILL` from the host stops it. That is why `enter.sh` ends with `exec`. With `exec /bin/sh` or `exec python train.py`, the real program becomes PID 1 and can handle the signal itself.
</details>

<details>
<summary>16. In Step 9, why does `free -h` inside the container still show the host's total RAM even when `memory.max` is `128M`?</summary>

Mount and PID namespaces do not virtualize `/proc/meminfo`. So `free -h` reads the host's global memory statistics. The container's real limit and usage live in `/sys/fs/cgroup/lab-ctr/memory.max` and `memory.current`, so read those files instead.
</details>

<details>
<summary>17. What happens if you try to `rmdir /sys/fs/cgroup/lab-ctr` while a container process is still running inside it?</summary>

The kernel refuses the `rmdir` with `EBUSY`, which prints as `Device or resource busy`. A cgroup directory can only go once all its member processes have exited or moved out. Any child cgroups must be removed first.
</details>

<details>
<summary>18. How do `capsh --drop=cap_sys_admin,cap_net_raw,cap_sys_module` and `setpriv --no-new-privs` harden the hand-built container?</summary>

Dropping `CAP_SYS_ADMIN` stops the container from mounting filesystems, or from calling `pivot_root` or `swapon`. Dropping `CAP_NET_RAW` stops it from crafting raw or ICMP sockets. Dropping `CAP_SYS_MODULE` stops it from loading kernel modules. And `--no-new-privs` makes sure that `execve()` of a setuid binary cannot win back privileges.
</details>

<details>
<summary>19. When you compare `/proc/$P/status` and `/proc/$P/mounts` of a real `docker run` container against your hand-built container in Step 8, what extra protections does Docker add?</summary>

Docker, working through `containerd` and `runc`, adds several protections. It drops capabilities down to a small default set. It installs a seccomp filter. The default profile is an allowlist that blocks many risky system calls, and the process shows `Seccomp: 2`. It applies an AppArmor or SELinux profile. It masks sensitive `/proc` paths by bind-mounting `/dev/null` over them, for example `/proc/kcore`, `/proc/keys` and `/proc/timer_list`. It also remounts other `/proc` paths read-only, for example `/proc/bus`, `/proc/fs`, `/proc/irq`, `/proc/sys` and `/proc/sysrq-trigger`. Finally, it mounts `/sys` read-only.
</details>

<details>
<summary>20. Why is running this lab rootless (`unshare --user --map-root-user`) harder for OverlayFS and networking?</summary>

Unprivileged user namespaces cannot create host `veth` pairs or attach interfaces to a host bridge by themselves. That needs a privileged helper, or a user-space network stack such as `slirp4netns` or `pasta`. Native unprivileged OverlayFS mounts also need Linux `5.11` or later. Older kernels needed `fuse-overlayfs` instead.
</details>

<details>
<summary>21. Why does the Step 5 memory test use an `awk` allocation rather than `head -c 300M /dev/zero | tail -c 1`?</summary>

The pipeline streams 300 MiB through a pipe, and `tail -c 1` keeps only the last byte. Almost nothing is held in memory at any moment, so `memory.max` is never reached and nothing is killed. The `awk` line builds one string about 300 MiB long, so the allocation itself is charged to the `lab-ctr` cgroup. Once it passes 128 MiB, the cgroup OOM killer acts, and `memory.events` records an `oom_kill`. Confirm the result on your own VM, because busybox `awk` builds differ.
</details>

<details>
<summary>22. In Step 6, what does `PID=$!` store, and why is `$$` the wrong value to save?</summary>

`$!` is the host PID of the last background job, which is the `unshare` process. Inside the new PID namespace, the sleeping shell is PID 1, so `$$` returns `1` there, and that number means nothing on the host. The `unshare` process itself shares the new network namespace, because `unshare` applied the `--net` flag to itself. So `$!` works with `nsenter -t` and with `ip link set ... netns`.
</details>

<details>
<summary>23. Why does Step 6 run `nsenter -t $PID -n ip link set lo up` before it adds the default route?</summary>

A new network namespace has a loopback interface, `lo`, but it starts down. Until it is up, `127.0.0.1` does not answer, and many services that bind to localhost fail. The default route sends traffic toward `10.77.0.1`, which is the bridge, so the gateway must exist and be reachable first. Bringing up `eth0` before the route also matters, because the kernel rejects a route through an interface that is down.
</details>

<details>
<summary>24. Why is the rootless attempt in Step 7 useful even though some of its steps fail?</summary>

Each failing step tells you which privilege the build really needed. `mknod` fails because creating device nodes needs real privilege in the initial user namespace. Mounts and the overlay can fail depending on the kernel and its policy. A failure names the missing privilege, and that tells you what a rootless runtime has to replace with something else, such as fuse-overlayfs or a user-space network stack. Read the error, then decide which privilege the workload truly needs.
</details>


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
