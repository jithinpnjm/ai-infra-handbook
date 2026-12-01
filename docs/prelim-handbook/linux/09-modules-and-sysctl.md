---
id: "ph-linux-09"
title: "Kernel modules and sysctl"
sidebar_label: "9. Modules and sysctl"
sidebar_position: 9
description: "Kernel modules, DKMS, and how sysctl parameters are read, set and made persistent."
---

# Kernel modules and sysctl

## Interview quick pass

**Kernel modules (30 sec).** A module extends the running kernel without rebuilding it. Check the running kernel version, module presence, dependency and signature state before loading or unloading. Out-of-tree drivers often use DKMS to rebuild for each installed kernel; kernel upgrades can therefore break GPU or NIC drivers if headers, build tools or signing are missing.

**sysctl (30 sec).** `sysctl` exposes runtime kernel parameters, commonly backed by `/proc/sys`. Use `sysctl -a` to inspect, `sysctl -w key=value` for a temporary change, and a managed file under `/etc/sysctl.d/` plus `sysctl --system` for persistence. Validate the workload and rollback path; do not copy generic tuning bundles blindly.

**Useful checks:** `uname -r`, `lsmod`, `modinfo nvidia`, `modprobe -n -v MODULE`, `dmesg -T | tail -100`, `sysctl key`, `sysctl --system`.


## 1.22 Kernel modules, DKMS and sysctl tuning for GPU nodes

### 1. What a kernel module is

![Kernel modules, DKMS and sysctl: lifecycle, persistent config and tuning](/img/linux-prelims/36a-modules-sysctl.jpg)

*Figure: module lifecycle, modprobe, DKMS failures, persistent config and sysctl families.*

Suppose a CUDA job fails at startup because the NVIDIA driver is missing from the running kernel. Before you can chase that down, you need one plain idea: what a kernel module is, and where it runs.

The Linux kernel is **monolithic**. That means it runs as one program in one address space, not as a set of small servers that talk to each other. It can still be **extended at run time** with **loadable kernel modules**, which are files ending in `.ko`, short for "kernel object". A module holds drivers for devices, filesystems and network protocols, or any other code that does not need to be compiled in. Picture the kernel as a house whose walls are already built, and a module as a room you slide into the frame while the lights are on. A module runs in kernel mode with full privilege. A bug in it can crash the machine, and a malicious module can take over the machine. That risk is why each module is tied to the exact kernel it was built for, and why Secure Boot and signing exist.

The following facts explain how modules fail, and why.

- **Module files live under `/lib/modules/<kernel-release>/`**, where the release comes from `uname -r`. They are organised by subsystem, under `kernel/drivers/...`, and by origin, under `extra/`, `updates/`, `weak-updates/` and `updates/dkms/`. Each kernel version has its own tree, so a new kernel without rebuilt modules has no NVIDIA driver at all.
- **`vermagic`**, short for version magic, is a string embedded in the module. It records the kernel release and the key build options, and you can read it with `modinfo nvidia | grep vermagic`. A mismatch gives `insmod: ERROR: could not insert module: Invalid module format`. Some distributions guarantee a stable internal ABI within a major release, and RHEL's **kABI** whitelist is the best-known example. Modules built for one minor kernel can then load in later ones, through `weak-updates` symlinks. Debian and Ubuntu make no such promise, so their modules are rebuilt for each kernel.
- **Symbol resolution.** Modules call functions exported by the kernel or by other modules. `modprobe` resolves **dependencies** from `modules.dep`, which **`depmod`** generates, and it loads the prerequisites first. The message "Unknown symbol in module" means a dependency is missing, or the kernel does not export the symbol. This often happens when the kernel changed and the module did not.
- **Licence taint.** Proprietary modules *taint* the kernel, and you can check the flag with `cat /proc/sys/kernel/tainted`. Kernel developers decline to debug tainted kernels. NVIDIA's **open kernel modules** are dual MIT/GPL, so they avoid the proprietary taint for the kernel-side code. The user-space libraries remain proprietary.
- **Loading mechanisms.** The kernel loads modules in four ways. It loads them on demand when hardware appears, because udev matches the device's `modalias` and runs `modprobe`. It loads them at boot from `/etc/modules-load.d/*.conf` through `systemd-modules-load.service`. It loads storage and boot-critical drivers from the **initramfs**. And you can load them yourself with `modprobe`. One more path exists inside the kernel itself: `request_module()` is how the kernel asks for a module, such as a filesystem type or a network protocol.

