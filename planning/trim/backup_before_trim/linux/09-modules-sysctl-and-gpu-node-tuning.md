---
id: "tr-linux-09"
title: "Kernel modules, sysctl and GPU node tuning"
sidebar_label: "9. Modules, sysctl and GPU nodes"
sidebar_position: 9
description: "Kernel modules, DKMS, Secure Boot, initramfs and sysctl, then tuning and validating a Linux GPU node from bring-up to fleet."
---

# Kernel modules, sysctl and GPU node tuning

A CUDA job fails at startup, and `nvidia-smi` cannot find a single GPU. The node was fine last week. Two things sit behind most problems like this one. The first is the kernel module that talks to the GPU, and whether it exists for the kernel that is running now. The second is the set of kernel settings and hardware settings that decide how fast the node runs. This chapter covers both. The first half is about modules, DKMS, Secure Boot, the initramfs and sysctl. The second half is about tuning a GPU node as a whole, and checking that every node in a fleet is set up the same way.

## 1.22 Kernel modules, DKMS and sysctl tuning for GPU nodes

### Basics before you start

In simple words, this part explains how the operating system gets its drivers, how those drivers survive a kernel update, and how you change the settings that the kernel uses while it runs.

Six words come up again and again.

- **Kernel.** The kernel is the core of Linux. It runs all the time, talks to the hardware, and shares the hardware among programs. Think of it as the building manager who runs the power and the lifts.
- **Driver.** A driver is code that lets the operating system use a device. A GPU needs a driver before any program can use it.
- **Kernel module.** A kernel module is a driver stored as a separate file, ending in `.ko`, that the kernel can load while it is running. You can load and unload modules without a reboot.
- **Kernel release.** The kernel release is the exact version string of the running kernel, such as `6.8.0-45-generic`. You print it with `uname -r`. Modules are built for one kernel release, and they do not work on another.
- **sysctl.** The `sysctl` tool reads and writes kernel settings. The settings are shown as files under `/proc/sys/`. A setting such as `vm.swappiness` is a number the kernel reads each time it makes a memory decision.
- **Initramfs.** The initramfs is a small temporary filesystem that the boot loader loads into memory before the real root filesystem is mounted. It holds the drivers needed to reach the disk, and the boot process uses it before the main system is ready.

A kernel module runs with full power inside the kernel. A bug in it can crash the machine. This is why modules are checked, tied to one kernel, and sometimes signed.

### 1. What a kernel module is

In simple words, a module is a piece of the kernel that you can add or remove while the machine runs.

The Linux kernel is **monolithic**. That means it is one program with one shared memory space. It can still be extended at run time with **loadable kernel modules**. These are files ending in `.ko` (short for "kernel object"). They hold drivers for devices, filesystems and network protocols. A module runs in kernel mode, which has full privilege. A bug can crash the machine, and a malicious module can take it over. That is why each module is tied to the exact kernel it was built for, and why Secure Boot and signing exist.

- **Module files live under `/lib/modules/<kernel-release>/`**, where the release comes from `uname -r`. The files are organised by subsystem (`kernel/drivers/...`) and by origin (`extra/`, `updates/`, `weak-updates/`, `updates/dkms/`). Each kernel has its own tree. A new kernel without rebuilt modules has no NVIDIA driver at all.
- **`vermagic`** is a string built into each module. It records the kernel release and key build options. You read it with `modinfo nvidia | grep vermagic`. A mismatch gives `insmod: ERROR: could not insert module: Invalid module format`. RHEL keeps a stable internal kernel interface within a major release, which it calls the **kABI** whitelist. Because of that, a module built for one minor kernel can load on later minor kernels, through `weak-updates` symlinks. Debian and Ubuntu make no such promise, so their third-party modules are rebuilt for each kernel.
- **Symbol resolution.** A module calls functions that the kernel or another module exports. `modprobe` reads the dependencies from `modules.dep`, which `depmod` generates, and it loads the prerequisites first. The message "Unknown symbol in module" means that a dependency is missing, or the kernel no longer exports the symbol. It often appears after a kernel change without a module rebuild.
- **Licence taint.** A proprietary module marks the kernel as *tainted*. You can read the flag with `cat /proc/sys/kernel/tainted`. Kernel developers decline to debug a tainted kernel. NVIDIA's **open kernel modules** are dual MIT/GPL, and they avoid the taint for the kernel-side code. The user-space libraries stay proprietary.
- **Loading mechanisms.** A module can load in five ways. It can load on demand when hardware appears, because udev matches the device's `modalias` and runs `modprobe`. It can load at boot from `/etc/modules-load.d/*.conf`, through `systemd-modules-load.service`. It can load from the **initramfs**, which is needed for storage and boot-critical drivers. You can load it by hand with `modprobe`. And the kernel can ask for it itself through `request_module()`, for example when a filesystem type or a network protocol is first used.

If a driver seems missing, first check that a module exists for the kernel you are running.

### 2. Working with modules

![Kernel modules](/img/tr/linux-09/01-kernel-modules.jpg)

*Figure 1.22.1. Loading modules: commands, dependencies, boot-time loading and options.*

In simple words, these commands show you what is loaded, what is available, and how to load or unload a module.

```bash
uname -r ; ls /lib/modules/                       # running kernel and kernels with module trees
lsmod | head                                      # Module  Size  Used by  (reads /proc/modules)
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
cat /proc/sys/kernel/tainted
```

Here is what each group does. `lsmod` lists the loaded modules, with their size and the number of users. `modinfo` reads the file on disk, not the running copy. `modprobe` loads a module with its dependencies. `modprobe -r` unloads it. `insmod` and `rmmod` work on one file or one name, and they skip dependency handling, so they are for low-level checks only. `depmod -a` must run after you copy new modules into the tree, or `modprobe` cannot find them. `/sys/module/<name>/` shows what the running module reports. `refcnt` is its reference count, and `holders` lists the modules that depend on it.

Module names can be written with a dash or an underscore. The kernel treats `nvidia-uvm` and `nvidia_uvm` as the same module.

#### Configuring modules persistently

In simple words, you use two files. One file says which modules to load at boot. The other file says how each module should load.

One file lists what to load at boot, and another sets how it loads.

```ini
# /etc/modules-load.d/gpu.conf        -> loaded early at boot by systemd-modules-load
nvidia
nvidia_uvm
nvidia_peermem
```

```ini
# /etc/modprobe.d/nvidia.conf          -> options and policy, read by modprobe
options nvidia NVreg_EnableGpuFirmware=1          # parameter names are driver-version specific: check modinfo -p
options nvidia NVreg_PreserveVideoMemoryAllocations=1
blacklist nouveau                                  # stop the open-source nouveau driver binding the GPU
options nouveau modeset=0
install nvidia-peermem /sbin/modprobe --ignore-install nvidia-peermem   # 'install' lines can run commands on load
```

- **`blacklist`** only stops automatic loading through aliases. An explicit `modprobe nouveau`, or a module that depends on it, can still load it. The stronger form is `install nouveau /bin/false`. For the NVIDIA driver, nouveau must be gone before the NVIDIA module loads. The **initramfs** must also be rebuilt (`update-initramfs -u` or `dracut -f`), so that early boot honours the blacklist.
- **`options`** sets a module parameter. The parameter names belong to a driver version, so always check them with `modinfo -p`.
- **`install`** replaces the normal load step with a command. The example above runs `modprobe` again with `--ignore-install`, which loads the module and then runs the rest of the normal steps. A line like `install nouveau /bin/false` makes every load attempt do nothing.
- Module parameters can also go on the kernel command line, as `nvidia.NVreg_...=1`, `module_blacklist=nouveau` or `modprobe.blacklist=nouveau`. The kernel command line is the most reliable way to enforce early-boot behaviour. The boot chapter of this round explains the command line.
- To see what actually applies, run `sudo modprobe -c | grep -i nvidia`. It prints the merged, effective configuration. Run `systemd-analyze cat-config modprobe.d` to see which file each line came from.
- Modules needed to mount the root filesystem, or to reach the network during boot, must be inside the **initramfs**. Check with `lsinitrd` on dracut systems, or with `lsinitramfs /boot/initrd.img-$(uname -r)` on Debian and Ubuntu. A missing module gives "cannot mount root", or a node that never reaches the network on PXE or NFS-root boots.

#### Why unloading fails and what to do

In simple words, the kernel will not unload a module while something is still using it.

`rmmod: ERROR: Module nvidia is in use` means references remain. There are two kinds. The first kind is user-space processes that hold `/dev/nvidia*` open. Training jobs, `nv-hostengine`, `nvidia-persistenced`, `nvidia-fabricmanager`, `dcgm-exporter`, GPU Operator pods, an X or Wayland session, and `nvidia-smi dmon` all do this. The second kind is dependent modules, such as `nvidia_uvm`, `nvidia_modeset`, `nvidia_drm` and `nvidia_peermem`.

Find the holders with `sudo lsof /dev/nvidia*`, `sudo fuser -v /dev/nvidia*`, `/sys/module/nvidia/holders` and `lsmod | grep nvidia`. Then stop the services in dependency order. Stop the workloads first, then the exporters, then DCGM, then fabric manager, and the persistence daemon last. Unload the dependent modules before the core module, for example with `rmmod nvidia_drm nvidia_modeset nvidia_uvm nvidia`. Only then load the new version. In Kubernetes, the GPU Operator's driver container performs this sequence. **Cordon and drain the node first**, so that you do not kill jobs. Cordon marks a node so that no new pods land on it. Drain moves or stops the pods already there.

### 3. Out-of-tree modules: DKMS

![DKMS](/img/tr/linux-09/02-dkms.jpg)

*Figure 1.22.2. What happens on a kernel update and where DKMS builds fail.*

In simple words, DKMS is a tool that rebuilds a third-party driver each time you install a new kernel.

A kernel update lands, the node reboots, and the driver no longer matches the kernel that just booted. Distributions ship the modules built for their own kernels. Third-party drivers, such as NVIDIA, Mellanox OFED, ZFS and some vendor RAID cards, are **out-of-tree**. Their source is not part of the kernel tree. They must be built against the headers of every kernel that you run. Headers are the description files of the kernel's internal functions, and a build needs them.

**DKMS** (Dynamic Kernel Module Support) automates that rebuild. The module source lives under `/usr/src/<name>-<version>/`, with a `dkms.conf` file that describes the build. Hooks run when a kernel is installed. On some distributions a boot service does the same job. The hooks compile the module for that kernel and install it into `/lib/modules/<kver>/updates/dkms/`.

```bash
dkms status                                       # nvidia/550.xx, 6.8.0-45-generic, x86_64: installed
sudo dkms build   -m nvidia -v 550.xx -k $(uname -r)
sudo dkms install -m nvidia -v 550.xx -k $(uname -r)
sudo dkms remove  -m nvidia -v 550.xx --all
cat /var/lib/dkms/nvidia/550.xx/$(uname -r)/x86_64/log/make.log      # build failures are explained here
dpkg -l | grep -E 'linux-headers|linux-image'   ;   rpm -q kernel-devel kernel-headers      # headers must match the kernel
gcc --version ; cat /proc/version                  # compiler used for kernel vs module
```

Start with `dkms status`. Each line shows a module, a version, a kernel and a state. A line that says `installed` for the target kernel is what you want. If a build failed, `make.log` says why, in the compiler's own words.

The **kernel ABI** is the set of internal functions and data layouts that a module is built against. Kernel developers may change it in any release. RHEL and its relatives promise a stable subset for a major release. That subset is called **kABI**. A module built against it keeps loading after minor updates, through the weak-updates links. Without that promise, every new kernel needs its own module build.

The six common DKMS failures come roughly in the order they happen.

1. **Missing or mismatched headers.** `linux-headers-$(uname -r)` or `kernel-devel-$(uname -r)` is missing, or it is newer than the installed kernel. The build cannot start.
2. **Compiler drift.** The kernel was built with GCC *N*, and a different default compiler on the node breaks the build.
3. **Kernel API change.** A very new kernel is paired with an old driver that does not support its internal APIs. Compile errors appear in `make.log`. The fix is a supported driver and kernel pair, not a source patch.
4. **Secure Boot.** The build succeeds, but the load fails because the module is unsigned. Section 4 covers this.
5. **Build timing and load.** When thousands of nodes compile at once, CPU use spikes and node readiness slows down. Builds also need network access for headers, and disk space in `/usr/src` and `/var/lib/dkms`.
6. **Partial upgrade.** A new kernel is installed, DKMS fails without a clear error, and the reboot lands in the new kernel with no GPU driver. Always check `dkms status` for the target kernel before you reboot.

#### Why an NVIDIA driver breaks after a kernel update

In simple words, the driver is tied to one kernel. A new kernel starts with no driver, so the GPU disappears until the driver is rebuilt or installed for that kernel.

The sequence goes like this. The package manager installs a new kernel image. The NVIDIA driver is not in the new kernel's module tree. If DKMS ran during the install and succeeded, the driver is there and the GPU works. If DKMS failed, or was never run, the module is missing for that kernel. The machine then boots into the new kernel, `nvidia-smi` cannot reach the driver, and the GPU looks dead. The old kernel may still be listed in the boot menu, and the old driver still works there.

Three checks tell you which case you have.

```bash
uname -r                                          # the kernel that booted
dkms status | grep nvidia                         # is there a built module for this kernel?
modinfo -k "$(uname -r)" nvidia 2>&1 | head -3    # does a module file exist for this kernel at all?
```

If `dkms status` shows the module as built and installed for the running kernel, but `nvidia-smi` still fails, look at the module load next. If it shows nothing for the running kernel, DKMS did not build for it. Read `make.log`, fix the headers or the compiler, and rebuild. Install the matching driver for the new kernel, or roll back the kernel, if the build cannot succeed.

### 4. Module signing and Secure Boot

![Secure Boot and initramfs](/img/tr/linux-09/03-secureboot-initramfs.jpg)

*Figure 1.22.3. Signed modules, MOK enrolment and when to rebuild the initramfs.*

In simple words, Secure Boot lets the firmware start only signed boot code. Linux extends that rule to kernel modules. A driver that nobody signed is refused.

Secure Boot is a UEFI feature. The firmware checks that the boot loader is signed by a trusted key. The signed `shim` then checks the boot loader, and the boot loader checks the kernel. When Secure Boot is on, the kernel also enters **lockdown** mode. In lockdown, the kernel accepts only modules signed by a key it trusts. A third-party NVIDIA module built on the node has no such signature, so the kernel refuses to load it.

The trusted keys live in the firmware database and the **MOK list** (Machine Owner Key). You add your own key to the MOK list, so that the kernel trusts the modules you sign with it.

```bash
mokutil --sb-state                                # is Secure Boot enabled?
cat /sys/kernel/security/lockdown                 # [none] or [integrity] or [confidentiality]
sudo mokutil --list-enrolled                      # keys in the MOK list
sudo mokutil --test-key MOK.der                   # is this key already enrolled?
modinfo -F signer nvidia ; modinfo -F sig_key nvidia ; modinfo -F sig_hashalgo nvidia
dmesg | grep -i 'module verification\|required key\|rejected'
```

The three `modinfo` fields show who signed the module, which key it uses, and the hash it uses. A module with empty signer fields is unsigned. The `dmesg` line `module verification failed: signature and/or required key missing - tainting kernel` means the kernel loaded an unsigned module, which taints it. The load errors you see come in two kinds. `Required key not available` means the kernel does not have the signing key at all. `Key was rejected by service` means the key is there, but the signature does not check out, or the key is blocked.

The fix has three parts. Create one signing key and keep it safe. Enrol the public part with `sudo mokutil --import MOK.der`. Set a one-time password when prompted. On the next reboot, a blue MOK Manager screen appears. Choose "Enroll MOK", type the password, and confirm. Then make every new module signed as it is built. On Debian and Ubuntu, DKMS can sign with the key. Set `mok_signing_key` and `mok_certificate` in `/etc/dkms/framework.conf`, and the build signs each module it produces. Vendor-signed packages are a third option, for example the signed NVIDIA modules shipped for Ubuntu. Disabling Secure Boot is the last resort. It removes the protection, and it hides the real problem, which is that the signing step is missing from your build pipeline.

The sign-by-hand step looks like this on a single machine. The `sign-file` tool comes with the kernel headers.

```bash
sudo /usr/src/linux-headers-$(uname -r)/scripts/sign-file sha256 MOK.priv MOK.der \
     /lib/modules/$(uname -r)/updates/dkms/nvidia.ko
```

Signing by hand is fine for a test box. On a fleet, the signing belongs in the image build or in DKMS, so that no node signs its own modules.

### 5. The initramfs and when it must be rebuilt

In simple words, the initramfs is a small copy of the drivers that the machine needs before the real disk is available. When you change what those drivers are, you must rebuild the copy.

Here is the problem the initramfs solves. The kernel needs a driver for the disk that holds the root filesystem. That driver must be loaded before the root filesystem can be read. But the driver lives on the disk. The initramfs breaks that loop. The boot loader loads a small image into memory, the image holds the drivers the early boot needs, and the image mounts the real root.

The image is built by a tool that depends on the distribution. On Debian and Ubuntu, `initramfs-tools` builds it, and `update-initramfs` runs the build. On RHEL, Fedora and SUSE, `dracut` builds it. You control what goes in. On Debian, add modules to `/etc/initramfs-tools/modules`, and the module configuration in `/etc/modprobe.d/` is copied in. On dracut systems, put files in `/etc/dracut.conf.d/*.conf` with lines such as `add_drivers+=" nvidia "` and `omit_drivers+=" nouveau "`.

```bash
sudo update-initramfs -u -k all                   # Debian/Ubuntu: rebuild for every installed kernel
sudo dracut --force --kver "$(uname -r)"          # RHEL family: rebuild for the running kernel
lsinitrd /boot/initramfs-$(uname -r).img | grep -E 'nvidia|nouveau'    # dracut: what is inside
lsinitramfs /boot/initrd.img-$(uname -r) | grep -E 'nvidia|nouveau'    # Debian/Ubuntu: what is inside
```

Rebuild the initramfs after you add or remove a blacklist, change a module option that early boot uses, install a new driver, or change the module list for boot. Installing a kernel normally rebuilds the image for that kernel. Editing `/etc/modprobe.d/` does not. That gap is the reason a blacklist "does nothing" after you add it. The file is right, but the copy inside the image is old. Check the image contents, not only the config file. A blacklist for `nouveau` that is missing from the image lets nouveau bind the GPU at boot, before the NVIDIA module can.

### 6. sysctl and kernel parameters

![sysctl](/img/tr/linux-09/04-sysctl.jpg)

*Figure 1.22.4. Live versus persistent settings, file precedence and the tunables that matter.*

In simple words, `sysctl` lets you read and change kernel settings. You can change a setting for now, or save it so that it survives a reboot.

Two situations catch people out. The first is a node that someone tuned by hand, where the tuning disappears after a reboot. The second is a setting written into a file at boot that did nothing, because its key only exists once a certain module is loaded.

#### Mechanics

`sysctl` reads and writes **kernel parameters** under `/proc/sys`. A dotted name maps to a path. For example, `vm.swappiness` is the file `/proc/sys/vm/swappiness`. **`sysctl -w` changes the value at run time only.** It works until the next reboot, and then it quietly disappears. To keep a change, write it to a file under `/etc/sysctl.d/`, with a name such as `90-gpu.conf`. The `systemd-sysctl.service` reads those files at boot.

