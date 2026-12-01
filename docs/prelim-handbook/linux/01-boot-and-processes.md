---
id: "ph-linux-01"
title: "Boot and processes"
sidebar_label: "1. Boot and processes"
sidebar_position: 1
description: "How a Linux machine boots, and how processes, signals, limits and resource monitoring work."
---

# Boot and processes

## 1.14 Boot: firmware, GRUB, kernel, initramfs

### 1. The big picture

![The seven Linux boot stages from firmware to login, with artifacts, timeline, commands and symptoms](/img/linux-prelims/01-linux-boot-stages.jpg)

*Figure: the seven boot stages, what each hands over, the boot artifacts, a typical timeline, and symptoms mapped to stages.*

Boot is a chain of hand-offs:

1. **Firmware** (BIOS or UEFI) runs, tests hardware and starts a boot loader.
2. **Boot loader** (GRUB) finds the kernel and initramfs on disk, loads them with their parameters, and starts the kernel.
3. **Kernel** initialises CPUs, memory, buses and drivers.
4. **Root filesystem** is mounted, using the initramfs when needed.
5. The kernel starts **`init`** as PID 1.
6. `init` (systemd) starts the rest of the system.
7. A login service becomes available.

The most useful boot-debugging skill is knowing which stage failed. Work from the symptom:

- Stuck before the GRUB menu: firmware or boot loader.
- GRUB menu appears but the kernel does not load: boot loader or kernel image.
- Kernel boots but cannot find root: initramfs or kernel parameters.
- Reaches systemd and hangs on a mount: `fstab`, storage or network.
- Boots but the GPU is missing: driver, Secure Boot or firmware.

You can read everything afterwards with `journalctl -k` (this boot), `journalctl -k -b -1` (previous boot, needs a persistent journal) or `dmesg`.

### 2. Firmware: BIOS and UEFI

![Firmware BIOS versus UEFI: POST, MBR and GPT, EFI System Partition, NVRAM entries, efibootmgr, Secure Boot and field diagnostics](/img/linux-prelims/03-firmware-bios-uefi.jpg)

*Figure: BIOS versus UEFI, the boot flow, NVRAM entries, Secure Boot, commands and troubleshooting.*

**BIOS (legacy).** The firmware runs POST (tests memory, enumerates devices), then reads the boot code from the first device in the boot order. On an **MBR** disk that is the first 512-byte sector: 446 bytes of boot code, a 64-byte partition table (four entries) and the `0x55AA` signature. That is too small for a boot loader, so BIOS loaders work in stages: the tiny MBR code loads `core.img` from the gap before the first partition. On a **GPT** disk GRUB needs a small **BIOS boot partition** to hold its core.

**UEFI.** Boot loaders are ordinary `.efi` files, not raw sectors.

- UEFI reads the GPT table and a FAT32 partition called the **EFI System Partition (ESP)**, normally mounted at `/boot/efi`. Loaders live in `EFI/<vendor>/` (for example `EFI/ubuntu/shimx64.efi`). `EFI/BOOT/BOOTX64.EFI` is the fallback path.
- Boot entries live in **NVRAM** and are managed with `efibootmgr`. A loader must be registered with the firmware, which is why a cloned disk can be unbootable until its entries are recreated.
- UEFI can network-boot (PXE or HTTP boot).
- **Secure Boot**: the firmware verifies `shim`, which verifies GRUB and the kernel. With lockdown active the kernel refuses unsigned out-of-tree modules such as an unsigned `nvidia.ko` (`Required key not available`). Fixes: sign the module with a Machine Owner Key (`mokutil --import`), use vendor-signed packages, or disable Secure Boot.

```bash
[ -d /sys/firmware/efi ] && echo "UEFI boot" || echo "legacy BIOS boot"
efibootmgr -v                       # entries, order, paths
sudo efibootmgr -n 0003             # boot entry 3 once, on next reboot
findmnt /boot/efi; ls /boot/efi/EFI
sudo mokutil --sb-state             # Secure Boot enabled?
```

On a production GPU server also verify these firmware settings: virtualization and IOMMU, Above-4G Decoding and Resizable BAR, SR-IOV, NUMA mode, a high-performance power profile, serial console redirection and the boot order.

### 3. The boot loader (GRUB 2)

![GRUB 2 boot flow, grub.cfg versus /etc/default/grub, kernel command line, rescue and reinstall](/img/linux-prelims/04-grub-boot-loader.jpg)

*Figure: GRUB 2 stages and core.img, configuration files, kernel command line, rescue commands and reinstall for BIOS and UEFI.*

The kernel cannot read the disk it lives on, so the boot loader carries its own small filesystem drivers. It must load the kernel and initramfs, pass **kernel parameters**, and let you pick a kernel or edit parameters. GRUB 2 is the default almost everywhere. `systemd-boot` is a simpler UEFI alternative.

At the GRUB menu (Shift on BIOS, Esc on UEFI; hidden on many cloud VMs, reachable via serial console):

- **Enter** boots the entry.
- **`e`** edits the entry for this boot only (Ctrl-X boots it). Best way to repair a bad boot temporarily.
- **`c`** opens the GRUB command line.

A menu entry looks like this:

```text
menuentry 'Ubuntu' ... {
    insmod part_gpt
    insmod ext2
    search --no-floppy --fs-uuid --set=root 8b92610e-...
    linux   /boot/vmlinuz-5.15.0-91-generic root=UUID=8b92610e-... ro quiet splash
    initrd  /boot/initrd.img-5.15.0-91-generic
}
```

GRUB has its own language: `insmod` loads *GRUB* modules, not kernel modules. **"root" has two meanings**: `set root=` / `search ... --set=root` is the GRUB root (where GRUB finds kernel and initrd files), while `root=UUID=...` on the `linux` line is the kernel parameter naming the Linux root filesystem. GRUB device names look like `(hd0,gpt2)`; entries use `search` by UUID because numbering can change.

If the menu is broken, boot by hand from the command line:

```text
grub> ls                              # (hd0) (hd0,gpt1) (hd0,gpt2)
grub> ls (hd0,gpt2)/boot
grub> set root=(hd0,gpt2)
grub> linux /boot/vmlinuz-5.15.0-91-generic root=/dev/sda2 ro
grub> initrd /boot/initrd.img-5.15.0-91-generic
grub> boot
```