If a driver seems missing, check first that a module exists for the kernel you are running.

### 2. Working with modules

When a node misbehaves, the module list is usually the first place to look, because it tells you what is actually loaded. The commands below show what is loaded, what a module expects, and what the kernel says about it.

```bash
uname -r ; ls /lib/modules/                       # running kernel and kernels with module trees
lsmod | head                                      # Module  Size  Used by  (reads /proc/modules)
lsmod | grep -E '^(nvidia|nouveau|mlx5|ib_)'       
modinfo nvidia                                    # filename, version, license, depends, vermagic, signer, sig_key, parm: options
modinfo -p nvidia                                 # only parameters
modinfo -F vermagic nvidia ; modinfo -F signer nvidia
sudo modprobe nvidia                              # load with dependencies (needs depmod data)
sudo modprobe -r nvidia_uvm                       # unload (and unused dependencies); fails if "in use"
sudo insmod /path/foo.ko ; sudo rmmod foo         # low level: no dependency handling, full path
sudo depmod -a                                    # rebuild modules.dep etc. after installing modules
modprobe --show-depends nvidia                    # what would be loaded
ls /sys/module/nvidia/parameters ; cat /sys/module/nvidia/version
cat /sys/module/nvidia/refcnt ; ls /sys/module/nvidia/holders
journalctl -k | grep -iE 'nvidia|NVRM|nouveau' ; dmesg --level=err,warn | tail -30
cat /proc/sys/kernel/tainted ; cat /proc/modules | head -3
```

#### Configuring modules persistently

Two kinds of file keep a module loaded at boot and set its options. The first lists what to load. The second sets how it loads.

```ini
# /etc/modules-load.d/gpu.conf        -> loaded early at boot by systemd-modules-load
nvidia
nvidia_uvm
nvidia_peermem
```

```ini
# /etc/modprobe.d/nvidia.conf          -> options and policy, read by modprobe
options nvidia NVreg_EnableGpuFirmware=1          # example parameter names are driver-version specific: check modinfo -p
options nvidia NVreg_PreserveVideoMemoryAllocations=1
blacklist nouveau                                  # stop the open-source nouveau driver binding the GPU
options nouveau modeset=0
install nvidia-peermem /sbin/modprobe --ignore-install nvidia-peermem   # 'install' lines can run commands on load
alias char-major-195* nvidia
```

- **`blacklist`** only stops automatic loading that goes through aliases. An explicit `modprobe nouveau`, or another module that depends on it, can still load it. The stronger form is `install nouveau /bin/false`. For the NVIDIA driver, nouveau must be gone before the NVIDIA module loads. The **initramfs** must also be rebuilt, with `update-initramfs -u` or `dracut -f`, so that early boot honours the blacklist.
- You can also set module parameters on the kernel command line. Parameters such as `nvidia.NVreg_...=1`, `module_blacklist=nouveau` and `modprobe.blacklist=nouveau` take effect before userspace starts. That makes them the most reliable way to enforce early-boot behaviour, as chapter 1.14 explains.
- To see what actually applies, run `sudo modprobe -c | grep -i nvidia` for the merged effective configuration. Then run `systemd-analyze cat-config modprobe.d` to see where each line came from.
- Modules needed to mount the root filesystem, or to reach the network during boot, must sit in the **initramfs**. Check them with `lsinitrd` on dracut systems, or with `lsinitramfs /boot/initrd.img-$(uname -r)` on Debian and Ubuntu. A missing module produces "cannot mount root", or a node that never reaches the network on PXE or NFS-root boots.

#### Why unloading fails and what to do