```bash
sysctl vm.swappiness ; cat /proc/sys/vm/swappiness
sudo sysctl -w vm.swappiness=1                     # immediate, not persistent
echo 'vm.swappiness = 1' | sudo tee /etc/sysctl.d/90-gpu.conf ; sudo sysctl --system   # reload all files; shows which file set what
sudo sysctl -p /etc/sysctl.d/90-gpu.conf           # apply one file only
sysctl -a -r '^net\.ipv4\.tcp_.*mem'                 # regex filter
systemd-analyze cat-config sysctl.d                  # merged view with sources
# per-interface keys are dynamic: net.ipv4.conf.<iface>.rp_filter; per-namespace keys differ inside containers
# boot-time parameters are separate: cat /proc/cmdline  (kernel command line, set through the boot loader)
```

Read the commands in pairs. `sysctl NAME` and `cat` of the file show the same value, so you can use either to check. `sysctl -a` prints every key. `-r` filters the output by a regular expression. `sysctl --system` reloads every file in the standard places, and it prints each setting as it applies it. That output tells you which file set each value. `sysctl -p FILE` loads a single file, which is handy while you test.

#### Precedence: which file wins

In simple words, more than one file can set the same key, and a rule decides which value is left.

Three directories hold sysctl files. `/usr/lib/sysctl.d/` holds the distribution defaults. `/run/sysctl.d/` holds files created at run time. `/etc/sysctl.d/` holds the files that an administrator writes. The files from all three are read in one sorted order by file name. A file that comes later in that order overrides the earlier ones. If two files have the same name, the copy in `/etc` wins over `/run`, and `/run` wins over `/usr/lib`. On systemd systems, `/etc/sysctl.conf` is also read, so keep one place for each value and avoid a second file that sets the same key.

```bash
grep -r 'vm.swappiness' /etc/sysctl.conf /etc/sysctl.d /run/sysctl.d /usr/lib/sysctl.d 2>/dev/null
systemd-analyze cat-config sysctl.d | grep -n swappiness
tuned-adm active                                     # a tuned profile can also write sysctl values at start
```

A tuned profile is a set of tuning rules that the `tuned` service applies. If a profile sets a key, it can overwrite your file. Run `tuned-adm active` when a value keeps changing back.

**Order matters.** Some parameters exist only after a module is loaded. For example, `net.netfilter.*` and `net.bridge.*` need `br_netfilter`. A sysctl file that is applied before that module loads fails silently, because the `/proc/sys` file does not exist yet. Load the module earlier through `modules-load.d`, or apply the settings from a service that runs after the module.

Many sysctls are **namespaced**. Network keys are per network namespace, and `kernel.shm*` and `fs.mqueue.*` are per IPC namespace. Containers can set only the "safe" namespaced keys. Kubernetes uses `securityContext.sysctls` for those, and it needs `--allowed-unsafe-sysctls` for the rest. Node-level values are the defaults that containers inherit. Change one thing at a time, measure the effect, and record the reason in the file comments.

#### The tunables that matter on GPU and HPC nodes

In simple words, these are the kernel settings that a GPU or HPC node is most likely to need. Each row says what the setting does, what to choose, and why. Check the current value first, and record it before you change it.

| Key or setting | Typical default | Choice for GPU and HPC nodes | Why and caution |
|---|---|---|---|
| `vm.swappiness` | `60` | `1`, or `0` with swap off | Swapping a page that a GPU copy needs adds large delays. A low value keeps the kernel from swapping unless it must. |
| `vm.overcommit_memory` | `0` (heuristic) | Keep `0` unless policy says otherwise | Mode `1` always allows a request. Mode `2` is strict, and it can make large virtual reservations fail, such as the big address ranges that some CUDA and JVM setups request. Test CUDA start-up before you change it. |
| `vm.max_map_count` | `65530` | `262144` to `1048576` for loader and mmap-heavy jobs | Each memory mapping counts. The default can run out with many data-loader workers or memory-mapped shards. The symptom and its fix are in item 12 of How it fails, and in checkpoint 16. |
| `vm.nr_hugepages` | `0` | Set only when an application asks for a fixed pool | Reserved huge pages are taken from memory and cannot be used by other programs. Check `HugePages_Total` and `HugePages_Free` in `/proc/meminfo`. |
| Transparent huge pages (`/sys/kernel/mm/transparent_hugepage/enabled`) | Distribution default | Pick `madvise` or `never` after a test | `always` can cause compaction stalls, where the kernel pauses to build huge pages. Watch the `thp_*` and `compact_stall` counters in `/proc/vmstat`. |
| `net.core.rmem_max`, `net.core.wmem_max` | `212992` | `134217728` on TCP-heavy storage or control paths | These set the upper limit for socket buffers. They do not change RDMA verbs traffic, which skips the socket stack. |
| `net.ipv4.tcp_rmem`, `net.ipv4.tcp_wmem` | Three numbers, min, default, max (commonly `4096 131072 6291456`) | Raise the max value to match the buffer limit | Applies to TCP only. Raise it for the paths that need it, and measure. |
| `fs.file-max` | Depends on RAM | `2097152` for many-file workloads | This is the system-wide limit on open files. Per-process limits are set with `ulimit` and are a separate control. |
| `fs.inotify.max_user_watches` | Depends on RAM | `524288` when tools watch many files | Each watch uses kernel memory. Too few watches make file-watching tools fail with an error about the limit. |
| `kernel.pid_max` | `32768` on older defaults, larger on newer 64-bit kernels | Raise for nodes that run thousands of threads or pods | The highest process or thread ID. A low limit makes `fork()` fail when many threads are running. Check the current value first. |
| `kernel.numa_balancing` | `1` on most distributions | `0` when processes are pinned explicitly | The kernel's automatic page migration adds page faults when the placement is already set by hand. Section 1.28 covers this in detail. |
| `net.ipv4.conf.all.rp_filter` | `1` (strict) | `2` (loose) on multi-homed fabric nodes | Strict filtering drops packets whose reply would leave another interface. Section 1.28 explains the trade-off. |

Two items are not sysctl keys, and you must set them with other tools. The first is the per-process memory lock limit, which is `ulimit -l`. The second is the per-process file limit, which is `ulimit -n`. The limits section below covers them.

#### Applying settings as code

In simple words, keep the values in a configuration tool so that each node gets the same ones. A value that exists only on one node is a value that you will forget.

Keep values in configuration management so every node gets the same ones.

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

Limits set only in the login shell are not seen by services, so set defaults in systemd.

```ini
# /etc/systemd/system.conf.d/limits.conf  (limits for systemd services; PAM limits.d is for login sessions)
[Manager]
DefaultLimitNOFILE=1048576
DefaultLimitMEMLOCK=infinity
```

Pinned memory and RDMA need `memlock unlimited`. Check it with `ulimit -l`. The source of the limit depends on how the process starts. Login sessions read `/etc/security/limits.d/*.conf`. Services read `LimitMEMLOCK=infinity` from their unit or from the manager defaults. Docker takes `--ulimit memlock=-1`. Pods take the defaults of the container runtime. Slurm uses `PropagateResourceLimits` and the limits of `slurmd`. Check the value inside the job itself, with `ulimit -a` in an `srun` step and in a pod. Limits do not propagate the way people assume. Record every parameter's current value before you change it, and record why.

```bash
ulimit -l ; ulimit -n                              # in this shell (login session limits)
systemctl show slurmd -p LimitMEMLOCK -p LimitNOFILE   # what the service itself gets
cat /proc/$(pgrep -n -x slurmd)/limits 2>/dev/null | egrep 'locked|open files'   # the running process
```

The last command reads the limits of a running process. It is the most direct check, because it shows what the process really got, whatever file the value came from.

### 7. Common mistakes

- Installing a new kernel and rebooting without checking that the GPU and NIC modules exist for it.
- Compiling drivers on thousands of nodes at boot, or letting unattended upgrades change kernels on GPU nodes.
- Mixing driver install methods or branches, and forgetting that Fabric Manager and the container toolkit must match.
- Adding `blacklist nouveau` without rebuilding the initramfs.
- Disabling Secure Boot to "fix" signing, instead of automating the signing.
- Setting giant sysctl values, such as 2 GB socket buffers, and believing they speed up RDMA.
- Persisting sysctls that depend on modules that are not loaded yet.
- Assuming that `/etc/security/limits.conf` applies to systemd services or containers.
- Tuning by copying settings from a blog, with no baseline, no measurement and no rollback. Treating one benchmark on one node as proof for the whole fleet.

### 8. Interview angles

- "After a kernel patch, half the nodes boot with no GPUs. Walk through the investigation." Start with DKMS status, the headers, `make.log`, Secure Boot, the initramfs, nouveau and Fabric Manager.
- "Why do you ban DKMS on production GPU fleets, and what do you use instead?"
- "How do you upgrade the NVIDIA driver on 1,000 nodes safely?" Cover cordon, drain, canary, validation with DCGM and NCCL, rollout in waves, and a rollback image.
- "Open versus proprietary NVIDIA kernel modules?"
- "What are `nvidia-persistenced`, Fabric Manager, `nvidia_peermem` and `nvidia_uvm`?"
- "Which sysctls do you set on a GPU training node, and why? Which do you refuse to change?"
- "How does Secure Boot interact with out-of-tree drivers?"

### How it fails

In simple words, these are the failures that show up most often in this part, with the cause and the fix for each.

1. The NVIDIA driver is gone after a kernel update. DKMS did not rebuild the module for the new kernel, because the headers were missing or the build failed. The node boots into the new kernel with no GPU. Check `dkms status` and `make.log`. Rebuild the module, or roll back the kernel.
2. The module is built, but the load is refused under Secure Boot. The message is `Required key not available` or `Key was rejected by service`. The module is unsigned, or its key is not enrolled. Check `mokutil --sb-state`, `modinfo -F signer` and `dmesg`. Sign the module and enrol the key.
3. `modprobe nvidia` says `Module not found`. No module file exists for the running kernel, or `depmod` has not run since the file was copied. Check `ls /lib/modules/$(uname -r)` and run `sudo depmod -a`.
4. `modprobe` says `Invalid module format`. The module was built for a different kernel release, so its `vermagic` does not match. Compare `modinfo -F vermagic nvidia` with `uname -r`, and rebuild.
5. `Unknown symbol in module`. A dependency is missing, or the kernel no longer exports a symbol that the module uses. Load the dependency first with `modprobe --show-depends`. If the kernel changed, rebuild the module.
6. `rmmod` says `in use`. A process still holds `/dev/nvidia*`, or a dependent module is loaded. Find the holder with `lsof` or `fuser`, stop it in order, and unload the dependent modules first.
7. nouveau takes the GPU at boot even though `blacklist nouveau` is in the config. The initramfs was not rebuilt, so its copy still has the old files. Rebuild it, and check the contents with `lsinitrd` or `lsinitramfs`.
8. A sysctl value is gone after a reboot. The change was made with `sysctl -w` only, or a later file or a tuned profile writes the same key. Write the value to `/etc/sysctl.d/`, and check the merged view with `systemd-analyze cat-config sysctl.d`.
9. A sysctl key is missing at boot. The key belongs to a module that loads later, such as `br_netfilter`. Add the module to `/etc/modules-load.d/` so that it loads first.
10. A module loads by hand but not at boot. The entry is missing from `modules-load.d`, the module is not in the initramfs, or a name is misspelled. Check the boot log for the module and the service.
11. `NVML: Driver/library version mismatch`. A package upgrade replaced the user-space libraries while the old kernel module stayed loaded. Drain the node, then reload the modules or reboot.
12. `mmap` or `malloc` returns `ENOMEM`, although the machine has free RAM. The mapping count has reached `vm.max_map_count`. Raise it, and check `/proc/sys/vm/max_map_count` in the job environment.

### Checkpoint questions (20)

<details>
<summary>1. What is a loadable kernel module (`.ko`), where do modules live on disk, and what is `vermagic`?</summary>

A loadable kernel module is object code the kernel links into itself at run time, in ring 0. Each kernel release has its own tree under `/lib/modules/$(uname -r)/`. Every `.ko` carries a **`vermagic`** string (kernel version, SMP and preemption flags, compiler ABI) that the kernel checks on load. A mismatch fails with `Invalid module format`. Read it with `modinfo -F vermagic`.
</details>

<details>
<summary>2. What is the difference between `insmod` and `modprobe`, and what does `depmod -a` do?</summary>

`insmod /path/to/foo.ko` loads one file by path, with no dependency resolution and no `/etc/modprobe.d/` processing. `modprobe foo` looks up `foo` in `/lib/modules/$(uname -r)/modules.dep` (generated by `sudo depmod -a`), loads every prerequisite first, and applies the options and blacklists in `/etc/modprobe.d/*.conf`.
</details>

<details>
<summary>3. How do modules get loaded automatically when hardware is detected or at boot?</summary>

When the kernel finds a PCI or USB device it sends a `uevent` with a `MODALIAS` string, and `systemd-udevd` runs `modprobe` on that alias (matched against `modules.alias`). Modules listed in `/etc/modules-load.d/*.conf` load early at boot through `systemd-modules-load.service`. Root-storage and boot-network drivers are packed inside the `initramfs`.
</details>

<details>
<summary>4. Why is `blacklist nouveau` alone sometimes not enough, and why must you rebuild the `initramfs` after adding it?</summary>

`blacklist` stops only automatic loading through aliases, so a module that depends on `nouveau` can still pull it in. Add `install nouveau /bin/false` to close the gap. Early boot loads graphics and KMS drivers from the `initramfs` before the root filesystem mounts, so run `sudo update-initramfs -u` (or `sudo dracut -f`) or the blacklist is not included.
</details>

<details>
<summary>5. Why does `rmmod nvidia` fail with `Module nvidia is in use`, and what is the exact sequence to unload it cleanly?</summary>

The kernel refuses to unload a module while a process holds an open descriptor to `/dev/nvidia*` or dependent modules are loaded (check `cat /sys/module/nvidia/refcnt` and `holders`). Stop all user-space consumers (workloads, `dcgm`, `nvidia-fabricmanager`, `nvidia-persistenced`; find them with `sudo lsof /dev/nvidia*`), then unload in order: `sudo rmmod nvidia_drm nvidia_modeset nvidia_peermem nvidia_uvm nvidia`.
</details>

<details>
<summary>6. How does DKMS work, and what are the six most common reasons a DKMS build fails after a kernel update?</summary>

DKMS keeps module source under `/usr/src/<module>-<version>/` and on each kernel installation runs hooks that compile the `.ko` into `/lib/modules/<kver>/updates/dkms/`. Failures: (1) the matching headers or `kernel-devel` package is missing; (2) the system `gcc` differs from the one that built the kernel; (3) the new kernel changed internal C APIs the driver does not support (see `make.log`); (4) the `.ko` is unsigned on a Secure Boot host; (5) many nodes build at once and exhaust CPU, network or disk; (6) a partial upgrade leaves the new kernel without a driver and the node reboots with no GPU.
</details>

<details>
<summary>7. Why do large GPU fleets avoid compiling drivers with DKMS on compute nodes, and what do they use instead?</summary>

Compiling on 1,000+ nodes at once causes boot storms, slow node readiness, and drift when a few fail. Fleets build once in CI against a pinned kernel and deploy **precompiled `kmod` packages** (RHEL `kABI` `kmod-nvidia`, Ubuntu `linux-modules-nvidia-*`), **immutable golden images** (Packer or BCM), or prebuilt **GPU Operator driver containers**.
</details>

<details>
<summary>8. Explain the role of each kernel module in the NVIDIA stack: `nvidia`, `nvidia_uvm`, `nvidia_modeset`, `nvidia_drm`, `nvidia_peermem`, and `nvidia-fs`.</summary>

`nvidia` is the core GPU driver (`/dev/nvidia0..N`, `/dev/nvidiactl`). `nvidia_uvm` implements CUDA Unified Virtual Memory and page migration (`/dev/nvidia-uvm`). `nvidia_modeset` and `nvidia_drm` provide display, KMS and DRM support. `nvidia_peermem` registers GPU `HBM` with the InfiniBand or RoCE RDMA stack (`ib_core`), enabling **GPUDirect RDMA**. `nvidia-fs` enables **GPUDirect Storage (GDS)**.
</details>

<details>
<summary>9. What are `nvidia-fabricmanager` and `nvidia-persistenced`, and what happens if either is stopped or mismatched?</summary>

`nvidia-fabricmanager` is a user-space daemon on NVSwitch servers (HGX, DGX) that trains and configures NVLink routing across the GPUs, and its version must match the driver exactly. If not, multi-GPU CUDA or NCCL jobs fail to set up peer access even though `nvidia-smi` lists all 8 GPUs. `nvidia-persistenced` keeps driver state initialised while the GPU is idle, saving `1–2 seconds` of cold initialisation per job and preserving clock and power settings.
</details>

<details>
<summary>10. What is the difference between NVIDIA's open GPU kernel modules and proprietary kernel modules?</summary>

The open modules move most hardware management into signed firmware on the GPU's on-die **GSP** (*GPU System Processor*), and avoid tainting the kernel with a proprietary licence flag. The open flavour (`nvidia-open`) is dual MIT/GPL and is the recommended or required path for modern datacenter architectures (Turing, Ampere, Hopper, Blackwell, Grace). The user-space CUDA and NVML libraries stay proprietary and are identical in both.
</details>

<details>
<summary>11. What causes `Failed to initialize NVML: Driver/library version mismatch`, and how do you fix it?</summary>

A package upgrade (`apt upgrade`) replaced the user-space NVML and driver libraries (`libnvidia-ml.so.1`, `nvidia-smi`) on disk with a newer version while the older `nvidia.ko` stays loaded in RAM. Drain the node, then reload the `nvidia*` modules or reboot.
</details>

<details>
<summary>12. How do CUDA runtime versions inside containers (`CUDA 12.x`, `CUDA 13.x`) relate to the host's NVIDIA driver branch (`R525`, `R580`), and what are `CUBIN` and `PTX`?</summary>

Only the kernel driver (`nvidia.ko`) and the matching user-space driver library (`libcuda.so.1`) come from the host. The CUDA runtime (`libcudart.so`) lives in the container. The host driver must meet the minimum branch for that CUDA major (`R525+` for CUDA `12.x`, `R580+` for `13.x`) unless the `cuda-compat` libraries are installed. `nvcc` bundles native **`CUBIN`** binaries (`SASS`) and virtual **`PTX`** assembly in a fatbinary, so future GPU architectures can JIT-compile the `PTX`.
</details>

<details>
<summary>13. How do `nvidia-smi -lgc`, `nvidia-smi -ac`, `PYTORCH_ALLOC_CONF`, and `TF_FORCE_GPU_ALLOW_GROWTH=true` tune GPU behavior?</summary>

`nvidia-smi -lgc` locks the GPU core clocks and `nvidia-smi -ac <mem>,<gfx>` locks memory and graphics clocks, removing thermal and boost jitter that makes benchmark runs differ. `PYTORCH_ALLOC_CONF=expandable_segments:True,max_split_size_mb:128` reduces fragmentation in the PyTorch caching allocator. `TF_FORCE_GPU_ALLOW_GROWTH=true` stops TensorFlow pre-allocating 100% of VRAM at startup.
</details>