At the minimal `grub rescue>` prompt GRUB cannot find its modules or config. Set `prefix` and `root` by hand, then run `insmod normal` and `normal`.

**Do not edit `grub.cfg`.** It is generated and the next kernel update overwrites your changes.

1. Put settings in `/etc/default/grub` (`GRUB_DEFAULT`, `GRUB_TIMEOUT`, `GRUB_CMDLINE_LINUX` for every entry, `GRUB_CMDLINE_LINUX_DEFAULT` for normal entries only). Custom entries go in `/etc/grub.d/40_custom`.
2. Regenerate: `sudo update-grub` (Debian/Ubuntu) or `sudo grub2-mkconfig -o /boot/grub2/grub.cfg` (RHEL family). On RHEL you can also run `grubby --update-kernel=ALL --args="..."`.
3. Verify with `cat /proc/cmdline` after reboot.

`grub-mkconfig` is a shell script that runs the scripts in `/etc/grub.d/` in order and writes the result. `grub-reboot` boots a chosen entry once. Back up `/boot/grub` and the ESP before experimenting.

### 4. The kernel starts

![Kernel start-up: boot flow, command line options, built-in versus modules, dmesg and kernel panic](/img/linux-prelims/06-kernel-startup.jpg)

*Figure: kernel start-up steps, command line options, built-in versus modules, dmesg and kernel panic causes.*

The boot loader puts the kernel (`/boot/vmlinuz-<version>`, a compressed image) and the initramfs in memory and passes the command line. Several kernels coexist so you can boot an older one when a new one fails. A full `/boot` is a classic cause of failed kernel installs (prune with `apt autoremove --purge` or `dnf remove --oldinstallonly`).

The kernel then inspects CPUs and memory, discovers buses and devices, binds built-in drivers, mounts the root filesystem and starts the first user-space process. Its messages go to the kernel ring buffer:

```bash
journalctl -k | head -50                  # or dmesg
dmesg --level=err,warn                    # problems only
dmesg | grep -iE 'Command line|iommu|nvidia|firmware|secure|NUMA|nvme|mlx'
```

Useful milestones: `Command line:` (what the loader passed), `sd ... Attached SCSI disk` (disk visible before any filesystem is mounted), `Run /init as init process` (initramfs started), and systemd's first message (user space started).

**Kernel parameters** are words and `key=value` pairs, readable in `/proc/cmdline`. The ones you meet most:

| Parameter | Meaning |
|---|---|
| `root=` | Root filesystem. Prefer `UUID=...` over device names |
| `ro` / `rw` | Mount root read-only first (so `fsck` is safe), then it is remounted read-write |
| `rootwait`, `rootfstype=` | Wait for slow root devices; filesystem type |
| `init=/bin/bash` | Run this instead of `/sbin/init` (emergency shell) |
| `console=tty0 console=ttyS0,115200n8` | Where the kernel console writes. The **last** `console=` is primary. Essential for serial and BMC consoles |
| `systemd.unit=rescue.target` / `emergency.target` | Boot to rescue or emergency mode |
| `quiet splash`, `loglevel=`, `debug` | Boot output verbosity (remove `quiet splash` to see messages) |
| `modprobe.blacklist=nouveau` | Keep a module from loading (the open driver must not take the GPU first) |
| `intel_iommu=on iommu=pt` | Enable the IOMMU (VFIO, SR-IOV) |
| `hugepages=`, `transparent_hugepage=` | Hugepage reservation and THP control |
| `isolcpus=`, `nohz_full=` | Isolate cores for latency-critical work |
| `crashkernel=` | Reserve memory for kdump |
| `net.ifnames=0` | Old `eth0` style names |

To change a parameter **for one boot**, press `e`, edit the `linux` line and press Ctrl-X. To make it **permanent**, set `GRUB_CMDLINE_LINUX` in `/etc/default/grub` and regenerate (or use `grubby`), then verify in `/proc/cmdline`. Cloud images may override with `/etc/default/grub.d/*.cfg`. Try a parameter on one boot first.

### 5. The initial RAM filesystem (initramfs)

![initramfs purpose, contents, flow from GRUB to switch_root, tools and cannot find root troubleshooting](/img/linux-prelims/07-initramfs.jpg)

*Figure: initramfs purpose, contents, boot flow to switch_root, tools and fixing cannot find root.*

To mount the real root, the kernel needs drivers (disk controller, filesystem, RAID, LVM, LUKS, sometimes network) that are usually **modules stored on that very filesystem**. Distributions ship a generic kernel with most drivers as modules and use an **initramfs** to bridge the gap: a small compressed cpio archive loaded into RAM as a temporary root. The kernel runs `/init` from it, which finds, assembles, unlocks and mounts the real root. Then `switch_root` replaces the temporary root and executes the real `init`.

| | Debian/Ubuntu (`initramfs-tools`) | RHEL/Fedora/SUSE (`dracut`) |
|---|---|---|
| Rebuild | `sudo update-initramfs -u` (`-k all` for every kernel) | `sudo dracut -f` (`--regenerate-all`) |
| List contents | `lsinitramfs /boot/initrd.img-$(uname -r)` | `lsinitrd /boot/initramfs-$(uname -r).img` |
| Debug shell | `break=premount` on the cmdline | `rd.break`, `rd.shell` |

**Rebuild whenever something boot needs changes:** a storage or NIC module, `mdadm.conf`, `crypttab`, LVM settings, driver blacklists, or a root moved to a new disk. A missed rebuild shows up as booting only on the old kernel, a RAID arriving as `md127`, or an `(initramfs)` prompt. Quick check: `lsinitramfs /boot/initrd.img-$(uname -r) | grep -E 'nvme|raid|dm_|mlx|nfs'`.

For a **golden image** that must boot on different hardware, build a generic initramfs (`dracut --no-hostonly`, or `MODULES=most` in `initramfs-tools`). `dracut` builds a small host-only image by default.

**Dropped to an `(initramfs)` or `dracut:/#` shell:** read the message first, it names the missing device. Usual causes: wrong `root=` UUID or changed disk, missing storage/RAID/LVM module, LUKS passphrase never given, slow USB or network disk needing `rootwait`. From the shell: `cat /proc/cmdline`, `ls /dev/disk/by-uuid`, `blkid`, `lsmod`, `dmesg | tail`, `modprobe nvme`, `mdadm --assemble --scan`, `lvm vgchange -ay`, `mount /dev/... /root`, then `exit`. Fix the cause and rebuild the image.