You will see `rmmod: ERROR: Module nvidia is in use` when a driver refuses to unload. That message means references still exist, and they come from two places. Some are user-space processes that hold `/dev/nvidia*`: training jobs, the DCGM host engine `nv-hostengine`, `nvidia-persistenced`, `nvidia-fabricmanager`, `dcgm-exporter`, `gpu-operator` pods, X or Wayland, and `nvidia-smi dmon`. Others are dependent modules: `nvidia_uvm`, `nvidia_modeset`, `nvidia_drm` and `nvidia_peermem`.

To find the holders, run `sudo lsof /dev/nvidia*` and `sudo fuser -v /dev/nvidia*`, then check `/sys/module/nvidia/holders` and `lsmod | grep nvidia`. Stop the services in dependency order: workloads, exporters, DCGM, fabric manager, and the persistence daemon. Unload the dependent modules first with `rmmod nvidia_drm nvidia_modeset nvidia_uvm nvidia`, and then load the new version. In Kubernetes, the GPU Operator's driver container performs this sequence. Cordon and drain the node first, so that you do not kill jobs.

Drain the node before you unload anything.

### 3. Out-of-tree modules: DKMS

This is the mechanism behind the failure that opens the chapter. A kernel update lands, the node reboots, and the driver no longer matches the kernel that just booted. Distributions ship modules built for their own kernels, and those are the ones the distribution supports. Third-party drivers sit outside that set. NVIDIA is one, and so are Mellanox OFED, ZFS, VirtualBox and vendor RAID cards. Such drivers are called **out-of-tree**, and you must build them against the headers of every kernel you run. Picture a driver as a piece of furniture cut to fit one room. Change the room, and you cut the furniture again.

**DKMS**, which stands for Dynamic Kernel Module Support, automates that rebuild. The module source lives under `/usr/src/<name>-<version>/` with a `dkms.conf` file. Hooks run when a kernel is installed, and on some distributions a boot service runs them as well. The hooks compile the module for that kernel and install it into `/lib/modules/<kver>/updates/dkms/`.

```bash
dkms status                                       # nvidia/550.xx, 6.8.0-45-generic, x86_64: installed
sudo dkms build   -m nvidia -v 550.xx -k $(uname -r)
sudo dkms install -m nvidia -v 550.xx -k $(uname -r)
sudo dkms remove  -m nvidia -v 550.xx --all
cat /var/lib/dkms/nvidia/550.xx/$(uname -r)/x86_64/log/make.log      # build failures are explained here
dpkg -l | grep -E 'linux-headers|linux-image'   ;   rpm -q kernel-devel kernel-headers      # headers must match the kernel
gcc --version ; cat /proc/version                  # compiler used for kernel vs module
```

Start with `dkms status`. If a build failed, the `make.log` file says why, in the compiler's own words. The last two lines of the block check the headers and the compilers, because both must match the kernel.

One term appears from here on. The **kernel ABI**, or application binary interface, is the set of internal functions and data layouts a module is compiled against. Kernel developers may change it in any release. Some distributions, such as RHEL and its relatives, promise a stable subset called **kABI** for the whole life of a major release. A module built against that subset keeps loading after minor kernel updates, and the kernel tooling, called weak-updates, links it into each new kernel's tree. Without that promise, every new kernel needs a module build of its own.

Six groups cover most DKMS failures. They are listed roughly in the order they happen, and you should check for them in that order.

1. **Missing or mismatched headers.** If `linux-headers-$(uname -r)` or `kernel-devel-$(uname -r)` is not installed, or is newer than the installed kernel, the build cannot start.
2. **Compiler drift.** The kernel was built with GCC *N*, and the module must be compatible with that build, which kernels check for. A different default compiler on the node breaks the build.
3. **Kernel API change.** A very new kernel can be paired with an old driver that does not support its internal APIs. The compile errors appear in `make.log`. The fix is to choose a supported driver and kernel pair, not to patch the source.
4. **Secure Boot.** The build succeeds, but the load fails because the module is unsigned. Section 5 takes that case apart.
5. **Build timing and load.** When thousands of nodes compile at once, the CPU spikes and node readiness slows. Builds also need network access for headers, and disk space in `/usr/src` and `/var/lib/dkms`.
6. **Partial upgrade.** A new kernel is installed, DKMS fails without a clear error, and the reboot lands in the new kernel with no GPU driver. Always verify `dkms status` for the *target* kernel **before** you reboot.