<details>
<summary>14. How do you sign an out-of-tree kernel module (`nvidia.ko`) for a UEFI Secure Boot node, and how do you verify the signature?</summary>

Generate an X.509 keypair (`openssl req -new -x509 -newkey rsa:2048 -keyout MOK.priv -outform DER -out MOK.der ...`), enroll the public key with `sudo mokutil --import MOK.der` and confirm on the boot console (or enroll it in UEFI `db` through Redfish or the BMC). Sign with `/usr/src/linux-headers-$(uname -r)/scripts/sign-file sha256 MOK.priv MOK.der nvidia.ko`, and verify with `modinfo nvidia | grep -E 'signer|sig_key'`.
</details>

<details>
<summary>15. How do `sysctl` keys map to `/proc/sys/`, how are they persisted, and why can a `/etc/sysctl.d/*.conf` setting fail silently at boot?</summary>

Dots become slashes (`vm.swappiness` is `/proc/sys/vm/swappiness`). Persist in `/etc/sysctl.d/90-gpu-node.conf` and apply with `sudo sysctl --system`. A setting fails silently at boot when its module is not loaded yet: if `systemd-sysctl.service` runs first, the `/proc/sys/` file does not exist (`br_netfilter` is an example). List the module in `/etc/modules-load.d/` so it loads first.
</details>

<details>
<summary>16. Why must `vm.max_map_count` be raised on GPU training nodes, and what symptom appears when the default (`65530`) is hit?</summary>

PyTorch `DataLoader` workers, memory-mapped dataset shards (`safetensors`, `mmap`), CUDA unified and pinned mappings, and JVMs create tens of thousands of virtual memory areas. At `65530`, `mmap()` or `malloc()` fails with `ENOMEM` ("Cannot allocate memory") even with hundreds of GiB of RAM free. Raise `vm.max_map_count` to `262144` or `1048576`.
</details>

<details>
<summary>17. Do `net.core.rmem_max`, `wmem_max`, and `net.ipv4.tcp_rmem` affect InfiniBand or RoCEv2 RDMA verbs traffic?</summary>

No. RDMA verbs (`ibv_post_send`, `ibv_post_recv`, as NCCL uses) bypass the Linux TCP/IP socket stack and move data directly between registered user or GPU memory buffers. `rmem_max` and `tcp_rmem` tune only kernel TCP and UDP sockets (S3 downloads, HTTP, TCP storage).
</details>

<details>
<summary>18. Why should multi-homed GPU nodes set `net.ipv4.conf.all.rp_filter = 0` or `2` (loose) and raise `net.ipv4.neigh.default.gc_thresh1/2/3`?</summary>

GPU nodes often have several NICs on overlapping or asymmetric routing fabrics, and strict reverse-path filtering (`rp_filter = 1`) silently drops incoming packets whose return route leaves through a different interface. `0` or `2` (loose) avoids that. On large flat cluster subnets with thousands of nodes and pods the ARP table overflows (`neighbour: arp_cache: neighbor table overflow`) unless you raise `gc_thresh1/2/3`.
</details>

<details>
<summary>19. How do you ensure `LimitNOFILE=1048576` and `LimitMEMLOCK=infinity` actually take effect for both SSH users and `systemd` services / containers?</summary>

`/etc/security/limits.d/*.conf` is read by `pam_limits.so` and applies only to PAM login sessions such as SSH. `systemd` services (`kubelet`, `containerd`, `slurmd`) ignore `limits.conf`, so set `DefaultLimitNOFILE=1048576` and `DefaultLimitMEMLOCK=infinity` in `/etc/systemd/system.conf.d/limits.conf` or in per-unit `[Service]` drop-ins, and also set them in the container runtime's default ulimits.
</details>

<details>
<summary>20. Walk through the diagnostic decision tree when `nvidia-smi` fails on a node after maintenance.</summary>

First `lspci | grep -i nvidia`: if the device is missing, check PCIe risers, power, BIOS, or `Xid 79` in the BMC logs or dmesg. If present, `lsmod | grep nvidia`: if not loaded, run `sudo modprobe nvidia` and read the error. `Module not found` means no module built for `uname -r`, `Invalid module format` a `vermagic` mismatch, `Required key not available` an unsigned module under Secure Boot, and a `nouveau` conflict means blacklist it and rebuild the initramfs. If loaded, read the `nvidia-smi` message: `Driver/library version mismatch` means reload the modules or reboot. On NVSwitch nodes also check `systemctl is-active nvidia-fabricmanager`.
</details>
## 1.28 Putting it together: tuning a Linux node for GPU and HPC work

### Basics before you start

In simple words, tuning means changing the settings of a machine so that it gives you the speed its hardware can deliver. A GPU server has many layers, from the firmware at the bottom to the job at the top, and each layer has settings that can help or hurt.

Here are the terms this part uses.

- **HPC.** High-performance computing. It means large jobs that use many CPUs, GPUs and fast networks together.
- **NUMA.** Non-uniform memory access. A large server has more than one CPU group, called a NUMA node. Each group has its own memory. A CPU reads its own memory quickly, and it reads the other group's memory more slowly. The best placement keeps a job, its memory and its GPU in the same NUMA node.
- **PCIe.** The bus that connects the GPU, the network card (NIC) and the NVMe disks to the CPU. A PCIe link has a speed (generation) and a width (number of lanes). A link that negotiates a smaller width or a slower generation is "downtrained", and it moves data more slowly.
- **NVLink and NVSwitch.** Fast links that join GPUs to each other inside one server. NVSwitch is the chip that connects many of them.
- **IRQ.** An interrupt request. It is a signal from a device, such as a network card, that asks the CPU to stop and handle some work. Each IRQ can be sent to chosen CPU cores.
- **Governor.** The policy that picks how fast each CPU core runs. The `performance` governor keeps the cores at full speed.
- **C-states.** Sleep levels for an idle CPU core. A deeper sleep saves power, but waking up takes time, and that time can make a job wait.
- **Pinned memory.** Memory that the operating system promises not to move or swap out. A GPU can copy data from it faster.
- **Baseline.** A saved record of how a healthy node looks and performs. You compare later nodes and later changes against it.
- **Drift.** The slow change of a node away from the settings that the rest of the fleet has.
- **Straggler.** A single slow node, or a single slow GPU, that holds back a whole job.

Here is a tiny example. Two nodes were bought together, and one trains 8% slower. The first step is not to guess. You compare the settings and the baseline of the two nodes, and you find the one difference that matters.

### Why this matters for AI infrastructure

In simple words, one slow node can slow down a whole training run, so every node must match the rest.

Picture a training run that was fast last week and crawls today. The code has not changed, so the on-call engineer has to stop reading logs and start looking at the machine itself. This part is about the work that keeps such a machine fast. It is about making a Linux server with GPUs deliver the hardware's full capability, proving that it does, and keeping it that way across a fleet.

This part is the capstone of the troubleshooting round for Linux. Every earlier chapter contributes a piece of the answer. Processes came first, then memory and NUMA, then scheduling and cgroups, namespaces, security, kernel modules and `sysctl`. Later chapters added methods, tracing, benchmarking and virtualisation. Here those pieces come together in one practical task, the kind you will meet again and again in your career. **Take a Linux server with GPUs, make it deliver the hardware's capability predictably, prove it, and keep it that way across a fleet.**

The cost logic behind that task is blunt. A single DGX or HGX class node costs hundreds of thousands of dollars, and it draws kilowatts of power. In a synchronous distributed training job, the slowest rank sets the speed of every other rank. One node with a throttled GPU, a badly placed data loader, a degraded PCIe link, a `vm.max_map_count` that is too low, or a NIC on the wrong NUMA node costs the whole job. Tuning is not about heroics on one machine. It is about making all nodes identical, within a tolerance you can measure, and finding the ones that are not.

Here are some situations you are likely to meet.

- NCCL all-reduce bandwidth varies by 20% between runs. After weeks of debugging, the cause turns out to be `numa_balancing` migrating pinned-memory pages, IOMMU translation in the DMA path, and a C-state wake-up in one data-loader thread.
- Throughput drops 6% after an OS image update, because THP, the CPU governor and a kernel parameter all reverted.
- A new rack of nodes passes `nvidia-smi` but fails `dcgmi diag -r 3`. Three GPUs run on a PCIe x8 link, and one runs on Gen3.
- A container job is OOM-killed three days into training, because a memory limit counted pinned buffers and page cache.
- Half the fleet trains 8% slower, because GRUB parameters were applied by hand on only some nodes.

This part gives you a layered node tuning playbook. It starts at BIOS and firmware, then moves through boot parameters, the kernel, OS services, memory, CPU and IRQs, storage, network, the GPU driver and runtime. It ends with containers and schedulers. Alongside the playbook you get a verification suite that runs in minutes, the configuration-as-code pattern that keeps a fleet consistent, and a retold performance case study. The case study shows how a careful method solves a real mystery. The part also has a lab in which you build your own node audit.

### Prerequisites and outcomes

You should know the earlier sections of this round first, because this part leans on all of them. The most important are memory and NUMA, CPU and cgroups, namespaces, security, kernel modules and `sysctl` (the first part of this chapter), and the method and tool sections on benchmarking and tracing. Slurm, Kubernetes, NCCL and the fabric get their own detail elsewhere. Here they appear only as the users of a well-tuned node.

When you finish this part, you should be able to do the following.

- Describe the hardware topology of a GPU server: sockets, NUMA nodes, PCIe switches, GPUs, NICs, NVMe, and NVLink or NVSwitch. Read it with `lscpu`, `numactl -H`, `lstopo`, `lspci -tv` and `nvidia-smi topo -m`.
- Apply a tuning stack and justify each choice. The stack covers BIOS and firmware settings, kernel boot parameters (`iommu`, `numa_balancing`, THP, C-states, isolation), `sysctl` and `ulimit` settings, the CPU governor and IRQ affinity, memory (huge pages, pinned memory, swap, dirty ratios), storage, network, GPU driver settings (persistence mode, clocks, ECC, MIG and MPS), the container runtime, Kubernetes (CPU Manager, Topology Manager, device plugin, GPU Operator) and Slurm (cgroup, binding, GRES).
- Bind processes, threads, memory, NICs and GPUs consistently to the right NUMA domains, in scripts, launchers and frameworks. PyTorch `DataLoader` workers are included.
- Decide which tuning knobs have contested or workload-dependent values, and settle them with A/B measurement rather than folklore.
- Build a node audit script, record a golden baseline, and detect drift. Express the configuration as code, using kickstart, autoinstall, cloud-init, golden images, Ansible, `tuned` and systemd, and roll it out safely with canaries.
- Retell and apply a methodology-driven investigation of an unexplained performance difference, the "unexplained win" case.
- Troubleshoot the classic node problems: PCIe downtraining, wrong NUMA binding, thermal and power throttling, fabric fallback, driver and module mismatch, memory limits, noisy neighbours, and drift.

### 1. The tuning stack, top to bottom

![Tuning stack](/img/tr/linux-09/05-tuning-stack.jpg)

*Figure 1.28.1. The seven layers of node tuning, from firmware to the scheduler.*

In simple words, a GPU node is a stack of layers. You build and check the bottom layer first, and then you add the layers above it.

A procurement team orders two identical GPU nodes, and the invoices agree down to the part numbers. Months later, one of them trains slower than the other, and nobody can say why. The answer usually hides in a layer of the machine that was never set on purpose. It helps to picture a GPU node as a stack of layers, with your workload at the top and the physical hardware at the bottom. Each layer has its own settings, and each one can hide a problem.

The order matters for two practical reasons. First, a lower layer cannot be fixed from above. An operating system cannot repair a PCIe link that negotiated at x8, and it cannot undo a BIOS setting that hides NUMA. Second, each layer must be verified before the next one is tuned. Otherwise you tune around a fault. So build and verify bottom-up, and diagnose symptoms top-down. Build from the bottom, and when something goes wrong in production, start from what the job sees and work down.

#### Guiding principles

1. Measure, then tune, then measure again. Take a baseline first (see the baseline discussion in section 11), change one thing at a time, and keep a rollback ready.
2. Keep things local. Keep the chain of storage, CPU memory, CPU thread, GPU and NIC inside one NUMA domain and under one PCIe switch wherever possible. Each cross-domain hop adds latency and uses interconnect bandwidth. Remote DRAM access can be roughly 1.5 to 2 times slower than local access. For example, one measured system showed about 80 ns for local access and about 140 ns for remote.
3. Prefer determinism over peak speed. Remove the sources of jitter, such as frequency scaling, deep C-states, THP compaction, NUMA balancing, swap, background daemons, IRQ migration and surprise power capping. In synchronous training, the slowest rank, which is the tail across ranks, is the metric that matters.
4. Keep the fleet uniform. Identical firmware, kernel, driver and settings matter. Variation is a defect, and the audit is how you find it.
5. Prefer no tuning to unexplained tuning. Every setting needs a recorded reason, a source and a test. A setting copied from another hardware generation is someone else's medicine, and it may not fit your patient.
6. Security is not optional. Keep the mandatory access control (MAC) system enabled, sign your kernel modules for Secure Boot, and apply least privilege. Document every exception.
7. Grace-class superchips put the CPU and GPU on one package, joined by a coherent link. That reduces locality problems but does not remove them. Linux still models CPU DRAM and GPU memory as separate pools. So keep threads on the local CPU, and configure huge pages and pinning.

#### Tune continuously and reduce bottlenecks across the stack

System tuning is not a one-time job, and it never really finishes. Workloads change, a new model arrives, and the CPU affinity or batch size that was best last quarter may not be best now. So monitor the key metrics on a regular schedule. Adjust CPU affinities, batch sizes and prefetch settings as the workload changes. Small gains add up over time.

The goal is for every layer to work in harmony, from the operating system and CPU up to the GPU driver and runtime. A slow memory allocation on the CPU can starve a GPU just as surely as a slow driver start. Find the bottleneck, fix it, and then look for the next one. Each fix removes some friction from data transfer and some waiting, so the hardware gets closer to its full potential.

### 2. Know the machine: topology first

![NUMA topology](/img/tr/linux-09/06-numa-topology.jpg)

*Figure 1.28.2. Sockets, memory, GPUs and NICs, the link types and the pinning rule.*

In simple words, topology is the map of which part of the server is close to which other part. You record that map before you tune, because a wrong guess here spoils every later step.

Here is a question worth thirty seconds of looking: which CPU cores can reach GPU 3's memory most directly? The answer is not written on the GPU. It belongs to the layout of the machine, and guessing it wrong costs you performance for the life of the node. That layout is the topology. It is the map of where the CPU cores, memory, PCIe switches, GPUs, NICs and NVMe drives sit, and which of them are close to each other. Record that map before you tune anything.

```bash
lscpu | egrep 'Model name|Socket|Core|Thread|NUMA|L3'          # sockets, cores per socket, SMT, NUMA nodes, cache
lscpu -e=CPU,NODE,SOCKET,CORE,L1d,L1i,L2,L3,ONLINE,MAXMHZ        # per logical CPU
numactl -H                                                       # NUMA nodes: CPUs, memory sizes, distances
lstopo --of ascii   # (hwloc) or: lstopo topo.svg                # full tree: packages, caches, PCIe, GPUs, NICs, NVMe
lspci -tv | less ; lspci -vv -s <BDF> | egrep 'LnkCap|LnkSta'    # PCIe tree and each link's capability versus status (speed/width)
nvidia-smi topo -m                                               # GPU-GPU (NV#/PIX/PXB/PHB/NODE/SYS), GPU-NIC, CPU & NUMA affinity
nvidia-smi --query-gpu=index,pci.bus_id,pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max --format=csv
cat /sys/bus/pci/devices/<BDF>/numa_node ; cat /sys/class/net/<ifname>/device/numa_node
ibstat ; ibv_devinfo ; rdma link ; ethtool <if> | egrep 'Speed|Duplex'
dmidecode -t memory | egrep 'Size|Speed|Locator' | head -40       # populated DIMM channels (missing DIMMs = lost bandwidth)
```

In the commands, `<BDF>` stands for the PCI address of a device, such as `0000:3b:00.0`. `<ifname>` is the network interface name, such as `ens1f0`. Replace each one with a real value.

Read the output of `nvidia-smi topo -m` with the connection codes in mind. Each code is a short statement about distance. `X` means the device itself. `NV#` means NVLink with that many links. `PIX` means the path crosses at most one PCIe bridge. `PXB` means it crosses several PCIe bridges. `PHB` means the path goes through a PCIe host bridge, which is the CPU's root complex. `NODE` means the path crosses PCIe host bridges within one NUMA node. `SYS` means the path crosses NUMA nodes, through the link between the CPU sockets.

Aim for GPU and NIC pairs at `PIX` or `PXB`, which is the best path for GPUDirect RDMA. GPUDirect RDMA lets the NIC read GPU memory without a copy through the CPU. Avoid `SYS` between a worker's CPU, GPU and NIC. Then record the whole matrix in the node's baseline.

Write these facts down for every node. Note the GPU-to-NUMA map, the NIC-to-NUMA map, the NVMe-to-NUMA map, and the CPU list for each NUMA node, including the SMT siblings. SMT (simultaneous multithreading, also called hyper-threading) means one physical core runs two hardware threads. Check the PCIe link speed and width of each device. Every GPU should run at its maximum generation and x16, and every NIC at its maximum. Confirm that all memory channels are populated, because missing DIMMs cost bandwidth. Confirm that all NVLink links are up. Keep this map with the baseline, since every later step depends on it.

#### Superchips such as Grace Blackwell

A superchip is a single package that holds both the CPU and the GPU. The Grace-based designs, such as GH200 and GB200, join the two with NVLink-C2C. That link gives coherent access between CPU and GPU memory, at up to about 900 GB/s in total bandwidth. Coherence removes many of the copy steps you would otherwise need.

Linux still treats the CPU DRAM and the GPU HBM (high-bandwidth memory) as two separate memory pools. So you still bind CPU threads to the local CPU NUMA node, and you keep the data near the CPU that feeds the GPU. The coherent link lowers the software overhead, but it does not remove the need for locality. Huge pages, prefetching and pinned memory still matter on these systems.

### 3. Firmware and BIOS

In simple words, firmware is the code on the board that runs before Linux starts. It decides what Linux is allowed to see. A setting in the BIOS can hide NUMA from the operating system, or it can leave deep sleep states on.

A node can boot cleanly, pass every GPU check, and still be throttled by a firmware option that was never set. Firmware sits below the operating system, and it decides what the operating system is even allowed to see. A BIOS that hides NUMA, or leaves deep C-states switched on, costs you performance that no amount of kernel tuning can win back. Firmware settings are chosen once per hardware generation, through vendor tooling, Redfish or the cluster manager (BCM). The audit then checks them on every node. Always follow the server vendor's reference profile for your model. The table below gives the concept behind each setting.

