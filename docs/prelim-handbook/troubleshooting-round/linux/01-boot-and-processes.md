---
id: "tr-linux-01"
title: "Boot and processes"
sidebar_label: "1. Boot and processes"
sidebar_position: 1
description: "How a Linux machine boots, and how processes, signals, limits and resource monitoring work."
---

# Boot and processes

It is the middle of the night, and a GPU node has not come back after a kernel update. Or a training job has run for six hours, and it now ignores your request to stop. Both problems have the same root. A Linux machine is a chain of small programs, and each program starts the next one. This chapter follows that chain from the power button to the login prompt. The second half follows the programs that run after the machine is up.

## 1.14 Boot: firmware, GRUB, kernel, initramfs

### Basics before you start

In simple words, boot is the work of going from a powered-off machine to a system that can run your programs.

Five words come up again and again in this part and the next.

- **Kernel.** The kernel is the core program of Linux. It runs all the time. It talks to the hardware (the CPU, memory, disks and network cards) and shares that hardware among every other program. Think of it as the building manager who runs the power, the water and the lifts, so that the tenants do not have to.
- **Process.** A process is a program that is running. A program is a file on disk, and a process is what the kernel creates when it runs that file. Section 1.8 covers processes in full.
- **Init and PID 1.** Every process gets a number called its process ID, or PID. The first process the kernel starts gets PID 1. It is the ancestor of every other process, and it is called `init`.
- **Shell.** A shell is the program that reads your typed commands and runs them. Your terminal window runs a shell, and the shell is itself a process.
- **Hand-off.** A hand-off is one program passing control to the next. Boot is a long chain of hand-offs.

### Why boot has stages

In simple words, boot has several stages because nothing is loaded at power-on, so each stage must be small and must load the next one.

At power-on, the only code the machine has is the firmware, which is built into the board. The firmware knows how to read a short list of devices. It does not understand a Linux filesystem, so it cannot open the kernel file directly. The first stage therefore loads a boot loader that can read the disk. The boot loader loads the kernel. The kernel then starts `init`, and `init` starts everything else.

Think of a relay of people passing a key down a line. Each person can open exactly one more door, and then hands the key on. If one person drops the key, nobody further down the line gets through. That is why knowing which stage failed is the first useful skill.

### 1. The big picture

![Linux boot from power button to PID 1](/img/linux-v2/01-boot-stages.jpg)

*Figure 1.14.1. Each boot stage, what it reads, what it does, what it hands over, and what breaks.*

In simple words, the seven stages are a map, and the symptom tells you which stage to look at.

#### The seven stages

There are seven stages in the simple form, and each stage is one hand-off.

1. Stage 1 is the firmware, which loads and runs a boot loader.
2. Stage 2 is the boot loader, which finds the kernel image on disk, loads it into memory with its parameters, and starts it.
3. Stage 3 is the kernel, which initialises devices and drivers.
4. Stage 4 is the root filesystem, which the kernel mounts, using the initramfs when it is needed.
5. Stage 5 is the point where the kernel starts `init` as PID 1.
6. Stage 6 is `init` starting the rest of the system.
7. Stage 7 is the moment a login service becomes available.

#### Start from the symptom

In simple words, you do not need to know every stage by heart. You need to match what you see on screen to the stage that is stuck.

Knowing which stage failed is the most useful boot-debugging skill you can build. The way to get there is to start from the symptom.

- A node stuck before the GRUB menu points at firmware or the boot loader.
- A GRUB menu that appears but never loads the kernel points at the boot loader or the kernel image.
- A kernel that boots but cannot find root points at the initramfs or the kernel parameters.
- A system that reaches systemd and then hangs on a mount points at `fstab`, storage or the network.
- A boot where the GPU is missing points at the driver, Secure Boot or firmware.

#### Read the logs after boot

In simple words, the boot messages are still saved, even when you never saw them scroll past.

Distributions often hide the early stages behind `quiet splash`, so you see little until the system is up. You can still read all of it afterwards. Use `journalctl -k` for the kernel messages of this boot. Use `journalctl -k -b -1` for the previous boot, which needs a persistent journal. You can also use `dmesg`.

### 2. Firmware: BIOS, UEFI and the hardware settings that matter

![Firmware: BIOS with MBR compared with UEFI with GPT and the EFI System Partition](/img/linux-v2/06-firmware.jpg)

*Figure 1.14.2. What firmware reads, how it finds the boot loader, NVRAM entries and Secure Boot.*

In simple words, firmware is the first code that runs on the machine, and it runs before Linux exists.

The first stage of boot happens before Linux exists. Long before any kernel code runs, the machine's firmware has already tested the memory, woken the devices and decided what to start.

#### Commands to check the boot mode

The next block answers three questions: did this machine boot in UEFI or BIOS mode, which boot entries exist, and is Secure Boot on.

```bash
[ -d /sys/firmware/efi ] && echo "UEFI boot" || echo "legacy BIOS boot"
efibootmgr -v                       # boot entries, order, paths; add -t/-n/-o to change timeout/next-boot/order
sudo efibootmgr -n 0003             # boot entry 3 only on the next reboot (handy for one-time PXE or rescue)
lsblk -f | grep -i vfat; findmnt /boot/efi; ls /boot/efi/EFI
sudo mokutil --sb-state             # is Secure Boot enabled?
bootctl status 2>/dev/null          # systemd-boot view (if used)
```

The first line is a quick test. If the directory `/sys/firmware/efi` exists, the machine booted through UEFI. If it does not, the machine booted in legacy BIOS mode.

`efibootmgr -v` lists the boot entries and their order. The `-n` option sets an entry for the next reboot only. That is handy for a one-time PXE boot or a rescue image.

#### Firmware settings that matter on a GPU server

Firmware settings decide what the hardware can do before Linux sees it. Check them in the firmware setup screen when you build or repair a node. Checkpoint 6 at the end of this part lists the full set.

### 3. The boot loader

![The GRUB boot loader](/img/linux-v2/07-grub.jpg)

*Figure 1.14.3. What GRUB loads, where its configuration comes from, the boot menu and the two meanings of root.*

In simple words, the boot loader is a small program that can read the disk, so it can load the kernel for you.

#### The two meanings of root

The most confusing part is that **"root" has two meanings**, and both of them appear in the same entry.

In `set root=` and `search ... --set=root`, it is the **GRUB root**. That is the filesystem where GRUB looks for the kernel and initrd files. In `linux ... root=UUID=...`, it is a **kernel parameter** that names the Linux root filesystem.

#### The GRUB command line

![Working at the GRUB prompt](/img/linux-v2/17-grub-prompt.jpg)

*Figure 1.14.9. Reading a GRUB entry, GRUB disk names, booting by hand and the grub rescue prompt.*

The **GRUB command line** is what saves you when the menu itself has failed. You open it with `c` at the menu. It helps you explore devices, partitions and files, and it lets you boot by hand when `grub.cfg` is damaged. Here is a short session.

```text
grub> ls                              # devices and partitions: (hd0) (hd0,gpt1) (hd0,gpt2)
grub> ls -l                           # with filesystem type and UUID
grub> echo $root; set                 # GRUB variables; $prefix = where GRUB finds its config and modules
grub> ls (hd0,gpt2)/                  # file listing of a partition (note the trailing slash)
grub> ls ($root)/boot
grub> set root=(hd0,gpt2)
grub> linux /boot/vmlinuz-5.15.0-91-generic root=/dev/sda2 ro single
grub> initrd /boot/initrd.img-5.15.0-91-generic
grub> boot
```

`Esc` returns you to the menu. If you land at the minimal `grub rescue>` prompt, GRUB could not find its modules or config. Then set `prefix` and `root` by hand, and run `insmod normal` and `normal`.