### 6. sysctl and kernel parameters

Two situations catch people out here. In the first, a node was tuned by hand last month, it behaved perfectly, and after a reboot the tuning is gone. In the second, a setting was written into a file at boot and did nothing at all, because the kernel key it targets only exists once a certain module is loaded. Both are cheap to prevent once you know the mechanism.

#### Mechanics

`sysctl` reads and writes **kernel parameters** exposed under `/proc/sys`. The dotted name maps to a path, so `vm.swappiness` ↔ `/proc/sys/vm/swappiness`. Changes made with `sysctl -w` are **runtime only**, and that is the trap. The new value works until the next reboot, then it quietly disappears. To keep a change, write it to a file in `/etc/sysctl.d/NN-name.conf`. Those files are read in lexical order by `systemd-sysctl.service`, and later files win. `/etc/sysctl.conf` is also read, and the distribution defaults live in `/usr/lib/sysctl.d`.

```bash
sysctl -a | wc -l ; sysctl vm.swappiness ; cat /proc/sys/vm/swappiness
sudo sysctl -w KEY=VALUE                         # temporary example: use only a measured, validated setting
echo 'KEY = VALUE' | sudo tee /etc/sysctl.d/90-site.conf ; sudo sysctl --system   # reload files; inspect the reported source/value
sysctl -a -r '^net\.ipv4\.tcp_.*mem'                 # regex filter
systemd-analyze cat-config sysctl.d                  # merged view with sources (newer systemd)
ls /proc/sys ; sysctl -n kernel.osrelease
# per-interface keys are dynamic: net.ipv4.conf.<iface>.rp_filter; per-namespace keys differ inside containers
# boot-time parameters are separate: cat /proc/cmdline  (GRUB: chapter 1.14)
```

Order matters, and this is where a tuned file can fail without telling you. Some parameters exist only after a module is loaded, and the `net.netfilter.*` and `net.bridge.*` keys need `br_netfilter`. A sysctl file applied before that module loads may not take effect; inspect `systemd-sysctl` logs for the missing key. Fix it by loading the module earlier through `modules-load.d`, or by applying the settings with a service that runs after the module.

Many sysctls are **namespaced**. Network keys are per net namespace, and `kernel.shm*` and `fs.mqueue.*` are per IPC namespace. Containers can set only the "safe" namespaced keys, and Kubernetes uses `securityContext.sysctls` with `--allowed-unsafe-sysctls` for the rest. Node-level values are the defaults that containers inherit.

Change one thing at a time, measure the result, and record the reason in the file comments. Configuration management, such as the Ansible `sysctl` module, applies the values consistently.

#### Applying settings as code

Keep the values in configuration management, so every node you manage gets the same ones. The Ansible task below writes them to a drop-in file and reloads it.

```yaml
# Ansible (roles/gpu_node/tasks/sysctl.yml)
- name: GPU node sysctls
  ansible.posix.sysctl:
    name: "{{ item.key }}"
    value: "{{ item.value }}"
    sysctl_file: /etc/sysctl.d/90-gpu-node.conf
    sysctl_set: true
    state: present
    reload: true
  loop: "{{ gpu_node_sysctls | dict2items }}"
```

If you set limits only in the login shell, services will not see them, so set the defaults in systemd.

```ini
# /etc/systemd/system.conf.d/limits.conf  (limits for systemd services; PAM limits.d is for login sessions)
[Manager]
DefaultLimitNOFILE=1048576
DefaultLimitMEMLOCK=infinity
```