### 6. `init`: the first user-space process

![init, the first user-space process: PID 1, orphan reaping, systemd and containers](/img/linux-prelims/06a-init-pid1.jpg)

*Figure: what PID 1 does, orphan reaping, systemd as init, init in containers and what happens if it dies.*

The kernel starts `/sbin/init` (or `init=`). **`init` is always PID 1, and if it dies the kernel panics.** It sets up the system, mounts filesystems, starts services, and adopts and reaps orphaned processes. Today `/sbin/init` is almost always **systemd** (check with `ps -p 1 -o comm=`).

systemd treats everything as a **unit** (services, sockets, mounts, devices, timers, targets). A **target** groups units and replaces a runlevel (`systemctl get-default`, usually `multi-user.target`). Dependencies (`Requires=`, `Wants=`, `After=`) let units start in parallel, and each service runs in its own cgroup. Unit files: `/etc/systemd/system` (yours, overrides), `/usr/lib/systemd/system` (packages), `/run/systemd/system` (runtime). Chapter 1.15 covers systemd in full.

### 7. Diagnosing and repairing boot problems

![Boot troubleshooting and recovery: symptom to stage to fix, rescue modes, chroot repair and fstab mistakes](/img/linux-prelims/08-boot-troubleshooting.jpg)

*Figure: symptom to boot stage to fix, rescue and emergency modes, live ISO chroot repair and fstab pitfalls.*

Routine: identify the failing stage, get a console (serial, BMC or KVM, hypervisor or cloud serial output), remove `quiet splash` and add `console=` to see messages, boot an older kernel or rescue medium, and change one thing at a time.

| Symptom | Likely cause | First actions |
|---|---|---|
| "No bootable device" | Boot order or mode wrong, ESP or MBR damaged | Firmware menu, `efibootmgr`, re-run `grub-install`, live image |
| `grub rescue>` | GRUB cannot find its `prefix` (disk renumbered, partition moved) | `ls`, set `prefix` and `root`, `insmod normal`, `normal`, then reinstall GRUB |
| GRUB "file not found" | Kernel or initrd path wrong, kernel removed | Edit entry (`e`), regenerate `grub.cfg` |
| `VFS: Unable to mount root fs on unknown-block(0,0)` | No driver for root device, wrong `root=`, stale initramfs | Boot older kernel, rebuild initramfs, check UUID |
| `(initramfs)` shell | Root device not found in time | `rootwait`, missing module, UUID changed after cloning |
| 1m30s "start job" then emergency mode | `fstab` entry for a missing device | `nofail,x-systemd.device-timeout=5s`, fix UUID |
| Emergency mode | Mount or `fsck` failed, root read-only | `journalctl -xb`, `mount -o remount,rw /`, fix `fstab`, `fsck` |
| Boots but GPU or network missing | DKMS build failed, Secure Boot rejected module | `dkms status`, `mokutil --sb-state`, rebuild or sign, boot previous kernel |
| Boot takes minutes | DHCP wait, hung NFS mount, slow `fsck`, firmware memory training | `systemd-analyze blame`, `critical-chain` |
| Random reboot or hang | Panic, watchdog, hardware or thermal fault | Serial console, `journalctl -b -1`, BMC logs, kdump |

**Rescue and emergency modes.** `systemd.unit=rescue.target` gives single-user mode with filesystems mounted. `emergency.target` is the most minimal, root read-only.

**Lost root password** (needs console access, which is why consoles must be protected). RHEL: add `rd.break`, then `mount -o remount,rw /sysroot; chroot /sysroot; passwd root; touch /.autorelabel`, then `exit` twice. Debian/Ubuntu: add `init=/bin/bash`, then `mount -o remount,rw /` and `passwd`. Protect with a GRUB password, a firmware setup password and LUKS.

**Repair from a live or rescue image** (the universal fix for GRUB and `fstab` damage):

```bash
sudo mount /dev/nvme0n1p2 /mnt                  # root (activate LVM/md first if needed)
sudo mount /dev/nvme0n1p1 /mnt/boot/efi         # ESP
for d in dev dev/pts proc sys run; do sudo mount --bind /$d /mnt/$d; done
sudo chroot /mnt /bin/bash
  grub-install /dev/nvme0n1      # or --target=x86_64-efi --efi-directory=/boot/efi
  update-grub                    # or grub2-mkconfig -o /boot/grub2/grub.cfg
  update-initramfs -u -k all     # or dracut -f --regenerate-all
  exit
sudo umount -R /mnt; sudo reboot
```

**kdump:** reserve memory with `crashkernel=` and enable `kdump`. After a panic a second kernel saves a `vmcore` under `/var/crash`. **Boot time:** `systemd-analyze blame`, `critical-chain`, `plot`. Large GPU servers spend minutes in firmware before Linux starts, so measure from BMC power-on to SSH.

### How it fails

1. **Boots the old kernel after an update.** `GRUB_DEFAULT=saved` or the config was not regenerated. Run `update-grub`, check `grub-editenv list`, compare `/proc/cmdline` with `uname -r`.
2. **New kernel has no GPU.** DKMS build failed, Secure Boot rejected the module, or `nouveau` grabbed the device. Check `dkms status`, `dmesg | grep -i nvidia`, `mokutil --sb-state`.
3. **`/boot` full, half-done kernel install.** Remove old kernels, reinstall, `update-initramfs -u -k all`.
4. **`fstab` typo or removed disk.** 90-second hang then emergency mode. Use UUIDs and `nofail`, test with `mount -a`.
5. **Root UUID changed** after re-creating or cloning a filesystem. Update GRUB, `fstab` and the initramfs.
6. **RAID or LVM root not assembled.** Rebuild initramfs, add `rd.lvm.vg=` and `rd.md.uuid=`.
7. **ESP missing or unmounted** so kernel updates cannot update GRUB. Mount `/boot/efi` and reinstall.
8. **UEFI entry lost** after a disk or motherboard replacement. `efibootmgr --create`, or rely on the fallback path.
9. **Serial console silent.** Baud rates differ, or `console=` order is wrong.
10. **Slow reboot on large servers.** Firmware memory training or option-ROM scan. Update firmware, disable unneeded option ROMs.

### Checkpoint questions

<details>
<summary>1. List the boot stages from power-on to login.</summary>