#### GRUB configuration: do not edit `grub.cfg`

GRUB reads `grub.cfg`, which lives in `/boot/grub/` or `/boot/grub2/`. On EFI systems there is also a small stub on the ESP.

**The file is generated, so your edits will be overwritten.** You edit the file, boot works, and the next kernel update quietly throws your work away. Make your changes in the right place, and then regenerate the file. The workflow has four steps.

1. Put settings in **`/etc/default/grub`**. The variables include `GRUB_DEFAULT`, `GRUB_TIMEOUT`, `GRUB_TIMEOUT_STYLE`, `GRUB_CMDLINE_LINUX`, `GRUB_CMDLINE_LINUX_DEFAULT`, `GRUB_TERMINAL` and `GRUB_SERIAL_COMMAND`. `GRUB_CMDLINE_LINUX` sets kernel parameters for **every** entry, including recovery. `GRUB_CMDLINE_LINUX_DEFAULT` applies to normal entries only.
2. Put custom menu entries in `/etc/grub.d/40_custom`, or in a `custom.cfg` that does not need regenerating.
3. Regenerate the file. On Debian and Ubuntu, run `sudo update-grub`, which is a wrapper for `grub-mkconfig -o /boot/grub/grub.cfg`. On the RHEL family, run `sudo grub2-mkconfig -o /boot/grub2/grub.cfg` (verify the path per release). On the RHEL family you can also set kernel arguments with `grubby`, for example `sudo grubby --update-kernel=ALL --args="intel_iommu=on iommu=pt"`.
4. Verify the result. Run `grep -n 'iommu' /boot/grub/grub.cfg`, reboot, and then run `cat /proc/cmdline`.

Step 4 is the check that matters most. A setting is real only when the running kernel shows it in `/proc/cmdline`.

### 4. The kernel starts

![What the kernel does when it starts](/img/linux-v2/08-kernel-start.jpg)

*Figure 1.14.4. The kernel start sequence and the kernel parameters that matter.*

In simple words, the kernel takes over once the boot loader has loaded it, and it sets up the hardware before it starts the first user program.

#### Kernel parameters

The kernel receives a text **command line** made of words and `key=value` pairs. You can read it at any time in `/proc/cmdline`.

The kernel passes any parameter it does not recognise on to `init`, such as `single` or `systemd.unit=rescue.target`. Options for a module use the form `modulename.param=value`.

| Parameter | Meaning |
|---|---|
| `root=` | The root filesystem: `/dev/sda2`, `/dev/mapper/vg-root`, **`UUID=...`** (preferred), `LABEL=`, `/dev/nfs`. Names that do not depend on device order are safer |
| `ro` / `rw` | Mount the root read-only at first (normal: the `fsck` can run safely, then it is remounted read-write) / read-write |
| `rootfstype=`, `rootflags=`, `rootwait` | Filesystem type, options, wait for the root device to appear (slow USB/network storage) |
| `init=/path` | Run this instead of `/sbin/init`; `init=/bin/bash` is the classic emergency shell |
| `console=tty0 console=ttyS0,115200n8` | Where the kernel console writes. **Several `console=` options are allowed and the last one is the primary** (`/dev/console`). Essential for servers managed over a serial port, BMC Serial-over-LAN or cloud serial console |
| `single`, `1`, `systemd.unit=rescue.target` / `emergency.target`, `systemd.unit=multi-user.target` | Boot to single-user/rescue/emergency mode or a different target |
| `nomodeset` | Do not set graphics mode in the kernel (fix black screens with certain GPUs; useful when an NVIDIA driver misbehaves at boot) |
| `modprobe.blacklist=nouveau`, `rd.driver.blacklist=nouveau` | Keep a module from loading (the open `nouveau` driver must not take the GPU before the NVIDIA driver) |
| `intel_iommu=on iommu=pt`, `amd_iommu=on iommu=pt` | Enable the IOMMU (passthrough mode for host devices: needed for VFIO/SR-IOV and lower overhead) |
| `default_hugepagesz=1G hugepagesz=1G hugepages=N`, `transparent_hugepage=madvise\|never\|always` | Reserve hugepages at boot (reliable only at boot), control THP |
| `isolcpus=`, `nohz_full=`, `rcu_nocbs=`, `irqaffinity=` | Isolate cores from the scheduler and tick for latency-critical work (chapters 1.18, 1.28) |
| `numa_balancing=disable`, `mitigations=off`, `processor.max_cstate=`, `intel_idle.max_cstate=`, `pcie_aspm=off` | Performance/latency tuning with trade-offs (note security mitigations) |
| `ip=dhcp`, `nfsroot=server:/path,opts`, `BOOTIF=` | Network boot configuration (section 10) |
| `rd.break`, `rd.shell`, `rd.lvm.vg=`, `rd.luks.uuid=`, `rd.md.uuid=` (dracut) / `break=premount` (initramfs-tools) | Initramfs behaviour and debugging (section 5) |
| `crashkernel=` | Reserve memory for `kdump` (crash dumps) |
| `nvidia-drm.modeset=1`, `nvidia.NVreg_*=` | NVIDIA driver module options (module parameters can also live in `/etc/modprobe.d`) |

#### Changing parameters for one boot

To **change parameters for one boot**, press `e` at the GRUB menu, append your words to the `linux` line, and press Ctrl-X. That change disappears at the next reboot, which is exactly what you want while you are still diagnosing.

### 5. The initial RAM filesystem (initramfs)

![initramfs: the bridge to the real root](/img/linux-v2/09-initramfs.jpg)

*Figure 1.14.5. Why initramfs exists, what it does, and when to rebuild it.*

In simple words, the initramfs is a small temporary root filesystem that holds the drivers needed to find the real root.

#### How the initramfs solves it

So distributions ship a **generic kernel with most drivers as modules**, and they use an **initramfs** to bridge the gap. The initramfs is a small compressed **cpio archive**. The boot loader loads it into memory, and the kernel unpacks it as a **temporary root filesystem in RAM**, a tmpfs or rootfs.

The kernel then runs `/init` from it. The programs and modules inside do exactly what is needed to find, assemble, unlock and mount the real root. Then **`switch_root`** replaces the temporary root with the real one, and execs the real `init`.

The older "initrd" was a block-device image. The name `initrd` survives in file names and commands, but today it is an initramfs.

#### When you must rebuild

You must **rebuild the initramfs whenever something it needs changes**. Rebuild after you add a kernel module that boot needs, such as a storage driver or a NIC for netboot.

Rebuild after you change `mdadm.conf`, `crypttab` or LVM settings. Rebuild after you install or update the NVIDIA driver on systems that load it early, although DKMS hooks do this for you. Rebuild after you move the root to a new disk.

#### What goes wrong without a rebuild

Missing a rebuild causes familiar symptoms. The system boots on the old kernel but not the new one, the RAID array arrives as `md127`, or the boot drops you to an `(initramfs)` prompt.

#### A quick check

**A quick check:** `lsinitramfs /boot/initrd.img-$(uname -r) | grep -E 'nvme|raid|dm_|mlx|nfs'` shows whether the image holds the modules you expect, and you do not need to reboot to run it.

#### Dropped to an initramfs shell

**Dropped to an initramfs shell.** The prompt reads `(initramfs)` or `dracut:/#`. The message on screen says which device was not found, so read it before you type anything.

The usual causes are a wrong `root=` UUID or a changed disk, a missing storage, RAID or LVM module, a LUKS passphrase that was never given, or a slow USB or network disk that needs `rootwait`.

