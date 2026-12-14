---
id: "tr-linux-09"
title: "Kernel modules, sysctl and GPU node tuning"
sidebar_label: "9. Modules, sysctl and GPU nodes"
sidebar_position: 9
description: "Kernel modules, DKMS, Secure Boot, initramfs and sysctl, then the layers of a tuned GPU node."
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
<summary>5. Why does `rmmod nvidia` fail with `Module nvidia is in use`, and what is the exact sequence to unload it cleanly?</summary>

The kernel refuses to unload a module while a process holds an open descriptor to `/dev/nvidia*` or dependent modules are loaded (check `cat /sys/module/nvidia/refcnt` and `holders`). Stop all user-space consumers (workloads, `dcgm`, `nvidia-fabricmanager`, `nvidia-persistenced`; find them with `sudo lsof /dev/nvidia*`), then unload in order: `sudo rmmod nvidia_drm nvidia_modeset nvidia_peermem nvidia_uvm nvidia`.
</details>

<details>
<summary>6. How does DKMS work, and what are the six most common reasons a DKMS build fails after a kernel update?</summary>

DKMS keeps module source under `/usr/src/<module>-<version>/` and on each kernel installation runs hooks that compile the `.ko` into `/lib/modules/<kver>/updates/dkms/`. Failures: (1) the matching headers or `kernel-devel` package is missing; (2) the system `gcc` differs from the one that built the kernel; (3) the new kernel changed internal C APIs the driver does not support (see `make.log`); (4) the `.ko` is unsigned on a Secure Boot host; (5) many nodes build at once and exhaust CPU, network or disk; (6) a partial upgrade leaves the new kernel without a driver and the node reboots with no GPU.
</details>

<details>
<summary>11. What causes `Failed to initialize NVML: Driver/library version mismatch`, and how do you fix it?</summary>

A package upgrade (`apt upgrade`) replaced the user-space NVML and driver libraries (`libnvidia-ml.so.1`, `nvidia-smi`) on disk with a newer version while the older `nvidia.ko` stays loaded in RAM. Drain the node, then reload the `nvidia*` modules or reboot.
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

### 1. The tuning stack, top to bottom

![Tuning stack](/img/tr/linux-09/05-tuning-stack.jpg)

*Figure 1.28.1. The seven layers of node tuning, from firmware to the scheduler.*

In simple words, a GPU node is a stack of layers. You build and check the bottom layer first, and then you add the layers above it.

A procurement team orders two identical GPU nodes, and the invoices agree down to the part numbers. Months later, one of them trains slower than the other, and nobody can say why. The answer usually hides in a layer of the machine that was never set on purpose. It helps to picture a GPU node as a stack of layers, with your workload at the top and the physical hardware at the bottom. Each layer has its own settings, and each one can hide a problem.

The order matters for two practical reasons. First, a lower layer cannot be fixed from above. An operating system cannot repair a PCIe link that negotiated at x8, and it cannot undo a BIOS setting that hides NUMA. Second, each layer must be verified before the next one is tuned. Otherwise you tune around a fault. So build and verify bottom-up, and diagnose symptoms top-down. Build from the bottom, and when something goes wrong in production, start from what the job sees and work down.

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

### 3. Memory: pinning, huge pages, allocation policy

In simple words, memory problems are quiet. A job still runs, but slower than it should. Or it dies days later, when a limit is finally reached. Nobody sees the cause at the moment it happens. The settings below prevent both kinds of failure.

- Local allocation. By default, a process allocates memory from the NUMA node of the CPU it runs on. Memory allocated before pinning, or by threads that have since moved, may be remote. Bind at launch with `numactl --cpunodebind=N --membind=N`, or with the Slurm or Kubernetes equivalents.
- Policy inheritance is not always reliable. A `numactl` policy is inherited by `fork`ed children, but not necessarily by `spawn`ed or `exec`ed workers. It is also not guaranteed for threads that some Python frameworks create, or for processes started by container runtimes. Re-assert the binding in every worker, as section 7 shows. Verify it with `numastat -p PID`, `/proc/PID/numa_maps` and `taskset -cp`.
- Pinned memory, also called page-locked memory, is memory the operating system promises not to move or swap. Allocations such as `cudaHostAlloc`, or PyTorch's `pin_memory=True` paired with `non_blocking=True` on host-to-device copies, allow true asynchronous DMA. Pinned copies are often measured at 2 to 3 times the host-to-device PCIe throughput of pageable memory. The size of the gap depends on the platform, so measure it yourself with `bandwidthTest --memory=pinned` and `bandwidthTest --memory=pageable`. Pinned memory is a limited resource. Raise `RLIMIT_MEMLOCK` with `ulimit -l`. Pinned memory also counts against cgroup memory limits, and it cannot be swapped.
- Huge pages. Use a transparent huge pages (THP) policy that suits the job, or explicit huge pages for pinned buffers and RDMA registrations. The gain is typically a few percent, from fewer page faults and TLB misses, and it depends on the workload.
- Allocators. For data-pipeline processes that allocate heavily, tune `jemalloc` with `MALLOC_CONF="narenas:8,background_thread:true,dirty_decay_ms:10000,muzzy_decay_ms:10000"`, or tune `tcmalloc` with larger thread caches. This keeps freed memory from being returned to the system and faulted in again and again. Measure the result.
- Swap. Avoid it. A page that has been swapped out, and then sits behind a GPU copy, costs far more time. If swap exists for safety, set low swappiness and per-job `memory.swap.max=0`.
- Page cache and checkpoints. Large checkpoint writes fill the page cache, and then they stall. Use the `dirty_*_bytes` settings, `O_DIRECT` or `io_uring`, and `posix_fadvise(DONTNEED)` after writes. Asynchronous or distributed checkpointing helps too. Or write to fast local NVMe, then copy the result later.
- Memory limits in containers. You have two choices for training containers. Leave the memory unlimited and monitor it, or set the limit well above the expected peak. That peak includes pinned buffers, page cache and framework overhead. A generous limit avoids OOM kills days into a run. The `Guaranteed` QoS class requires requests equal to limits for CPU and memory.
- Grace-class. CPU LPDDR and GPU HBM stay as separate pools in Linux. Bind CPU threads locally, and configure huge pages. Coherent access removes some copy overhead, but it does not remove the need for locality.