| Setting | Typical for GPU training nodes | Why / caution |
|---|---|---|
| Power/performance profile | Maximum performance / "HPC" profile | Disable aggressive CPU power saving; consistent clocks |
| C-states / package C-states | Limit deep states (C0/C1) | Wake-up latency causes jitter and GPU bubbles; costs idle power |
| SMT / hyper-threading | Vendor/workload-dependent (often on; some sites off or use one thread per core) | Test; affects per-thread performance and core counts for pinning |
| NUMA exposure | NUMA enabled; sub-NUMA clustering/NPS per vendor guidance; do **not** interleave sockets (no "node interleaving") | The OS and tools need real topology |
| IOMMU / VT-d / AMD-Vi | Enabled if virtualisation/SR-IOV/security needed; combine with `iommu=pt` | See section 4 |
| PCIe: ACS, ATS, Above-4G decoding, Resizable BAR, link speed | Per vendor guidance for GPUDirect RDMA and P2P: ACS often needs to be disabled on PCIe switches between GPU and NIC for P2P without hairpinning through the root complex; large BARs on | Verify with `nvidia-smi topo -m` and `ib_write_bw --use_cuda`; security trade-off (ACS isolates devices) |
| Memory | All channels populated, ECC on, appropriate memory mode, patrol scrub per vendor | Bandwidth and reliability |
| Turbo/boost | On unless deterministic benchmarking is required | Record the setting |
| SR-IOV | On if used | |
| Secure Boot | On if policy requires (then module signing pipeline, in the first part of this chapter) | |
| Firmware versions | Pinned, identical across fleet: BIOS, BMC, NIC (ConnectX), GPU VBIOS, NVSwitch, PSU, CPLD, drives | Mixed versions cause "identical node" differences |
| Boot mode | UEFI; network boot (PXE/HTTP Boot) enabled in the right order | Boot chapter of this round |
| Serial console / BMC SOL | On | Debugging and remote management |

Two rows deserve a second look. The PCIe row carries a security trade-off, because ACS is the feature that isolates devices from each other. The firmware row warns that mixed versions cause "identical node" differences, so pin every version and keep them identical across the fleet. Read the table once with the vendor's guide open beside you, and let the audit enforce it forever after.

### 4. Kernel boot parameters

In simple words, boot parameters are settings that you pass to the kernel on its command line, through the boot loader. They take effect at boot, and they are hard to change by accident once they are in the right place.

The kernel command line is one of the quietest places a fleet can drift. Someone edits it by hand on the node in front of them, the node reboots, and the change never reaches the image that built it. So change boot parameters only through the distribution's supported mechanism. On RHEL-family systems with BLS entries, use `grubby`. On Ubuntu, edit `/etc/default/grub` and run `update-grub`. For image builds, use your image tooling. Then verify the result with `cat /proc/cmdline`, and keep the parameters under version control.

```text
# Example baseline for a bare-metal HGX-class node (adapt; flags are workload and platform dependent)
console=tty0 console=ttyS0,115200n8
iommu=pt                    # IOMMU on, identity mapping for host-owned devices (lower DMA translation overhead); omit if you need strict isolation
numa_balancing=disable      # stop automatic NUMA page migration when you pin explicitly
transparent_hugepage=madvise   # or never/always: decided by measurement (below)
processor.max_cstate=1 intel_idle.max_cstate=1    # Intel; AMD: BIOS C-state control is more reliable
cpufreq.default_governor=performance
intel_pstate=passive        # or per vendor guidance
hugepagesz=1G hugepages=<N> default_hugepagesz=2M   # only if applications use explicit huge pages (DPDK, some inference stacks)
isolcpus=managed_irq,domain,<list> nohz_full=<list> rcu_nocbs=<list> irqaffinity=<housekeeping>   # only for jitter-critical designs
systemd.unified_cgroup_hierarchy=1     # cgroup v2
audit=1 crashkernel=<size>             # per distribution default
pcie_aspm=off                          # only on vendor advice (links dropping)
mitigations=...                        # leave default unless risk-accepted and measured
module_blacklist=nouveau               # also blacklist in modprobe.d + rebuild initramfs
```

In the block, `<N>`, `<list>`, `<size>` and `<housekeeping>` are placeholders. Replace each one with a real value for your node.

Several of these items are genuinely contested, and experienced engineers disagree about them. Settle each one with an A/B test on your own workload. An A/B test runs the same job twice, once with each setting, in alternating order, and compares the results.

- `iommu=pt`. With a default translation-enabled IOMMU, every device DMA needs IOMMU and IOTLB handling. DMA is the direct transfer of data between a device and memory. The IOTLB is the cache that speeds up that translation. Passthrough mode keeps the IOMMU available for VFIO and SR-IOV, but it uses identity mapping for host devices. Reports of better stability and bandwidth for RDMA and GPUDirect are common. Some GPUDirect configurations have their own IOMMU and ACS requirements. Do not use this setting where DMA isolation of untrusted devices is required.
- `numa_balancing=disable`. Automatic NUMA balancing unmaps pages to detect remote access, and then migrates them. With explicit pinning, through `numactl`, Slurm or Kubernetes binding, it only adds page faults and migration jitter. For unpinned workloads, it may help.
- THP. `always` can cause compaction stalls, when khugepaged or direct compaction pauses a process to build huge pages. `never` loses TLB efficiency for large-memory processes. The TLB is the CPU's cache of address translations. `madvise` lets applications that ask for huge pages benefit, and some allocators do ask. Training throughput often gains a few percent with huge pages. Latency-sensitive inference prefers deterministic behaviour. Check `/proc/vmstat` for the `thp_*` counters and `compact_stall`.
- C-states. Lower deep sleep means lower wake-up latency, but more idle power. For GPU nodes, you typically accept the extra power.
- `mitigations`. This is a security decision. Measure before you relax it, and keep the mitigations on multi-tenant hosts.
- Isolation (`isolcpus`, `nohz_full`). This is worth the effort for real-time or jitter-critical designs and for dedicated communication cores. For ordinary training, pinning plus cgroup cpusets, with housekeeping cores left free, is usually enough.

Choose each value by measurement, not by copying it from another machine. A setting that helped a neighbour's cluster tells you only that it did not hurt theirs.

### 5. Sysctl, limits and services

In simple words, this layer covers the kernel settings from the first part of this chapter, the resource limits, and the services that must run. A node can pass every boot-parameter check and still kill a long job, because a service limit was never raised.

Below the boot parameters sits the rest of the operating system layer. It holds kernel settings, resource limits and services. These are the files people copy from a blog post and then forget for three years. Every line in them needs a reason and a test. The first part of this chapter explains the mechanics of `sysctl`, and the table of tunables there gives the meaning of each key.

```ini
# /etc/sysctl.d/90-gpu-node.conf   (every line needs a reason and a test; see the sysctl tunables table earlier in this chapter)
vm.swappiness = 1                      # or 0 with swap off; cgroup memory.swap.max for jobs
vm.max_map_count = 1048576             # dataloader/mmap heavy jobs
vm.dirty_background_bytes = 1073741824 # prefer bytes forms on 1-2 TB RAM nodes
vm.dirty_bytes = 8589934592
vm.zone_reclaim_mode = 0
kernel.numa_balancing = 0
kernel.pid_max = 4194304
fs.file-max = 2097152
fs.inotify.max_user_watches = 524288
net.core.rmem_max = 134217728          # TCP paths only; RDMA unaffected
net.core.wmem_max = 134217728
net.ipv4.tcp_rmem = 4096 262144 134217728
net.ipv4.tcp_wmem = 4096 262144 134217728
net.core.netdev_max_backlog = 250000
net.ipv4.conf.all.rp_filter = 2        # loose, multi-homed fabric nodes
kernel.yama.ptrace_scope = 1
kernel.core_pattern = /var/crash/core.%e.%p.%t
```

The `vm.dirty_*` settings control how much written data may sit in memory before the kernel forces it to disk. Setting them in bytes, as this file does, is clearer on big-memory nodes, because the percentage forms then mean very large amounts. `kernel.yama.ptrace_scope = 1` limits which processes may attach a debugger to others. `kernel.core_pattern` sets where core dumps go.

```ini
# /etc/security/limits.d/90-hpc.conf (login sessions) and systemd unit/manager defaults (services, Slurm, containers)
*  soft  memlock  unlimited
*  hard  memlock  unlimited
*  soft  nofile   1048576
*  hard  nofile   1048576
*  soft  stack    unlimited
# systemd: DefaultLimitMEMLOCK=infinity DefaultLimitNOFILE=1048576   (and LimitMEMLOCK/LimitNOFILE in slurmd.service and containerd.service)
```

Check limits where the job actually runs, not where you happen to be typing. Run `ulimit -a` inside `srun`, inside a pod, or in a systemd service, and you will see what the job gets. Login-session limits do not apply to services or containers, so a value that looks correct in your shell can still be missing from the job.

Services need the same care and the same written reason. Enable and order `nvidia-persistenced`. Enable `nvidia-fabricmanager` as well, and make it start before GPU workloads on NVSwitch systems. Run `dcgm` or `nv-hostengine` with an exporter. Keep `chronyd` running for tight time sync in logs and some protocols. Use `irqbalance` only with a ban mask, or disable it and pin IRQs by hand. Enable `tuned` with a profile, along with `rasdaemon`, `node_exporter`, `sshd`, `slurmd` or `kubelet`, and `containerd`.

Disable what you do not need, and write down why. Examples are a display manager that grabs the GPU, `cups`, `avahi`, mDNS, and unneeded timers such as `apt-daily` on managed images. Decide deliberately about `systemd-oomd`, because it can fight job limits. Then run `swapoff`, or limit swap. Mask services that run periodic `nvidia-smi` calls unless you need them, because those calls contend on driver locks.

A systemd drop-in file lets you order `slurmd` after the GPU services. The block below is illustrative.

```ini
# /etc/systemd/system/slurmd.service.d/gpu-order.conf (illustrative ordering)
[Unit]
After=nvidia-persistenced.service nvidia-fabricmanager.service
Requires=nvidia-persistenced.service
```

Treat the `sysctl` file and the limits file as code. Each change should come with the test that proves it helped, and a note that says what would make you remove it.

### 6. Memory: pinning, huge pages, allocation policy

In simple words, memory problems are quiet. A job still runs, but slower than it should. Or it dies days later, when a limit is finally reached. Nobody sees the cause at the moment it happens. The settings below prevent both kinds of failure.

- Local allocation. By default, a process allocates memory from the NUMA node of the CPU it runs on. Memory allocated before pinning, or by threads that have since moved, may be remote. Bind at launch with `numactl --cpunodebind=N --membind=N`, or with the Slurm or Kubernetes equivalents.
- Policy inheritance is not always reliable. A `numactl` policy is inherited by `fork`ed children, but not necessarily by `spawn`ed or `exec`ed workers. It is also not guaranteed for threads that some Python frameworks create, or for processes started by container runtimes. Re-assert the binding in every worker, as section 7 shows. Verify it with `numastat -p PID`, `/proc/PID/numa_maps` and `taskset -cp`.
- Pinned memory, also called page-locked memory, is memory the operating system promises not to move or swap. Allocations such as `cudaHostAlloc`, or PyTorch's `pin_memory=True` paired with `non_blocking=True` on host-to-device copies, allow true asynchronous DMA. Pinned copies are often measured at 2 to 3 times the host-to-device PCIe throughput of pageable memory. The size of the gap depends on the platform, so measure it yourself with `bandwidthTest --memory=pinned` and `bandwidthTest --memory=pageable`. Pinned memory is a limited resource. Raise `RLIMIT_MEMLOCK` with `ulimit -l`. Pinned memory also counts against cgroup memory limits, and it cannot be swapped.
- Huge pages. Use the THP policy from section 4, or explicit huge pages for pinned buffers and RDMA registrations. The gain is typically a few percent, from fewer page faults and TLB misses, and it depends on the workload.
- Allocators. For data-pipeline processes that allocate heavily, tune `jemalloc` with `MALLOC_CONF="narenas:8,background_thread:true,dirty_decay_ms:10000,muzzy_decay_ms:10000"`, or tune `tcmalloc` with larger thread caches. This keeps freed memory from being returned to the system and faulted in again and again. Measure the result.
- Swap. Avoid it. A page that has been swapped out, and then sits behind a GPU copy, costs far more time. If swap exists for safety, set low swappiness and per-job `memory.swap.max=0`.
- Page cache and checkpoints. Large checkpoint writes fill the page cache, and then they stall. Use the `dirty_*_bytes` settings, `O_DIRECT` or `io_uring`, and `posix_fadvise(DONTNEED)` after writes. Asynchronous or distributed checkpointing helps too. Or write to fast local NVMe, then copy the result later.
- Memory limits in containers. You have two choices for training containers. Leave the memory unlimited and monitor it, or set the limit well above the expected peak. That peak includes pinned buffers, page cache and framework overhead. A generous limit avoids OOM kills days into a run. The `Guaranteed` QoS class requires requests equal to limits for CPU and memory.
- Grace-class. CPU LPDDR and GPU HBM stay as separate pools in Linux. Bind CPU threads locally, and configure huge pages. Coherent access removes some copy overhead, but it does not remove the need for locality.

Pick a memory policy for each job, and measure before you keep it.

#### The OOM killer and memory limits

In simple words, the OOM killer is the kernel's emergency step when memory runs out. It picks a process to kill, and the choice may not be the process that caused the trouble.

A memory limit protects the host, but it can also end your job. Without limits, one greedy container can take too much host memory. The host then starts to swap, and the Linux OOM (out-of-memory) killer may step in. The OOM killer is the kernel's emergency procedure for freeing memory, and it picks its victims with heuristics. It may choose your large training job, even when another process caused the pressure.

For this reason, many teams leave memory limits off training and inference containers. The job can then use all the memory it needs. If you do set a limit, put it above the peak you expect, and leave headroom. Watch usage with monitoring and alerts. A limit that is too tight can kill a job three days into a long run, and the log will not tell you why. To find out which limit killed a process, read `memory.events` in the cgroup, and read `dmesg` for the OOM report.

### 7. CPU placement and interrupts

In simple words, a process should run on the CPU cores that sit next to its GPU, and the device interrupts should be handled on cores that are near the device too.

Here is the failure this section prevents. A data loader runs on a CPU socket that sits far from the GPU it feeds. Every batch crosses the interconnect before it can reach the card. The GPU waits, the step time wobbles, and nothing in the profiler says "wrong NUMA node". The fix is placement. Each training process should run on the CPUs of the NUMA node that holds its GPU. The simplest pattern is one process per GPU, bound to that GPU's NUMA domain. The launcher below reads the GPU's NUMA node from sysfs, which is more robust than parsing the text of `nvidia-smi topo`. Then it binds the process with `numactl`.

The launcher sets `CUDA_DEVICE_ORDER=PCI_BUS_ID`. That line matters. By default, CUDA numbers its devices from the fastest to the slowest. `nvidia-smi` numbers them by PCI bus order. Without the setting, the GPU index that the launcher looks up and the GPU index that CUDA uses can point at different cards.

```bash
#!/usr/bin/env bash
# launch_bound.sh <gpu_index> -- <command...>     (illustrative; test on your platform)
set -euo pipefail
gpu="$1"; shift; [[ "${1:-}" == "--" ]] && shift
busid=$(nvidia-smi --query-gpu=pci.bus_id --format=csv,noheader -i "$gpu")   # e.g. 00000000:3B:00.0
bdf=${busid,,}; bdf=${bdf:4}                                                  # -> 0000:3b:00.0
node=$(cat /sys/bus/pci/devices/$bdf/numa_node); [[ $node -lt 0 ]] && node=0
echo "GPU $gpu ($bdf) -> NUMA node $node" >&2
export CUDA_DEVICE_ORDER=PCI_BUS_ID                 # match CUDA's numbering to nvidia-smi's PCI order
export CUDA_VISIBLE_DEVICES="$gpu"
exec numactl --cpunodebind="$node" --membind="$node" "$@"
```

The scheduler can do this for you, and that is often the better choice. Slurm offers `--gpus-per-task`, `--gpu-bind=closest` and `--cpu-bind=cores`, with `gres.conf` set to `AutoDetect=nvml` or to explicit `Cores=`. Kubernetes offers the CPU Manager with the `static` policy, the Topology Manager, and the device plugin described in section 9. When the scheduler does not handle it, set the affinity inside the framework, for the process and its workers:

```python
# in each training process (before creating DataLoader workers); worker_init_fn re-applies it
import os, psutil, ctypes
def numa_cpus(node):   # parse /sys/devices/system/node/node<N>/cpulist
    cpus = []
    for part in open(f"/sys/devices/system/node/node{node}/cpulist").read().strip().split(","):
        a, _, b = part.partition("-"); cpus += range(int(a), int(b or a) + 1)
    return cpus
def bind(node):
    psutil.Process().cpu_affinity(numa_cpus(node))
    libnuma = ctypes.CDLL("libnuma.so.1"); libnuma.numa_run_on_node(node); libnuma.numa_set_preferred(node)
# DataLoader(..., num_workers=N, persistent_workers=True, pin_memory=True, worker_init_fn=lambda wid: bind(node))
# do not call CUDA APIs inside worker_init_fn; pass the node by closure/env var
```

The `worker_init_fn` in that block re-applies the binding inside each DataLoader worker. A DataLoader is the PyTorch component that prepares batches, and its workers are the processes it starts to do that work. Do not call CUDA APIs in `worker_init_fn`. Pass the node number by closure or by environment variable instead.

The full helper, `get_gpu_numa_node(device)`, finds a GPU's NUMA node through an explicit fallback chain. It tries three tiers, in order.

1. NVML (`pynvml`, preferred). Normalise the GPU's PCI bus ID, taken from `torch.cuda.get_device_properties(device).pci_bus_id`, to an 8-hex-digit domain (`nvmlDeviceGetHandleByPciBusId_v2`). Then query the NUMA node directly with `nvmlDeviceGetNumaNodeId(handle)`, if the driver exposes it. If it does not, read the GPU's CPU-affinity bitmask with `nvmlDeviceGetCpuAffinity(handle, elems)`, and map those CPUs against `/sys/devices/system/node/node*/cpulist`. The majority NUMA node wins.
2. sysfs fallback. Read `/sys/bus/pci/devices/<bdf>/numa_node`. If the value is negative, return `0`.
3. CLI or process fallback. In shell scripts, parse `nvidia-smi topo -m -i $GPU | awk '/NUMA Affinity/ {print $NF}'`. Otherwise, fall back to the preferred node that `numactl --show` reports.

The `numa_run_on_node` call restricts CPU placement. The `numa_set_preferred` call biases allocations. Stricter memory binding uses `set_mempolicy` or `numa_bind`. Check that libnuma is available on your distribution, and check its version and soname too.

Set `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OMP_PROC_BIND` and `OMP_PLACES`, so that each rank's thread pool matches the cores you gave it. Oversubscription is a common silent loss, and it happens when more threads run than there are cores. Removing cross-NUMA traffic and migrations gains several percent. The bigger benefit is lower jitter from run to run.

SMT is the next choice. For per-core predictability, some sites give each rank one hardware thread per core, pinned to one sibling. Others disable SMT in the BIOS. Test both before you choose.