From the shell, run `cat /proc/cmdline`, `ls /dev/disk/by-uuid`, `blkid`, `lsmod`, `dmesg | tail`, `modprobe nvme`, `mdadm --assemble --scan`, `lvm vgchange -ay` and `mount /dev/... /root`. Then type `exit` to continue the boot. Fix the cause, such as the parameter or the missing module, and rebuild the image.

### 6. `init`: the first user-space process

![PID 1 and boot targets](/img/linux-v2/10-pid1-targets.jpg)

*Figure 1.14.6. What PID 1 does, what happens if it dies, and the common targets.*

In simple words, `init` is the first program that runs as a normal user program, and it is the parent of everything else.

#### Which init you have

Today `/sbin/init` is almost always a link to **systemd**, which replaced the older **SysV init**. Check with `ps -p 1 -o comm=`.

### 7. Diagnosing and repairing boot problems

![Boot troubleshooting from symptom to fix](/img/linux-v2/11-boot-troubleshooting.jpg)

*Figure 1.14.7. Six common boot symptoms: stage, first check, fix.*

In simple words, when a node will not boot, you find the failing stage, get a console, read the messages, and change one thing at a time.

#### The routine

When a node will not boot, follow the same routine every time, because it stops you changing too much at once.

1. Identify the stage that fails, as section 1 explains.
2. Get a console, such as a serial console, a BMC or KVM, a hypervisor console, or cloud serial output. You can read cloud serial output with `gcloud compute instances get-serial-port-output`.
3. Read the messages. Remove `quiet splash` and add `console=`, so that you can see the output.
4. Boot an older kernel or a rescue medium.
5. Change one thing at a time.

#### Symptoms and first actions

The table pairs each symptom with its likely cause and the first actions to take.

| Symptom | Likely cause | First actions |
|---|---|---|
| Firmware screen, "no bootable device" | Boot order/mode wrong (UEFI vs legacy), ESP or MBR damaged, disk not detected | Check firmware boot menu, `efibootmgr`, re-run `grub-install`, boot a live image |
| `grub rescue>` prompt | GRUB cannot find its `prefix` (disk renumbered, partition moved/deleted, filesystem changed) | `ls`, find the partition with `/boot/grub`, `set prefix=(hd0,gpt2)/boot/grub`, `set root=...`, `insmod normal`, `normal`; then reinstall GRUB from the running system |
| GRUB menu but "file not found", "invalid magic" | Kernel/initrd path wrong, a removed kernel | Edit the entry (`e`), pick an existing file (`ls ($root)/boot/`), regenerate `grub.cfg` |
| Kernel panic: "VFS: Unable to mount root fs on unknown-block(0,0)" | No driver for the root device in the kernel/initramfs, wrong `root=`, stale initramfs | Boot an older kernel; rebuild the initramfs with the right modules; check `root=` UUID |
| `(initramfs)` shell, "ALERT: /dev/disk/by-uuid/... does not exist" | Root device not found in time | Section 5; `rootwait`, missing module, changed UUID after cloning |
| Hangs "A start job is running for dev-disk-by-uuid-..." 1m30s then emergency mode | `fstab` entry for a missing device | Add `nofail,x-systemd.device-timeout=5s`, fix the UUID |
| "You are in emergency mode" | A mount (`fstab`) or `fsck` failed; read-only root | `journalctl -xb`; fix `/etc/fstab` (remount rw: `mount -o remount,rw /`), run `fsck` on the unmounted problem filesystem |
| Boots, but GPU missing / no network | Driver not built for this kernel (DKMS failed), Secure Boot rejected the module, firmware setting | `dkms status`, `journalctl -b -p err`, `mokutil --sb-state`, rebuild/sign, reboot into the previous kernel |
| Boot takes minutes | Waiting on DHCP, a hung NFS mount, a slow `fsck`, entropy/clock, device timeouts | `systemd-analyze blame`, `systemd-analyze critical-chain`, `journalctl -b` |
| Random reboot/hang right after loading | Panic, watchdog, hardware fault, thermal; capture with `crashkernel`/kdump and BMC logs | Serial console log, `last -x reboot`, `journalctl -b -1 -e`, BMC SEL |

#### Rescue and emergency modes

![Boot recovery: rescue, root password, chroot repair](/img/linux-v2/16-boot-recovery.jpg)

*Figure 1.14.8. Rescue and emergency modes, resetting a lost root password, and the live-image chroot repair.*

**Rescue and emergency modes** belong to systemd. Add `systemd.unit=rescue.target` to the kernel line for single-user mode, where filesystems are mounted and basic services run.

Add `systemd.unit=emergency.target` for the most minimal mode, which gives you only the root filesystem, read-only. Set a root password if the system requires one, using `sulogin`.

#### Resetting a lost root password

**Reset a lost root password** only when you have physical or console access. That requirement is exactly why consoles must be controlled.

On RHEL, add `rd.break`, which drops you to an initramfs shell before the switch to the real root. Then run `mount -o remount,rw /sysroot; chroot /sysroot; passwd root; touch /.autorelabel`, and finish with `exit; exit`. The `touch` line triggers the SELinux relabel.

On Debian and Ubuntu, add `init=/bin/bash` or `systemd.unit=rescue.target`. Then run `mount -o remount,rw /` and `passwd`.

Protect the boot loader with a GRUB password, and protect the firmware with a setup password, on systems where console access is not otherwise secure. Encrypting the disk with LUKS makes the rescue-password route useless to an attacker.

#### Repairing from a live or rescue image

**Repairing from a live or rescue image** is the universal fix for GRUB and `fstab` damage. Boot a live ISO, mount the broken system, and enter it with `chroot`. Then reinstall the boot loader and rebuild the initramfs from inside it.

```bash
sudo mount /dev/nvme0n1p2 /mnt                       # the root filesystem (or activate LVM/md first)
sudo mount /dev/nvme0n1p1 /mnt/boot/efi              # ESP (and /boot if separate)
for d in dev dev/pts proc sys run sys/firmware/efi/efivars; do sudo mount --bind /$d /mnt/$d; done 2>/dev/null
sudo chroot /mnt /bin/bash
  grub-install /dev/nvme0n1   # or:  grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=ubuntu
  update-grub                 # or grub2-mkconfig -o /boot/grub2/grub.cfg
  update-initramfs -u -k all  # or dracut -f --regenerate-all
  exit
sudo umount -R /mnt; sudo reboot
```

The bind mounts let the commands inside the chroot see devices, processes and firmware variables as if they were running on the real system.

#### Crash dumps (kdump)

![Boot evidence: logs, kdump, boot time](/img/linux-v2/23-boot-evidence.jpg)

*Figure 1.14.10. Reading boot logs, capturing a kernel crash with kdump, and measuring boot time.*

**Crash dumps (`kdump`).** Reserve memory with `crashkernel=`, for example `crashkernel=512M`, and enable `kdump` or `kexec-tools`. After a panic, a second small kernel boots from the reserved memory. It saves a vmcore under `/var/crash`, and then the machine reboots.

Combine this with serial console logging and BMC logs to diagnose spontaneous reboots on GPU servers.

### How it fails

In simple words, these are the boot failures seen most often, with the cause and the fix for each.