Firmware, boot loader, kernel, root filesystem mount (via initramfs if needed), `init` as PID 1, `init` starting services, login service available.
</details>

<details>
<summary>2. How does UEFI boot differ from BIOS, and how do you inspect UEFI entries?</summary>

BIOS runs boot code from the MBR in raw sectors. UEFI reads GPT and FAT32 and runs `.efi` files from the ESP (`/boot/efi`). Entries live in NVRAM: `efibootmgr -v`, `efibootmgr -o` to reorder, `efibootmgr -n` for one-time boot.
</details>

<details>
<summary>3. Why does an unsigned NVIDIA driver fail under Secure Boot?</summary>

The firmware verifies shim, shim verifies GRUB and the kernel, and with lockdown the kernel refuses unsigned modules. Fix by signing with a MOK, using vendor-signed packages, or disabling Secure Boot.
</details>

<details>
<summary>4. What are the two meanings of <code>root</code> in a GRUB entry?</summary>

`set root=` is the GRUB root, the filesystem where GRUB finds the kernel and initrd. `root=UUID=...` on the `linux` line is the kernel parameter naming the Linux root filesystem.
</details>

<details>
<summary>5. Why never edit <code>grub.cfg</code> directly, and what is the safe workflow?</summary>

It is generated and gets overwritten. Edit `/etc/default/grub` (or `/etc/grub.d`), then run `update-grub` or `grub2-mkconfig`, and verify with `/proc/cmdline` after a reboot.
</details>

<details>
<summary>6. How do you recover from <code>grub rescue&gt;</code>?</summary>

Use `ls` to find the partition with `/boot/grub`, set `root` and `prefix`, run `insmod normal` and `normal`. Then reinstall GRUB from the running system, or from a live ISO via chroot.
</details>

<details>
<summary>7. What is the initramfs, and when must you rebuild it?</summary>

A RAM-based temporary root with the drivers and tools to find and mount the real root, followed by `switch_root`. Rebuild (`update-initramfs -u` or `dracut -f`) after changing storage or NIC modules, `mdadm.conf`, `crypttab`, LVM or driver blacklists.
</details>

<details>
<summary>8. A node hangs 90 seconds at boot and drops into emergency mode after a disk change. Why?</summary>

An `fstab` entry points to a device that no longer exists. Fix the UUID, add `nofail,x-systemd.device-timeout=5s`, and test with `mount -a`.
</details>

<details>
<summary>9. How do you reset a lost root password, and how do you prevent abuse?</summary>

RHEL: `rd.break`, remount `/sysroot` read-write, chroot, `passwd root`, `touch /.autorelabel`. Ubuntu: `init=/bin/bash`, remount, `passwd`. Prevent with console and BMC protection, GRUB and firmware passwords, and LUKS.
</details>

<details>
<summary>10. Before rebooting a GPU node after a kernel upgrade, what should you check?</summary>

That DKMS built the NVIDIA module for the new kernel (`dkms status`), that Secure Boot will accept it, that the initramfs was regenerated, that `/boot` has space and the previous kernel is still available, and that you have console access.
</details>

## 1.8 Processes, signals and job control

### 1. What the kernel does for processes

![Linux processes: lifecycle, states, signals, memory layout, limits and troubleshooting](/img/linux-prelims/02-linux-processes.jpg)

*Figure: process lifecycle, anatomy, states, signals, limits, commands and common production problems.*

The kernel manages hardware and shares it among processes. Linux uses a **monolithic kernel**: scheduling, memory, filesystems, network and drivers all run together in one privileged program, extensible through loadable modules. System libraries such as `libc` wrap system calls.

**Kernel mode and user mode.** The CPU has privileged mode (kernel, ring 0) and unprivileged mode (user, ring 3). A privileged instruction in user mode raises an exception, usually "permission denied" or a crash. Processes run in user mode and ask the kernel for privileged work through a **system call**. Switching modes is a **mode switch**. Switching between threads is a **context switch** (registers swapped). Blocking calls cause a context switch so another thread can use the CPU. Hot paths avoid the cost: the **vDSO** serves calls such as reading the clock in user space, and **kernel bypass** (DPDK, RDMA verbs, GPUDirect) lets user space talk to a device directly.

**System calls** are small, well-defined requests that return an error code (`errno`, for example `ENOENT`, `EACCES`). The ones worth remembering:

| System call | What it does |
|---|---|
| `read`, `write` | Move bytes to or from a file descriptor (file, pipe, socket, device) |
| `open`/`openat`, `close` | Open and close a file, returning a file descriptor |
| `fork`, `clone` | Create a process (or thread, or process in new namespaces) |
| `execve` | Replace the running program with another |
| `wait`/`waitpid` | Collect a child's exit status |
| `kill` | Send a signal |
| `mmap`, `brk` | Map memory, grow the heap |
| `futex` | Kernel half of a user-space lock |
| `ioctl` | Catch-all device control (the NVIDIA driver is driven through `ioctl` on `/dev/nvidia*`) |

**Interrupts and the clock.** A **hardware interrupt** makes the CPU enter the kernel and run a handler. Driver work is split into a quick **top half** and a deferred **bottom half** (softirqs, work queues). The kernel also keeps a periodic **clock tick** (commonly 250 Hz) that updates time and lets the scheduler preempt. Ticks cause slight "OS jitter", so kernels go tickless when idle (`NO_HZ`), and `nohz_full` removes the tick on a single-task CPU for latency tuning. **Preemption** (taking the CPU away) depends on the kernel build: none, voluntary (common server default) or full (`PREEMPT_RT`).

### 2. What a process is

![What a process is: PID, address space, states, fork and exec, threads](/img/linux-prelims/02a-what-is-a-process.jpg)

*Figure: what a process is: identity, memory, file descriptors, states, fork and exec, threads.*

A **program** is a file on disk. A **process** is what the kernel builds to run it:

- an **address space** (code, libraries, heap, stacks, mapped files);
- one or more **threads**, each with a stack and registers;
- a table of **open file descriptors**;
- **credentials**, a working directory, `umask`, environment and **resource limits**;
- scheduling attributes (nice value, CPU affinity);
- bookkeeping: **PID**, **PPID**, state.