Set the governor with `cpupower frequency-set -g performance`, or use a tuned profile such as `throughput-performance`, `accelerator-performance` or `latency-performance`. Profile names differ by distribution. Check the real clocks with `turbostat`, and confirm there is no thermal or power-cap throttling in `dmesg` or the BMC.

```bash
cpupower frequency-info | egrep 'driver|governor'          # which driver and governor each core uses
cpupower idle-info                                          # which C-states exist and which are enabled
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor   # quick check of one core
turbostat --quiet --show Busy%,Bzy_MHz,PkgWatt,CoreTmp -i 5 # real clocks, power and temperature under load
```

GPU, NIC and NVMe interrupts should be served on cores in the same NUMA node as the device, and away from the cores that do the training work. You can also spread them across the cores local to the device.

```bash
grep -E 'mlx5|nvme|nvidia' /proc/interrupts | head                          # which IRQs, per-CPU counts
cat /proc/irq/<N>/smp_affinity_list ; echo <cpus> > /proc/irq/<N>/smp_affinity_list
set_irq_affinity.sh <ifname>   # vendor scripts distribute NIC IRQs on local cores (mlnx_affinity / set_irq_affinity_bynode.sh)
ethtool -l <if> ; ethtool -L <if> combined <n>                               # queues
systemctl disable --now irqbalance   # or configure IRQBALANCE_BANNED_CPUS
mpstat -P ALL 1 | egrep ' (soft|irq)'                                        # a CPU stuck at high %soft/%irq is an IRQ hot spot
```

Reserve housekeeping cores for kernel threads, `kubelet`, `containerd`, monitoring agents and IRQs. Use systemd `CPUAffinity=`, `kubelet --reserved-cpus`, Slurm `CoreSpecCount`, or `isolcpus` to do it. Verify every binding with the tools from section 6 before you trust a throughput number.

#### Keeping the CPU ahead of the GPU

The CPU does host-side work that the GPU cannot do for itself. It loads each batch from disk, tokenises and transforms the data, dispatches GPU kernels, and coordinates threads and processes. If that work is slow, or the OS schedules it badly, the GPU sits idle. Keep the cores that feed the GPU free of unrelated work. Set the CPU affinity so the right cores handle the right data, and move background daemons and OS tasks onto their own cores.

#### Scheduler priority and core isolation

Linux uses the Completely Fair Scheduler by default, and it works well for most jobs. A very latency-sensitive thread that feeds the GPU can get a real-time priority, using FIFO or round-robin scheduling. That thread then runs without being preempted by normal threads. Use this with care, because real-time threads can starve other processes.

If the thread already has a dedicated core, you often do not need a real-time priority. Core isolation is another tool. `cset`, the `isolcpus` and `nohz_full` kernel parameters, or a cgroup `cpuset` can leave cores free for your work. Then the scheduler keeps other work off those cores.

#### Finding a GPU's NUMA node in Python

The helper below finds a GPU's NUMA node. It tries NVML first, then sysfs, and then the process's current preferred node. Call it once at startup, before the process binds itself to CPUs. The code keeps each fallback step in this order. The CPU list parser accepts both the comma-separated sysfs form and the space-separated form that `numactl --show` prints.

```python
import glob, os, re, subprocess
import psutil
import torch
try:
    import pynvml as nvml  # pip install nvidia-ml-py
    _HAS_NVML = True
except Exception:
    _HAS_NVML = False

def parse_physical_cpu_list(phys_str: str):
    """Parse '0-3,8-11' or '0 1 2 3 8' -> [0,1,2,3,8,9,10,11] (commas or spaces)."""
    cpus = []
    if not phys_str:
        return cpus
    for part in re.split(r'[,\s]+', phys_str.strip()):
        if not part:
            continue
        if '-' in part:
            start, end = map(int, part.split('-'))
            cpus.extend(range(start, end + 1))
        else:
            cpus.append(int(part))
    return cpus

def get_numa_cpus_and_memory():
    """Return (current_cpu_mask, preferred_node) from numactl --show."""
    out = subprocess.run(["numactl", "--show"],
                         capture_output=True, text=True).stdout
    phys = re.search(r"physcpubind:\s*([\d \t]+)", out).group(1)
    cpus = parse_physical_cpu_list(phys)
    m = re.search(r"preferred node:\s*(-?\d+)", out)   # prints "(none)" when no node is preferred
    node = int(m.group(1)) if m else -1
    return cpus, node

def get_gpu_numa_node(device: int) -> int:
    """NVML first, then sysfs, then the current preferred node."""
    if _HAS_NVML:
        try:
            nvml.nvmlInit()
            props = torch.cuda.get_device_properties(device)
            pci = props.pci_bus_id  # '0000:03:00.0' or '00000000:03:00.0'
            domain, bus, devfn = pci.split(':')
            pci8 = f"{domain.rjust(8, '0')}:{bus}:{devfn}"
            try:
                handle = nvml.nvmlDeviceGetHandleByPciBusId_v2(pci8)
            except AttributeError:
                handle = nvml.nvmlDeviceGetHandleByPciBusId(pci8)
            # Direct NUMA ID, if the driver exposes it
            try:
                numa_id = nvml.nvmlDeviceGetNumaNodeId(handle)
                if isinstance(numa_id, int) and numa_id >= 0:
                    return numa_id
            except Exception:
                pass
            # Otherwise, derive it from the GPU's CPU affinity mask
            cpu_count = psutil.cpu_count(logical=True)
            elems = (cpu_count + 63) // 64
            mask = nvml.nvmlDeviceGetCpuAffinity(handle, elems)
            cpus = []
            for i, m in enumerate(mask):
                m = int(m)
                for b in range(64):
                    if m & (1 << b):
                        cpu_id = i * 64 + b
                        if cpu_id < cpu_count:
                            cpus.append(cpu_id)
            # Build a CPU-to-NUMA map from sysfs and choose the majority node
            cpu2node = {}
            for node_path in sorted(glob.glob("/sys/devices/system/node/node*")):
                node_id = int(os.path.basename(node_path).replace("node", ""))
                with open(os.path.join(node_path, "cpulist"), "r") as f:
                    for c in parse_physical_cpu_list(f.read().strip()):
                        cpu2node[c] = node_id
            counts = {}
            for c in cpus:
                n = cpu2node.get(c)
                if n is not None:
                    counts[n] = counts.get(n, 0) + 1
            if counts:
                return max(counts.items(), key=lambda kv: kv[1])[0]
        except Exception:
            pass
    # sysfs fallback
    try:
        pci = torch.cuda.get_device_properties(device).pci_bus_id
        with open(f"/sys/bus/pci/devices/{pci}/numa_node", "r") as f:
            val = int(f.read().strip())
        return val if val >= 0 else 0
    except Exception:
        pass
    # last resort: the current preferred node
    _, node = get_numa_cpus_and_memory()
    return node if node >= 0 else 0
```

The NVML path is the most direct answer. If the driver exposes the NUMA node, the helper uses it. If not, it reads the GPU's CPU affinity mask and maps those CPUs to NUMA nodes, and the node that holds most of them wins. The sysfs file is the next fallback. The `numactl --show` output is the final resort. The sysfs PCI address in the fallback must use the same format as the sysfs directory name, which is the four-digit domain form. If a call fails on one of these paths, the helper moves to the next path instead of stopping, so check which path your node actually used.

### 8. Storage, network and the GPU driver

In simple words, storage, network and the GPU driver are three places where a slow result can start. Each one has settings that you must choose on purpose, and the reasons matter as much as the values.

Three very different things can all present as "the GPU is slow": slow local disks, a slow fabric, or a driver that nobody configured. This section covers local and network storage, the host side of the network, and the GPU driver and runtime.

#### Local storage and filesystems

- Start with the disk layout. A typical layout puts the OS on a mirrored pair (RAID1) of small NVMe or SATA devices. Use the remaining NVMe drives as scratch, either striped (md RAID0 or an LVM stripe) or individually. Do not use parity RAID for scratch. Scratch holds the dataset cache, the container layers (`/var/lib/containerd` and the enroot cache) and checkpoint staging. Use the mount options `noatime` and `nodev,nosuid`, as your policy allows. Modern kernels default to `relatime`, which updates access times less often. Use XFS or ext4, aligned to the stripe, and enable `fstrim.timer`, which trims unused blocks on SSDs and NVMe on a schedule. Put container storage on its own partition, so that it cannot fill the root filesystem.
- Tune only after you have measured. Adjust queue depth, the I/O scheduler (`none` for NVMe), `read_ahead_kb` and `nr_requests`. Also check the NUMA locality of each NVMe drive to the workers that read it, and watch for thermal throttling under sustained load. Use `fio` for the measurements.
- Never mirror or parity the scratch unless durability requires it. Durability for checkpoints comes from copying them to shared or object storage.
- Network filesystems such as Lustre, GPFS, NFS and WekaFS need their mount options and client settings tuned as well. These include readahead, RPCs in flight, `nconnect` for NFS, client cache sizes and stripe counts. Metadata-heavy access patterns need attention too. Avoid many small files by packing datasets into shards. Validate the result with IOR and mdtest at job scale.
- Keep container image layers and writable layers on fast NVMe. Keep large mutable data on bind-mounted volumes, not in the overlay writable layer.

#### Network (host side)

- Start with the interfaces. A GPU node usually has three networks. The management network runs at 1 GbE or 10 GbE, and the BMC sits on a separate out-of-band path. The storage or front-end Ethernet carries storage and control traffic. The compute fabric, InfiniBand or RoCE, often has one NIC per GPU. Check each link's speed and width, and its firmware, with `mlxlink`, `mlxfwmanager` or `flint`, and with `ibstat`. Set the MTU end to end: jumbo frames on Ethernet and RoCE, and an IB MTU of 4096. For RoCE, configure PFC and ECN, and validate the lossless classes on both the NICs and the switches. PFC is priority flow control, and ECN is explicit congestion notification. Both keep a RoCE fabric from dropping packets under load. For InfiniBand, check Subnet Manager health.
- On the software side, pin the MOFED and DOCA versions together with the kernel and driver, as one release train. MOFED is the Mellanox OpenFabrics driver stack for the NICs. Make sure `nvidia_peermem` is loaded for GPUDirect RDMA, and use `rdma-core`. Verify the path with `ib_write_bw --use_cuda`. Set the NCCL environment with `NCCL_IB_HCA`, `NCCL_SOCKET_IFNAME`, `NCCL_NET_GDR_LEVEL`, and `NCCL_TOPO_FILE` when topology detection is incomplete in VMs.
- TCP still carries storage, the control plane and parameter services. Apply the buffer and congestion settings from the sysctl section of this chapter. Keep the RSS and RPS queues local to the NIC's NUMA node, and set the IRQ affinity to match. Check offloads with `ethtool -k`, ring sizes with `ethtool -g`, and the pause and flow-control policy.
- The firewall needs its own decision. InfiniBand traffic bypasses the host firewall, so protect it with fabric partitions. Where you firewall Ethernet fabric interfaces, allow RoCE v2 on UDP port 4791.
- For time, point chrony at a local source. Use PTP where you need tracing correlation.

Multinode training depends on the network as much as on the GPUs. Use an RDMA-enabled fabric, such as InfiniBand or Ethernet with RoCE, for traffic between nodes. Then tune the host side as well. TCP buffers, MTU and interrupt affinity all affect throughput during distributed training and inference. Check them with the fabric tools before you trust a benchmark.

#### GPU driver and runtime settings

The table below lists the GPU driver and runtime settings. Each row asks you to make a choice, and to record it.

| Setting | How | Guidance |
|---|---|---|
| **Persistence mode** | `nvidia-persistenced` service (`systemctl enable nvidia-persistenced`, preferred) or `nvidia-smi -pm 1` | Keep the driver initialised; saves `1–2 seconds` of cold driver initialization latency per job; negligible idle power cost; enable on all nodes |
| **Driver stays loaded** | Do not unload modules between jobs | Reload only for upgrades/troubleshooting |
| **Application clocks / locked clocks** | `nvidia-smi -lgc min,max` (lock GPU core clocks), `-rgc`, `nvidia-smi -ac <mem_clock>,<graphics_clock>` (application clocks for memory and graphics); `-lmc` for memory | For benchmarking determinism so thermal throttling in later runs does not skew results; in production leave GPU Boost on unless variance is a problem (then lock to a validated value); record the policy |
| **Power limit** | `nvidia-smi -pl W` | A slightly lower limit below TDP can reduce thermal throttling with minimal loss; or enforce rack power budgets; note the permitted range per SKU |
| **ECC** | `nvidia-smi -e 1` (needs reset) | Keep enabled on data-centre GPUs; disabling saves little and removes protection |
| **Compute mode** | `nvidia-smi -c DEFAULT` / `EXCLUSIVE_PROCESS` | Default for typical jobs; exclusive process for MPS or strict isolation |
| **MIG** | `nvidia-smi -mig 1` (reset needed), create GPU instances/compute instances; GPU Operator MIG Manager in Kubernetes | Only for multi-tenant small jobs/inference; no cross-GPU MIG P2P, CUDA IPC across GPU instances, or NCCL across MIG instances; plan partitions up front |
| **MPS** | `nvidia-cuda-mps-control -d`, `CUDA_MPS_ACTIVE_THREAD_PERCENTAGE` | Overlap kernels from several processes on one GPU (inference packing); no memory isolation; same-user considerations |
| **Kubernetes time-slicing** | Device plugin config | Coarse sharing without overlap |
| **Fabric Manager** | `nvidia-fabricmanager.service` (versions must match driver) | Mandatory on NVSwitch systems; verify `nvidia-smi nvlink -s` |
| **Retired pages / row remapping, Xid** | `nvidia-smi -q -d PAGE_RETIREMENT,ROW_REMAPPER`, `journalctl -k \| grep Xid` | Health checks; replace GPUs per vendor RMA thresholds |
| **GPUDirect Storage / RDMA** | `nvidia-fs`, `nvidia_peermem`, supported filesystems/NICs | Enable where supported; validate with `gdscheck`, `ib_write_bw --use_cuda` |
| **Memory oversubscription** | CUDA managed memory / UVM page migration (Hopper/Blackwell Page Migration Engine, PME) | Safety net, not a performance feature; avoid for training |
| **Framework allocator** | `PYTORCH_ALLOC_CONF=expandable_segments:True,max_split_size_mb:128` (formerly `PYTORCH_CUDA_ALLOC_CONF`), `TF_FORCE_GPU_ALLOW_GROWTH=true` for TensorFlow on-demand VRAM growth instead of pre-allocating all GPU memory, `torch.cuda.empty_cache()` sparingly | Fragmentation vs reuse; diagnose with `torch.cuda.memory_stats()` and `torch.cuda.memory_summary()` |
| **CUDA / driver compatibility** | Host driver at least as new as the CUDA runtime in the container requires (`R580` or newer for CUDA 13.x; `R525` or newer for CUDA 12.x; `cuda-compat` forward compatibility across minor/major updates; PTX + CUBIN fatbinaries across hardware generations) | Check NVIDIA's compatibility tables; containers carry the CUDA runtime (`libcudart.so`), hosts inject the driver libraries (`libcuda.so`, `libnvidia-ml.so`) |

Read the table one row at a time, and record the choice you make for each row. Boot order matters as much as the values. Load the modules, start `nvidia-persistenced`, start `nvidia-fabricmanager`, set the clocks, power and MIG policies, start DCGM, and run the health check. Only then start `slurmd` or `kubelet`, or mark the node schedulable. A node that fails any step stays **drained**. Drained means the scheduler will not place new work on it.

#### Driver, toolkit and CUDA versions

In simple words, the driver is the part on the host, and the toolkit is the part inside your container. They are different things, and each has its own version. The host driver must be new enough for the CUDA version that the container uses.

Three layers carry CUDA. The **driver** is the kernel module and its user-space library, and it comes from the host. The **CUDA runtime** is the library your program links against, such as `libcudart.so`, and it usually comes inside the container image. The **toolkit** is the full set of build tools, such as `nvcc`. A container image often carries the runtime and sometimes the toolkit, but never the driver. Check each layer on its own.

```bash
nvidia-smi                                         # header: Driver Version, and "CUDA Version" = newest CUDA the driver supports
cat /proc/driver/nvidia/version                    # the exact driver build that is loaded
nvcc --version                                     # toolkit inside the image, if one is installed
python3 -c "import torch; print(torch.version.cuda)"   # CUDA runtime that PyTorch was built with
```

The "CUDA Version" in the `nvidia-smi` header is not the toolkit you installed. It is the newest CUDA runtime that this driver can run. A container built for a newer CUDA than that will fail to start its CUDA calls. Compare the two numbers before you debug the application.

#### MIG basics

In simple words, MIG (Multi-Instance GPU) cuts one physical GPU into several smaller GPUs. Each piece has its own memory and its own compute units, and the pieces are isolated from each other. MIG suits small inference jobs and shared development use. It does not suit one large training job that needs every GPU.

The steps run in order. You enable MIG mode on the GPU, which needs a reset. You create GPU instances from a profile, and then compute instances inside them. Each piece then appears to CUDA as its own device.

```bash
sudo nvidia-smi -i 0 -mig 1                        # enable MIG mode on GPU 0 (may need a GPU reset)
nvidia-smi mig -lgip                               # list the GPU instance profiles this GPU supports
sudo nvidia-smi mig -cgi 1g.5gb,1g.5gb -C          # create two GPU instances, and a compute instance in each
nvidia-smi -L                                      # the MIG devices now show with their own UUIDs
sudo nvidia-smi mig -dci && sudo nvidia-smi mig -dgi   # destroy the compute and GPU instances
sudo nvidia-smi -i 0 -mig 0                        # turn MIG mode off again
```

Plan the partitions before you create them. Changing them later means you must stop everything that uses the GPU. Also note the limits that the table lists. NCCL cannot span MIG instances, and CUDA IPC does not cross them. A multi-GPU training job therefore needs the whole GPU, not slices of it.

#### Fabric Manager and NVSwitch

In simple words, on servers with NVSwitch, the GPUs talk to each other through a switch. Fabric Manager is the service that sets up that switch. If it is down, or the wrong version, the GPUs may show up in `nvidia-smi` and still fail to talk to each other.

The service runs on HGX and DGX-class systems. It must start before any GPU job runs. Its version must match the driver. Its log is normally at `/var/log/fabricmanager.log`.

```bash
systemctl status nvidia-fabricmanager             # running or failed, and the last log lines
systemctl is-active nvidia-fabricmanager          # prints active or inactive, for scripts
nvidia-smi nvlink -s                              # per-link state: up or down, and speed
nvidia-smi topo -m                                # NV# codes show that NVLink paths exist
tail -n 50 /var/log/fabricmanager.log             # the reason for a failed start
```

A fabric with a down link shows `inactive` in `nvidia-smi nvlink -s` for that link. A mismatch between the fabric manager and the driver usually shows up in the log as a start failure. Fix the version first, and then check the links again.

### 9. Containers, Slurm and Kubernetes as consumers of the tuned node

In simple words, the tuning you did on the node is kept only if the software above it keeps it too. A container runtime that injects the wrong libraries, or a scheduler that ignores the binding you set, can quietly undo your work.