1. **The machine boots into the old kernel after an update.** The default entry may be `GRUB_DEFAULT=saved`, or the update did not regenerate the config. Run `update-grub`, check `grub-editenv list`, and compare `/proc/cmdline` with `uname -r`.
2. **The new kernel has no GPU.** The DKMS build may have failed because headers were missing or the driver was too old. Secure Boot may reject the module. Or the initramfs lacks `blacklist` handling, so `nouveau` grabbed the device. Check with `dkms status`, `dmesg | grep -i nvidia` and `mokutil --sb-state`.
3. **`/boot` is full, the kernel install is half-done, or the initramfs is missing.** Remove old kernels, reinstall, and run `update-initramfs -u -k all`.
4. **A `fstab` typo, or a removed disk, makes the boot hang for 90 seconds and land in emergency mode.** Use UUIDs and `nofail`, and test with `mount -a`.
5. **The root UUID changed** after you re-created the filesystem or cloned it. The GRUB entry and `fstab` need updates, and the initramfs holds `root=` information too.
6. **The RAID or LVM root is not assembled**, because the initramfs has no `mdadm.conf` or LVM support. Rebuild the initramfs, and add `rd.lvm.vg=` and `rd.md.uuid=`.
7. **The ESP is missing or unmounted** after a reinstall. Kernel updates then cannot update GRUB there. Mount `/boot/efi`, and reinstall.
8. **The UEFI entry is lost** after you replace a disk, or after a motherboard or BMC reset. Recreate it with `efibootmgr --create`, or rely on the fallback `EFI/BOOT/BOOTX64.EFI`.
9. **The firmware mode is wrong**, legacy or UEFI, after you change a setting. Switch the setting back, or reinstall the boot loader for the other mode.
10. **The serial console does not work**, because the baud rates differ or `console=` puts it second. Make firmware, GRUB and the kernel agree.
11. **A PXE node gets an IP but no file**, and shows "No boot filename received". Either `filename` or `next-server` is missing for that client class, or the class match is wrong for UEFI versus BIOS.
12. **TFTP times out or aborts** with big images or many nodes. Switch to HTTP or iPXE, or reduce the number of simultaneous boots.
13. **An NFS-root node hangs at "Waiting for root device"**, or mounts read-only and its services fail. The usual causes are an initramfs missing the NIC or NFS driver, wrong export options, or no tmpfs for writable directories.
14. **Cloned nodes show duplicate hostnames, IPs or SSH host keys.** Regenerate the identity at first boot.
15. **A reboot "works" but takes 20 minutes** on a large server. The time goes to memory training or the option-ROM scan in firmware. Update the firmware and disable unneeded option ROMs.

### Checkpoint questions

<details>
<summary>4. How do you check whether a running Linux node booted in UEFI mode or legacy BIOS mode, and whether Secure Boot is enabled?</summary>

Run `[ -d /sys/firmware/efi ]`. That directory exists only when the machine booted through UEFI. To check Secure Boot, run `sudo mokutil --sb-state`, or `efibootmgr -v`.
</details>

<details>
<summary>11. What is the `initramfs`, how do you inspect and rebuild it on Ubuntu vs RHEL, and when is a rebuild mandatory?</summary>

A compressed `cpio` archive that the kernel unpacks into a temporary RAM root. `/init` loads the storage, RAID, LVM, LUKS and network drivers, mounts the real root and calls `switch_root`. Inspect it with `lsinitramfs` (Ubuntu) or `lsinitrd` (RHEL), rebuild with `update-initramfs -u` or `dracut -f`. Rebuild after changing `mdadm.conf`, `crypttab`, the LVM root layout, driver blacklists such as `nouveau`, or any boot-critical storage or network module.
</details>

<details>
<summary>14. Why does a node hang for 90 seconds (`1min 30s`) at boot and drop into emergency mode after a disk change, and how do you fix and prevent it?</summary>

An `/etc/fstab` entry points to a `UUID` or device that no longer exists. `systemd` waits the default 90-second device timeout (`A start job is running for dev-disk-by-uuid-...`), then enters emergency mode. Fix: `mount -o remount,rw /` and correct or comment out the line. Prevent: `nofail,x-systemd.device-timeout=5s` on optional data mounts.
</details>

<details>
<summary>15. How do you reset a lost root password from the GRUB menu on Ubuntu and RHEL, and how do you secure a server against unauthorized console resets?</summary>

Ubuntu: append `init=/bin/bash` or `systemd.unit=rescue.target`, then `mount -o remount,rw /` and `passwd root`. RHEL: append `rd.break`, then `mount -o remount,rw /sysroot && chroot /sysroot`, `passwd root`, `touch /.autorelabel` for SELinux, and `exit` twice. Guard with BMC and physical console security, a GRUB password, a UEFI setup password and LUKS.
</details>


## 1.8 Processes, signals and job control

### Basics: programs, processes, parents and signals

In simple words, a process is a running program, and the kernel tracks every one of them with a number.

Part 1.14 used some of these words already. This part uses them every few lines, so here they are in one place.

- **Program and process.** A program is a file, such as `/usr/bin/ls`, sitting on disk. A process is that program while it runs. You can start the same program many times, and each run is a separate process.
- **PID.** The kernel gives every process a **process ID**, or PID. It is a number, and it is unique while the process lives.
- **Parent and child.** A process that starts another process is its **parent**. The started one is the **child**. Your shell is the parent of every command you type. The parent's PID is the child's **PPID** (parent PID).
- **Shell.** The shell reads your commands and starts them. Bash and zsh are common shells.
- **Signal.** A signal is a short notice sent to a process. It says that something happened, such as Ctrl-C being pressed, or that another process wants it to stop. It carries almost no information. The process decides how to respond.
- **Exit status.** When a process ends, it leaves a number. `0` means success, and any other number means something went wrong.
- **Zombie.** A zombie is a process that has finished, but whose parent has not yet collected its exit status. It is like a finished worker whose name is still on the attendance sheet. It uses no CPU or memory, but its slot stays in the process table.
- **Orphan.** An orphan is a child whose parent died first. The kernel gives the orphan to PID 1, which then collects its exit status.

### 1. What the kernel does for processes

![What the kernel does for processes](/img/linux-v2/12-kernel-and-processes.jpg)

*Figure 1.8.0. The kernel's jobs for processes, and the user-mode to kernel-mode boundary.*

In simple words, the kernel shares the CPU, memory and devices among all the running programs, so that each one behaves as if it has the machine to itself.

### 2. What a process is

![Linux process life and states](/img/linux-v2/02-process-life-and-states.jpg)

*Figure 1.8.1. Process life (fork, exec, exit, wait), the states R S D T Z, zombie versus orphan, and the commands to see them.*

In simple words, a process is the program plus everything the kernel attaches to it so that the program can run: memory, open files, a user, and a place in the queue for the CPU.

#### What a process holds

A **program** is a file on disk. A **process** is what the kernel makes when it runs that program. The kernel builds an environment around the program so it can execute. A process consists of the following.