**Threads.** A thread is the unit the scheduler runs. Threads in a process share the address space and file descriptors but each has its own stack and registers. On Linux threads and processes are both *tasks*, created with `clone()`. `ps -eLf` shows threads (TID; the main thread's TID equals the PID). A PyTorch job shows all three: one process per GPU, extra threads for CUDA, NCCL and autograd, and `DataLoader(num_workers=N)` forks N more processes.

**fork and exec.** `fork()` makes a near-exact copy of the caller (new PID). It is cheap because of **copy-on-write**: pages are shared until one side writes. The child then calls `execve` to replace itself with a new program (same PID). A shell runs `ls` by forking, the child exec'ing `ls`, and the shell waiting. Consequences:

- **Children inherit almost everything**: environment, open file descriptors, working directory, `umask`, limits, signal dispositions. That is why `ulimit` in a shell affects everything started from it, and why a leaked descriptor shows up in every child.
- **Every process has a parent** (`PPID`). The root is **PID 1**. Inside a container PID 1 is the container's entrypoint. Use `pstree -p` or `ps fax`.
- **Every process ends with an exit status** (0 = success). A process killed by a signal appears to a shell as `128 + signal`, so **137 = SIGKILL** and **143 = SIGTERM**. "Exit code 137" in Kubernetes usually means the OOM killer or a forced kill.

**Zombies and orphans.** After a process exits, the kernel keeps its process-table entry (holding the exit status) until the parent calls `wait()`. Until then it is a **zombie** (`Z`, `<defunct>`). A zombie uses no CPU or memory, only a PID slot, and **cannot be killed** because it is already dead. Make the parent `wait()`, or restart the parent; PID 1 then adopts and reaps it. Thousands can exhaust the PID table. If the parent exits first, its children become **orphans** and are re-parented to PID 1 (or a subreaper). That is why PID 1 in a container matters: if it never reaps, every orphan becomes a permanent zombie. Fix with a tiny init (`tini`, `docker run --init`).

**Process states:**

| State | Letter | Meaning |
|---|---|---|
| Running / runnable | `R` | On a CPU or in the run queue |
| Interruptible sleep | `S` | Waiting for an event; a signal can wake it |
| Uninterruptible sleep | `D` | Waiting inside the kernel (disk, NFS, driver); **signals including SIGKILL are not acted on** until the wait ends |
| Stopped | `T` | Suspended by SIGSTOP/SIGTSTP or a debugger |
| Zombie | `Z` | Terminated, waiting to be reaped |

**`D` state causes the worst cluster days.** Typical causes: a hung NFS, Lustre or GPFS mount, a failing disk, or a driver waiting on a GPU that fell off the bus. `kill -9` is ignored. Fix the underlying cause (restore the server or mount, reset the GPU, or reboot). See what it waits for with `cat /proc/<pid>/stack` (root) or `/proc/<pid>/wchan`.

**Run queue and load average.** The scheduler keeps runnable tasks in run queues. The **load average** is a smoothed count (1, 5, 15 minutes in `uptime`) of tasks running or runnable, **plus tasks in `D` state** on Linux. Read it against the CPU count (`nproc`): below means spare cores, above means queuing. **High load with idle CPUs means many tasks are stuck on I/O**, so check `vmstat` `b` and `wa`, and `iostat`. High load with a sluggish system points to memory pressure (thrashing) or I/O.

### 3. Looking at processes from outside

![Observing processes with ps, top, pstree, /proc and lsof, process states, zombies and D-state hangs](/img/linux-prelims/09-process-monitoring.jpg)

*Figure: process tools, states, /proc layout, zombies and D-state hangs, with commands and troubleshooting.*

```bash
ps aux                  # all processes: user, %cpu, %mem, VSZ, RSS, state, command
ps -ef                  # UNIX style, shows PPID
ps fax                  # process forest
ps -eLf                 # one line per thread
ps -eo pid,ppid,user,stat,etime,pcpu,pmem,rss,wchan:32,comm --sort=-pcpu | head
ps axo stat,pid,comm | awk '$1 ~ /^D/'          # uninterruptible sleep
ps axo stat,ppid,pid,comm | awk '$1 ~ /^Z/'     # zombies and their parents
```

`VSZ` is virtual size, `RSS` is the physical RAM held now. `TIME` is CPU time used, not wall-clock time.

**`top`** refreshes continuously. Useful keys: `P`/`M`/`T` sort by CPU/memory/time, `1` per-CPU rows, `H` threads, `u` user filter, `k` kill, `r` renice, `c` full command. `top -b -n 1` suits scripts. CPU is a percentage of **one core**, so a multithreaded process can show 800%. `htop` is friendlier; `atop` records history.

```bash
pgrep -a python                 # PIDs and command lines matching a name
pstree -ap 1234                 # tree under a PID
fuser -v /dev/nvidia0           # who has this file open
fuser -vn tcp 8080              # who listens on port 8080
```

**`/proc/<pid>`** is how `ps` and `top` work, and what you read when tools are missing:

| Path | Contents |
|---|---|
| `status` | Name, state, PID, PPID, UIDs, threads, `VmRSS`, `VmSwap`, context switches |
| `cmdline`, `environ` | Command line, environment (NUL-separated) |
| `cwd`, `exe`, `root` | Symlinks to working directory, executable, root |
| `fd/` | One symlink per open file descriptor |
| `maps`, `smaps` | Memory mappings (per-mapping RSS in `smaps`) |
| `limits` | Resource limits |
| `wchan`, `stack` | Kernel function a sleeping task waits in |
| `io` | Bytes read and written |
| `cgroup`, `ns/` | cgroups and namespaces |

System-wide: `/proc/loadavg`, `/proc/meminfo`, `/proc/pressure/*` (PSI for CPU, memory, I/O).

**`lsof`** lists open files (regular files, devices, pipes and sockets alike). Columns: `COMMAND`, `PID`, `USER`, `FD` (descriptor, or role such as `cwd`, `txt`, `mem`), `TYPE` (`REG`, `DIR`, `CHR`, `IPv4`), `NAME`.

```bash
sudo lsof -p 1234                    # everything one process has open
sudo lsof /dev/nvidia0               # who has the GPU open
sudo lsof -i :8080                   # who uses port 8080
sudo lsof -iTCP -sTCP:LISTEN -P -n   # all listening TCP sockets
sudo lsof +L1                        # deleted but still open files
```

Two classics. **`df` says the disk is full but `du` cannot find the files:** a process holds a deleted log open, so `lsof +L1` finds it and restarting it frees the space. **Cannot unmount, device busy:** `lsof` or `fuser -vm /mountpoint` shows who is inside.

**`strace`** prints every system call with arguments and return values. It answers "what is this program actually asking the kernel?" when a program dies, hangs, or cannot find a file without a useful message.

```bash
strace -o /tmp/ls.trace ls /nonexistent       # trace a command
grep -E 'ENOENT|EACCES' /tmp/ls.trace         # failed lookups, the usual culprits
strace -f -o /tmp/trace crummyd               # follow forks
strace -p 1234                                # attach to a running process
strace -e trace=openat,connect -p 1234        # selected calls only
strace -c -p 1234                             # summary of calls and time
```

A successful `open` returns a descriptor (0, 1, 2 are stdin, stdout, stderr, so the first new one is usually 3). A failure returns `-1` with an error name, for example `openat(..., "not_a_file", O_RDONLY) = -1 ENOENT`. A hung process shows the call it is stuck in (a `read` on a socket, a `futex` wait, a `connect`), which is half the diagnosis. `strace` slows the target considerably, so use it on production processes with care, and it needs to be the owner or root (subject to `ptrace_scope`). `ltrace` does the same for shared-library calls.

### 4. Signals

![Linux signals: SIGTERM, SIGKILL, SIGHUP, handlers and kill](/img/linux-prelims/04a-signals.jpg)

*Figure: common signals, default actions, handlers, kill usage and what cannot be caught.*

A **signal** is a small asynchronous notification to a process. The kernel sends some (bad memory access, child exit, Ctrl-C) and processes send others with `kill`. A process can only signal processes with the same owner; root can signal anyone. For each signal a process takes the **default action** (usually terminate, sometimes core dump, ignore, stop or continue), **ignores** it, or **catches** it with a handler. **`SIGKILL` and `SIGSTOP` can never be caught, ignored or blocked.**

| # | Name | Default | Meaning |
|---|---|---|---|
| 1 | `SIGHUP` | Terminate | Terminal closed. Daemons reuse it for **reload config** |
| 2 | `SIGINT` | Terminate | Ctrl-C |
| 3 | `SIGQUIT` | Terminate + core | Ctrl-\\ |
| 6 | `SIGABRT` | Terminate + core | `abort()`, often a failed assertion |
| 9 | `SIGKILL` | Terminate | **Cannot be caught.** Immediate, no cleanup |
| 10, 12 | `SIGUSR1`, `SIGUSR2` | Terminate | User-defined (often checkpoint or dump state) |
| 11 | `SIGSEGV` | Terminate + core | Invalid memory reference |
| 13 | `SIGPIPE` | Terminate | Write to a pipe with no reader |
| 15 | `SIGTERM` | Terminate | **Polite request to terminate.** `kill` default. Clean up and exit |
| 17 | `SIGCHLD` | Ignore | Child stopped or exited |
| 18 | `SIGCONT` | Continue | Resume a stopped process |
| 19 | `SIGSTOP` | Stop | **Cannot be caught.** Suspend |
| 20 | `SIGTSTP` | Stop | Ctrl-Z, catchable |

Numbers are for x86 Linux; use names in scripts (`kill -l` lists them).

```bash
kill 1234               # SIGTERM
kill -9 1234            # SIGKILL, last resort
kill -HUP $(pidof sshd) # reload
kill -STOP 2345; kill -CONT 2345
kill -0 1234            # no signal: tests that the process exists
pkill -f 'train.py'     # match full command line
kill -- -1234           # whole process group 1234
```

**Escalate in order:** try `SIGTERM` first and give the program time to flush buffers, save a checkpoint and remove lock files. `SIGKILL` gives no chance to clean up and can leave lock files, half-written files, orphaned children and GPU memory the driver must reclaim. A signal to a process in `D` state takes effect only when it leaves that state.

**Shell scripts** handle signals with `trap`:

```bash
#!/usr/bin/env bash
set -euo pipefail
workdir=$(mktemp -d)
cleanup() { rm -rf "$workdir"; }
trap cleanup EXIT                       # runs on any exit
trap 'kill "$child" 2>/dev/null; wait "$child"; exit 143' TERM INT
sleep 1000 &                            # stand-in for a long command
child=$!
wait "$child"
```

A shell defers its trap while a foreground command runs, so start long children in the background and `wait`. `exec` replaces the shell with the command so signals reach it directly. Use `exec` as the last line of a container entrypoint so the real program receives `SIGTERM`.

**Core dumps.** A signal marked "core" makes the kernel write a memory image for `gdb`. `ulimit -c` sets the size limit (0 disables) and `/proc/sys/kernel/core_pattern` sets the path or a handler (`systemd-coredump`, read with `coredumpctl`). Large training processes produce huge cores, so clusters keep dumps off and enable them for a specific crash.

### 5. Shell job control

![Shell job control and resource limits: jobs, fg, bg, nohup, ulimit, prlimit](/img/linux-prelims/10c-jobcontrol-limits.jpg)

*Figure: job control, signals from the terminal, nohup/disown, soft and hard limits and prlimit.*

A **job** is a pipeline the shell started. Its processes form a **process group** inside a **session** tied to the controlling terminal. One group is in the **foreground** (gets Ctrl-C and Ctrl-Z, may read the terminal); others run in the **background**.

| Action | Command |
|---|---|
| Run in background | `command &` |
| Suspend foreground job | Ctrl-Z (`SIGTSTP`) |
| List, resume, foreground | `jobs -l`, `bg %1`, `fg %1` |
| Start immune to hangups | `nohup command > out.log 2>&1 &` |
| Detach a running job | `disown -h %1` |
| New session, no terminal | `setsid command` |

Closing the terminal or dropping SSH sends `SIGHUP`, which by default kills the shell's jobs. That is the classic cause of "my job died when my VPN dropped". Remedies, in order of preference:

1. **`tmux` or `screen`**: the multiplexer owns the terminal and survives disconnects.
2. **Submit to the scheduler** (`sbatch`, a Kubernetes Job): the right answer for anything that matters on a cluster.
3. **`nohup` or `setsid`** for a quick one-off.
4. **`disown`** for a job you forgot to protect (Ctrl-Z, `bg`, `disown -h`).
5. **A systemd service or timer** for anything permanent.

A background job that reads the terminal gets `SIGTTIN` and stops. `command &` alone does not protect from `SIGHUP`. Choose the remedy before starting the job.

### 6. Priority: `nice`, `ionice`, CPU affinity

![Job control, nice and ionice priority, taskset CPU affinity and ulimit limits with commands and troubleshooting](/img/linux-prelims/10-job-control-priority.jpg)

*Figure: job control, nice and ionice, taskset affinity and ulimit/prlimit limits.*

When more tasks are runnable than cores, the scheduler decides. You influence priority with the **nice value**, -20 to +19 (default 0). Higher means nicer (lower priority). Users can only raise niceness; only root can go below 0. In `top`, `PR` is the kernel's current priority and `NI` is your hint.

```bash
nice -n 15 ./long_job.sh           # start with low priority
renice -n 10 -p 3322               # make a running process nicer
ps -o pid,ni,pri,stat,comm -p 3322
```

**I/O priority** is separate: `ionice -c 3` (idle, only when nobody else needs the disk), `-c 2` (best-effort, default, levels 0 to 7), `-c 1` (real-time, root). It only works with schedulers that honour priorities (such as BFQ), and NVMe `none` or `mq-deadline` may ignore it.

**CPU affinity** restricts which cores a task may use, central for NUMA-aware GPU feeding:

```bash
taskset -cp 1234                  # show CPU list
taskset -c 0-7 ./prog             # start restricted to cores 0 to 7
numactl --cpunodebind=1 --membind=1 python train.py
```

Real-time policies (`chrt -f 50`) exist for latency-critical work, but a runaway real-time task can starve the whole machine. Note that nice only ranks tasks within a cgroup or autogroup. For priority between groups use `cpu.weight` (cgroup v2) or systemd `CPUWeight=`.

### 7. Limits: `ulimit` and `prlimit`

Two errors cause a surprising number of GPU cluster tickets: "Too many open files" and "Cannot allocate memory", both while RAM and disk are free. Each process has **rlimits**, a *soft* value (enforced) and a *hard* ceiling. Children inherit them.

| Limit | Flag | Meaning |
|---|---|---|
| `nofile` | `-n` | Open file descriptors. Exhaustion shows as "Too many open files" (default soft limit often 1024) |
| `nproc` | `-u` | Processes and threads per user |
| `memlock` | `-l` | Locked memory. **Set to unlimited for RDMA/InfiniBand and CUDA pinned memory** |
| `stack` | `-s` | Stack size |
| `core` | `-c` | Core file size |

```bash
ulimit -a                       # soft limits of this shell
ulimit -n 65536                 # raise soft limit for this shell and children
cat /proc/1234/limits           # limits of a running process
sudo prlimit --pid 1234 --nofile=65536:65536
```

**Where limits are set** depends on how the process starts:

- Login sessions: PAM reads `/etc/security/limits.conf` and `limits.d/*.conf` (`* soft memlock unlimited`).
- **systemd services**: `limits.conf` does **not** apply. Use `LimitNOFILE=`, `LimitMEMLOCK=infinity` in the unit.
- Containers: the runtime sets them (`docker run --ulimit memlock=-1:-1`).
- Slurm jobs: limits propagate from the submitting environment unless configured otherwise.

A frequent bug: you raised `limits.conf`, but the job runs under a daemon or under `sshd` with `UsePAM no`, which never reads it. Limits are per process; for group-wide caps use cgroups. Check which layer sets the limit before raising it.

### 8. First resource monitoring: CPU time, memory, I/O

![First resource monitoring: CPU time, memory and I/O per process with top, ps, pidstat, /proc, iostat and vmstat](/img/linux-prelims/11a-resource-monitoring.jpg)

*Figure: per-process CPU, memory and I/O monitoring, load average, iostat and vmstat, and how to read the numbers.*

Measure first, tune only when a measurement shows a problem.

**`time`:** `real` is elapsed wall-clock, `user` is CPU time in the program, `sys` is kernel time on its behalf. `real - (user + sys)` is time spent **not on a CPU** (waiting for disk, network, locks or the scheduler). `user + sys > real` means several cores were used. `/usr/bin/time -v` also prints peak resident memory, page faults and context switches.

**Memory in brief.** The MMU translates virtual to physical addresses in **pages** (4 KiB normally). The kernel allocates on demand. A **minor page fault** (page already in RAM, only the mapping needs updating) is cheap and thousands per second are normal. A **major page fault** reads from disk and is slow. A continuous stream of them means memory pressure.

```bash
free -h                             # read "available", not "free"
grep -E 'MemTotal|MemAvailable|SwapFree|Dirty' /proc/meminfo
ps -o pid,min_flt,maj_flt,rss,comm -p 1234
```

Linux uses spare RAM for the page cache, so a small "free" is normal. A system is short on memory when *available* is small **and** it is swapping (`si`/`so`) or taking many major faults.

**`vmstat 2`** gives the whole machine in one line per interval. **Ignore the first line** (average since boot).

| Column | Meaning |
|---|---|
| `r` | Runnable tasks, compare with core count |
| `b` | Tasks blocked in uninterruptible sleep (usually I/O) |
| `si`, `so` | Memory swapped in/out per second. **Sustained non-zero `so` is trouble** |
| `bi`, `bo` | Blocks read/written per second |
| `in`, `cs` | Interrupts, context switches per second |
| `us`, `sy`, `id`, `wa`, `st` | CPU in user, kernel, idle, **I/O wait**, stolen by hypervisor |

Patterns: high `us`, low `wa` is CPU-bound. High `wa` and `b` is I/O-bound (go to `iostat`). Growing `so` with falling `free` and `cache` means memory is exhausted. High `r` with high `us`+`sy` is CPU contention. High `sy` and `cs` mean many system calls or lock contention. High `st` means noisy neighbours on a shared VM.

**I/O tools** (from `sysstat`, plus `iotop`):

```bash
iostat -xz 2              # extended per-device stats every 2 s, hide idle devices
sudo iotop -oPa           # processes actually doing I/O
pidstat -u -r -d -t 2     # CPU, memory, disk per thread
mpstat -P ALL 2           # per-core utilisation (spot one saturated core)
sar -u 1 5                # CPU; sar also keeps history (sar -u -f /var/log/sa/sa23)
```

In `iostat -x`, `await` is the average request latency in milliseconds (the number to watch), `aqu-sz` is queue length, and `%util` is meaningful for a single spinning disk but misleading for NVMe and arrays.

### How it fails

1. **`kill -9` does nothing.** Process is in `D` state, waiting on the kernel (hung NFS or Lustre, dying disk, GPU in error). Fix the resource, or reboot. Find them: `ps axo stat,pid,wchan,comm | grep '^D'`.
2. **"Cannot be killed" but shows `Z`.** Already dead, parent has not called `wait()`. Restart or signal the parent. In containers make PID 1 a reaping init.
3. **Job dies when the session closes.** `SIGHUP`. Use `tmux`, `nohup`, `setsid` or the scheduler.
4. **`Too many open files`.** `nofile` too low. Raise `LimitNOFILE`, `limits.conf` or `--ulimit nofile`. Check `ls /proc/PID/fd | wc -l` and `/proc/PID/limits`.
5. **`Cannot allocate memory` when pinning for RDMA or GPU.** `memlock` too low. Set unlimited via `limits.conf`, `LimitMEMLOCK=infinity` or `--ulimit memlock=-1:-1`.
6. **Pod takes 30 s to die and loses data.** `SIGTERM` never reaches the training process because a shell wrapper is PID 1. Use `exec`, handle `SIGTERM`, or raise `terminationGracePeriodSeconds`.
7. **High load, idle CPUs.** Tasks in `D` count in the load. Check `vmstat` `b`/`wa`, `iostat -x` `await`, stuck mounts.
8. **Container exit code 137.** `SIGKILL`: the cgroup memory limit triggered an OOM kill (check `dmesg` and `memory.events`) or a grace-period timeout fired.
9. **Disk full but `du` shows free space.** Deleted files still held open: `lsof +L1`, restart the holder.
10. **A script's `trap` never fires.** A foreground command defers it. Background the command and `wait`, or use `exec`, or signal the process group.
11. **Throttled containers.** `nr_throttled` rising in `cpu.stat`. Raise or remove CPU limits.
12. **`strace` attach denied.** `ptrace_scope` or a different owner. Run as root, or relax `kernel.yama.ptrace_scope` on a debugging host (a security trade-off).

### Checkpoint questions

<details>
<summary>1. What is a process made of, and how does a thread differ?</summary>

An address space, one or more threads, open file descriptors, credentials, working directory, limits, scheduling attributes and a PID/PPID. Threads share the address space and descriptors but have their own stack and registers, and each has a TID.
</details>

<details>
<summary>2. What is the difference between a mode switch and a context switch?</summary>

A mode switch moves between user and kernel mode (every system call). A context switch changes which thread runs on the CPU (registers swapped). Blocking calls cause both.
</details>

<details>
<summary>3. How do <code>fork</code>, <code>exec</code> and <code>wait</code> work together, and why is fork cheap?</summary>

`fork` copies the caller (copy-on-write pages), the child calls `execve` to become a new program, and the parent calls `wait` to collect the exit status. Pages are copied only when written.
</details>

<details>
<summary>4. What do the <code>ps</code> state letters R, S, D, T, Z mean?</summary>

R running or runnable, S interruptible sleep, D uninterruptible sleep (kernel wait, ignores signals), T stopped, Z zombie.
</details>

<details>
<summary>5. Why does <code>kill -9</code> fail on D and Z processes, and what do you do?</summary>

A `D` process is waiting inside the kernel and acts on signals only when the wait ends, so fix the hung resource. A `Z` process is already dead, so make the parent call `wait()` or restart the parent.
</details>

<details>
<summary>6. What does load average count, and how can load be 60 on 16 cores with idle CPUs?</summary>

Running, runnable and uninterruptible (`D`) tasks. Many tasks stuck on I/O (such as a hung NFS mount) raise load without using CPU. Check `vmstat` `b` and `wa`, and `iostat`.
</details>

<details>
<summary>7. Name three problems solved immediately by <code>lsof</code>.</summary>

`lsof +L1` finds deleted-but-open files holding disk space, `lsof /dev/nvidia0` shows who holds the GPU, `lsof -i :8080` shows who uses a port.
</details>

<details>
<summary>8. How do you use <code>strace</code> on a failing binary versus a hung daemon?</summary>

For a failing binary, trace it and grep for `ENOENT` and `EACCES`. For a hung process attach with `strace -p` and see which call it is stuck in (socket `read`, `futex`, `connect`).
</details>

<details>
<summary>9. Contrast SIGTERM, SIGKILL, SIGHUP, SIGINT and SIGSTOP.</summary>

SIGTERM (15) is the catchable polite request. SIGKILL (9) cannot be caught and gives no cleanup. SIGHUP (1) means terminal closed, often reused as reload. SIGINT (2) is Ctrl-C. SIGSTOP (19) suspends and cannot be caught (SIGTSTP, Ctrl-Z, can).
</details>

<details>
<summary>10. What happens to background jobs when SSH drops, and how do you keep work running?</summary>

The shell gets SIGHUP and ends its jobs. Use `tmux` or `screen`, submit to the scheduler, `nohup` or `setsid`, `disown`, or a systemd service.
</details>

<details>
<summary>11. How do <code>nice</code> and <code>ionice</code> work?</summary>

`nice` ranges -20 to +19 and higher is nicer (lower CPU priority). `ionice` classes are idle (3), best-effort (2, levels 0 to 7) and real-time (1), and need a scheduler that honours priorities.
</details>

<details>
<summary>12. Why raise <code>memlock</code> and <code>nofile</code> on GPU nodes, and where do you set them?</summary>

RDMA and CUDA pinned memory need `memlock` unlimited, and data loaders need many descriptors. Set them in `limits.conf` for logins, `LimitMEMLOCK=` and `LimitNOFILE=` in systemd units, and `--ulimit` for containers.
</details>

<details>
<summary>13. In <code>time</code> output, what do real, user and sys measure?</summary>

Real is wall-clock, user is CPU time in the program, sys is kernel time on its behalf. If real is much larger than user+sys the job is waiting.
</details>

<details>
<summary>14. In <code>vmstat 2</code>, why ignore the first line and what do r, b, si, so, wa tell you?</summary>

The first line averages since boot. `r` is runnable tasks, `b` blocked in I/O, `si`/`so` swap traffic, `wa` I/O wait.
</details>

<details>
<summary>15. Why does a pod whose entrypoint is a shell wrapper ignore SIGTERM?</summary>

The shell is PID 1 and does not forward the signal to the child. Use `exec` in the entrypoint, or a proper init, and handle SIGTERM in the program.
</details>