You can tune a node perfectly and then lose all of it one layer higher up. A container runtime that injects the wrong libraries, or a scheduler that ignores the binding you set, will quietly undo your work. A tuned node is only useful if the software on top keeps its settings. This section covers the container runtime, Kubernetes and Slurm.

#### Container runtime

- Use the NVIDIA Container Toolkit, with CDI preferred. CDI is the Container Device Interface, a standard way to describe devices to a runtime. The toolkit injects the host driver libraries (`libcuda.so`, `libnvidia-ml.so`) and the device nodes (`/dev/nvidia0`, `/dev/nvidiactl`, `/dev/nvidia-uvm`, `/dev/nvidia-modeset`) into the container. The CUDA runtime (`libcudart.so`) comes from the image. With a properly configured container environment, performance stays within `< 2%` of bare-metal host execution. Red Hat's `MLPerf Inference v5.0` submission on OpenShift and Kubernetes matched bare-metal efficiency and latency.
- For NCCL over InfiniBand, use host networking (`--network=host` or `hostNetwork: true`), or an RDMA device plugin or SR-IOV CNI. An overlay network adds latency and NAT. If you are forced to use one, control the ports and interfaces with `NCCL_SOCKET_IFNAME` and the ephemeral port range.
- Set `--ipc=host` or a large `--shm-size` for DataLoader and NCCL shared memory, and add `--ulimit memlock=-1`. Do not bake the driver into images, and pin image digests.
- Keep data off the overlay writable layer. Use bind mounts to NVMe or parallel filesystem paths instead.
- Run cgroup v2 with the systemd driver. Then verify that the runtime enforces the GPU device cgroup entries.

#### Kubernetes

Kubernetes expresses the same ideas through its own knobs, and the names are different. The table below lists each concern and its mechanism.

| Concern | Mechanism |
|---|---|
| GPU allocation | NVIDIA device plugin (`nvidia.com/gpu`), GPU Operator (driver, toolkit, device plugin, DCGM exporter, GFD node labels, MIG manager) |
| CPU pinning | `kubelet` `cpuManagerPolicy: static`: `Guaranteed` pods with integer CPU requests get exclusive cores |
| NUMA alignment | `topologyManagerPolicy: single-numa-node` (strict) or `restricted`/`best-effort`; `memoryManagerPolicy: Static` for guaranteed memory pinning; device plugin must report topology hints |
| Reserved cores | `reservedSystemCPUs` / `kubeReserved` / `systemReserved` for daemons |
| Memory | `Guaranteed` QoS (requests = limits) for training pods; consider generous or no memory limits; hugepages resources |
| Network | hostNetwork or Multus + SR-IOV/RDMA device plugin; NCCL env via pod spec |
| I/O isolation | Not native in Kubernetes: use node-level cgroup v2 `io.max`/dedicated devices |
| Scheduling | Node labels/taints for GPU types and fabric domains, gang scheduling (Kueue, Volcano, KAI), topology-aware plugins |
| Jitter | Run homogeneous workloads per node; dedicate whole nodes (request all CPUs and GPUs) for performance-critical jobs |

The jitter row is the one to remember. Run similar workloads on each node, and dedicate whole nodes to performance-critical jobs by requesting all of their CPUs and GPUs.

#### Slurm

Slurm needs settings in three configuration files, plus flags at job launch. In `slurm.conf`, set `ProctrackType=proctrack/cgroup`, `TaskPlugin=task/cgroup,task/affinity`, `SelectType=select/cons_tres` and `GresTypes=gpu`. Use `CoreSpecCount` or `CpuSpecList` to reserve cores for housekeeping. In `cgroup.conf`, set `ConstrainCores=yes`, `ConstrainRAMSpace=yes` and `ConstrainDevices=yes`. In `gres.conf`, use `AutoDetect=nvml`, or write the device explicitly, for example `Name=gpu File=/dev/nvidia0 Cores=0-31`.

When you write a job script, use `--gpus-per-node`, `--ntasks-per-node`, `--cpus-per-task`, `--gpu-bind=closest`, `--cpu-bind=cores`, `--mem-bind=local` and `--exclusive` as the job needs them. Make sure memlock stays unlimited, either with `PropagateResourceLimitsExcept=MEMLOCK` or by setting it in the `slurmd` service. Also keep `UnkillableStepTimeout` in the configuration.

Prolog and epilog scripts, along with node health scripts, clean up the state a job leaves behind. A prolog runs before a job starts, and an epilog runs after it ends. They kill leftover processes, apply your `drop_caches` policy, reset GPUs after failures, and verify clocks.

### 10. Configuration as code and fleet operations

In simple words, a fleet stays uniform only when every node is built the same way. That is a pipeline problem, not a matter of discipline. Hand-built consistency lasts until the first busy week. The pipeline takes a change from Git through a canary to the whole fleet, in waves. A canary is one node, or a small group, that gets the change first, so that a problem is caught early.

A failed canary rejects the image. Drift or a fault sends the node back for diagnosis.

#### Provisioning pipeline

- Start with bare-metal provisioning. Nodes can boot over PXE or HTTP, using DHCP options, TFTP or HTTP, and UEFI. Kickstart handles RHEL-family systems, and Autoinstall with cloud-init handles Ubuntu. You can also stream or `dd` a golden image (`.qcow2`, `.raw`, `.squashfs`), or use BCM-managed images. A golden image is a prebuilt disk image that every node starts from. The storage layout is mirrored OS disks and unmirrored scratch. Set hostnames, SSH keys and host keys uniquely for each node. Regenerate the host keys and `machine-id` on first boot.
- Then decide what belongs in a golden image and what belongs in runtime configuration. Put the heavy, version-sensitive components in the image: the kernel, the GPU driver modules, MOFED and the toolkit. Build them once in CI against the pinned kernel, so that no node compiles DKMS modules. Apply per-node and site parameters at boot, with cloud-init, Ansible or BCM.
- The Ansible role is where most of this becomes repeatable. A skeleton role has tasks for each part of the node. It sets GRUB arguments with `grubby`, or with `lineinfile` plus `update-grub`, and a handler rebuilds and reboots. It sets `sysctl` through `ansible.posix.sysctl` with a `sysctl_file`. It also sets limits, services and their ordering, the tuned profile, persistence and the fabric manager, IRQ scripts, node-exporter and DCGM, and the audit script. A final `assert` task runs the audit and fails the play if the audit fails. Run the role with `--check --diff` in CI, and apply it with `serial:` so it rolls through the fleet. Never reboot the whole fleet in one batch.
- Then watch for idempotence and drift. Idempotent means that running the role again changes nothing. Run the role again on a schedule in check mode, and report any differences. Alert on any change in `/proc/cmdline`, `sysctl -a`, module versions, firmware versions or PCIe link status. Keep the audit result for each node in a database or metrics system.
- Then handle updates. The kernel, driver, MOFED and firmware move together. Hold their packages with `apt-mark hold` or `dnf versionlock`. Roll out the canary first, then the waves, and keep the previous image bootable for rollback.

#### Fleet health checks (what to automate)

1. Boot-time audit (section 11). It checks topology, links, settings and versions. It fails closed, so a failing node stays drained.
2. Prolog and epilog. The prolog verifies that GPUs are visible and healthy, ECC is clean, there has been no Xid since the last job, clocks are nominal, no leftover processes exist, memory is free and scratch space is available. Xid is the NVIDIA error code that the driver writes to the kernel log when the GPU reports a fault. The epilog resets that state.
3. Periodic checks. Run the quick `dcgmi diag -r 1` often, and run `-r 2` or `-r 3` on a schedule or after an incident. Run `nccl-tests` pair and ring tests across the fabric on a schedule. Also watch the InfiniBand and Ethernet error counters, PCIe AER and corrected-error rates, EDAC, SMART and NVMe health, temperatures and fans from the BMC, and power. PCIe AER is the PCIe advanced error reporting feature. EDAC is the kernel's error detection and correction reporting for memory.
4. Statistical outlier detection. Compare each node's reference-step time, NCCL bus bandwidth (busbw), GPU clocks and temperatures with the fleet median. Flag outliers beyond 3 MAD (median absolute deviation) for investigation. Stragglers are the expensive failure.

### 11. The node audit and baseline (verification suite)

In simple words, the audit is a script that checks a node against the settings you chose. It prints PASS or FAIL for each check. A baseline is a saved snapshot of a healthy node, so that a later node can be compared with it.

Before a node joins the pool, someone has to say yes to it, and that yes should come from a script rather than a feeling. The audit is also the part of this chapter you will come back to most often, so keep it small. Write one short script that prints PASS or FAIL for each check, and exits non-zero when any check fails. Adapt the expected values to your platform, including the GPU count, link speeds, kernel version string, cmdline tokens and `sysctl` values. Here is an illustrative skeleton. It is untested, so adapt it before use.

```bash
#!/usr/bin/env bash
# node_audit.sh - quick GPU node audit. Usage: node_audit.sh [expected_gpus] ; exit code = number of failures
exp_gpus=${1:-8}; fail=0
chk() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then echo "PASS  $name"; else echo "FAIL  $name"; fail=$((fail+1)); fi; }
val() { local name="$1" want="$2" got="$3"; if [[ "$got" == "$want" ]]; then echo "PASS  $name ($got)"; else echo "FAIL  $name (got '$got', want '$want')"; fail=$((fail+1)); fi; }

echo "== identity =="; uname -r; hostnamectl --static; cat /etc/os-release | head -2
echo "== kernel cmdline =="; for t in iommu=pt numa_balancing=disable; do chk "cmdline has $t" grep -qw "$t" /proc/cmdline; done
echo "== sysctl =="; val swappiness 1 "$(sysctl -n vm.swappiness)"; val max_map_count 1048576 "$(sysctl -n vm.max_map_count)"
val numa_balancing 0 "$(sysctl -n kernel.numa_balancing)"
echo "== memory =="; val THP "madvise" "$(sed 's/.*\[\(.*\)\].*/\1/' /sys/kernel/mm/transparent_hugepage/enabled)"
swapon --show --noheadings | wc -l | { read n; [[ $n -eq 0 ]] && echo "PASS  no swap" || echo "WARN  swap devices: $n"; }
echo "== limits =="; val memlock unlimited "$(ulimit -l)"
echo "== cpu =="; val governor performance "$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)"
echo "== gpus =="; n=$(nvidia-smi -L | wc -l); val gpu_count "$exp_gpus" "$n"
val persistence Enabled "$(nvidia-smi --query-gpu=persistence_mode --format=csv,noheader | sort -u | tr '\n' ' ' | sed 's/ $//')"
nvidia-smi --query-gpu=index,pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max,ecc.errors.uncorrected.volatile.total,clocks_throttle_reasons.active --format=csv,noheader |
while IFS=, read -r i gc gm wc wm ecc thr; do
  [[ "${gc// /}" == "${gm// /}" && "${wc// /}" == "${wm// /}" ]] && echo "PASS  GPU$i PCIe gen${gc// /} x${wc// /}" || echo "FAIL  GPU$i PCIe gen${gc// /}/${gm// /} x${wc// /}/${wm// /}"
  [[ "${ecc// /}" =~ ^(0|\[N/A\])$ ]] || echo "FAIL  GPU$i uncorrected ECC: $ecc"
done
chk "fabric manager active (NVSwitch systems)" systemctl is-active --quiet nvidia-fabricmanager
chk "no recent Xid errors" bash -c '! journalctl -k --since "-1 day" | grep -q "NVRM: Xid"'
echo "== network =="; command -v ibstat >/dev/null && ibstat | egrep 'State|Rate' | sort | uniq -c
echo "== modules =="; for m in nvidia nvidia_uvm nvidia_peermem; do chk "module $m" bash -c "lsmod | grep -q '^$m '"; done
echo "failures: $fail"; exit $fail
```

Three details in this script need care. The `ulimit -l` line reports the limit of the audit's own shell, not the limit of services. Check limits in the real environments, as section 5 explains. The module checks use `bash -c` so that the grep runs inside the check. A pipe written after `chk` would run outside it, and the check would then always pass. The fabric manager check fails on a node that has no NVSwitch, so turn that check off for PCIe-only nodes.

Collect the baseline once for each node generation or image, and store it with the image version. The commands below do that.

```bash
mkdir -p baseline/$(hostname); cd baseline/$(hostname)
{ uname -a; cat /proc/cmdline; lscpu; numactl -H; lspci -vv; nvidia-smi -q; nvidia-smi topo -m; ibstat; ibv_devinfo; ethtool -i <if>; sysctl -a; \
  systemctl list-unit-files --state=enabled; dmidecode; lsmod; modinfo nvidia | egrep 'version|license|vermagic'; } > env.txt 2>&1
dcgmi diag -r 2 > dcgm_r2.txt 2>&1 ; ./nccl-tests/build/all_reduce_perf -b 8 -e 8G -f 2 -g 8 > nccl_single.txt
```

Later, compare new nodes and later snapshots against this baseline, using `diff` or structured checks. Also compare them against the fleet distribution.

#### Node bring-up validation checklist

In simple words, this checklist is the order of steps for a new or repaired node. Each step must pass before you move to the next one. A node that fails any step stays drained.

1. Hardware and firmware. Check that every DIMM is populated, every GPU and NIC is listed by `lspci`, and the firmware versions match the fleet record.
2. Topology and links. Run the commands from section 2. Each GPU and NIC should run at its maximum PCIe generation and width. All NVLink links should be up.
3. Kernel and boot. Check `uname -r` against the image, and `cat /proc/cmdline` against the approved list. Check that the module tree exists for the running kernel, with `dkms status` if the node builds its own modules.
4. Kernel modules and Secure Boot. Load the `nvidia`, `nvidia_uvm` and `nvidia_peermem` modules, and check that they are signed when Secure Boot is on. Check that nouveau is not loaded.
5. Services. Start `nvidia-persistenced`, then `nvidia-fabricmanager` on NVSwitch systems. Then start `dcgm` or `nv-hostengine`.
6. Settings. Apply the sysctl values, the limits and the clock, power and MIG policies. Check each one against the baseline.
7. GPU health. Run `nvidia-smi`, then `dcgmi diag -r 1` for a quick check, and `dcgmi diag -r 2` for a fuller one on a new node. Check the Xid log for recent errors.
8. Fabric. Run `ib_write_bw --use_cuda` between two nodes, and the single-node and two-node `nccl-tests` runs.
9. Audit and baseline. Run `node_audit.sh` with exit code 0, and save the baseline bundle for the node.
10. Join the pool. Only now start `slurmd` or `kubelet`, or mark the node schedulable.

### 12. A case study: the unexplained 3 to 4 times win

In simple words, sometimes a system gets faster for reasons nobody can explain. That is exactly when you need a method rather than a guess. This case study shows the method on a real mystery, retold from Brendan Gregg's *Systems Performance*. The platform is a cloud, not a GPU node, but the technique is the one you will use on nodes.

Sometimes a system gets faster for reasons nobody can explain, and that is exactly when you need a method rather than a hunch. The earlier sections of this round gave you one, so here it is applied to a real mystery, retold from Gregg's *Systems Performance*, chapter 16. The case is a service that moved platforms and suddenly ran several times faster, and nobody on the team trusted the number. The platform is a cloud rather than a GPU node, but the technique is the one you will use on nodes.


Every investigation starts with the problem statement. A microservice that computes recommendations was moved from VM instances to a new container platform. One of its two components took 3 to 4 seconds per request on the VMs, and 1 second on the containers. A 3 to 4 times gain "sounded too good to be true". The question was whether the gain was permanent, or an artefact of the test.

The team had two initial hypotheses. One was better CPU cache use, because the component now ran alone. The other was bursting into idle CPU on the container platform.

The strategy was a fair comparison. A load balancer split traffic between the two environments at the same time. The analyst logged in to both hosts at once and ran identical commands. That compared the same time of day, with the same traffic mix. Access to the container *host*, not just the container, allowed any tool. The method was the 60-second checklist, then the USE method, then drill-down. The USE method checks the utilisation, saturation and errors of each resource.

Start with `uptime`. The load average was 85 on the VM, which had 48 CPUs, and 18 on the container host, which had 64 CPUs. The VM's load was about twice its CPU count. Next, `mpstat` showed the VM at about 2% idle, with about 98% user plus system time, and about 8% system time. The container host was about 78% idle. Each core has two hardware threads here. Going above 50% utilisation implies hyper-thread contention, so the VM's per-thread speed was degraded. The `vmstat` run queues matched the load averages, so the load was CPU-based. `iostat` and `sar` showed little disk and network activity.

The arithmetic gives the size of the CPU problem. The VM spent about 77% of its time waiting for a CPU, which is 85 / 48 − 1. Removing that wait would explain about a 4 times difference. But why was the load so different?

The static configuration check gave a partial answer. `/proc/cpuinfo` showed different processor generations. The VM had a 2.5 GHz base clock and a 33 MB last-level cache. The container host had 2.3 GHz and a 45 MB LLC. Cache size can matter a great deal, depending on the workload, so the analyst moved on to the hardware counters.

The counters told a sharper story. A PMC tool for the cloud, reading architectural counters, showed an IPC of about 0.57 on the VM and about 1.52 on the container. IPC means instructions per cycle, and a higher number means the CPU does more work per tick. That is a ratio of 2.6 times. The last-level-cache hit ratio was about 30% on the VM and about 90% on the container. Low IPC with a poor LLC hit ratio means the CPU is stalling on main memory. The VM's poor hit ratio had three contributing causes: its smaller LLC, the full workload running on it (with more instruction text and data) instead of one subcomponent, and heavy context switching.

Software events measured the rate of those switches. `perf stat -e cs -a -I 1000` showed about 2 million context switches per second on the VM. The container's process had about 1,000 per second.

Tracing showed the distribution. With BCC `cpudist`, threads on the VM typically ran for less than 10 µs on CPU before they left. The involuntary switches were confirmed by `nonvoluntary_ctxt_switches` and by `sched_switch` stacks. On the container, threads ran for 2 to 4 ms each time. Short slices prevent caches from warming up, so the VM's threads never got the chance.

The conclusion has three parts. First, there were no neighbours on the container host. The one container had all the caches and no contention. That condition will not last in production, once other tenants arrive. Second, the LLC size and workload differed. The VM's IPC was 2.6 times lower, driven by a 30% versus 90% LLC hit ratio, with a smaller cache, a bigger workload, many context switches and hyper-thread contention. Third, the VM was driven to saturation, with a load of 85 on 48 CPUs. That caused 2 million context switches per second and run-queue latency of about 4 times.

The lessons carry over to GPU nodes. State the problem first. Compare two systems at the same time. Use the checklist and the USE method to find the resource. Check the static configuration, such as the CPU model, cache sizes and SMT. Use PMCs for efficiency, looking at IPC and cache misses. Use software events for rates, and tracing for distributions such as on-CPU time and run-queue latency. Finally, state what will not persist, such as the advantage of running without neighbours. The result of this method is several quantified contributing factors, not a single cause.

### 13. Troubleshooting map

In simple words, this map starts from what you see, and it lists the likely causes and the first checks for each symptom.

When a node misbehaves, you rarely get to choose the question. The symptom chooses it for you. Match the symptom to the likely causes in the table, then run the first checks in the same row.