Locked memory matters for pinned memory and RDMA, which you can check with `ulimit -l`. A process that pins large buffers needs `memlock unlimited`. Where that limit comes from depends on how the process starts. Login sessions read `/etc/security/limits.d/*.conf`, services read `LimitMEMLOCK=infinity`, Docker takes `--ulimit memlock=-1`, pods take the container runtime defaults, and Slurm uses `PropagateResourceLimits` and the `slurmd` limits.

Check the value inside the job itself, with `ulimit -a` in an `srun` step and in a pod, because limits do not propagate the way people assume.

Record the current value of every parameter before you change it, and write down why you want the new one.

### 9. Common mistakes

These are the mistakes teams make most often on GPU nodes. Read the list before you change a node, and look for the one your team most often skips.

- Installing a new kernel and rebooting without checking that the GPU and NIC modules exist for it.
- Compiling drivers on thousands of nodes at boot. Letting unattended upgrades change kernels on GPU nodes.
- Mixing driver install methods or branches, and forgetting that Fabric Manager and the container toolkit must match.
- `blacklist nouveau` without rebuilding the initramfs.
- Disabling Secure Boot to "fix" signing instead of automating signing.
- Setting giant sysctl values, such as 2 GB socket buffers, believing they accelerate RDMA.
- Persisting sysctls that depend on modules not yet loaded.
- Assuming `/etc/security/limits.conf` applies to systemd services or containers.
- Tuning by copy-paste from a blog, with no baseline, no measurement and no rollback.
- Treating one benchmark on one node as proof for the fleet, and accepting configuration drift between nodes.

Put a check for your team's most-skipped item into the runbook, so that the next change does not skip it.

### 10. Interview angles

You may meet these questions when you interview for a role that runs GPU fleets. Each one asks you to explain a mechanism and a trade-off, so practise answering in your own words.

- "After a kernel patch, half the nodes boot with no GPUs. Walk through the investigation." Your answer should cover DKMS status, headers, make.log, Secure Boot, initramfs, nouveau, and Fabric Manager.
- "Why do you ban DKMS on production GPU fleets, and what do you use instead?"
- "How do you upgrade the NVIDIA driver on 1,000 nodes safely?" Your answer should cover cordon, drain, canary, validation with DCGM and NCCL, waves, and a rollback image.
- "Open versus proprietary NVIDIA kernel modules?"
- "What are `nvidia-persistenced`, Fabric Manager, `nvidia_peermem`, `nvidia_uvm`?"
- "Which sysctls do you set on a GPU training node and why? Which do you refuse to change?"
- "How does Secure Boot interact with out-of-tree drivers?"

Practise each answer out loud, and check that it names the command or file you would actually use.

### Checkpoint questions (20)

Try to answer each question before you open its answer.

<details>
<summary>1. What is a loadable kernel module (`.ko`), where do modules live on disk, and what is `vermagic`?</summary>

A loadable kernel module is object code that the kernel links into itself while it runs, in ring 0. Each kernel release has its own module tree under `/lib/modules/$(uname -r)/`. Every `.ko` file carries a **`vermagic`** string, which holds the kernel version, the SMP and preemption flags, and the compiler ABI. The kernel checks that string when it loads the module. A mismatch fails with `Invalid module format`. You can read the string with `modinfo -F vermagic`.
</details>

<details>
<summary>2. What is the difference between `insmod` and `modprobe`, and what does `depmod -a` do?</summary>

`insmod /path/to/foo.ko` is a low-level tool. It loads one file by path. It does not resolve dependencies, and it does not read `/etc/modprobe.d/`. `modprobe foo` is the fuller tool. It looks up `foo` in `/lib/modules/$(uname -r)/modules.dep`, which `sudo depmod -a` generates. It loads every prerequisite module first, and it applies the options and blacklists in `/etc/modprobe.d/*.conf`.
</details>

<details>
<summary>3. How do modules get loaded automatically when hardware is detected or at boot?</summary>

When the kernel finds a PCI or USB device, it sends a `uevent` that contains a `MODALIAS` string. `systemd-udevd` runs `modprobe` on that alias, matched against `modules.alias`. Modules listed in `/etc/modules-load.d/*.conf` load early at boot, through `systemd-modules-load.service`. Root-storage and boot-network drivers are packed inside the `initramfs`.
</details>

