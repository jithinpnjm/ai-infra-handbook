---
id: "ph-linux-07"
title: "Containers on Linux: namespaces"
sidebar_label: "7. Containers on Linux"
sidebar_position: 7
description: "Namespaces, mount and network namespaces, OverlayFS and what a container runtime does."
---

# Containers on Linux: namespaces

## 1.19 Namespaces: the kernel feature behind containers

### 1. A container is not a kernel object

The Linux kernel has no object called a container. A "container" is user-space tooling (Docker, containerd with runc, Podman, LXC, Enroot) that combines several separate kernel features:

| Feature | What it controls | Chapter |
|---|---|---|
| **Namespaces** | What the process *sees* (processes, mounts, network, hostname, IPC, users, cgroup view, clocks) | this one |
| **cgroups** | What the process may *use* (CPU, memory, I/O, PIDs, devices) | 1.18 |
| **Root filesystem** | Its own `/` (an image unpacked or overlaid, entered with `pivot_root`) | this one |
| **Capabilities, seccomp, LSMs** | What it may *do* (privileged operations, system calls, files by label/profile) | 1.21 |

The closest thing the kernel has to a "container" is `struct nsproxy`, the pointer from each task to its namespaces. Because the kernel is shared, a container starts in milliseconds, uses no guest-kernel memory, has no virtualisation overhead on CPU or memory, and calls the GPU driver natively. The price is real: all containers contend for the same kernel locks, caches and queues (the noisy-neighbour problem), a kernel bug or panic affects every container on the node, guests cannot load their own kernel modules or run a different kernel, and isolation is weaker than hardware virtualisation because the attack surface is the whole system-call interface.

Before you debug a container, decide which of those four pieces is the likely cause.

### 2. The namespace types

![Linux namespaces: pid, net, mnt, uts, ipc, user, cgroup and how containers use them](/img/linux-prelims/38a-namespaces.jpg)

*Figure: namespace types, unshare/nsenter, /proc/PID/ns and how runtimes compose namespaces.*

Two services on one host can both insist on port 80 without noticing each other, thanks to the network namespace. A **namespace** wraps a global system resource so the processes inside see their own isolated copy. Changes made inside are visible only to members. Every process belongs to exactly one namespace of each type, starting with the host's initial ("init") namespaces.

| Namespace | Clone flag | Isolates | Notes |
|---|---|---|---|
| **mnt** | `CLONE_NEWNS` | Mount points (the filesystem tree as seen) | First namespace (2002), hence the odd flag name |
| **pid** | `CLONE_NEWPID` | Process ID numbering and visibility (`/proc` content) | First process is PID 1 inside; nests hierarchically |
| **net** | `CLONE_NEWNET` | Network devices, IP addresses, routes, firewall rules, sockets, ports, `/proc/net` | A new one has only a down `lo` |
| **uts** | `CLONE_NEWUTS` | Hostname and NIS domain name | |
| **ipc** | `CLONE_NEWIPC` | System V IPC objects and POSIX message queues | Shared memory segments (`shmget`) |
| **user** | `CLONE_NEWUSER` | UID/GID number space, capabilities | Root inside can be an unprivileged user outside |
| **cgroup** | `CLONE_NEWCGROUP` | The view of the cgroup hierarchy root | Container sees its own cgroup as `/` |
| **time** | `CLONE_NEWTIME` | `CLOCK_MONOTONIC`/`CLOCK_BOOTTIME` offsets | Linux 5.6+; rarely used |

Three system calls do all the work:

- **`clone(2)`** (and `clone3`) creates a new process, optionally inside new namespaces through `CLONE_NEW*` flags. Runtimes use it to start a container's first process.
- **`unshare(2)`** moves the calling process into new namespaces (for PID namespaces, only its future children enter the new one). The `unshare(1)` command wraps it.
- **`setns(2)`** joins an existing namespace through a file descriptor from `/proc/PID/ns/*`. `nsenter(1)` wraps it, and `docker exec` and `kubectl exec` are essentially "setns into the container's namespaces and exec a program".

A namespace stays alive as long as something refers to it: a process inside it, an open file descriptor to `/proc/PID/ns/xxx`, or a bind mount of that file (how `ip netns` keeps named namespaces under `/run/netns` alive with no process running).

#### Inspecting namespaces

Each `ns` symlink carries an inode number, and two processes showing the same number share a namespace.