| Symptom | Likely causes | First checks |
|---|---|---|
| One rank slower than others | Thermal/power throttling, PCIe downtrain, different GPU clocks, ECC retired pages, noisy NUMA | `nvidia-smi -q -d PERFORMANCE,CLOCK,POWER`, `lspci -vv`, throttle reasons, `dcgmi diag`, per-rank step time |
| Run-to-run variance | THP/NUMA balancing/C-states, IRQs on training cores, background daemons, other tenants | `perf sched`, `mpstat`, `vmstat` THP counters, `top -H`, PSI |
| Low NCCL bandwidth | Wrong NIC/GPU affinity, fallback to TCP, GDR disabled, ACS enabled, MTU, one bad link | `NCCL_DEBUG=INFO`, `nvidia-smi topo -m`, `ib_write_bw --use_cuda`, port counters |
| H2D copies slow | Pageable memory, remote NUMA, PCIe x8/Gen3 | Pinned memory, `numastat`, link status, `nvbandwidth` |
| DataLoader stalls | Remote NUMA, too few workers, slow FS, small files, GIL, CPU quota | `iostat`, `perf`/flame graph, `pidstat`, cgroup `cpu.stat` |
| `mmap`/`ENOMEM` with free RAM | `vm.max_map_count`, `ulimit -l`, cgroup limit | `sysctl`, limits in the job environment |
| OOM kill in a long job | Memory limit counted pinned/cache; leak; QoS BestEffort/Burstable | `memory.events`, `dmesg`, QoS, limits above peak |
| Node fine after boot, degrades later | Thermal, memory fragmentation/THP, clocks, errors accumulating, leaked pinned memory | Time series of clocks/temp, `/proc/buddyinfo`, `/proc/vmstat`, error counters |
| Fleet differs after update | Image/GRUB/`sysctl`/driver drift | Run audit, diff against baseline |
| Fabric Manager/NVLink issues | Version mismatch, service not started before jobs | `nvidia-smi nvlink -s`, `systemctl status nvidia-fabricmanager`, logs |
| Secure Boot module failure | Unsigned module after kernel update | `dmesg`, signing pipeline (first part of this chapter) |

Start with the first checks in the row that matches what you see. Only then move on to the other causes in that row.

### 14. Hands-on lab: tune, audit, and prove

In simple words, this lab turns the chapter into practice on a machine you can afford to break. Do the steps in order, and write down every value you change.

Begin with the self-checking Python lab, and run it on your own machine, if you have the lab file from the source material. It verifies the `sysfs` `cpulist` range parsing (`0-3,8,12-14`). It checks the three-tier `get_gpu_numa_node` fallback chain (NVML, then sysfs, then `nvidia-smi topo -m`), and the `node_audit.sh` verification suite. It also covers the straggler math for synchronous distributed training, and the quantitative findings of Gregg's Chapter 16 case study (*The Unexplained Win*).

Next, move to a disposable GPU VM or bare-metal GPU node. The interactive node commands below were not run on live hardware, so treat the steps as a plan to validate. Work through them in order.

1. Build a topology report. Run the commands from section 2, and draw the topology by hand or from `lstopo` output. Fill in a table with the GPU, its PCI address, its NUMA node and its NIC. Add the PCIe links (current and max), and the DIMM population.
2. Capture the baseline before you tune anything. Save the baseline bundle from section 11. Run `dcgmi diag -r 2`, `nvbandwidth` or `bandwidthTest` (both pinned and pageable), and a single-node `all_reduce_perf`. Then run a reference training step: a fixed small model, a fixed seed, 200 steps, discarding the first 20. Record the step-time distribution, and the GPU clocks and temperature over time.
3. Apply the tuning in stages, one setting at a time, with A/B measurement and a rollback for each. Work through these in order: (a) governor performance; (b) `numa_balancing` off; (c) THP `never`, `madvise` and `always`, compared; (d) the `sysctl` set; (e) persistence mode; (f) a NUMA-bound launcher compared with an unbound one; (g) DataLoader worker affinity; (h) IRQ affinity for the NIC; (i) `iommu=pt`, on bare metal only, which needs a reboot. Record the effect of each setting on step time, on variance (the coefficient of variation, CoV, which is the standard deviation divided by the mean) and on NCCL busbw. Use at least 5 interleaved runs per setting, and compare the spread of the results, not only the average. Keep a table of settings and their observed effects, and remove any setting that shows no effect.
4. Break the node on purpose, and then detect the fault. Pin the process to the wrong NUMA node. Set `ulimit -l` low, and watch a pinned allocation fail. Set `vm.max_map_count` low, and trigger `mmap` failures. Drop the PCIe link speed if you can, or use a different slot. Limit the GPU clocks with `-lgc`, and watch the straggler effect on multi-GPU runs. Use the audit and the tools to detect each fault.
5. Write the audit script from section 11 for your platform. Run it on a healthy configuration and on a broken one. Then extend it with two checks of your own.
6. Encode the tuned settings as an Ansible role. The role covers GRUB arguments, `sysctl`, limits, services, `tuned`, persistence, and the audit install and assert. Run it in check mode first, then apply it, reboot, and audit again. Show idempotence: the second run should report no change.
7. Run the reference step in a container with the NVIDIA runtime, and compare it with the bare host. Try `--network=host`, `--ipc=host`, `--shm-size`, `--ulimit memlock=-1`, and CPU pinning with `--cpuset-cpus` and `--cpuset-mems`.
8. On Slurm (optional), run the same job with and without `--gpu-bind=closest --cpu-bind=cores`. On Kubernetes, compare a `Guaranteed` pod, with CPU Manager static and Topology Manager `single-numa-node`, against a Burstable pod. Check `cpuset.cpus` and `numa_maps` of the processes.
9. On a copy of the node, change one `sysctl` and one GRUB argument. Run the audit and the diff, and confirm that they catch the change. Then add that check to a cron job or systemd timer that exports a metric.
10. Run the case-study exercise. Using the method of section 12, investigate a deliberate difference between two nodes, for example one node with a CPU hog or with a different THP setting. Write a problem statement. Collect the 60-second checklist from both nodes at the same time, then run USE, a static config diff, `perf stat` for IPC and `cs` rates, and `runqlat` and `cpudist`. Finish with a conclusion that quantifies each contributing factor.

### 15. Common mistakes

- Tuning before you verify the topology and links, or copying settings from another hardware generation.
- Binding the main process but not its DataLoader workers or children, or assuming that `numactl` policy is inherited everywhere.
- Setting sysctls but leaving values only in `limits.conf`, which services and containers ignore.
- Disabling security controls instead of fixing labels or device access.
- Letting DKMS or unattended upgrades change the kernel, or running mixed driver, MOFED and Fabric Manager versions.
- Fixing one hero node by hand and not encoding the change in the image.
- Using `GPU-Util` as the success metric, tuning without A/B statistics, or ignoring variance. `GPU-Util` only says that a kernel was running at some point in the sample, not how much work was done.
- Leaving `irqbalance` at its default on pinned designs, or not isolating housekeeping cores.
- Placing performance-critical jobs on shared nodes that mix training and inference.
- Not draining nodes that fail the audit, and letting stragglers into jobs.

### 16. Interview angles

- "You inherit 200 GPU nodes with inconsistent throughput. What do you do?" Cover the audit, the baseline, outlier detection, configuration as code and canary rollouts.
- "Walk me through tuning a new HGX server for multi-node training, bottom to top."
- "Which settings do you consider contested, and how would you decide them?" Think about THP, SMT, `iommu=pt`, C-states and mitigations, and use A/B tests with variance.
- "How do you make PyTorch data loading NUMA-aware?" Cover the GPU-to-NUMA mapping, process and worker affinity, pinned memory and persistent workers.
- "What does Topology Manager do, and what are its limits?"
- "A GPU is slow on one node only. What do you check?" Look at throttle reasons, the PCIe link, ECC, clocks, NUMA, thermal behaviour and neighbours.
- "How would you validate a fabric and a node before putting them in service?" Walk through the bring-up checklist in section 11.
- "Explain the unexplained 3 to 4 times win, and say what methodology it demonstrates."

### Exercises

1. Build the stack bottom-up, and do the straggler math. (a) Explain why you build and verify a GPU node bottom-up (Hardware, then Firmware/BIOS, then Kernel/GRUB, then OS, then Driver, then Runtime, then Containers and Schedulers), but diagnose symptoms top-down. (b) Work out the effective step time and the cluster slowdown percentage when 63 ranks complete a step in `100.0 ms`, and 1 straggler rank on a degraded node takes `125.0 ms`. A synchronous step ends when the slowest rank finishes, so the effective step time is `125.0 ms`. That is a slowdown of 25% for the whole cluster, caused by one rank.

2. Work through the BIOS/UEFI settings and the contested kernel boot parameters. State the purpose and trade-off of each of the following on an HGX GPU node. (a) The BIOS Maximum Performance profile, the C-state limits (`processor.max_cstate=1 intel_idle.max_cstate=1`), Above-4G Decoding and Resizable BAR, and disabling PCIe ACS on GPU-NIC switches. (b) The kernel boot parameters `iommu=pt`, `numa_balancing=disable` and `transparent_hugepage=madvise`.

3. Trace the three-tier GPU NUMA fallback chain and DataLoader worker binding. (a) Trace `get_gpu_numa_node()` through its three tiers (NVML, then sysfs, then `nvidia-smi topo -m` or `numactl --show`), and explain how the sysfs `numa_node` value of `-1` is handled. It is treated as node `0`. (b) Trace the CPU list `0-3,8,12-14` through the parser. Then explain why PyTorch `DataLoader` needs `worker_init_fn` to re-apply the CPU and NUMA affinity inside each worker process. Explain why it also needs `pin_memory=True` (compare `bandwidthTest --memory=pinned` with `pageable`) and `persistent_workers=True`.

4. Work through GPU driver daemons, clock locking, allocators and scheduler integration. (a) State the required boot startup order, from kernel module load to `slurmd` or `kubelet` readiness. Explain how `jemalloc` (`MALLOC_CONF="narenas:8,background_thread:true,dirty_decay_ms:10000"`) and `PYTORCH_ALLOC_CONF=expandable_segments:True,max_split_size_mb:128` help with host and GPU memory allocation. (b) State the Kubernetes settings (`Guaranteed` QoS, `cpuManagerPolicy: static`, `topologyManagerPolicy: single-numa-node`) and the Slurm settings (`--gpu-bind=closest`, `--cpu-bind=cores`, `--mem-bind=local`) that enforce NUMA-aligned placement of GPU, CPU and memory.

5. Audit a node and plan a fleet rollout. Run the `node_audit.sh` checks on a healthy 8-GPU node and on a drifted node, and compare the two outputs. The script performs the 14 settings checks listed in checkpoint 18, plus the three module checks. Then explain how golden images, Ansible check-mode drift detection and `3 * MAD` statistical outlier gates keep a 1,000-node fleet uniform.

6. Walk through Gregg's chapter 16 case study, *The Unexplained 3 to 4 times Win*. Explain how Gregg investigated why a recommendation service took `3 to 4 seconds` on a `48`-CPU VM but `1 second` on a `64`-CPU container host. Cite the exact numbers from `uptime` (`85` versus `18`), `/proc/cpuinfo` (`33 MB` versus `45 MB` LLC), PMC data (`IPC 0.57` versus `1.52`, `LLC% 30%` versus `90%`), `perf stat -e cs` (`2,000,000` versus `1,000` cs/s), and `cpudist` (`less than 10 µs` versus `2 to 4 ms` on-CPU slices). Then explain which part of the win was an artefact that would disappear once neighbour tenants arrived.

### How it fails

In simple words, these are the failures that show up most often on a GPU node. Each one has a cause and a first fix.

1. A GPU is missing after a kernel update. The driver was not rebuilt for the new kernel, because DKMS could not build it or was never run. Check `dkms status` for the running kernel, and read `make.log`. Rebuild, or roll back the kernel.
2. The NVIDIA module is refused at load time under Secure Boot. It is unsigned, or its key is not in the MOK list. Check `mokutil --sb-state`, `modinfo -F signer nvidia`, and `dmesg`. Sign the module and enrol the key, rather than turning Secure Boot off.
3. `nvidia-smi` cannot talk to the driver, with the message that it could not communicate with the NVIDIA driver. The module is not loaded, or a newer user-space library is paired with an older module. Check `lsmod`, `dmesg`, and the versions in `/proc/driver/nvidia/version`.
4. A GPU shows a PCIe link at x8 or Gen3, while its maximum is higher. The link was downtrained, often by a bad riser, a loose card or a BIOS setting. Compare `LnkCap` and `LnkSta` in `lspci -vv`, and reseat the card or check the riser before you tune anything else.
5. Two GPUs on a node work alone, but a multi-GPU job fails to set up peer access. The Fabric Manager is stopped, or its version does not match the driver. Check `systemctl status nvidia-fabricmanager`, and read `/var/log/fabricmanager.log`.
6. A job is much slower on one node. The node is throttling, or its NUMA binding is wrong. Check the throttle reasons with `nvidia-smi -q -d PERFORMANCE`, and check `numastat -p` on the job's processes. Compare the node with the baseline.
7. A job gets `ENOMEM` from `mmap`, with plenty of free RAM. The mapping count has hit `vm.max_map_count`, or the locked memory limit is too low for pinned buffers. Check `/proc/sys/vm/max_map_count` and `ulimit -l` inside the job.
8. A long job is OOM-killed on day three. The cgroup limit was set below the real peak, which included pinned buffers and page cache. Check `memory.events` and `dmesg`, and set the limit above the measured peak.
9. A limit that looks right in your shell is missing in the job. The value was set in `limits.conf`, which services and containers ignore. Check `ulimit` inside `srun`, inside the pod, or with `/proc/<pid>/limits`, and set the value in the systemd defaults or the runtime.
10. After a reboot, the nodes differ from one another. A hand-made change to the kernel command line or to `sysctl` was lost, because it never reached the image or the Ansible role. Run the audit, then diff the result against the baseline.
11. The audit passes on one node and fails on its twin. The two nodes differ in firmware, driver, or one sysctl value. Diff the `env.txt` files from the two baselines.
12. A new image makes every node slower. A kernel parameter or a governor reverted during the image build. Diff `/proc/cmdline` and the governor against the previous image, and roll back the canary.

### Checkpoint questions (20)

<details>
<summary>1. Why does a single slow node degrade an entire 1,024-GPU synchronous training job, and why must tuning focus on fleet uniformity rather than hero-node peak numbers?</summary>

In synchronous distributed training, each step waits at collective communication barriers, such as `AllReduce`, `AllGather` and `ReduceScatter`, until the **slowest rank** arrives. One node that is 20% slower therefore slows all 1,024 GPUs by 20%. That is why fleet engineering aims to make every node identical within a tight, audited tolerance, and to drain outliers automatically.
</details>

<details>
<summary>2. Why do you build and verify a GPU server bottom-up (Hardware -> Firmware -> Kernel -> OS -> Driver -> Workload), but diagnose symptoms top-down?</summary>

Software in a higher layer cannot repair a lower one. No `sysctl` or PyTorch flag can fix a GPU PCIe link negotiated at `x8` Gen3, or a missing DIMM channel. So provisioning and verification have to check from the hardware upward. When you investigate a live slowdown, start at the workload metric, such as `tokens/s` or the step-time breakdown. That way you only drill into the resources that sit on the critical path.
</details>

<details>
<summary>3. How do you read `nvidia-smi topo -m`, and which GPU-to-NIC topology code is required for full-speed GPUDirect RDMA?</summary>

The topology legend runs from fastest to slowest: `NV#` (`#` NVLink lanes), `PIX` (at most one PCIe switch), `PXB` (multiple PCIe switches), `PHB` (crossing a PCIe Host Bridge within one NUMA node), `NODE` (crossing NUMA nodes within a socket), and `SYS` (crossing the inter-socket UPI or xGMI link). For full-speed GPUDirect RDMA, each GPU and its paired RDMA NIC should sit at **`PIX`**, sharing the same PCIe switch, on the same NUMA node.
</details>

<details>
<summary>4. List seven critical BIOS/UEFI settings for bare-metal GPU training servers.</summary>

The seven settings are: (1) the Maximum Performance or HPC power profile; (2) C-states restricted to `C0` and `C1`, to remove wake-up jitter from the cores; (3) NUMA enabled, with node interleaving disabled; (4) Above-4G Decoding and Resizable BAR (`ReBAR`) enabled, for large GPU memory apertures; (5) the IOMMU (`VT-d` or `AMD-Vi`) enabled, paired with `iommu=pt` on bare metal; (6) PCIe ACS disabled on the GPU-NIC switch ports, following the vendor's GPUDirect RDMA guidance for P2P; and (7) identical, pinned firmware for the BIOS, BMC, GPU VBIOS, NVSwitch and ConnectX NIC across all nodes.
</details>

<details>
<summary>5. Explain the rationale and trade-offs of the kernel boot parameters `iommu=pt`, `numa_balancing=disable`, and `transparent_hugepage=madvise`.</summary>

`iommu=pt` keeps the IOMMU active for SR-IOV and VFIO. It sets up a 1:1 identity mapping for host-owned DMA devices, which avoids IOTLB translation overhead on high-rate RDMA, NVMe and GPU DMA. `numa_balancing=disable` stops the kernel from periodically unmapping pages and migrating them across sockets, which matters once ranks and workers are explicitly pinned. `transparent_hugepage=madvise` reduces the chance of synchronous compaction stalls, because huge pages are built only for regions that ask for them, while still allowing opt-in `2 MiB` huge pages.
</details>

<details>
<summary>6. How do you verify that `memlock unlimited` (`ulimit -l`) and `nofile 1048576` (`ulimit -n`) are actually active inside your training job?</summary>

Running `ulimit -a` in an interactive root SSH shell only tests PAM's `/etc/security/limits.d/*.conf`. Services such as `slurmd`, `containerd` and `kubelet` ignore PAM `limits.d`. So you must also set `DefaultLimitMEMLOCK=infinity` and `DefaultLimitNOFILE=1048576` in `/etc/systemd/system.conf.d/`, along with the container runtime `ulimit` settings. Then verify with `srun ... bash -c 'ulimit -l -n'` or `kubectl exec ... -- sh -c 'ulimit -l -n'`, run inside the actual job container.
</details>

<details>
<summary>7. Trace the 3-tier fallback chain used by `get_gpu_numa_node(device)` in chapter 3 of *AI Systems Performance Engineering* to find a GPU's home NUMA node.</summary>

The chain has three steps. (1) NVML (`pynvml`, the primary method): normalize the GPU's PCI bus ID to an 8-digit domain (`nvmlDeviceGetHandleByPciBusId_v2`), then query `nvmlDeviceGetNumaNodeId(handle)` directly. Or read `nvmlDeviceGetCpuAffinity(handle)` and match the CPU bitmask against `/sys/devices/system/node/node*/cpulist`. (2) sysfs fallback: read `/sys/bus/pci/devices/<bdf>/numa_node`, and treat `-1` as `0`. (3) CLI or process fallback: parse `nvidia-smi topo -m -i $GPU`, or use `numactl --show`.
</details>

<details>
<summary>8. Why is launching a training script under `numactl` sometimes not enough for PyTorch `DataLoader` workers, and how do you fix it?</summary>