Pick a memory policy for each job, and measure before you keep it.

### 4. Storage, network and the GPU driver

In simple words, storage, network and the GPU driver are three places where a slow result can start. Each one has settings that you must choose on purpose, and the reasons matter as much as the values.

Three very different things can all present as "the GPU is slow": slow local disks, a slow fabric, or a driver that nobody configured. This section covers local and network storage, the host side of the network, and the GPU driver and runtime.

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

### 5. Containers, Slurm and Kubernetes as consumers of the tuned node

In simple words, the tuning you did on the node is kept only if the software above it keeps it too. A container runtime that injects the wrong libraries, or a scheduler that ignores the binding you set, can quietly undo your work.

You can tune a node perfectly and then lose all of it one layer higher up. A container runtime that injects the wrong libraries, or a scheduler that ignores the binding you set, will quietly undo your work. A tuned node is only useful if the software on top keeps its settings. This section covers the container runtime, Kubernetes and Slurm.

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

### 6. Troubleshooting map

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
| Fleet differs after update | Image/GRUB/`sysctl`/driver drift | Diff against a known-good baseline node |
| Fabric Manager/NVLink issues | Version mismatch, service not started before jobs | `nvidia-smi nvlink -s`, `systemctl status nvidia-fabricmanager`, logs |
| Secure Boot module failure | Unsigned module after kernel update | `dmesg`, signing pipeline (first part of this chapter) |

Start with the first checks in the row that matches what you see. Only then move on to the other causes in that row.

### 7. Common mistakes

- Tuning before you verify the topology and links, or copying settings from another hardware generation.
- Binding the main process but not its DataLoader workers or children, or assuming that `numactl` policy is inherited everywhere.
- Setting sysctls but leaving values only in `limits.conf`, which services and containers ignore.
- Disabling security controls instead of fixing labels or device access.
- Letting DKMS or unattended upgrades change the kernel, or running mixed driver, MOFED and Fabric Manager versions.
- Fixing one hero node by hand and not encoding the change in the image.
- Using `GPU-Util` as the success metric, tuning without A/B statistics, or ignoring variance. `GPU-Util` only says that a kernel was running at some point in the sample, not how much work was done.
- Leaving `irqbalance` at its default on pinned designs, or not isolating housekeeping cores.
- Placing performance-critical jobs on shared nodes that mix training and inference.
- Not draining nodes that fail health checks, and letting stragglers into jobs.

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
<summary>3. How do you read `nvidia-smi topo -m`, and which GPU-to-NIC topology code is required for full-speed GPUDirect RDMA?</summary>

The topology legend runs from fastest to slowest: `NV#` (`#` NVLink lanes), `PIX` (at most one PCIe switch), `PXB` (multiple PCIe switches), `PHB` (crossing a PCIe Host Bridge within one NUMA node), `NODE` (crossing NUMA nodes within a socket), and `SYS` (crossing the inter-socket UPI or xGMI link). For full-speed GPUDirect RDMA, each GPU and its paired RDMA NIC should sit at **`PIX`**, sharing the same PCIe switch, on the same NUMA node.
</details>

<details>
<summary>12. State the required boot-time startup order for GPU services before a node accepts Slurm or Kubernetes jobs.</summary>

(1) Load the kernel modules (`nvidia`, `nvidia_uvm`, `nvidia_peermem`, `nvidia-fs`, `mlx5_core` and `mlx5_ib`). (2) Start `nvidia-persistenced.service`. (3) Start `nvidia-fabricmanager.service` on NVSwitch systems. (4) Apply the clock, power and MIG policies. (5) Start `dcgm` or `nv-hostengine`. (6) Run the boot-time `node_audit.sh` health gate. (7) Only if `node_audit.sh` passes with `exit 0`, start `slurmd.service` or `kubelet.service`. Otherwise, keep the node drained.
</details>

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