- an **address space** (virtual memory: the program's code, libraries, heap, stacks, mapped files);
- one or more **threads**, each with a stack and a set of CPU registers (including the program counter);
- a table of **open file descriptors**;
- **credentials** (real, effective and saved user and group IDs, plus supplementary groups and capabilities, chapter 1.6);
- a **current working directory**, a **root directory**, a **umask**, an **environment** (the `KEY=value` strings) and **resource limits**;
- scheduling attributes (priority, nice value, CPU affinity);
- kernel bookkeeping: the **process ID (PID)**, **parent PID (PPID)**, state, accounting.

The kernel runs thousands of processes on a few cores by giving each one short slices of CPU time. That is the scheduler's job (chapter 1.18).

#### Where processes come from: `fork` and `exec`

![Born, exit, zombie, orphan](/img/linux-v2/18-born-exit-zombie.jpg)

*Figure 1.8.7. How a process is born, exits, becomes a zombie, or is orphaned.*

In simple words, a new process starts as a copy of its parent, and then it usually swaps in the new program.

On Unix, a new process starts with **fork()**, which on Linux is a wrapper around `clone()`. `fork()` makes a near-exact **copy** of the caller. The copy has the same program, the same memory contents and the same open files, but a new PID.

The copy is cheap because Linux uses **copy-on-write**. Both processes first point at the same physical memory pages. A page is copied only when one of them writes to it. The original is the **parent**, and the copy is the **child**.

To run a different program, the child calls **exec** (the kernel call is `execve`). That replaces its memory with the new program and starts it. The PID stays the same. When a shell runs `ls`, it forks a child, the child execs `ls`, and the shell waits.

Three practical consequences follow, and you will meet all of them.

- **Children inherit almost everything.** A child gets the parent's environment variables, open file descriptors, working directory, `umask`, resource limits and signal dispositions. That is why `ulimit` in a shell affects every program started from it. It is also why a leaked file descriptor in a parent shows up in every child.
- **Every process has a parent**, shown as `PPID`. Run `pstree -p` or `ps fax` to draw the tree. Its root is **PID 1**, the first process the kernel starts. Today that is usually `systemd` (chapter 1.15). Inside a container, PID 1 is whatever the container's entrypoint is.
- **Every process ends with an exit status**, an integer where 0 means success and other values are errors. The shell's `$?` holds the status of the last command.

#### Exit codes and signals

A process killed by a signal has status `128 + signal number` as seen by a shell. So 137 means `SIGKILL` and 143 means `SIGTERM`. That is why "Exit code 137" in Kubernetes usually points to the kernel's out-of-memory killer or a forced kill.

#### Zombies and orphans

In simple words, a zombie is a finished process waiting for its parent to read its result, and an orphan is a process whose parent left first.

When a process exits, it releases its memory and files. The kernel keeps a small **process-table entry**, though, and that entry holds the exit status until the **parent** collects it with `wait()`. Until then the process is a **zombie** (state `Z`, shown as `<defunct>`).

A zombie consumes **no CPU and no memory**. It holds only a PID slot, and you can see it in `ps` if you look. You **cannot kill it**, because it is already dead.

The fix is to make the parent call `wait()`. You can also restart or terminate the parent. The zombie is then adopted by PID 1, which reaps it. A few zombies are harmless. Thousands of them can exhaust the PID table.

If a parent exits before its children do, those children become **orphans**. The kernel re-parents them to PID 1, or to the nearest "subreaper", and that process must `wait()` for them.

#### Why PID 1 matters in a container

This is why **PID 1 in a container matters**. If your container's PID 1 is a Python script that never reaps children, every orphaned subprocess becomes a permanent zombie.

The standard fixes are to run a tiny init as PID 1, such as `tini`, `docker run --init`, or Kubernetes `shareProcessNamespace` with a proper init. The init forwards signals and reaps children (section 10).

#### Process states

In simple words, the kernel writes down one letter for what each process is doing right now, and `ps` and `top` show that letter.

Every task is in exactly one state at any moment, and the kernel writes that state down as a single letter. `ps` and `top` simply report the letter.

| State | Letter | Meaning |
|---|---|---|
| Running / runnable | `R` | On a CPU now, or in the **run queue** waiting for one |
| Interruptible sleep | `S` | Waiting for an event (input, a timer, a child); can be woken by a signal. Most processes are here most of the time |
| Uninterruptible sleep | `D` | Waiting inside the kernel for hardware or a filesystem (typically disk or **network filesystem** I/O); signals, **including `SIGKILL`, are not acted on** until the wait finishes |
| Stopped | `T` | Suspended by `SIGSTOP`/`SIGTSTP` (or by a debugger); resumed by `SIGCONT` |
| Zombie | `Z` | Terminated, waiting for the parent to reap it |
| Idle kernel thread | `I` | Kernel worker with nothing to do (newer kernels) |

`ps` adds modifier characters: `s` session leader, `l` multithreaded, `+` in the foreground process group of its terminal, `<` high priority, `N` low priority.

#### The D state

**The `D` state causes the worst cluster days.** A process in `D` is waiting on a kernel operation that has not returned. The usual causes are a hung NFS, Lustre or GPFS mount, a failing disk, or a driver waiting for a GPU that has fallen off the bus.

You cannot kill it. `kill -9` is ignored until the I/O completes, and the process still counts in the load average. Fix the underlying cause first. Restore the server, fix the mount, reset the GPU or reboot.

To see what the process is waiting for, read `cat /proc/<pid>/stack` (as root) or `/proc/<pid>/wchan`.

#### The run queue and the load average

![Run queue and load average](/img/linux-v2/19-load-average.jpg)

*Figure 1.8.8. What counts toward load and how to compare it with the CPU count.*

In simple words, the load average is a rough count of how many programs want the CPU right now, averaged over recent minutes.

The scheduler keeps runnable tasks in **run queues** and gives each one a time slice. With more runnable tasks than cores, the extra tasks wait their turn.

The **load average** is an exponentially smoothed count of tasks that are running or runnable. On Linux it also counts tasks in uninterruptible sleep (`D`). The kernel samples it over 1, 5 and 15 minutes, which are the three numbers in `uptime`.

### 3. Looking at processes from outside

![Process commands and how to read their output](/img/linux-v2/04-process-commands.jpg)

*Figure 1.8.3. The commands that show processes, and the one thing to read in each output.*

In simple words, you can inspect any process without touching it, because each tool reads the same kernel records from a different angle.

Every tool in this section reads the same kernel bookkeeping, and each one reads it from a different angle.

#### `ps`

In simple words, `ps` takes a snapshot of the processes that exist at this moment.

`ps` gives a snapshot of what processes are doing right now. Its options are a historical tangle of UNIX, BSD and GNU styles. On Linux, some options need a leading dash and some must not have one. These are the invocations worth memorising.

```bash
ps aux                  # all processes, BSD style: user, %cpu, %mem, VSZ, RSS, state, command
ps -ef                  # all processes, UNIX style: shows PPID
ps fax                  # all processes as a forest (who descended from whom); add u for owners
ps -eLf                 # one line per thread (LWP = thread ID, NLWP = number of threads)
ps -eo pid,ppid,user,stat,etime,pcpu,pmem,rss,wchan:32,comm --sort=-pcpu | head   # custom columns, top CPU
ps -o pid,min_flt,maj_flt -p 1234     # page faults of one process (section 8)
ps axo stat,pid,comm | awk '$1 ~ /^D/'   # find processes in uninterruptible sleep
ps axo stat,ppid,pid,comm | awk '$1 ~ /^Z/'   # find zombies and their parents
```

#### `/proc`: the kernel's window on every process

![Inspecting a process: /proc and lsof](/img/linux-v2/21-proc-lsof.jpg)

*Figure 1.8.10. The /proc/PID files, how to read lsof, and two classic investigations.*

In simple words, `/proc` is a folder that the kernel fills in on the fly, with one sub-folder for each running process.

`/proc` is a virtual filesystem (chapter 1.10). Each process has a directory, `/proc/<pid>`. Reading these files is how `ps` and `top` work. You can read them yourself when the tools are missing, as in a stripped container, or when you need more detail.

| Path | Contents |
|---|---|
| `/proc/PID/status` | Human-readable summary: name, state, PID, PPID, UIDs and GIDs, thread count, memory (`VmRSS`, `VmSwap`), voluntary and non-voluntary context switches, signal masks |
| `/proc/PID/cmdline` | The command line (NUL-separated) |
| `/proc/PID/environ` | The environment (NUL-separated; readable by the owner and root) |
| `/proc/PID/cwd`, `exe`, `root` | Symlinks: working directory, the executable, root directory |
| `/proc/PID/fd/` | One symlink per open file descriptor (files, sockets, pipes) |
| `/proc/PID/maps`, `smaps` | Memory mappings, with per-mapping RSS in `smaps` (chapter 1.17) |
| `/proc/PID/limits` | The process's resource limits (soft and hard) |
| `/proc/PID/wchan`, `stack` | What kernel function a sleeping task is waiting in; the kernel stack (root) |
| `/proc/PID/cgroup`, `ns/` | Which cgroups and namespaces the process is in |
| `/proc/PID/io` | Bytes read and written by the process (`read_bytes`, `write_bytes`) |
| `/proc/loadavg`, `/proc/stat`, `/proc/meminfo`, `/proc/pressure/*` | System-wide counters; pressure stall information (PSI) for CPU, memory, I/O |

```bash
cat /proc/$$/status | head -20            # $$ is the PID of the current shell
ls -l /proc/$$/fd                        # the shell's open file descriptors
tr '\0' ' ' < /proc/$$/cmdline; echo
grep -E 'Name|State|Threads|VmRSS|Cpus_allowed_list' /proc/$$/status
cat /proc/$$/limits
```

#### `lsof`: who has what open?

In simple words, `lsof` answers the question "which process is using this file, device or port?"

Unix treats files, devices, pipes and sockets alike, so **`lsof`** (list open files) is one of the most useful diagnostic tools you have. `COMMAND`, `PID` and `USER` say who holds the file.

`FD` is a descriptor number with a mode (`3u` is read-write) or a role (`cwd`, `txt` for program text, `mem` for a mapped library). `TYPE` is the kind of object (`REG`, `DIR`, `CHR`, `IPv4`, `unix`), and `NAME` is the file or socket.

```bash
sudo lsof -p 1234                 # everything one process has open
sudo lsof /dev/nvidia0            # who has the GPU device open
sudo lsof -i :8080                # what is using TCP/UDP port 8080
sudo lsof -iTCP -sTCP:LISTEN -P -n   # all listening TCP sockets, numeric
sudo lsof +L1                     # files that are deleted but still open (space not freed)
```

#### `strace` and `ltrace`: what is this program actually doing?

![strace: what is this program doing](/img/linux-v2/22-strace.jpg)

*Figure 1.8.11. How to run strace, read one trace line, and recognise the common errors.*

In simple words, `strace` shows every request a program makes to the kernel, so you can see where it fails or waits.

If a program dies immediately, hangs, or "cannot find a file" with no useful message, you need to see what the program **asks of the kernel**. `strace` prints every system call with its arguments and return value. The first line is the `execve`, then a flurry of library loading, and then the program's real work.

```bash
strace -o /tmp/ls.trace ls /nonexistent       # trace a command, save to a file
grep -n ENOENT /tmp/ls.trace | head           # the failed lookups
strace -f -o /tmp/trace crummyd               # follow forks
strace -p 1234                                # attach to a running process (Ctrl-C to detach)
strace -e trace=openat,connect -p 1234        # only selected calls
strace -c -p 1234                             # summary table of calls and time instead of a trace
```

### 4. Signals

![Linux signals](/img/linux-v2/03-signals.jpg)

*Figure 1.8.2. The common signals, which can be caught, and the right order to stop a process.*

In simple words, a signal is a short notice that tells a process something has happened, and the process decides how to react.

A **signal** is a small, asynchronous notification sent to a process. It says that something happened and asks the process to react. Signals are the simplest form of inter-process communication. They carry almost no information, only which event occurred.

Ctrl-C and Ctrl-Z are both signals. Each sends the program a short message, and the program decides how to respond.

#### What a process can do with a signal

Each signal has a **disposition** in each process. The process can take the **default action**, which is usually to terminate, and sometimes to write a core dump, ignore, stop or continue. It can also **ignore** the signal, or **catch** it by running a **handler** function.

Two signals can never be caught, ignored or blocked. They are **`SIGKILL`** and **`SIGSTOP`**, and the kernel acts on them directly. Every other signal can be handled. The table lists the ones you will meet most often.

| # | Name | Default action | Typical meaning and use |
|---|---|---|---|
| 1 | `SIGHUP` | Terminate | "Hang up": the controlling terminal closed. Many daemons reuse it to mean **reload configuration** (`systemctl reload`, `kill -HUP`) |
| 2 | `SIGINT` | Terminate | Keyboard interrupt (**Ctrl-C**) |
| 3 | `SIGQUIT` | Terminate + core | Keyboard quit (**Ctrl-\\**); gives a core dump or a stack trace in some runtimes |
| 6 | `SIGABRT` | Terminate + core | Program called `abort()`, often a failed assertion |
| 7 | `SIGBUS` | Terminate + core | Bad memory access (truncated memory-mapped file, I/O error on mapped data) |
| 9 | `SIGKILL` | Terminate | **Cannot be caught or ignored.** Immediate termination, no cleanup |
| 10 | `SIGUSR1` | Terminate | User-defined; often used to trigger a checkpoint or dump state |
| 11 | `SIGSEGV` | Terminate + core | Invalid memory reference (segmentation fault) |
| 12 | `SIGUSR2` | Terminate | User-defined |
| 13 | `SIGPIPE` | Terminate | Wrote to a pipe or socket whose reader has gone (why `yes \| head` ends quietly) |
| 15 | `SIGTERM` | Terminate | **Polite request to terminate.** The default of `kill`; programs should clean up and exit |
| 17 | `SIGCHLD` | Ignore | A child process stopped or terminated |
| 18 | `SIGCONT` | Continue | Resume a stopped process |
| 19 | `SIGSTOP` | Stop | **Cannot be caught.** Suspend the process |
| 20 | `SIGTSTP` | Stop | Terminal stop (**Ctrl-Z**); catchable |
| 21, 22 | `SIGTTIN`, `SIGTTOU` | Stop | Background process tried to read from or write to its terminal |

The numbers are for x86 Linux, so use names in scripts. `kill -l` lists all of them.

#### Sending signals

```bash
kill 1234               # SIGTERM (15)
kill -9 1234            # SIGKILL, last resort
kill -HUP $(pidof sshd) # ask a daemon to reload
kill -STOP 2345         # freeze a process
kill -CONT 2345         # let it continue
kill -0 1234            # no signal sent: tests whether the process exists and you may signal it
pkill -f 'train.py'     # match on the full command line
kill -- -1234           # signal the whole PROCESS GROUP 1234 (note the minus)
```

#### Escalate in order

**Escalate in order.** When you are tempted to reach for `kill -9`, try `SIGTERM` first, and give the program time to shut down. It can flush buffers, save a checkpoint, close files and remove lock files. Use `SIGKILL` only when the program does not respond.

### 5. Shell job control

![Shell job control](/img/linux-v2/13-job-control.jpg)

*Figure 1.8.4. Foreground, background and stopped jobs, and how to keep a job alive after logout.*

In simple words, job control is how one terminal runs several commands, and how those commands react when you close the terminal.

You start a long command over SSH, the VPN hiccups, the session drops, and the job dies with the terminal. Or you press Ctrl-Z in front of a long task, and the shell says `Stopped`. Both events come from the same small mechanism.

#### Five remedies

You have five remedies, listed here in order of preference.

1. **Run it in `tmux` (or `screen`)** (chapters 1.5 and 1.29). The multiplexer owns the terminal, survives your disconnection and lets you reattach. It suits interactive work best.
2. **Submit it to the scheduler** (`sbatch`, a Kubernetes Job). This is the right answer for anything that matters on a cluster. The job is no longer a child of your login shell at all.
3. **`nohup` or `setsid`** for a quick one-off: `nohup ./run.sh > run.log 2>&1 &`. The process ignores `SIGHUP`, and its output goes to the file. Otherwise the output goes to `nohup.out`.
4. **`disown`** for a job you forgot to protect: `Ctrl-Z`, `bg`, `disown -h`.
5. **A systemd service or timer** for anything permanent (chapter 1.15).

### 6. Priority: `nice`, `ionice`, CPU affinity

![Priority and CPU placement](/img/linux-v2/14-priority.jpg)

*Figure 1.8.5. What nice, ionice and taskset each control.*

In simple words, priority decides which waiting program gets the CPU or the disk first when several want it at once.

#### The nice value

When more tasks are runnable than there are cores, the scheduler decides who runs. Every task has a **priority**, but you cannot set it directly. You influence it through the **nice value**, a number from **-20 to +19** (default 0).

A higher nice value makes the process nicer to others, so its priority drops. A normal user may only increase niceness. Only root can lower it below 0.

```bash
nice -n 15 ./long_job.sh           # start with low priority (nice 15)
renice -n 10 -p 3322               # make an existing process nicer
ps -o pid,ni,pri,stat,comm -p 3322 # see NI (nice) and PRI (kernel priority)
```

In `top`, `PR` is the kernel's current priority and `NI` is the nice value, the setting you control.

Nice values matter little on a lightly loaded machine, and a lot when a login node is shared. Recent kernels apply nice per autogroup or cgroup, so the effect between sessions can be subtler than between processes in one session (chapter 1.18). Keep negative values for rare cases, because they can starve system processes.

### 7. Limits: `ulimit` and `prlimit`

![Resource limits: ulimit and prlimit](/img/linux-v2/15-limits.jpg)

*Figure 1.8.6. Soft and hard limits, the limits that matter, and where to set them.*

In simple words, a limit is a cap the kernel puts on how much of something one process may use, such as the number of files it can have open.

"Too many open files" and "Cannot allocate memory" account for a surprising number of GPU cluster tickets, and both appear while the machine has plenty of RAM and disk free.

#### What a limit is

Each process has **resource limits**, called rlimits. Each limit has a *soft* value, which the kernel enforces, and a *hard* value, the ceiling the process may raise the soft limit to. Children inherit them.

The table lists the limits you are most likely to hit.

| Limit | `ulimit` flag | Meaning |
|---|---|---|
| `nofile` | `-n` | Open file descriptors. Raise for servers and data loaders; exhaustion shows as "Too many open files" |
| `nproc` | `-u` | Processes/threads per user. Restrict on login nodes (fork bombs) |
| `memlock` | `-l` | Locked (pinned) memory. **Set to unlimited for RDMA/InfiniBand and CUDA pinned memory** |
| `stack` | `-s` | Stack size (MPI/Fortran codes sometimes need unlimited) |
| `core` | `-c` | Core file size |

```bash
ulimit -a                       # show all soft limits of this shell
ulimit -n 65536                 # raise the soft limit for this shell and its children
cat /proc/1234/limits           # limits of a running process
sudo prlimit --pid 1234 --nofile=65536:65536   # change a running process
```

### 8. First resource monitoring: CPU time, memory, I/O

![Reading CPU, memory and I/O numbers](/img/linux-v2/20-resource-numbers.jpg)

*Figure 1.8.9. First numbers to read for CPU, memory and I/O.*

In simple words, a process competes for three things, CPU, memory and I/O, and each monitoring tool answers one narrow question about them.

When a job that should take minutes takes most of the morning, the tools in this section each answer one narrow question about where the time went. Together they cover the three resources that processes compete for.

Those resources are **CPU, memory and I/O**. The kernel is a resource too, since it creates processes and talks to other processes. The default settings are sensible. Use these tools to understand what the kernel is doing, and tune only when a measurement shows a real problem. The method is covered in chapter 1.23.

#### `vmstat`: the whole machine in one line per interval

In simple words, `vmstat` prints one line of machine-wide numbers every few seconds, so you can see the trend.

`vmstat 2` reports statistics every two seconds. One rule matters more than the rest. **Always start looking at the second line of output, because the first line is an average for the entire uptime of the system since boot.**

| Column | Meaning |
|---|---|
| `r` | Runnable tasks (queued for CPU); compare to the number of cores |
| `b` | Tasks blocked in uninterruptible sleep (usually I/O) |
| `swpd`, `free`, `buff`, `cache` | Swap used, free memory, buffer and page-cache memory (KiB) |
| `si`, `so` | Memory swapped **in** from / **out** to disk per second. **Non-zero `so` sustained = trouble** |
| `bi`, `bo` | Blocks read from / written to block devices per second |
| `in`, `cs` | Interrupts and context switches per second |
| `us`, `sy`, `id`, `wa`, `st` | CPU percent in user code, kernel, idle, **waiting for I/O**, stolen by the hypervisor (VMs) |

#### Reading the patterns

Here is how you should read the patterns.

- All idle (`id` about 99, with no `si` or `so`) means the system is healthy.
- High `us` with low `wa` is CPU-bound compute.
- High `wa` and `b` mean I/O-bound work, so look at `iostat`.
- Growing `so` with falling `free` or `cache` means memory is exhausted and the kernel is paging out.
- High `r` with high `us` plus `sy` means CPU contention.
- High `sy` and `cs` mean many system calls or lock contention.
- High `st` points to noisy neighbours on a shared VM.

### How it fails

In simple words, these are the process failures seen most often, with the cause and the fix for each.

1. **`kill -9` does nothing.** The process is in `D` state, which means it is waiting on the kernel. Typical causes are a hung NFS or Lustre mount, a dying disk, or a GPU in error. Fix the resource. As a last resort, reboot. To find such processes, run `ps axo stat,pid,wchan,comm | grep '^D'`.
2. **A process "cannot be killed" but shows `Z`.** It is already dead, and its parent has not called `wait()`. Restart or signal the parent. In containers, make PID 1 a reaping init.
3. **Orphans after the login node closes your session.** The job received `SIGHUP`. Use `tmux`, `nohup`, `setsid`, or submit the job to the scheduler.
4. **`Too many open files`.** The `nofile` limit is too low, and the default soft limit is 1024. Raise `LimitNOFILE` for a service, `limits.conf` for a login, or `--ulimit nofile` for a container. Check the current state with `ls /proc/PID/fd | wc -l` and `/proc/PID/limits`.
5. **`Cannot allocate memory` when pinning for RDMA or GPU.** The `memlock` limit is too low. Set it to unlimited with `limits.conf`, with `LimitMEMLOCK=infinity`, or with `--ulimit memlock=-1:-1` in a container.
6. **Pod takes 30 s to die and loses data.** `SIGTERM` never reaches the training process, because the shell wrapper is PID 1. Use `exec`, handle `SIGTERM`, or raise `terminationGracePeriodSeconds`.
7. **High load, idle CPUs.** If you see this, look at I/O first. Tasks in `D` count in the load average. Check `vmstat` `b` and `wa`, `iostat -x` `await`, and any stuck mounts.
8. **Container exit code 137.** That means `SIGKILL`. Either the cgroup's memory limit triggered an OOM kill (check `dmesg` and `memory.events`), or a grace-period timeout fired.
9. **Disk full but `du` shows free space.** Deleted files are still held open. Run `lsof +L1`, then restart the holder.
10. **A script's trap never fires.** A foreground command defers the trap. Background the command and `wait` for it. Or the child ignores the signal because it never received it. Use `exec`, or signal the process group with `kill -- -PGID`.
11. **Throttled containers with low CPU limits.** `nr_throttled` rises in `cpu.stat`. Raise or remove the CPU limits, or tune the period. Latency-sensitive services suffer most.
12. **`strace` attach denied.** `ptrace_scope` or a different owner blocks the attach. Run as root, or relax `kernel.yama.ptrace_scope` on a debugging host. That is a security trade-off.
13. **`nice` ineffective.** Tasks in the same cgroup share CPU, or autogroup applies. Nice only ranks tasks within a group. For priority between groups, use `cpu.weight` in cgroup v2, or systemd `CPUWeight=`.

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Use the method: say the symptom, look wide, pick the resource, get evidence, fix the smallest thing, then check it is gone.

![Troubleshooting a stuck or slow process](/img/linux-v2/05-process-troubleshooting.jpg)

*Figure TR.1. Decision flow: symptom, first command, cause, fix.*


In simple words, each practice case gives you a symptom, a short list of checks in order, and a fix. Work through the checks before you touch anything.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: a process will not die

Situation: a copy job has hung on a shared mount, and `kill` has no effect. A second job died and left a `Z` entry in the list.

What you check first:

1. `ps axo stat,pid,wchan,comm | grep '^D'` to list processes in uninterruptible sleep.
2. `cat /proc/<pid>/wchan` and, as root, `cat /proc/<pid>/stack` to see what the process waits for.
3. `vmstat 2` and read the second line, looking at `b` and `wa`.
4. `ps axo stat,ppid,pid,comm | awk '$1 ~ /^Z/'` to find zombies and their parents.

What the output tells you: a `D` process is inside a kernel wait, often a hung NFS or Lustre mount or a failing device. Signals, including `SIGKILL`, wait until the wait ends. A `Z` process is already dead, and only its parent can clear it.

The fix: for `D`, restore the mount or device, and reboot only as a last resort. For `Z`, restart or signal the parent so that PID 1 adopts and reaps the zombie. Do not spend time on `kill -9` for either state.

#### Case 2: a node does not boot to the right target

Situation: after a disk change, the node stops at a long wait and lands in emergency mode, and you need it back in multi-user mode.

What you check first:

1. `cat /proc/cmdline` to see whether the kernel line asks for `systemd.unit=rescue.target` or `emergency.target`.
2. `systemctl get-default` on a booted system, to see the default target, which is typically `multi-user.target`.
3. `journalctl -xb` to find the failed mount or the fsck error.
4. `findmnt --verify` and a read of `/etc/fstab` to find the bad entry.

What the output tells you: a `fstab` entry that points to a missing device causes a long wait and emergency mode. A kernel line with a rescue or emergency target explains why you are not in multi-user mode.

The fix: press `e` at the GRUB menu to test a change for one boot, then fix the `fstab` line with `nofail,x-systemd.device-timeout=5s` and the right UUID. Run `mount -o remount,rw /` if the root is read-only, and test the file with `mount -a`. Make a kernel parameter permanent only after the node comes up correctly, using `/etc/default/grub` and `update-grub`, and check the result with `cat /proc/cmdline`.

#### Case 3: a process eats the CPU

Situation: a server is sluggish, and one process seems to take most of the CPU. Load is high, but you are not sure whether the cause is CPU or I/O.

What you check first:

1. `uptime` and `nproc`, to compare the load with the number of CPU threads.
2. `top`, then `P` to sort by CPU, and `1` to show each core.
3. `ps -eo pid,ppid,user,stat,etime,pcpu,pmem,rss,wchan:32,comm --sort=-pcpu | head` for the exact list.
4. `vmstat 2`, reading the second line for `us`, `wa` and `so`.

What the output tells you: high `us` with low `wa` means the process is CPU-bound. High `wa` or `b` means the work is waiting on I/O, so look at `iostat -xz 2` instead. A process that shows 800% is multi-threaded, because `top` measures CPU use against a single core. Growing `so` means memory pressure, not CPU.

The fix: lower the priority of batch work with `renice -n 10 -p <pid>`, or start it with `nice`. If the process must stop, send `kill <pid>` first and give it time to shut down. Use `kill -9` only when it does not respond. Remember that nice ranks tasks only within their cgroup, so check `cpu.weight` or `CPUWeight=` when two groups compete.

#### Case 4: a process hits a file limit

Situation: a data loader logs "Too many open files", while the disk and RAM are fine.

What you check first:

1. `ls /proc/<pid>/fd | wc -l` to count the open file descriptors of the process.
2. `cat /proc/<pid>/limits` to read the soft and hard limit for open files, the `nofile` line.
3. `ulimit -n` in the shell that starts the job, to see what children inherit.
4. `sudo lsof -p <pid>` to see which files or sockets make up the count.

What the output tells you: if the count is close to the soft `nofile` value, the limit is the cause. The default soft limit is 1024, so a busy data loader can reach it quickly. If the count keeps climbing, a leaked file descriptor is the more likely problem.

The fix: for a running process, run `sudo prlimit --pid <pid> --nofile=65536:65536` as a temporary step. For a systemd service, set `LimitNOFILE=65536` in the unit. For a login session, add the line to `/etc/security/limits.conf`. For a container, pass `--ulimit nofile`. Then fix the leak, if the count kept growing.


### Checkpoint questions

<details>
<summary>4. What do the `ps` state letters `R`, `S`, `D`, `T`, `Z`, and `I` mean?</summary>

`R` running or in the run queue, `S` interruptible sleep, `D` uninterruptible sleep inside the kernel (hardware or storage I/O), `T` stopped by `SIGSTOP`, `SIGTSTP` or `ptrace`, `Z` zombie (`<defunct>`, waiting for its parent to call `wait()`), `I` idle kernel worker thread.
</details>

<details>
<summary>5. Why does `kill -9` (`SIGKILL`) fail to remove a process in state `D` or state `Z`, and how do you resolve each?</summary>

A process in `D` sits inside a kernel wait that has not returned, such as a hung NFS or Lustre mount or a dead disk or GPU. It does not act on pending signals until the call returns. Fix the storage or device, or reboot. A process in `Z` is already dead and holds only a PID-table slot. Make its parent call `wait()`, or kill or restart the parent so that `PID 1` adopts and reaps it.
</details>

<details>
<summary>6. What does Linux's load average (`uptime`) actually count, and how can load be `60` on a 16-core server while CPUs are `90%` idle?</summary>

It counts runnable tasks (`R`) and also tasks in uninterruptible sleep (`D`). If 60 processes are blocked in `D` on a stalled NFS or Lustre mount, load climbs to `60` while the CPUs stay idle. `vmstat` shows high `b` and `wa`.
</details>

<details>
<summary>8. What information lives in `/proc/<pid>/status`, `/proc/<pid>/fd/`, `/proc/<pid>/limits`, and `/proc/<pid>/wchan`?</summary>

`status` shows state, UIDs, thread count, `VmRSS`, `VmSwap` and context switches. `fd/` holds a symlink for every open file descriptor. `limits` shows soft and hard `rlimits`. `wchan` (with `stack`) shows the kernel function where a sleeping task is blocked, so read those to see where a process is stuck.
</details>

<details>
<summary>10. How do you use `strace` to diagnose a failing binary versus a hung multi-process daemon?</summary>

For a failing command, run `strace -o /tmp/trace cmd`, then `grep -E 'ENOENT|EACCES' /tmp/trace` to find the open that returned `-1`. For a daemon that forks children, run `strace -f -o /tmp/trace -ff daemon`. Or attach to a hung process with `strace -p PID`. Either way you see which system call each child is blocked in, such as `futex`, `read` or `connect`.
</details>

<details>
<summary>12. What happens to background jobs when your SSH session disconnects, and what are the five ways to keep work running?</summary>

When the SSH session closes, the login shell receives `SIGHUP` and forwards it to its child process groups. You can prevent the termination in five ways. Run inside `tmux` or `screen`. Submit a batch job through `sbatch` or Kubernetes. Start the command with `nohup cmd > out.log 2>&1 &` or `setsid`. Detach a running job with `disown -h %1`. Or run the work as a `systemd` service.
</details>