```bash
ls -l /proc/$$/ns/                     # symlinks like net:[4026531992]; the number is the namespace inode
lsns                                   # list all namespaces, number of processes, first process
lsns -t net                            # only network namespaces
sudo nsenter -t 1234 -n ip addr        # run `ip addr` in PID 1234's network namespace
sudo nsenter -t 1234 -m -u -i -n -p /bin/sh   # approximately what `docker exec` does
cat /proc/self/uid_map /proc/self/gid_map     # user namespace mappings (section 6)
cat /proc/sys/user/max_user_namespaces        # per-user limits
```

A practical Kubernetes debugging recipe: find the container's host PID (`crictl inspect <id> | grep -i pid` or `docker inspect -f '{{.State.Pid}}'`), then run `nsenter -t PID -n` to use host tools (tcpdump, ss, ethtool) inside the pod's network namespace, even when the image has none of them. Learn to read `/proc/PID/ns` links before you need them during an incident.

### 3. PID namespaces

![PID, user, UTS, IPC, cgroup and time namespaces](/img/linux-prelims/56b-pid-user-uts-ns.jpg)

*Figure: PID and user namespaces, UID mapping, and the smaller namespaces.*

Run `ps` inside a container and the list starts at PID 1. A PID namespace gives its members a private PID numbering, and the first process is always PID 1. Inside, the process sees only itself and its descendants in `/proc` (once `/proc` is mounted from inside). The same process can have a different PID in each namespace: PID 1 in a container may be PID 45982 on the host. A parent namespace sees all descendants, and a child sees nothing above it.

PID 1 is the init of its namespace and follows three special rules:

1. **No default signal actions.** A signal sent from inside reaches PID 1 only if it installed a handler. `SIGKILL` and `SIGSTOP` from inside are ignored. From the parent namespace they still work, which is how `docker stop`, `kubectl delete pod` and the kubelet's `SIGTERM` then `SIGKILL` reach it. The trap: a shell script as PID 1 with no `SIGTERM` handler ignores the request, the runtime waits out the grace period (30 s in Kubernetes), then sends `SIGKILL`, and a training job loses its chance to checkpoint. **Fix:** end the script with `exec python train.py` so the program itself is PID 1 and installs its own handler, or use a tiny init (`tini`, `docker run --init`, `dumb-init`).
2. **Reap zombies.** Orphans are re-parented to PID 1, which must call `wait()`. If it does not, zombies accumulate and can exhaust `pids.max` (chapter 1.18).
3. **When PID 1 exits, the kernel kills every other process in the namespace with `SIGKILL`.** That is why a container dies when its main process dies.

`unshare --pid` affects only children, so add `--fork` if you want the shell itself to be PID 1. `/proc` is a mount too, so mount a fresh one (`unshare --mount-proc`) or `ps` still shows the host's view.

In Kubernetes each pod has a `pause` (infra) container that holds the pod's shared namespaces. With `shareProcessNamespace: true`, all containers share one PID namespace and `pause` runs as PID 1 and reaps zombies. `hostPID: true` puts the pod in the **host** PID namespace, which some profilers need but is a strong security exposure, so check the workload truly needs to see host processes first.

From the host, the same container shell that is PID 1 inside shows up with a much larger real PID. When you debug a container, look at it from the host as well as from inside.

### 4. Mount namespaces, root changes and OverlayFS

![Mount namespaces, OverlayFS and network namespaces](/img/linux-prelims/56a-mount-overlay-netns.jpg)

*Figure: Mount namespaces and OverlayFS build the filesystem; network namespaces and veth pairs build the network.*

#### Mount namespaces and propagation

A new mount namespace begins with a **copy** of its parent's mount table, and later mounts inside do not affect the other namespace. **Propagation flags** on each mount point decide what may cross:

| Flag | Meaning |
|---|---|
| `shared` | Mount/unmount events propagate to and from peer mounts |
| `slave` | Receives events from the master, sends none |
| `private` | No propagation either way |
| `unbindable` | Private and cannot be bind-mounted |

`systemd` makes `/` shared by default, so a naive new mount namespace can leak mounts back to the host. Runtimes therefore remount the root as `rslave` or `rprivate` first (`unshare --propagation private`, `mount --make-rprivate /`). Kubernetes exposes the choice as `mountPropagation`: `HostToContainer` (rslave) lets a pod see mounts created later on the host (CSI drivers rely on it), and `Bidirectional` (rshared) lets the container create mounts visible on the host and needs privileged mode. Inspect with `findmnt -o TARGET,PROPAGATION` or `/proc/self/mountinfo`.