When `DataLoader` spawns worker processes, especially with the `spawn` or `forkserver` start method, or when native thread pools start up, the CPU affinity or memory policy can be reset. Pass a **`worker_init_fn`** to `DataLoader` that binds each worker's CPU affinity, with `psutil.Process().cpu_affinity(...)` or `os.sched_setaffinity`, and binds the `libnuma` policy to the GPU's NUMA node. Use `persistent_workers=True` so the workers survive across epochs, and set `pin_memory=True` with `non_blocking=True`.
</details>

<details>
<summary>9. How much faster are host-to-device PCIe transfers from pinned memory compared to pageable memory, and what tool measures both directly?</summary>

Pinned transfers, from `cudaMallocHost` or `pin_memory=True`, are often measured at **`2x` to `3x`** the speed of pageable transfers in both directions. The exact gap depends on the platform. Pageable memory must first be copied by the CPU into an internal driver staging buffer. Pinned memory also allows true asynchronous overlap with GPU compute. Measure both directly on the host with `bandwidthTest --memory=pinned` and `bandwidthTest --memory=pageable`, or with `nvbandwidth`.
</details>

<details>
<summary>10. How should NIC, NVMe, and GPU hardware interrupts (`IRQs`) and housekeeping daemons be placed on a GPU server?</summary>

Stop `irqbalance` from moving interrupts onto training cores. Either disable `irqbalance` and run `set_irq_affinity_bynode.sh`, or write `/proc/irq/<N>/smp_affinity_list` directly, so that each NIC's and NVMe's IRQs land on cores in its own NUMA node. Or set `IRQBALANCE_BANNED_CPUS`. Confine host housekeeping daemons, such as `kubelet`, `containerd`, `slurmd` and exporters, to reserved housekeeping cores. Use `systemd` `CPUAffinity=`, `kubelet --reserved-cpus`, or Slurm `CoreSpecCount` to do that.
</details>

<details>
<summary>11. How should local NVMe drives be configured on a GPU compute node?</summary>

Use a small mirrored pair (RAID1) for the OS root filesystem. Stripe the remaining fast NVMe drives with `mdadm` RAID0 or an LVM stripe, and never use parity RAID 5 or 6. Format them with XFS or ext4, mounted with `noatime`, run `fstrim.timer`, and set the I/O scheduler to `none`. The result is high-bandwidth, ephemeral scratch for dataset caching, container `/var/lib/containerd` storage, and local checkpoint staging before an asynchronous upload to shared or object storage.
</details>

<details>
<summary>12. State the required boot-time startup order for GPU services before a node accepts Slurm or Kubernetes jobs.</summary>

(1) Load the kernel modules (`nvidia`, `nvidia_uvm`, `nvidia_peermem`, `nvidia-fs`, `mlx5_core` and `mlx5_ib`). (2) Start `nvidia-persistenced.service`. (3) Start `nvidia-fabricmanager.service` on NVSwitch systems. (4) Apply the clock, power and MIG policies. (5) Start `dcgm` or `nv-hostengine`. (6) Run the boot-time `node_audit.sh` health gate. (7) Only if `node_audit.sh` passes with `exit 0`, start `slurmd.service` or `kubelet.service`. Otherwise, keep the node drained.
</details>

<details>
<summary>13. How do `nvidia-smi -lgc`, `nvidia-smi -ac`, `PYTORCH_ALLOC_CONF`, `TF_FORCE_GPU_ALLOW_GROWTH=true`, and `jemalloc` tune runtime behavior?</summary>

`nvidia-smi -lgc` and `-ac <mem>,<gfx>` lock the GPU clocks, which makes benchmarks deterministic. `PYTORCH_ALLOC_CONF=expandable_segments:True,max_split_size_mb:128` reduces PyTorch VRAM fragmentation. `TF_FORCE_GPU_ALLOW_GROWTH=true` stops TensorFlow from grabbing 100% of VRAM at startup. On the host CPU side, preloading `jemalloc` with `MALLOC_CONF="narenas:8,background_thread:true,dirty_decay_ms:10000,muzzy_decay_ms:10000"` prevents arena bloat and page-fault churn in multi-threaded data loaders.
</details>

<details>
<summary>14. What is the CPU/GPU performance overhead of running AI workloads in containers with the NVIDIA Container Toolkit versus bare metal?</summary>

Containers share the host kernel, and they reach `/dev/nvidia*` and `/dev/infiniband/*` directly, using the host-injected `libcuda.so.1`. So the runtime overhead is **`< 2%`** compared with bare metal. Red Hat's `MLPerf Inference v5.0` submission on OpenShift and Kubernetes matched bare-metal throughput and latency. It paired host networking or SR-IOV, `--ipc=host` or a large `--shm-size`, and `--ulimit memlock=-1`.
</details>

<details>
<summary>15. Which Kubernetes `kubelet` policies and Pod QoS settings are required to get exclusive, NUMA-aligned CPUs, memory, and GPUs?</summary>

Run the Pod in the **`Guaranteed` QoS class**, where `requests` equal `limits` for both CPU and memory, with an integer CPU request. The `kubelet` must be configured with **`cpuManagerPolicy: static`**, **`topologyManagerPolicy: single-numa-node`** (or `restricted`), **`memoryManagerPolicy: Static`**, and `--reserved-cpus` for system daemons.
</details>

<details>
<summary>16. Which Slurm configuration settings and `srun` flags enforce NUMA-local CPU, memory, and GPU binding?</summary>

In `slurm.conf` and `cgroup.conf`, set `ProctrackType=proctrack/cgroup`, `TaskPlugin=task/cgroup,task/affinity`, `SelectType=select/cons_tres`, `ConstrainCores=yes`, `ConstrainRAMSpace=yes` and `ConstrainDevices=yes`. In `gres.conf`, set `AutoDetect=nvml`. At job launch, use `srun` with `--gpus-per-node=8`, `--ntasks-per-node=8`, `--gpu-bind=closest`, `--cpu-bind=cores` and `--mem-bind=local`.
</details>

<details>
<summary>17. What belongs inside a baked Golden Image versus boot-time configuration management, and why?</summary>

Bake the heavy, kernel-coupled parts into the golden image once, in CI: the pinned Linux kernel, the precompiled NVIDIA driver `.ko` modules, the MOFED or DOCA RDMA stack, the NVIDIA Container Toolkit, and the monitoring and observability tools. Doing this in CI avoids DKMS compile storms on the nodes and avoids drift. Apply the per-node identity at boot, such as the hostname, IP address, regenerated SSH host keys and `/etc/machine-id`, along with site configs, through cloud-init, Ansible or BCM.
</details>

<details>
<summary>18. What 14 items does `node_audit.sh` check before allowing a GPU node into the scheduling pool?</summary>

`node_audit.sh` runs these 14 checks: (1) `iommu=pt` in `/proc/cmdline`; (2) `numa_balancing=disable` in `/proc/cmdline`; (3) `vm.swappiness == 1`; (4) `vm.max_map_count == 1048576`; (5) `kernel.numa_balancing == 0`; (6) THP mode `madvise`; (7) zero active swap devices; (8) `ulimit -l == unlimited`; (9) CPU `scaling_governor == performance`; (10) the expected GPU count is present (`8`); (11) GPU persistence mode is `Enabled`; (12) every GPU's PCIe link gen and width equal its maximum, with `0` uncorrected ECC errors; (13) `nvidia-fabricmanager` is active; and (14) there are zero `NVRM: Xid` errors in `journalctl -k` over the last 24 hours. The script also runs three module checks (`nvidia`, `nvidia_uvm`, `nvidia_peermem`), which are not part of the 14.
</details>

<details>
<summary>19. In Gregg's Chapter 16 Case Study (*The Unexplained 3 to 4x Win*), what three quantified factors explained why the container ran `3 to 4x` faster than the VM?</summary>

(1) **No neighbours on the container host.** The container host was `78%` idle, with a load of `18` on `64` CPUs. The VM was saturated, at `2%` idle and a load of `85` on `48` CPUs, which means `85/48 - 1 = 77%` of its time was spent waiting for a CPU. That explains the `~4x` delay. (2) **A larger LLC and a smaller working set.** The container host had a `45 MB` LLC against `33 MB` on the VM, and it ran only one subcomponent. It reached a **`90%` versus `30%` LLC hit ratio** and an **`1.52` versus `0.57` IPC (`2.6x`)**. (3) **Context-switch thrashing on the VM.** The overloaded VM suffered **`2,000,000` context switches per second**, with `< 10 µs` on-CPU bursts (from `cpudist`). The container had `1,000` cs/s and `2–4 ms` bursts.
</details>

<details>
<summary>20. Why was it critical in the Chapter 16 Case Study to warn management that part of the `3 to 4x` container speedup would not last?</summary>

A large part of the container's advantage came from running **alone on an empty 64-CPU host**, with full access to the `45 MB` L3 cache and no run-queue wait. Once production tenants, who are neighbours on the same host, move onto the container host, LLC contention and CPU scheduling wait will return.
</details>

### Sources and review notes

- Sources used for this part:
  - AI Systems Performance Engineering, chapter 3 (OS, Docker and Kubernetes tuning for GPU environments). It covers NUMA awareness and CPU pinning, the three-tier NUMA lookup, pinned and pageable memory, huge pages, scheduler and interrupt affinity, swapping, filesystem caching, CPU frequency and C-states, host allocators, the GPU driver settings and their effects, the container runtime overhead, CUDA driver compatibility, and the Kubernetes CPU, Topology and Memory Managers.
  - Systems Performance, second edition, by Brendan Gregg, chapter 16 (case study *An Unexplained Win*). It compares a 48-CPU VM at load 85 with a 64-CPU container host at load 18.
  - Supercomputers for Linux SysAdmins, by Sergey Zhumatiy (Slurm and HPC node practices, and housekeeping-core guidance).
  - The operating system provisioning and hardening notes of the NVIDIA DevOps book, volume 10. They cover kernel and GRUB parameters, `sysctl`, PXE and Kickstart, golden images, DKMS compared with prebuilt modules, and Ansible role patterns.
- Parts that are the author's synthesis, not a quotation from a source: the `node_audit.sh` script, the `launch_bound.sh` wrapper, the provisioning-to-canary pipeline, and the bring-up checklist. Treat them as a starting point for your own platform.
- None of the interactive commands in this part were run on live hardware. Validate them on a canary node before any fleet rollout.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what each output means, and a fix. Work through the checks before you change anything. Start by stating the symptom, look at the wide picture, pick the layer that is failing, get evidence, fix the smallest thing, and then check that the symptom is gone.

The outputs in these cases are typical, not copied from one machine. Your own output will differ in version numbers and paths, but the shape of the answer is the same.

#### Case 1: nvidia-smi fails after a kernel update

Situation: the node was patched overnight and rebooted. Jobs fail at start, and `nvidia-smi` prints an error. The old kernel is still listed in the boot menu.

What you check first:

1. `uname -r` to see which kernel booted, and `dkms status` to see whether the driver was built for it.
2. `lsmod | grep nvidia` to see whether any NVIDIA module is loaded.
3. `modinfo -k "$(uname -r)" nvidia | head -3` to see whether a module file exists for this kernel.
4. `grep -i 'nvidia\|dkms' /var/log/apt/history.log | tail -5` on Debian or Ubuntu, or `journalctl -u dkms` if the build ran as a service, to see what the update did.
5. `cat /var/lib/dkms/nvidia/*/$(uname -r)/x86_64/log/make.log | tail -20` only if `dkms status` shows a failed or missing build.

```text
$ uname -r
6.8.0-51-generic
$ dkms status
nvidia/550.127.05, 6.8.0-45-generic, x86_64: installed
$ lsmod | grep nvidia
(no output)
$ nvidia-smi
NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that the latest NVIDIA driver is installed and running.
```

What the output tells you: the node booted into `6.8.0-51`, but DKMS only built the driver for `6.8.0-45`. The module for the new kernel was never built, so no `nvidia` module is loaded and `nvidia-smi` cannot reach the driver. The message from `nvidia-smi` does not name the cause. The `dkms status` line is the cause.

The fix: install the matching headers, then build and install the driver for the running kernel. If the build fails, read `make.log`, and fix the headers or compiler it names. Load the module, check the GPUs, and drain the node until the audit passes.

```text
$ sudo apt install linux-headers-$(uname -r)
$ sudo dkms install -m nvidia -v 550.127.05 -k $(uname -r)
$ sudo depmod -a && sudo modprobe nvidia
$ nvidia-smi -L
GPU 0: NVIDIA H100 80GB HBM3 (UUID: GPU-...)
```

If the build cannot succeed for the new kernel, boot the previous kernel from the menu, and pin the kernel package until the driver supports the new one.

#### Case 2: Secure Boot rejects the module

Situation: after a rebuild, the module is present, but the load fails. The node has Secure Boot enabled, and the build pipeline was changed last week.

What you check first:

1. `mokutil --sb-state` to confirm that Secure Boot is on.
2. `sudo modprobe nvidia` to read the exact error from the load.
3. `modinfo -F signer nvidia ; modinfo -F sig_key nvidia` to see whether the module carries a signature.
4. `sudo mokutil --list-enrolled | grep -i subject` to see which keys the firmware trusts.
5. `dmesg | grep -i 'module verification\|required key\|rejected'` for the kernel's own message.

```text
$ mokutil --sb-state
SecureBoot enabled
$ sudo modprobe nvidia
modprobe: ERROR: could not insert 'nvidia': Key was rejected by service
$ modinfo -F signer nvidia
(no output)
$ sudo mokutil --list-enrolled | grep -i subject
subject: CN=Ubuntu Secure Boot ...
```

What the output tells you: the module has no signer at all, so it was built and not signed. The error is `Key was rejected by service`, which means the kernel refused the unsigned module. A signed module with an unknown key would show the signer and fail with `Required key not available`. Here the list of enrolled keys has no key of yours, so nothing can verify this module even if you signed it.

The fix: create or reuse the signing key, and enrol it once with `mokutil --import`. Reboot, and confirm the enrolment in the blue MOK Manager screen. Then set `mok_signing_key` and `mok_certificate` in `/etc/dkms/framework.conf` so that each build is signed, rebuild the module, and load it.

```text
$ sudo mokutil --test-key MOK.der
MOK.der is already enrolled
$ sudo modprobe nvidia && lsmod | grep '^nvidia ' | head -1
nvidia               ...
```

Do not turn Secure Boot off to get past this. Disabling it removes a protection, and the next kernel update would hit the same problem.

#### Case 3: modprobe works by hand but not at boot

Situation: after a reboot, the GPU is missing. Running `sudo modprobe nvidia` by hand afterwards brings it back. The module is in the same place both times.

What you check first:

1. `cat /etc/modules-load.d/*.conf` to see whether the module is listed for boot.
2. `systemctl status systemd-modules-load.service` and `journalctl -b -u systemd-modules-load` to see what the boot-time loader did.
3. `journalctl -k -b | grep -i nvidia | head` to see whether the kernel tried to load the module at boot.
4. `lsinitrd /boot/initramfs-$(uname -r).img | grep nvidia` on dracut systems, or `lsinitramfs /boot/initrd.img-$(uname -r) | grep nvidia` on Debian and Ubuntu, to see whether the module and its options are in the boot image.
5. `systemd-analyze cat-config modprobe.d | grep -i 'nvidia\|nouveau'` to see whether a blacklist applies at boot.

```text
$ cat /etc/modules-load.d/gpu.conf
nvidea
nvidia_uvm
$ journalctl -b -u systemd-modules-load
systemd-modules-load[612]: Failed to find module 'nvidea'
$ lsmod | grep nvidia
(no output)
$ sudo modprobe nvidia        # typed by hand with the right name, it works
```

What the output tells you: the boot-time list asks for a module called `nvidea`, which does not exist. `systemd-modules-load` logs that it cannot find the module, skips the line, and carries on, so the boot is not stopped. The by-hand command works because you typed the right name. A dash and an underscore are the same to the kernel, but a letter typed wrongly is a different name. Check the spelling of every line in the file, and read the journal for the word "Failed".

The fix: correct the name in `/etc/modules-load.d/gpu.conf`, so that `nvidia` comes before `nvidia_uvm`. Check the initramfs contents if the module must load before the root filesystem, and rebuild the initramfs if it is missing. Reboot once, and confirm with `lsmod`.

```text
$ printf 'nvidia\nnvidia_uvm\n' | sudo tee /etc/modules-load.d/gpu.conf
$ sudo modprobe -n -v nvidia nvidia_uvm            # dry run: prints the insmod steps without loading
$ sudo reboot
$ lsmod | grep -c '^nvidia'
4
```

If the module loads at boot but then disappears, look for a `blacklist` or `install ... /bin/false` line in `systemd-analyze cat-config modprobe.d`, and for a stale copy of the module in the initramfs.

#### Case 4: sysctl change lost after reboot

Situation: someone tuned `vm.swappiness` and `vm.max_map_count` on the node yesterday. The jobs ran well. After today's reboot, the values are back to the old defaults, and a job fails with `ENOMEM`.

What you check first:

1. `sysctl vm.swappiness vm.max_map_count` to see the current values.
2. `ls -l /etc/sysctl.d/` and `grep -r 'swappiness\|max_map_count' /etc/sysctl.conf /etc/sysctl.d /run/sysctl.d /usr/lib/sysctl.d` to see whether any file sets them.
3. `systemd-analyze cat-config sysctl.d` to see the merged view, with the source of each line.
4. `journalctl -b -u systemd-sysctl` to see whether the boot-time service applied the file.
5. `tuned-adm active` to see whether a tuned profile is in charge.

```text
$ sysctl vm.swappiness vm.max_map_count
vm.swappiness = 60
vm.max_map_count = 65530
$ ls /etc/sysctl.d/
10-console-messages.conf  99-sysctl.conf
$ grep -r 'swappiness' /etc/sysctl.conf /etc/sysctl.d /run/sysctl.d /usr/lib/sysctl.d
(no output)
```

What the output tells you: no file on this node sets the key, so the value was never saved. The earlier tuning was done with `sysctl -w` only, which lasts until the next reboot. If the grep had shown a line in a later file, such as `99-sysctl.conf` with `vm.swappiness = 60`, that file would have overridden an earlier value. The tuned profile check tells you whether `tuned` would write the value back after boot.

The fix: write the values into one file, `/etc/sysctl.d/90-gpu-node.conf`, and remove the same keys from any file that would override them. Apply the file with `sudo sysctl -p /etc/sysctl.d/90-gpu-node.conf`, then reboot and check the value again. Keep the file in configuration management, so that every node receives the same values.

```text
$ echo -e 'vm.swappiness = 1\nvm.max_map_count = 1048576' | sudo tee /etc/sysctl.d/90-gpu-node.conf
$ sudo sysctl --system | grep -E 'swappiness|max_map_count'
* Applying /etc/sysctl.d/90-gpu-node.conf ...
vm.swappiness = 1
vm.max_map_count = 1048576
$ sudo reboot
$ sysctl vm.swappiness vm.max_map_count
vm.swappiness = 1
vm.max_map_count = 1048576
```

If the value still reverts after the reboot, look for a later file that sets it, using the merged view from `systemd-analyze cat-config sysctl.d`, or for a tuned profile that writes it at start.