<details>
<summary>4. Why is `blacklist nouveau` alone sometimes not enough, and why must you rebuild the `initramfs` after adding it?</summary>

`blacklist nouveau` stops only the automatic loading that goes through module aliases. Another module that depends on `nouveau` can still pull it in. To close that gap, add `install nouveau /bin/false` as well. Early boot loads graphics and KMS drivers from the `initramfs` before the root filesystem mounts. So you must run `sudo update-initramfs -u` (or `sudo dracut -f`). Otherwise the `initramfs` will not include the blacklist.
</details>

<details>
<summary>5. Why does `rmmod nvidia` fail with `Module nvidia is in use`, and what is the exact sequence to unload it cleanly?</summary>

Picture a training node that you must upgrade without a reboot. The kernel refuses to unload a module while a process holds an open file descriptor to `/dev/nvidia*`, or while dependent modules are still loaded. Check `cat /sys/module/nvidia/refcnt` and the `holders` directory to see which. Stop all user-space consumers first, such as workloads, `dcgm`, `nvidia-fabricmanager` and `nvidia-persistenced`. Find them with `sudo lsof /dev/nvidia*`. Then unload the dependent modules in order: `sudo rmmod nvidia_drm nvidia_modeset nvidia_peermem nvidia_uvm nvidia`.
</details>

<details>
<summary>6. How does DKMS work, and what are the six most common reasons a DKMS build fails after a kernel update?</summary>

DKMS keeps module source under `/usr/src/<module>-<version>/`. On each kernel installation, it runs hooks that compile the `.ko` files into `/lib/modules/<kver>/updates/dkms/`. A build fails for six common reasons. First, the matching `linux-headers-<kver>` or `kernel-devel-<kver>` package is missing. Second, the system `gcc` differs from the compiler that built the kernel. Third, the new kernel changed internal C APIs that this driver version does not support, which shows up in `make.log`. Fourth, the compiled `.ko` is left unsigned on a Secure Boot host. Fifth, many nodes build at once and run out of CPU, network or disk in `/usr/src` and `/var/lib/dkms`. Sixth, a partial upgrade leaves the new kernel without a driver, so the node reboots with no GPU.
</details>

<details>
<summary>7. Why do large GPU fleets avoid compiling drivers with DKMS on compute nodes, and what do they use instead?</summary>

Picture a fleet of 1,000+ nodes that all compile the driver at once. That causes boot storms. Node readiness slows down, and nodes drift apart when a few of them fail to compile. Large fleets therefore build once in CI, against a pinned kernel. They deploy one of three things: **precompiled `kmod` packages** (RHEL `kABI` `kmod-nvidia`, or Ubuntu `linux-modules-nvidia-*`), **immutable golden images** (built with Packer or BCM), or prebuilt **GPU Operator driver containers**.
</details>

<details>
<summary>8. Explain the role of each kernel module in the NVIDIA stack: `nvidia`, `nvidia_uvm`, `nvidia_modeset`, `nvidia_drm`, `nvidia_peermem`, and `nvidia-fs`.</summary>

`nvidia` is the core GPU driver, with device nodes `/dev/nvidia0..N` and `/dev/nvidiactl`. `nvidia_uvm` implements CUDA Unified Virtual Memory and page migration, through `/dev/nvidia-uvm`. `nvidia_modeset` and `nvidia_drm` provide display, KMS and DRM support. `nvidia_peermem` registers GPU `HBM` with the InfiniBand or RoCE RDMA stack (`ib_core`), which enables **GPUDirect RDMA**. Finally, `nvidia-fs` enables **GPUDirect Storage (GDS)**.
</details>

<details>
<summary>9. What are `nvidia-fabricmanager` and `nvidia-persistenced`, and what happens if either is stopped or mismatched?</summary>