#### OverlayFS: images as layers

A container image is an ordered stack of **read-only layers** (tars of filesystem changes, named by hash). The runtime mounts them with **OverlayFS**, a kernel union filesystem:

- `lowerdir=` one or more read-only directories (image layers), colon-separated, **leftmost topmost**.
- `upperdir=` the read-write layer, empty at first, where all changes land.
- `workdir=` an empty scratch directory on the same filesystem as `upperdir`, used for atomic operations.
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

Four behaviours matter in practice:

1. **Copy-up.** The first write to a file in a lower layer copies the *entire file* into the upper layer (metadata-only changes copy only metadata with `metacopy`). A job that appends to a multi-GB file baked into an image triggers a huge copy that doubles disk use and can fill the node's image storage (`/var/lib/containerd` or `/var/lib/docker`), causing evictions and `NodeNotReady`. Mutable and large data belongs in volumes (bind mounts, `emptyDir`, hostPath, PVCs), which bypass overlay.
2. **Whiteouts.** Deleting a lower file creates a 0/0 character device (or an opaque-directory xattr) in the upper layer. The marker hides the file but the lower data stay on disk, so deleting a file in a later Dockerfile layer does not shrink the image, and a secret baked into a layer and "deleted" later can still be extracted.
3. **Performance.** Metadata-heavy operations (`stat`, `readdir`) cost more through overlay, and random I/O on the image layer is slower than on a raw filesystem. Put package caches in volumes, and mount model weights and datasets instead of copying them into images. The underlying filesystem matters too (overlayfs needs `d_type` support, and XFS needs `ftype=1`).
4. **Sharing.** Containers from the same image share lower-layer files and their page cache, saving memory compared with VMs. Rootless mode uses `fuse-overlayfs` on older kernels (slower), and kernel 5.11+ allows unprivileged overlay mounts inside user namespaces.

Image builds add a layer for each `RUN` or `COPY` step. Habits that follow: combine Dockerfile steps and use multi-stage builds to keep build tools out of the final image, pin base image tags or digests (`latest` is not reproducible), and use the exec form `["python","train.py"]` for `ENTRYPOINT` and `CMD` because they define PID 1. Docker keeps stopped containers and old images by default, so check `docker ps -a`, `docker images` and `docker system df`, and clean with care. Before you size a node's disk, check whether writes land in a volume or the image layer.

#### Reading an overlay mount on the host

Inside a container, `mount` shows the root as an overlay:

```
overlay on / type overlay (rw,relatime,lowerdir=/var/lib/docker/overlay2/l/C3D66CQYRP4SCXWFFY6HHF6X5Z:/var/lib/docker/overlay2/l/K4BLIOMNRROX3SS5GFPB7SFISL,upperdir=/var/lib/docker/overlay2/d064be66.../diff,workdir=/var/lib/docker/overlay2/d064be66.../work)
```

`lowerdir` holds several colon-separated paths, one per build layer, with the base distribution last. `upperdir` sits on top and receives every change the container makes. `workdir` is scratch space the driver uses before writing to the upper directory, and it must be empty when mounted. Rootless Podman uses the FUSE version, so `mount` shows less detail and you inspect the `fuse-overlayfs` processes on the host instead.

### 5. Network namespaces

When a pod's network misbehaves, start in its network namespace. A new one contains only a loopback interface, and it is down: no other devices, routes or firewall rules. Each namespace has its own IP addresses, routing table, ARP table, `iptables`/`nftables` rules, sockets, port space and `/proc/net`, which is why two containers can both listen on port 80. Moving an interface into a namespace removes it from the original.

The standard way to connect a namespace is a **veth pair**, a virtual Ethernet cable with two ends. One end stays in the host namespace and attaches to a **bridge** (`docker0`, `cni0`) or is routed, and the other moves into the container's namespace, is renamed `eth0` and gets an address. Traffic leaving the host is usually **NAT**ed (masqueraded), and published ports use DNAT rules. Wiring it by hand on a disposable host:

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

Variants you will meet:

- **Kubernetes pod networking**: all containers in a pod share one network namespace, created by the pause container. A CNI plugin (Calico, Cilium, Flannel) creates the veth, assigns the pod IP and installs routes or tunnels. `hostNetwork: true` puts the pod in the *host's* namespace (no isolation), used by node agents and some performance-sensitive jobs.
- **Docker modes**: `bridge` (default), `host`, `none`, `container:<id>` (join another container's namespace), and `macvlan`/`ipvlan` (an address directly on the physical network).
- **Rootless Podman** cannot create veth pairs without privilege, so it uses a user-space TCP/IP stack (`slirp4netns`, `pasta`) with lower throughput.
- **High-performance fabrics**: SR-IOV virtual functions or RDMA devices can move into a container's namespace (Multus, SR-IOV CNI, `rdma-shared-device-plugin`). `hostNetwork` is often used with NCCL over InfiniBand to avoid NAT and the CNI path.
- **Tracing**: run `ss`, `tcpdump` and `ethtool` from the host with `nsenter -t PID -n` or `ip netns exec`.

### 6. User namespaces, UID mapping and rootless containers

A user namespace has its own UID and GID number space and its own capability set. The kernel keeps the mapping in `/proc/PID/uid_map` and `gid_map` as triplets `inside_start outside_start length`. Root (UID 0) inside can be UID 100000 on the host, so even if it escapes it is an unprivileged user outside. Inside, root has capabilities only over resources the namespace owns (it can mount in its own mount namespace and configure its own network namespace) but no real power over the host. An unprivileged user can therefore create a user namespace and, inside it, other namespaces. This is the basis of **rootless containers** (Podman, rootless Docker, Enroot, Apptainer in user-namespace mode).

```bash
unshare --user --map-root-user bash        # become "root" inside, mapped to your UID outside
id; cat /proc/self/uid_map                 # uid 0 inside = your uid outside
touch /root-owned 2>&1                     # no real privilege: fails on host-owned paths
exit
cat /etc/subuid /etc/subgid                # subordinate ID ranges allotted to each user (newuidmap/newgidmap)
```

The trade-off on HPC and AI clusters: files on shared storage (NFS, Lustre, GPFS, BeeGFS) are owned by real UIDs, so ID-mapped access can break ownership, permissions and quotas in ways that are hard to spot from inside the container. Support for ID-mapped mounts (5.12+) varies. That is why many clusters run containers as the real user (Enroot and Pyxis, Apptainer's setuid or fakeroot modes), or run privileged containers with AppArmor, SELinux and seccomp (chapter 1.21) instead of remapping. Kubernetes support (`hostUsers: false`) is newer and behind a feature gate. User namespaces also enlarge the kernel attack surface, and some distributions restrict unprivileged creation (`kernel.unprivileged_userns_clone`, or an AppArmor restriction on recent Ubuntu). Before moving a workload to rootless mode, check who owns its data on shared storage.

### 7. UTS, IPC, cgroup and time namespaces

A PyTorch job crashes with a bus error and its logs say nothing about memory: a common cause is the IPC namespace and the size of `/dev/shm`.

- **UTS**: the container has its own hostname (Kubernetes sets it to the pod name). BPF tools can use the UTS nodename as a convenient container identifier.
- **IPC**: System V shared memory, semaphores and message queues (and POSIX message queues) are namespaced. All containers in a pod share the IPC namespace by default, and `hostIPC: true` joins the host's. NCCL, MPI and PyTorch `DataLoader` workers use shared memory heavily, via `/dev/shm`, a tmpfs that **Docker defaults to 64 MiB**, a classic cause of "bus error" crashes. Raise it with `--shm-size`, `--ipc=host`, or an `emptyDir` with `medium: Memory`. MPI ranks in separate pods on the same node fall back to network paths because they do not share IPC.
- **Cgroup namespace**: `/proc/self/cgroup` and `/sys/fs/cgroup` show the container's cgroup as the root (`0::/`), hiding the host layout. It changes the *view*, not the limits (chapter 1.18).
- **Time namespace**: per-container offsets for the monotonic and boot clocks (not wall time), used by CRIU checkpoint and restore.

When a PyTorch job crashes on shared memory, check the size of `/dev/shm` before changing the code.

### 8. Putting it together: what a runtime does

![Container runtime flow, observing and failure modes](/img/linux-prelims/56c-runtime-observe-failures.jpg)

*Figure: What a runtime does, how to observe containers from the host, and how they fail.*

The chain: `kubelet` calls `containerd` through CRI. `containerd` unpacks the image layers into an OverlayFS snapshot and starts `containerd-shim`. The shim runs `runc` with the OCI bundle (`config.json` plus `rootfs`). `runc` calls `clone(CLONE_NEW*)`, sets up cgroups, mounts, `pivot_root`, capabilities and seccomp, then `execve()`s the entrypoint as PID 1 and exits. The shim stays as parent, keeping stdio and exit status so containerd can restart without killing the containers.

The OCI `config.json` lists every namespace, mount, capability, cgroup path and hook. `runc spec` generates a template, and reading a real container's `config.json` is the best way to learn what your platform configures. When a container fails at start, look at the step that failed, not only the final error.

### 10. Observing containers (and the traps)

Containers hide some information and distort the rest:

- **Tools inside a container often show host data.** `top`, `uptime` and load average, `mpstat`, `vmstat`, `free` and `iostat` all report the host, because `/proc` and `/sys` statistics are not namespaced (`/proc/cpuinfo`, `/proc/meminfo`, `/proc/stat` describe the whole machine). Per-process tools (`ps`, `pidstat`) are filtered by the PID namespace. For a container's true usage and limits, read its cgroup files: `cpu.stat`, `memory.current`, `memory.events`, `io.stat` and PSI (chapter 1.18). `lxcfs` can present cgroup-aware `/proc` files.
- **Limits are hit first.** Software resource-control limits are reached long before hardware limits, and tools like `top` and `iostat` are blind to them, so check cgroup limits and throttling before blaming hardware.
- **From the host, everything is visible.** Container processes appear in the host's `ps` with host PIDs. Map a PID to its container through `/proc/PID/cgroup` (the container ID appears in the path), or use `crictl ps`, `docker ps`, `nsenter`. The kernel has no container ID of its own, and BPF tools use the cgroup ID or UTS nodename.
- **Tracing from inside is mostly blocked.** `perf`, `bpftrace` and `strace` need capabilities (`SYS_ADMIN`, `PERFMON`, `BPF`, `SYS_PTRACE`), and container seccomp profiles block `perf_event_open`, `bpf` and `ptrace` by default. Trace from the host, or use ephemeral debug containers (`kubectl debug`) that share the target's PID namespace.
- **Noisy neighbours.** Contention on shared kernel resources (dentry cache, locks, interrupts, CPU caches) can slow a container with no limit hit, and diagnosing it needs host-side tools.

### 13. Failure modes and diagnosis

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Pod ignores `SIGTERM`, killed after 30 s, no checkpoint | Shell wrapper or non-handling program is PID 1 | `exec` in entrypoint, `tini`/`--init`, handle `SIGTERM` in the program; raise `terminationGracePeriodSeconds` for large checkpoints |
| Zombie processes pile up, `fork: retry` | PID 1 does not reap; `pids.max` reached | Use an init; check `ps -eo stat \| grep Z`, `cgroup pids.current` |
| `free`/`nproc` show host values, app oversizes thread pools | `/proc` not namespaced | Read cgroup limits; set thread counts explicitly; `lxcfs` |
| PyTorch "bus error" / DataLoader hangs in container | `/dev/shm` too small (64 MiB default in Docker) | `--shm-size`, `--ipc=host`, memory-backed `emptyDir` |
| Cannot see new host mounts inside container | Mount propagation `private` | Use `HostToContainer` (`rslave`) |
| Node disk full under `/var/lib/containerd` | Large writes to writable layer, stopped containers, unused images, logs | `crictl images`, `du`, move data to volumes, image GC thresholds, log rotation |
| Same image works as root, fails as non-root | UID mapping, file ownership of volumes | `id` inside vs outside, `fsGroup`, user namespace mappings, `/etc/subuid` |
| `Operation not permitted` for `mount`, `ip`, `sysctl` | Missing capability or seccomp/LSM block | Chapter 1.21; do not "fix" with `--privileged` without review |
| `nvidia-smi` fails inside container: "driver/library version mismatch" | Container has its own libcuda not matching the host driver, or toolkit hook missing | Let the toolkit inject host driver libs; do not bake driver libs into images |
| GPU visible on host, not in container | Device nodes missing / devices cgroup denies / runtime not configured | `ls -l /dev/nvidia*` in container, runtime class, CDI spec, cgroup driver match (1.18) |
| Pod-to-pod traffic works across nodes but not on the same node (or vice versa) | CNI, bridge netfilter, MTU, hairpin | `nsenter -t PID -n ip route; ss; tcpdump`, check `br_netfilter` sysctls |
| `Cannot create user namespace` | Disabled by policy/sysctl, `user.max_user_namespaces=0` | Distribution policy; AppArmor restriction on Ubuntu |
| Mount leaks onto the host | Shared propagation on root | `--make-rprivate`; verify with `findmnt -o PROPAGATION` |

When you cannot tell where to start, work through five questions top-down and stop at the first that explains the symptom:

1. Can the process start at all? (image pull, rootfs, entrypoint exit code, `crictl ps -a`, `kubectl describe pod`, events)
2. Are any limits hit? (cgroup `memory.events`, `cpu.stat` throttling, `pids`)
3. What does the container see (mounts, network, user, devices)?
4. What does the host see for the same PID? (`nsenter`, host-side `strace` and `perf`)
5. What does the container share with its neighbours (kernel, devices, NIC, disks)?

### 15. Common mistakes

- Believing a container has its own kernel, or is a security boundary equal to a VM.
- Trusting `top`, `free`, `/proc/cpuinfo` or `nproc` inside a container (they show the host).
- A shell script as PID 1 without `exec` or an init, which loses signals and zombie reaping.
- Writing datasets, checkpoints or caches into the image layer. Deleting a file in a later layer does not remove a secret or shrink the image.
- Running `--privileged`, `hostPID`, `hostNetwork` or `hostIPC` casually to make something work.
- Expecting two cooperating MPI or NCCL workers in different pods to share memory.
- Remapping user namespaces without considering ownership on shared storage.
- Baking driver libraries into images, when the runtime should inject them from the host.

### 16. Interview angles

- "What is a container, at the kernel level?" Namespaces plus cgroups, a rootfs, and capabilities and seccomp, all on a shared kernel. There is no kernel object.
- "How does `kubectl exec` work?" A CRI call goes to the runtime, which uses `setns` to enter the container's namespaces, then execs the program.
- "Why does my container ignore SIGTERM?" PID 1 semantics.
- "Explain container networking on a node." A namespace, a veth pair, a bridge, and NAT or CNI. A pod shares one network namespace.
- "Containers versus VMs for multi-tenant GPU cloud?" Isolation, GPU passthrough, noisy neighbours, Kata or KubeVirt, and MIG.
- "What does OverlayFS do and what is copy-up?"
- "What does `hostNetwork: true` change for NCCL over InfiniBand?"
- "What are user namespaces good for, and why are they hard on HPC storage?"

### Checkpoint questions (20)

<details>
<summary>1. Is there a "container" object in the Linux kernel, and how do namespaces and cgroups divide the work?</summary>

No. The closest structure is `struct nsproxy`, which points to a task's namespaces. A container is an ordinary process tree. Namespaces limit what it can see, cgroups limit what it can use, a root filesystem (`OverlayFS` plus `pivot_root`) gives it its own `/`, and capabilities, seccomp and LSMs limit what it can do. All of it runs on the one host kernel.
</details>

<details>
<summary>2. Name the eight Linux namespace types, their `CLONE_NEW*` flags, and what each isolates.</summary>

`mnt` (`CLONE_NEWNS`): mount table. `pid` (`CLONE_NEWPID`): process ID numbering. `net` (`CLONE_NEWNET`): devices, IPs, routes, firewall rules, sockets. `uts` (`CLONE_NEWUTS`): hostname and NIS domain. `ipc` (`CLONE_NEWIPC`): SysV IPC and POSIX message queues. `user` (`CLONE_NEWUSER`): UID/GID space and capabilities. `cgroup` (`CLONE_NEWCGROUP`): root view of `/sys/fs/cgroup`. `time` (`CLONE_NEWTIME`, Linux 5.6+): `CLOCK_MONOTONIC` and `CLOCK_BOOTTIME` offsets.
</details>

<details>
<summary>3. Contrast the three namespace system calls `clone(2)`, `unshare(2)`, and `setns(2)`.</summary>

`clone(2)` creates a child directly in new namespaces (`CLONE_NEW*`). `unshare(2)` moves the calling process into new namespaces (except `CLONE_NEWPID`, where only later children enter). `setns(2)` joins an existing namespace through an open file descriptor to `/proc/PID/ns/*`; `nsenter`, `docker exec` and `kubectl exec` use it.
</details>

<details>
<summary>4. How do you inspect which namespaces a process belongs to, and what keeps a namespace alive when all its processes exit?</summary>

Read the `/proc/PID/ns/*` symlinks (`net:[4026531992]`; matching inodes mean the same namespace) or run `lsns -p PID`. A namespace stays alive while a process is in it, while a process holds an open descriptor to `/proc/PID/ns/*`, or while the namespace file is bind-mounted (as `ip netns add` does under `/run/netns/`).
</details>

<details>
<summary>5. What three special rules apply to `PID 1` inside a PID namespace?</summary>

First, PID 1 has no default signal actions: signals are ignored unless it installs a handler, and `SIGKILL`/`SIGSTOP` from inside are ignored (from the parent or host namespace `SIGKILL` still works). Second, it must reap orphans, which are re-parented to it, or zombies pile up. Third, when PID 1 exits, the kernel sends `SIGKILL` to every remaining process in the namespace.
</details>

<details>
<summary>6. Why does a training container started with `ENTRYPOINT ["/bin/sh", "-c", "python train.py"]` ignore `SIGTERM` on `kubectl delete pod`, and how do you fix it?</summary>

`/bin/sh` becomes PID 1 and does not forward `SIGTERM` to its child, and does not exit on it either. After `terminationGracePeriodSeconds` (default `30 s`) the kubelet sends `SIGKILL` and the job dies without a checkpoint. Use the exec form `ENTRYPOINT ["python", "train.py"]`, or end a wrapper script with `exec python train.py`, or run `tini` or `--init` as PID 1.
</details>

<details>
<summary>7. Why must `unshare --pid` be combined with `--fork` and `--mount-proc`?</summary>

`unshare(CLONE_NEWPID)` places only future children in the new PID namespace, so `--fork` makes a child shell that becomes PID 1. `ps` and `top` read `/proc`, so you also need a fresh `proc` mount (`--mount-proc`, which implies a new mount namespace). Without it `ps` still lists the host.
</details>

<details>
<summary>8. Explain mount propagation modes (`shared`, `slave`, `private`, `unbindable`) and when Kubernetes needs `HostToContainer` (`rslave`).</summary>

`shared` propagates events both ways between peers, `slave` only receives from its master, `private` isolates in both directions, `unbindable` is private and cannot be bind-mounted. Runtimes default container mounts to `rprivate` or `rslave` so they never leak to the host. Kubernetes CSI plugins use `HostToContainer` (`rslave`) so volumes mounted on the host later appear inside running containers.
</details>

<details>
<summary>9. Why do container runtimes use `pivot_root(2)` instead of `chroot(2)`?</summary>

`chroot(2)` only changes the root for path lookups, so the host filesystem stays mounted and reachable through open directory descriptors or `fchdir` tricks. `pivot_root(2)`, inside a private mount namespace, swaps the root mount to the container's rootfs, and the old host root can then be unmounted and detached completely.
</details>

<details>
<summary>10. How does `OverlayFS` combine `lowerdir`, `upperdir`, and `workdir` into `merged`, and in what order are multiple `lowerdir` layers stacked?</summary>

`lowerdir` holds read-only image layers separated by colons, with the leftmost topmost (`lowerdir=layer3:layer2:layer1`). `upperdir` is the writable container layer where every change goes. `workdir` is an empty directory on the same filesystem as `upperdir`, used for atomic staging. `merged` presents the unified `/`.
</details>

<details>
<summary>11. What are `OverlayFS` copy-up and whiteouts, and why does deleting a file in a later `Dockerfile` `RUN` step not reduce image size or remove secrets?</summary>

Copy-up: the first write to a lower-layer file copies the entire file into `upperdir`, so modifying a multi-GB file baked into an image doubles disk use and stalls I/O. A whiteout: deleting a lower-layer file creates a `0, 0` character device in `upperdir` that hides the name in `merged`, but the bytes stay in the read-only lower layer. So deleting in a later step neither shrinks the image nor removes a secret.
</details>

<details>
<summary>12. How does a `veth` pair and host bridge wire up a container's network namespace, and how do you run host `tcpdump` or `ss` inside a minimal container that lacks networking tools?</summary>

A `veth` pair is a virtual patch cable. One end (`eth0`) moves into the container's network namespace with `ip link set ... netns`, and the host end attaches to a bridge (`docker0`, `cni0`) with NAT rules from `iptables` or `nftables`. For a minimal container, find its host PID (`crictl inspect` or `docker inspect -f '{{.State.Pid}}'`), then run `sudo nsenter -t <PID> -n tcpdump -ni eth0` or `ss -tlnp`.
</details>

<details>
<summary>13. Which namespaces do containers inside the same Kubernetes Pod share, and what do `hostNetwork: true`, `hostPID: true`, and `hostIPC: true` do?</summary>

By default they share the `pause` (sandbox) container's `net`, `ipc` and `uts` namespaces. The `pid` namespace is shared only with `shareProcessNamespace: true`. Each container keeps its own `mnt` namespace for its image rootfs. The three `host*` settings place the pod in the host's matching namespace.
</details>

<details>
<summary>14. How do user namespaces (`CLONE_NEWUSER`) and `/proc/PID/uid_map` enable rootless containers, and why are they problematic on shared HPC filesystems?</summary>

`/proc/PID/uid_map` maps container UIDs to unprivileged host UIDs (`0 100000 65536` sends container root to host UID 100000), and the process holds capabilities only over resources its user namespace owns. On shared HPC filesystems (`NFS`, `Lustre`, `GPFS`, `BeeGFS`) files carry the user's real cluster UID, so remapped subordinate UIDs fail permission and quota checks. That is why `Enroot`/`Pyxis` and `Apptainer` map the user's real UID instead.
</details>

<details>
<summary>15. Why do PyTorch `DataLoader` workers and `NCCL` often crash with `Bus error` (`SIGBUS`) inside Docker containers, and how do you fix it?</summary>

`DataLoader` queues and NCCL intra-node SHM channels put shared memory in `/dev/shm`, a `tmpfs` that Docker caps at `64 MiB` by default. When a batch is larger, writes into the `mmap`ed file hit `SIGBUS`. Fix with `--shm-size=16g` or `--ipc=host`, or in Kubernetes mount an `emptyDir` with `medium: Memory` at `/dev/shm`.
</details>

<details>
<summary>16. Trace the hand-off between `kubelet`/`docker`, `containerd`, `containerd-shim`, and `runc` when starting a container.</summary>

`kubelet` calls `containerd` through CRI. `containerd` unpacks the image layers into an OverlayFS snapshot and starts `containerd-shim`, which runs `runc` with the OCI bundle (`config.json` plus `rootfs`). `runc` calls `clone(CLONE_NEW*)`, sets up cgroups, mounts, `pivot_root`, capabilities and seccomp, then `execve()`s the entrypoint as PID 1 and exits. The shim stays as parent, supervising stdio and exit status.
</details>

<details>
<summary>17. Compare hardware VMs (`KVM`/`QEMU`), OS containers (`runc`), MicroVMs (`Firecracker`/`Kata`), and user-space kernels (`gVisor`).</summary>

Hardware VMs run a full guest kernel with strong hardware isolation (VT-x/EPT) and support VFIO GPU passthrough, at the cost of seconds of boot and hundreds of MiB of RAM. OS containers share the host kernel, start in milliseconds, add near-zero memory overhead and reach `/dev/nvidia*` at native speed, but expose the host's syscall surface. MicroVMs (Firecracker, Kata) boot a minimal guest kernel in ~100–200 ms with hardware isolation. gVisor intercepts container syscalls in a user-space Go kernel.
</details>

<details>
<summary>18. Why do `top`, `free`, `vmstat`, `iostat`, and `nproc` lie when run inside a container, and what should you read instead?</summary>

`/proc/meminfo`, `/proc/cpuinfo`, `/proc/stat` and `/proc/diskstats` are not namespaced, so these tools show the whole host (CPUs, RAM, load, disk I/O). Read the container's cgroup files instead (`/sys/fs/cgroup/cpu.max`, `cpu.stat`, `memory.current`, `memory.max`, `memory.events`, `io.stat`, `*.pressure`), or mount `lxcfs`.
</details>

<details>
<summary>19. What three actions must a container runtime (`nvidia-container-toolkit` / CDI) take to give a container access to a GPU, and why must you never bake `libcuda.so.1` into an image?</summary>

It exposes `/dev/nvidia0..N`, `/dev/nvidiactl`, `/dev/nvidia-uvm` and `/dev/nvidia-caps/*` in the container's mount namespace, allows those major and minor numbers in the container's devices cgroup, and bind-mounts the host's user-space driver libraries (`libcuda.so.1`, `libnvidia-ml.so.1`) and `nvidia-smi`. An image with its own `libcuda.so.1` causes a `driver/library version mismatch` on any host whose kernel driver differs.
</details>

<details>
<summary>20. How do Python `venv` / `conda` environments (`test-venv/bin/activate`) and HPC runtimes (`Enroot` + `Pyxis`) differ from Docker?</summary>

A `venv` only changes user-space paths (`PATH`, `VIRTUAL_ENV`, `sys.path`), with no namespace or cgroup isolation. Enroot with Pyxis (`srun --container-image=...`) is NVIDIA's daemonless HPC container runtime: it unpacks OCI images into squashfs trees and uses unprivileged user and mount namespaces, running as the job's real UID inside Slurm's job cgroup.
</details>