`nvidia-fabricmanager` is a user-space daemon on NVSwitch servers (HGX or DGX). It trains and configures NVLink routing across the GPUs. Its version must match the driver exactly. If it does not, multi-GPU CUDA or NCCL jobs fail to set up peer access, even though `nvidia-smi` still lists all 8 GPUs. `nvidia-persistenced` keeps the driver state initialized while the GPU is idle. That saves `1–2 seconds` of cold initialization latency per job, and it preserves the clock and power settings.
</details>

<details>
<summary>10. What is the difference between NVIDIA's open GPU kernel modules and proprietary kernel modules?</summary>

The open kernel modules move most hardware management into signed firmware that runs on the GPU's on-die **GSP** (*GPU System Processor*). They also avoid tainting the Linux kernel with a proprietary license flag. The open flavour, `nvidia-open`, is dual MIT/GPL licensed. It is the recommended or required path for modern datacenter architectures, which include Turing, Ampere, Hopper, Blackwell and Grace. The user-space CUDA and NVML libraries stay proprietary, and they are identical in both flavours.
</details>

<details>
<summary>11. What causes `Failed to initialize NVML: Driver/library version mismatch`, and how do you fix it?</summary>

A package upgrade, such as `apt upgrade`, replaced the user-space NVML and driver libraries on disk with a newer version. Those libraries are `libnvidia-ml.so.1` and `nvidia-smi`. The older `nvidia.ko` kernel module stays loaded in RAM. Drain the node. Then either unload and reload the `nvidia*` kernel modules, or reboot.
</details>

<details>
<summary>12. How do CUDA runtime versions inside containers (`CUDA 12.x`, `CUDA 13.x`) relate to the host's NVIDIA driver branch (`R525`, `R580`), and what are `CUBIN` and `PTX`?</summary>

Only the kernel driver, `nvidia.ko`, and the matching user-space driver library, `libcuda.so.1`, come from the host. The CUDA runtime, `libcudart.so`, lives inside the container. The host driver must meet the minimum branch for that CUDA major release. That is `R525+` for CUDA `12.x` and `R580+` for CUDA `13.x`, unless the `cuda-compat` forward-compatibility libraries are installed. For GPU device code, `nvcc` bundles native **`CUBIN`** binaries, which are `SASS`, with virtual **`PTX`** assembly in a fatbinary. Future GPU architectures can then JIT-compile the `PTX`.
</details>

<details>
<summary>13. How do `nvidia-smi -lgc`, `nvidia-smi -ac`, `PYTORCH_ALLOC_CONF`, and `TF_FORCE_GPU_ALLOW_GROWTH=true` tune GPU behavior?</summary>

`nvidia-smi -lgc` locks the GPU core clocks. `nvidia-smi -ac <mem>,<gfx>` locks the memory and graphics clocks. Both remove the thermal and boost frequency jitter that makes benchmark runs differ. `PYTORCH_ALLOC_CONF=expandable_segments:True,max_split_size_mb:128` reduces fragmentation in the PyTorch caching allocator. `TF_FORCE_GPU_ALLOW_GROWTH=true` stops TensorFlow from pre-allocating 100% of VRAM at startup.
</details>

<details>
<summary>14. How do you sign an out-of-tree kernel module (`nvidia.ko`) for a UEFI Secure Boot node, and how do you verify the signature?</summary>

Start by generating an X.509 keypair with `openssl req -new -x509 -newkey rsa:2048 -keyout MOK.priv -outform DER -out MOK.der ...`. Enroll the public key in the Machine Owner Key list with `sudo mokutil --import MOK.der`. You then confirm it on the boot console. You can also enroll it in UEFI `db` through Redfish or the BMC. Next, sign the module with `/usr/src/linux-headers-$(uname -r)/scripts/sign-file sha256 MOK.priv MOK.der nvidia.ko`. Verify the result with `modinfo nvidia | grep -E 'signer|sig_key'`.
</details>

<details>
<summary>15. How do `sysctl` keys map to `/proc/sys/`, how are they persisted, and why can a `/etc/sysctl.d/*.conf` setting fail silently at boot?</summary>

Dots in a `sysctl` key become slashes under `/proc/sys/`, so `vm.swappiness` maps to `/proc/sys/vm/swappiness`. Persist settings in `/etc/sysctl.d/90-gpu-node.conf`, and apply them with `sudo sysctl --system`. A setting can fail silently at boot when it belongs to a module that is not loaded yet. If `systemd-sysctl.service` runs while the module is still unloaded, the `/proc/sys/` file does not exist. `br_netfilter` is one example. List the module in `/etc/modules-load.d/` so that it loads first.
</details>

<details>
<summary>16. Why must `vm.max_map_count` be raised on GPU training nodes, and what symptom appears when the default (`65530`) is hit?</summary>

PyTorch `DataLoader` workers, memory-mapped dataset shards (`safetensors`, `mmap`), CUDA unified and pinned mappings, and JVMs all create tens of thousands of distinct virtual memory areas (`VMA`s). When the count reaches `65530`, `mmap()` or `malloc()` fails with `ENOMEM`, which shows up as `Cannot allocate memory`. That happens even when hundreds of GiB of physical RAM are free. If you hit that symptom, raise `vm.max_map_count` to `262144` or `1048576`.
</details>

<details>
<summary>17. Do `net.core.rmem_max`, `wmem_max`, and `net.ipv4.tcp_rmem` affect InfiniBand or RoCEv2 RDMA verbs traffic?</summary>

No. RDMA verbs, such as `ibv_post_send` and `ibv_post_recv` that NCCL uses over InfiniBand or RoCEv2, bypass the Linux TCP/IP socket stack. They move data directly between registered user or GPU memory buffers. `rmem_max` and `tcp_rmem` tune only kernel TCP and UDP sockets. Those cover S3 object-store downloads, HTTP, and TCP storage. So when you tune those values for an RDMA job, you do not change the RDMA path.
</details>

<details>
<summary>18. Why should multi-homed GPU nodes set `net.ipv4.conf.all.rp_filter = 0` or `2` (loose) and raise `net.ipv4.neigh.default.gc_thresh1/2/3`?</summary>

GPU nodes often have several NICs on overlapping or asymmetric routing fabrics. Strict reverse-path filtering, `rp_filter = 1`, silently drops incoming packets whose return route leaves through a different interface. Setting `0` or `2`, which is loose mode, avoids that drop. On large flat L2 or L3 cluster subnets with thousands of nodes and pods, the ARP table overflows. You will see `neighbour: arp_cache: neighbor table overflow` unless you raise `gc_thresh1/2/3`.
</details>

<details>
<summary>19. How do you ensure `LimitNOFILE=1048576` and `LimitMEMLOCK=infinity` actually take effect for both SSH users and `systemd` services / containers?</summary>

`/etc/security/limits.d/*.conf` is read by `pam_limits.so`, and it applies only to PAM login sessions, such as SSH. `systemd` services such as `kubelet`, `containerd` and `slurmd` ignore `limits.conf`. Set `DefaultLimitNOFILE=1048576` and `DefaultLimitMEMLOCK=infinity` in `/etc/systemd/system.conf.d/limits.conf`, or in per-unit `[Service]` drop-ins. Also set them in the container runtime's default ulimits.
</details>

<details>
<summary>20. Walk through the diagnostic decision tree when `nvidia-smi` fails on a node after maintenance.</summary>

Picture a node that fails `nvidia-smi` right after maintenance. First, run `lspci | grep -i nvidia`. If the device is missing, check the PCIe risers, power, BIOS, or `Xid 79` in the BMC logs or dmesg. If the device is present, run `lsmod | grep nvidia`. When the module is not loaded, run `sudo modprobe nvidia` and read the error. `Module not found` means no module is built for `uname -r`. `Invalid module format` means a `vermagic` mismatch. `Required key not available` means an unsigned module under Secure Boot. A `nouveau` conflict means you should blacklist it and rebuild the initramfs. If the module is loaded, read the `nvidia-smi` message. `Driver/library version mismatch` means you should reload the modules or reboot. On NVSwitch nodes, also check `systemctl is-active nvidia-fabricmanager`.
</details>
