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

There are seven stages in the simple form, and each stage is one hand-off. Stage 1 is the firmware, which loads and runs a boot loader. Stage 2 is the boot loader, which finds the kernel image on disk, loads it into memory with its parameters, and starts it. Stage 3 is the kernel, which initialises devices and drivers. Stage 4 is the root filesystem, which the kernel mounts, using the initramfs when it is needed. Stage 5 is the point where the kernel starts `init` as PID 1. Stage 6 is `init` starting the rest of the system. Stage 7 is the moment a login service becomes available.

Knowing which stage failed is the most useful boot-debugging skill you can build, and the way to get there is to start from the symptom. A node stuck before the GRUB menu points at firmware or the boot loader. A GRUB menu that appears but never loads the kernel points at the boot loader or the kernel image. A kernel that boots but cannot find root points at the initramfs or the kernel parameters. A system that reaches systemd and then hangs on a mount points at `fstab`, storage or the network. A boot where the GPU is missing points at the driver, Secure Boot or firmware.

### 2. Firmware: BIOS, UEFI and the hardware settings that matter

![Firmware BIOS versus UEFI: POST, MBR and GPT, EFI System Partition, NVRAM entries, efibootmgr, Secure Boot and field diagnostics](/img/linux-prelims/03-firmware-bios-uefi.jpg)

*Figure: BIOS versus UEFI, the boot flow, NVRAM entries, Secure Boot, commands and troubleshooting.*

With a BIOS and an **MBR**-partitioned disk (*How Linux Works* Section 5.8.1), the firmware reads the **Master Boot Record**. That is the first 512-byte sector of the disk. It holds **446 bytes of boot code**, which is `441` bytes of executable code before the 4-byte disk signature. After that come a **64-byte partition table** of four 16-byte entries, and the 2-byte magic signature `0x55AA`.

#### UEFI boot

**UEFI** stands for *Unified Extensible Firmware Interface*, and it works in a very different way. For the most part it is easier to understand (*How Linux Works* Section 5.8.2).

The old way put executable boot code in raw sectors, outside any filesystem. UEFI replaces that with ordinary files. Every boot loader gets its own folder under `EFI`, such as `EFI/ubuntu`, `EFI/grub` or `EFI/microsoft`, and its file ends in `.efi`. You may find `grubx64.efi`, the UEFI version of GRUB, and `shimx64.efi` in those folders. An old BIOS-style loader cannot simply be copied into this partition, because it was written for the BIOS interface. You must install the UEFI build of GRUB, not the BIOS build.

- UEFI never looks at raw sectors. It reads the GPT partition table, and then it reads a VFAT (FAT32) filesystem called the **EFI System Partition (ESP)**. The ESP has partition type `EF00` and GUID `C12A7328-F81F-11D2-BA4B-00A0C93EC93B`, and it is normally mounted at **`/boot/efi`**. Boot loaders are ordinary `.efi` files inside `EFI/<vendor>/` on the ESP, such as `EFI/ubuntu/shimx64.efi`, `grubx64.efi` and `EFI/redhat/`. The file `EFI/BOOT/BOOTX64.EFI` is the standard fallback path for removable media.
- Boot entries live in **NVRAM** variables, and you manage them with **`efibootmgr`**. Each entry has a number such as `Boot0003`, a label, and the path of an `.efi` file. `BootOrder` lists the sequence. A loader must be **registered** with the firmware, and the installer (`grub-install`) does that for you. This is why a disk copied to another machine can stay unbootable until its entries are recreated, and the fallback path `EFI/BOOT/BOOTX64.EFI` can help in that case.
- The firmware also has a built-in shell and a boot menu. You usually reach the menu with F11 or F12, or with Esc, F2 or Del, at power-up. BMC consoles give you remote access to it.
- The firmware can network-boot with **PXE/HTTP boot** through its UEFI network drivers.
- **Secure Boot**, which the next section covers.

The ESP is not the same as a BIOS boot partition, and it has a different UUID. You should not find a system that has both. Once you know that the ESP is the place where UEFI looks, the rest of the boot chain is easier to follow.

```bash
[ -d /sys/firmware/efi ] && echo "UEFI boot" || echo "legacy BIOS boot"
efibootmgr -v                       # boot entries, order, paths; add -t/-n/-o to change timeout/next-boot/order
sudo efibootmgr -n 0003             # boot entry 3 only on the next reboot (handy for one-time PXE or rescue)
lsblk -f | grep -i vfat; findmnt /boot/efi; ls /boot/efi/EFI
sudo mokutil --sb-state             # is Secure Boot enabled?
bootctl status 2>/dev/null          # systemd-boot view (if used)
```

### 3. The boot loader

![GRUB 2 boot flow, grub.cfg versus /etc/default/grub, kernel command line, rescue and reinstall](/img/linux-prelims/04-grub-boot-loader.jpg)

*Figure: GRUB 2 stages and core.img, configuration files, kernel command line, rescue commands and reinstall for BIOS and UEFI.*

- **Enter** boots the highlighted entry.
- **`e`** lets you edit that entry's commands for this boot only. This is the most convenient way to repair a bad boot temporarily. Ctrl-X or F10 boots the edited entry, and Esc returns you to the menu.
- **`c`** opens the GRUB **command line**.
- The advanced options submenu lists older kernels and recovery mode.

```text
menuentry 'Ubuntu' --class ubuntu --class gnu-linux --class gnu --class os $menuentry_id_option 'gnulinux-simple-8b92610e-...' {
    recordfail
    load_video
    insmod gzio
    insmod part_gpt
    insmod ext2
    set root='hd0,gpt2'
    search --no-floppy --fs-uuid --set=root 8b92610e-1db7-4ba3-ac2f-30ee24b39ed0
    linux   /boot/vmlinuz-5.15.0-91-generic root=UUID=8b92610e-... ro quiet splash $vt_handoff
    initrd  /boot/initrd.img-5.15.0-91-generic
}
```

**GRUB has its own world.** Everything in that entry is GRUB's internal language, and it is not the Linux you know. `insmod` loads *GRUB* modules, which are unrelated to Linux kernel modules. `ls` lists *GRUB's* devices and files. Seeing the configuration for the first time can feel like a double take, and that reaction is normal. GRUB borrows words from many sources, so its commands look familiar while meaning something else. It has its own "kernel", and it has its own `insmod` command. Many of its commands look like Unix shell commands. A GRUB module for LVM is needed to boot a system whose kernel sits on a logical volume, so you may see that module on your system too.

The most confusing part is that **"root" has two meanings**, and both of them appear in the same entry. In `set root=` and `search ... --set=root`, it is the **GRUB root**, the filesystem where GRUB looks for the kernel and initrd files. In `linux ... root=UUID=...`, it is a **kernel parameter** that names the Linux root filesystem.

The **GRUB command line** is invaluable, and it is what saves you when the menu itself has failed. You open it with `c` at the menu. It helps you explore devices, partitions and files (*How Linux Works* Section 5.4.2). It also lets you boot by hand when `grub.cfg` is damaged. Here is a short session:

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

GRUB reads `grub.cfg`, which lives in `/boot/grub/` or `/boot/grub2/`. On EFI systems there is also a small stub on the ESP. **The file is generated, so your edits will be overwritten.** That surprises almost everyone once: you edit the file, boot works, and the next kernel update quietly throws your work away. Make your changes in the right place, and then regenerate the file. The workflow has four steps.

1. Put settings in **`/etc/default/grub`**. The variables include `GRUB_DEFAULT`, `GRUB_TIMEOUT`, `GRUB_TIMEOUT_STYLE`, `GRUB_CMDLINE_LINUX`, `GRUB_CMDLINE_LINUX_DEFAULT`, `GRUB_TERMINAL`, `GRUB_SERIAL_COMMAND`, `GRUB_DISABLE_OS_PROBER`, `GRUB_GFXMODE` and `GRUB_DISABLE_RECOVERY`. `GRUB_CMDLINE_LINUX` sets kernel parameters for **every** entry, including recovery. `GRUB_CMDLINE_LINUX_DEFAULT` applies to normal entries only.
2. Put custom menu entries in `/etc/grub.d/40_custom`. That file is a script, and it is easy to lose during upgrades. A more robust choice is a file named `custom.cfg`, which `41_custom` or `grub.cfg` reads at boot. That file does not need regenerating.
3. Regenerate the file. On Debian and Ubuntu, run `sudo update-grub`, which is a wrapper for `grub-mkconfig -o /boot/grub/grub.cfg`. On the RHEL family with BIOS, run `sudo grub2-mkconfig -o /boot/grub2/grub.cfg`. The UEFI path is `/boot/grub2/grub.cfg` on current releases, and `/boot/efi/EFI/redhat/grub.cfg` on older ones. Verify that per release. On the RHEL family you can also set kernel arguments for each kernel with `grubby`, for example `sudo grubby --update-kernel=ALL --args="intel_iommu=on iommu=pt"`.
4. Verify the result. Run `grep -n 'iommu' /boot/grub/grub.cfg`, reboot, and then run `cat /proc/cmdline`.

`grub-mkconfig` is a shell script, and that one fact explains most of its behaviour. It runs every executable in **`/etc/grub.d/`** in numeric order: `00_header`, `10_linux`, `20_linux_xen`, `30_os-prober`, `40_custom` and `41_custom`. It then concatenates their output into one file.

### 4. The kernel starts

![Kernel start-up: boot flow, command line options, built-in versus modules, dmesg and kernel panic](/img/linux-prelims/06-kernel-startup.jpg)

*Figure: kernel start-up steps, command line options, built-in versus modules, dmesg and kernel panic causes.*

The boot loader finishes its work by putting two files into memory: the kernel and the initramfs. The **kernel image** comes from `/boot/vmlinuz-<version>`, and it is a compressed image called `bzImage`. Its first part is a small program that sets up a minimal hardware state and decompresses the rest into memory. The boot loader also loads the **initramfs** from `/boot/initrd.img-<version>` or `initramfs-<version>.img`. It passes the **command line** along with both.

Several kernel versions normally coexist, so you can boot an older one when a new one fails. A full `/boot` is a classic cause of failed kernel installs. When you run short of space, prune the old kernels with `sudo apt autoremove --purge` or `dnf remove --oldinstallonly`.

```bash
journalctl -k | head -50                  # or dmesg
dmesg --level=err,warn                    # problems only
dmesg | grep -iE 'Command line|iommu|nvidia|firmware|secure|ACPI|NUMA|hugepage|nvme|mlx'
journalctl -k | grep -E 'Run /init|Freeing unused|mounted filesystem|systemd\[1\]'    # key milestones
```

Next come the CPU and memory detection lines (`NUMA`, `e820`), the PCI enumeration, and `sd 0:0:0:0: [sda] Attached SCSI disk`. Then `Freeing unused kernel memory: 2408K` and `Write protecting the kernel read-only data: 20480k` appear. Two more `Freeing unused kernel memory` lines follow, with `2008K` and `1892K`. Those lines show the kernel cleaning up initialisation memory and write-protecting its own read-only data pages.

The kernel receives a text **command line** made of words and `key=value` pairs. You can read it at any time in `/proc/cmdline`. A few parameters are essential, and many more tune behaviour. The kernel's reference is `Documentation/admin-guide/kernel-parameters.txt`, and `man bootparam` covers them too. The kernel passes any parameter it does not recognise on to `init`. Examples are `single`, `-s` and `systemd.unit=rescue.target`. Options for a module use the form `modulename.param=value`.

| Parameter | Meaning |
|---|---|
| `root=` | The root filesystem: `/dev/sda2`, `/dev/mapper/vg-root`, **`UUID=...`** (preferred), `LABEL=`, `/dev/nfs`. Without it the kernel cannot do the user-space start. Names that do not depend on device order are safer |
| `ro` / `rw` | Mount the root read-only at first (normal: the `fsck` can run safely, then it is remounted read-write) / read-write |
| `rootfstype=`, `rootflags=`, `rootwait` | Filesystem type, options, wait for the root device to appear (slow USB/network storage) |
| `init=/path` | Run this instead of `/sbin/init`; `init=/bin/bash` is the classic emergency shell |
| `quiet`, `splash`, `loglevel=N`, `earlyprintk`, `debug` | Verbosity of boot output |
| `console=tty0 console=ttyS0,115200n8` | Where the kernel console writes. **Several `console=` options are allowed and the last one is the primary** (`/dev/console`). Essential for servers managed over a serial port, BMC Serial-over-LAN or cloud serial console |
| `single`, `1`, `systemd.unit=rescue.target` / `emergency.target`, `systemd.unit=multi-user.target` | Boot to single-user/rescue/emergency mode or a different target |
| `nomodeset` | Do not set graphics mode in the kernel (fix black screens with certain GPUs; useful when an NVIDIA driver misbehaves at boot) |
| `modprobe.blacklist=nouveau`, `rd.driver.blacklist=nouveau` | Keep a module from loading (the open `nouveau` driver must not take the GPU before the NVIDIA driver) |
| `intel_iommu=on iommu=pt`, `amd_iommu=on iommu=pt` | Enable the IOMMU (passthrough mode for host devices: needed for VFIO/SR-IOV and lower overhead) |
| `default_hugepagesz=1G hugepagesz=1G hugepages=N`, `transparent_hugepage=madvise\|never\|always` | Reserve hugepages at boot (reliable only at boot), control THP |
| `isolcpus=`, `nohz_full=`, `rcu_nocbs=`, `irqaffinity=` | Isolate cores from the scheduler and tick for latency-critical work (chapters 1.18, 1.28) |
| `numa_balancing=disable`, `mitigations=off`, `processor.max_cstate=`, `intel_idle.max_cstate=`, `pcie_aspm=off` | Performance/latency tuning with trade-offs (note security mitigations) |
| `net.ifnames=0 biosdevname=0` | Use the old `eth0` names instead of predictable names |
| `ip=dhcp`, `nfsroot=server:/path,opts`, `BOOTIF=` | Network boot configuration (section 10) |
| `rd.break`, `rd.shell`, `rd.lvm.vg=`, `rd.luks.uuid=`, `rd.md.uuid=` (dracut) / `break=premount` (initramfs-tools) | Initramfs behaviour and debugging (section 5) |
| `crashkernel=` | Reserve memory for `kdump` (crash dumps) |
| `audit=0`, `selinux=0`, `enforcing=0`, `apparmor=0` | Security module toggles (troubleshooting only) |
| `nvidia-drm.modeset=1`, `nvidia.NVreg_*=` | NVIDIA driver module options (module parameters can also live in `/etc/modprobe.d`) |

To **change parameters for one boot**, press `e` at the GRUB menu, append your words to the `linux` line, and press Ctrl-X. That change disappears at the next reboot, which is exactly what you want while you are still diagnosing.

To **make a change permanent**, edit `GRUB_CMDLINE_LINUX` in `/etc/default/grub`, run `update-grub` or `grub2-mkconfig`, reboot, and verify with `cat /proc/cmdline`. On the RHEL family, use `grubby --update-kernel=ALL --args="..."`, and `--remove-args` to take them out. Some cloud images manage boot configuration with `/etc/default/grub.d/*.cfg` files that override yours, so check which file wins. Under UEFI with a Unified Kernel Image, the parameters are embedded in the image, and you rebuild it with `ukify` or `dracut`.

### 5. The initial RAM filesystem (initramfs)

![initramfs purpose, contents, flow from GRUB to switch_root, tools and cannot find root troubleshooting](/img/linux-prelims/07-initramfs.jpg)

*Figure: initramfs purpose, contents, boot flow to switch_root, tools and fixing cannot find root.*

The kernel now faces a chicken-and-egg problem, and this whole section exists because of it. To mount the real root filesystem, the kernel needs a driver for your disk controller. The driver is usually a module, and modules are files that live on the filesystem the kernel has not mounted yet.

The kernel then runs `/init` from it. The programs and modules inside do exactly what is needed to find, assemble, unlock and mount the real root. Then **`switch_root`** replaces the temporary root with the real one, and execs the real `init`. The older "initrd" was a block-device image. The name `initrd` survives in file names and commands, but today it is an initramfs.

The two families of distributions use different tools. Debian and Ubuntu use `initramfs-tools`, while RHEL, Fedora and SUSE use `dracut`. The table compares the commands for each.

**A quick check:** `lsinitramfs /boot/initrd.img-$(uname -r) | grep -E 'nvme|raid|dm_|mlx|nfs'` shows whether the image holds the modules you expect, and you do not need to reboot to run it.

**Dropped to an initramfs shell.** You know you are there when the prompt reads `(initramfs)` or `dracut:/#`. This is the smallest environment the machine can give you, and it is not a broken system but a system waiting for one missing piece. The message on screen says which device was not found, so read it before you type anything. The usual causes are a missing root device, such as a wrong `root=` UUID or a changed disk. A missing storage, RAID or LVM module causes it too. So does a LUKS passphrase that was never given, or a slow USB or network disk that needs `rootwait`.

From the shell, run `cat /proc/cmdline`, `ls /dev/disk/by-uuid`, `blkid`, `lsmod`, `dmesg | tail`, `modprobe nvme`, `mdadm --assemble --scan`, `lvm vgchange -ay` and `mount /dev/... /root`. Then type `exit` to continue the boot. Fix the cause, such as the parameter or the missing module, and rebuild the image.

### 6. `init`: the first user-space process

![init, the first user-space process: PID 1, orphan reaping, systemd and containers](/img/linux-prelims/06a-init-pid1.jpg)

**`init` always has PID 1, and it is the only process the kernel watches. If it dies, the kernel panics.** That sentence explains a whole family of boot failures, so it is worth reading twice. The duties of `init` are to set up the system, mount filesystems, start services, and **adopt and reap orphaned processes**, which chapter 1.8 covers.

#### systemd, in one screen

systemd treats everything as a **unit**. Units include services, sockets, mounts, devices, timers, paths, slices, scopes and **targets**. A **target** groups units and replaces a runlevel, but several targets can be active at once, which is one real difference from SysV. Run `systemctl get-default` to see the default. On servers it is typically `multi-user.target`, which is like runlevel 3, or `graphical.target`, which is like runlevel 5.

Dependencies such as `Requires=`, `Wants=`, `After=`, `Before=` and `Conflicts=` let systemd start units **in parallel**. Each service runs in its own **cgroup**, so every one of its processes is tracked and can be killed reliably.

### 7. Diagnosing and repairing boot problems

![Boot troubleshooting and recovery: symptom to stage to fix, rescue modes, chroot repair and fstab mistakes](/img/linux-prelims/08-boot-troubleshooting.jpg)

*Figure: symptom to boot stage to fix, rescue and emergency modes, live ISO chroot repair and fstab pitfalls.*

Step 1 is to identify the stage that fails, as section 1 explains. Step 2 is to get a console, such as a serial console, a BMC or KVM, a hypervisor console, or cloud serial output. You can read cloud serial output with `gcloud compute instances get-serial-port-output`. Step 3 is to read the messages. Remove `quiet splash` and add `console=`, so that you can see the output. Step 4 is to boot an older kernel or a rescue medium. Step 5 is to change one thing at a time.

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

**Rescue and emergency modes** belong to systemd. Add `systemd.unit=rescue.target` to the kernel line for single-user mode, where filesystems are mounted and basic services run. Add `systemd.unit=emergency.target` for the most minimal mode, which gives you only the root filesystem, read-only. Set a root password if the system requires one, using `sulogin`.

**Reset a lost root password** only when you have physical or console access. That requirement is exactly why consoles must be controlled. On RHEL, add `rd.break`, which drops you to an initramfs shell before the switch to the real root. Then run `mount -o remount,rw /sysroot; chroot /sysroot; passwd root; touch /.autorelabel`, and finish with `exit; exit`. The `touch` line triggers the SELinux relabel.

On Debian and Ubuntu, add `init=/bin/bash` or `systemd.unit=rescue.target`. Then run `mount -o remount,rw /` and `passwd`. Protect the boot loader with a GRUB password, and protect the firmware with a setup password, on systems where console access is not otherwise secure. Encrypting the disk with LUKS makes the rescue-password route useless to an attacker.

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

**Crash dumps (`kdump`).** Reserve memory with `crashkernel=`, for example `crashkernel=512M`, and enable `kdump` or `kexec-tools`. After a panic, a second small kernel boots from the reserved memory. It saves a vmcore under `/var/crash`, and then the machine reboots. Combine this with serial console logging and BMC logs to diagnose spontaneous reboots on GPU servers.

**Boot time** can be analysed with `systemd-analyze`, which separates kernel time from user-space time. You can use it to see where your boot time goes. Run `systemd-analyze blame`, `systemd-analyze critical-chain`, and `systemd-analyze plot > boot.svg`. Large GPU servers spend minutes in firmware, doing memory training and option ROM scanning, before Linux starts at all. So measure boot end to end, from BMC power-on to SSH, so that the firmware time is counted too.

### How it fails

1. **The machine boots into the old kernel after an update.** The default entry may be `GRUB_DEFAULT=saved`, or the update did not regenerate the config. Run `update-grub`, check `grub-editenv list`, and compare `/proc/cmdline` with `uname -r`.
2. **The new kernel has no GPU.** The DKMS build may have failed because headers were missing or the driver was too old. Secure Boot may reject the module. Or the initramfs lacks `blacklist` handling, so `nouveau` grabbed the device. Check with `dkms status`, `dmesg | grep -i nvidia` and `mokutil --sb-state`.
3. **`/boot` is full, the kernel install is half-done, or the initramfs is missing.** Remove old kernels, reinstall, and run `update-initramfs -u -k all`.
4. **A `fstab` typo, or a removed disk, makes the boot hang for 90 seconds and land in emergency mode.** Use UUIDs and `nofail`, and test with `mount -a`.
5. **The root UUID changed** after you re-created the filesystem or cloned it. The GRUB entry and `fstab` need updates, and the initramfs holds `root=` information too.
6. **The RAID or LVM root is not assembled**, because the initramfs has no `mdadm.conf` or LVM support. Rebuild the initramfs, and add `rd.lvm.vg=` and `rd.md.uuid=`.
7. **The ESP is missing or unmounted** after a reinstall. Kernel updates then cannot update GRUB there. Mount `/boot/efi`, and reinstall.
8. **The UEFI entry is lost** after you replace a disk, or after a motherboard or BMC reset. Recreate it with `efibootmgr --create`, or rely on the fallback `EFI/BOOT/BOOTX64.EFI`.
9. **The firmware mode is wrong**, legacy or UEFI, after you change a setting. The installed system then does not match. Switch the setting back, or reinstall the boot loader for the other mode.
10. **The serial console does not work**, because the baud rates differ or `console=` puts it second. Make firmware, GRUB and the kernel agree.
11. **A PXE node gets an IP but no file**, and shows "No boot filename received". Either `filename` or `next-server` is missing for that client class, or the class match is wrong for UEFI versus BIOS.
12. **TFTP times out or aborts** with big images or many nodes. Switch to HTTP or iPXE, reduce the number of simultaneous boots, or increase the block size.
13. **An NFS-root node hangs at "Waiting for root device"**, or it mounts read-only and its services fail. The usual causes are an initramfs missing the NIC or NFS driver, wrong export options, or no tmpfs for writable directories.
14. **Cloned nodes show duplicate hostnames, IPs or SSH host keys.** Regenerate the identity at first boot.
15. **You lose the root password or get locked out.** Use the console recovery procedure. Protect the console physically, and protect the BMC credentials.
16. **A reboot "works" but takes 20 minutes** on a large server. The time goes to memory training or the option-ROM scan in firmware. Measure it with BMC logs, then update the firmware and disable unneeded option ROMs.

### Checkpoint questions (20)

<details>
<summary>1. List the seven stages of the Linux boot process from power-on to login prompt.</summary>

Step 1 is the firmware (`BIOS` or `UEFI`), which runs `POST`, initializes the hardware, and selects a boot device. In step 2, the boot loader (`GRUB 2`, `systemd-boot`, or `iPXE`) loads `vmlinuz` and `initramfs` into RAM with the kernel parameters. In step 3, the kernel decompresses itself and initializes the CPUs, the memory, and the built-in buses and drivers. In step 4, the kernel unpacks `initramfs` and runs `/init`, which loads the storage and network modules and mounts the real root filesystem read-only. In step 5, `switch_root` pivots to the real root and starts `/sbin/init` (`systemd`) as `PID 1`. In step 6, `systemd` mounts the filesystems in `/etc/fstab` and starts services in parallel toward the default target. In step 7, `getty` and `sshd` accept logins.
</details>

<details>
<summary>3. How does UEFI boot differ from legacy BIOS boot, where is the ESP mounted, and how do you inspect or change UEFI boot order from Linux?</summary>

UEFI firmware reads GPT partition tables and FAT32 filesystems natively, and it runs `.efi` binaries. Those binaries sit on the **EFI System Partition (ESP)**, which is mounted at `/boot/efi`. For example, they include `EFI/ubuntu/shimx64.efi`, `grubx64.efi`, or the fallback `EFI/BOOT/BOOTX64.EFI`. Boot entries live in the motherboard NVRAM. You inspect them with `efibootmgr -v`, reorder them with `sudo efibootmgr -o ...`, and set a one-time next boot with `sudo efibootmgr -n 0003`.
</details>

<details>
<summary>4. How do you check whether a running Linux node booted in UEFI mode or legacy BIOS mode, and whether Secure Boot is enabled?</summary>

Run `[ -d /sys/firmware/efi ]`. That directory exists only when the machine booted through UEFI. To check Secure Boot, run `sudo mokutil --sb-state`, or `efibootmgr -v`.
</details>

<details>
<summary>5. Explain the UEFI Secure Boot chain (`shim` -> `GRUB` -> kernel -> modules) and why an unsigned NVIDIA driver (`nvidia.ko`) fails under Secure Boot.</summary>

Under Secure Boot, the firmware verifies the Microsoft-signed `shimx64.efi`. Shim then verifies `grubx64.efi` and the kernel (`vmlinuz`), against the distribution's key or an enrolled Machine Owner Key (`MOK`). When Secure Boot lockdown is active, the kernel refuses to load unsigned out-of-tree DKMS modules, such as `nvidia.ko`, and reports `Required key not available`. You have three fixes. You can sign the modules with a MOK enrolled through `mokutil --import`. You can use vendor-signed precompiled driver packages. Or you can disable Secure Boot in firmware.
</details>

<details>
<summary>7. What are the two different meanings of `root` inside a GRUB 2 `menuentry`?</summary>

In `set root='hd0,gpt2'`, or in `search --fs-uuid --set=root ...`, `root` is GRUB's own working filesystem. GRUB looks there for `/boot/vmlinuz-*` and `/boot/initrd.img-*`. In `linux /boot/vmlinuz-... root=UUID=...`, `root=` is a Linux kernel command-line parameter. It tells the kernel and the initramfs which filesystem to mount as the Linux `/` directory.
</details>

<details>
<summary>8. Why must you never edit `/boot/grub/grub.cfg` directly, and what is the safe workflow on Ubuntu/Debian versus RHEL/Rocky?</summary>

Never edit `grub.cfg` directly, because a kernel package install or update overwrites it. Edit `/etc/default/grub`, for example `GRUB_CMDLINE_LINUX` or `GRUB_TIMEOUT`, and the files in `/etc/grub.d/`. Then regenerate `grub.cfg`. On Ubuntu and Debian, run `sudo update-grub`, which calls `grub-mkconfig -o /boot/grub/grub.cfg`. On RHEL or Rocky, run `sudo grub2-mkconfig -o /boot/grub2/grub.cfg`, or set kernel arguments with `sudo grubby --update-kernel=ALL --args="..."`.
</details>

<details>
<summary>9. How do you recover from a `grub rescue>` prompt, and how do you reinstall GRUB from a live rescue ISO?</summary>

At the `grub rescue>` prompt, run `ls` to find the partition that holds `/boot/grub`. Then run `set root=(hd0,gpt2)` and `set prefix=(hd0,gpt2)/boot/grub`. Run `insmod normal`, and then `normal`, to reach the menu. For a permanent repair from a live ISO, mount the root partition at `/mnt`, plus `/mnt/boot` and `/mnt/boot/efi`. Bind-mount `/dev`, `/proc`, `/sys` and `/run` into `/mnt`, and then run `chroot /mnt`. Finish by running `grub-install` and `update-grub`.
</details>

<details>
<summary>10. Why does the kernel command line include `ro`, and how does `console=tty0 console=ttyS0,115200n8` decide which console is `/dev/console`?</summary>

`ro` mounts the root filesystem read-only at first. That lets `fsck` check it safely before `systemd` remounts it read-write. When you give several `console=` options, the kernel prints boot messages to all of them. The last one listed, `ttyS0,115200n8` here, becomes `/dev/console`. That is the primary console, which receives the output of `/sbin/init` and the emergency shells.
</details>

<details>
<summary>11. What is the `initramfs`, how do you inspect and rebuild it on Ubuntu vs RHEL, and when is a rebuild mandatory?</summary>

The `initramfs` is a compressed `cpio` archive. The kernel unpacks it into a temporary RAM rootfs at boot. `/init` then loads the storage, RAID, LVM, LUKS and network drivers, mounts the real root filesystem, and calls `switch_root`. Inspect it with `lsinitramfs` on Ubuntu, or with `lsinitrd` on RHEL. Rebuild it with `sudo update-initramfs -u` or `sudo dracut -f`. A rebuild is mandatory after you change `mdadm.conf`, `crypttab`, the LVM root layout, driver blacklists such as `nouveau`, or any boot-critical storage or network module.
</details>

<details>
<summary>14. Why does a node hang for 90 seconds (`1min 30s`) at boot and drop into emergency mode after a disk change, and how do you fix and prevent it?</summary>

An entry in `/etc/fstab` points to a `UUID` or device that does not exist. `systemd` waits for the default 90-second device timeout, which shows up as `A start job is running for dev-disk-by-uuid-...`. Then it fails the local filesystem target and enters emergency mode. To fix it, remount `/` read-write with `mount -o remount,rw /`, and then fix or comment out the bad `/etc/fstab` line. To prevent it, add `nofail,x-systemd.device-timeout=5s` to optional data mounts.
</details>

<details>
<summary>15. How do you reset a lost root password from the GRUB menu on Ubuntu and RHEL, and how do you secure a server against unauthorized console resets?</summary>

On Ubuntu, append `init=/bin/bash` or `systemd.unit=rescue.target` at the GRUB menu. Then run `mount -o remount,rw /`, followed by `passwd root`. On RHEL, append `rd.break` to stop in the `initramfs` before `switch_root`. Run `mount -o remount,rw /sysroot && chroot /sysroot`, then `passwd root`. Create `touch /.autorelabel` so that SELinux relabels `/etc/shadow`, and then type `exit` twice. To guard against unauthorized resets, secure the BMC and physical console access. Set a GRUB password and a UEFI setup password, and use LUKS disk encryption.
</details>

<details>
<summary>20. Before rebooting a GPU node after a kernel upgrade, what five checks verify that the node and its GPUs will come back online cleanly?</summary>

Run five checks before you reboot a GPU node after a kernel upgrade. First, confirm that `/boot` has free space, and that `vmlinuz-<new>` and `initrd.img-<new>` both exist and are non-empty. Second, confirm that `dkms status`, or `/lib/modules/<new>/`, shows `nvidia.ko` and `mlx5_core.ko` built for `<new>`. Third, if Secure Boot is on (check with `mokutil --sb-state`), confirm that the new `.ko` modules are signed, using `modinfo -F signer`. Fourth, confirm that `/etc/default/grub` and the generated `grub.cfg` keep the required parameters, such as `iommu`, the `nouveau` blacklist and `console=ttyS0`, and keep the previous kernel as a fallback. Fifth, confirm that `sudo findmnt --verify` passes on `/etc/fstab`.
</details>

## 1.8 Processes, signals and job control

### 1. What the kernel does for processes

![Linux processes: lifecycle, states, signals, memory layout, limits and troubleshooting](/img/linux-prelims/02-linux-processes.jpg)

*Figure: process lifecycle, anatomy, states, signals, limits, commands and common production problems.*

#### The operating system in one picture

The kernel is the program that is always running. It manages the hardware and shares it among processes. Linux uses a **monolithic kernel**, which means scheduling, memory management, filesystems, network protocols and device drivers all run together in one privileged program. Other designs exist. Microkernels keep very little inside the kernel, and unikernels compile the application and the kernel together. Linux's kernel is still extensible, through loadable modules (chapter 1.22).

Around the kernel sit **system libraries**. The C library, `libc`, is one of them, and it wraps system calls in a friendlier interface. Applications sit above the libraries. Programs normally reach the kernel through libraries, but they can also invoke system calls directly, as some language runtimes, such as Go's, do.

#### Kernel mode and user mode

In **privileged mode** (kernel mode), every instruction and all the hardware are accessible. In **unprivileged mode** (user mode), a privileged instruction raises an exception. The kernel turns that exception into an error, typically "permission denied" or a crash. On x86 this is implemented with protection **rings**. Ring 0 is the kernel and ring 3 is user code.

Processes run in user mode, so you rarely see the kernel at work. You see only its results. When a process needs privileged work, mainly I/O, it asks the kernel with a **system call**. Switching between the two modes is a **mode switch**. Switching from one thread to another is a **context switch**, in which the CPU registers are swapped.

#### System calls

If you trace a program, you will see system calls one after another. A system call is a small, well-defined request to the kernel. There are hundreds of them. Each has a manual page in section 2, a simple interface, and an error code on failure. Errors come back through `errno`, as `ENOENT` ("no such file or directory"), `EACCES`, `EINTR` and so on. These are the ones worth remembering:

| System call | What it does |
|---|---|
| `read`, `write` | Move bytes to or from a file descriptor (file, pipe, socket, device) |
| `open`/`openat`, `close` | Open and close a file, returning a **file descriptor** (a small integer) |
| `fork`, `clone` | Create a new process (or, with flags, a thread or a process in new namespaces) |
| `execve` (the `exec` family) | Replace the running program with a different one |
| `wait`/`waitpid` | Collect a child's exit status |
| `exit_group` | Terminate the process |
| `kill` | Send a signal |
| `connect`, `accept` | Network connection setup |
| `stat` | Fetch file metadata |
| `ioctl` | A catch-all control call, used heavily by device drivers (the NVIDIA driver is driven mostly through `ioctl` on `/dev/nvidia*`) |
| `mmap`, `brk` | Map files or anonymous memory into the address space; grow the heap |
| `futex` | The kernel half of a user-space lock; blocked threads wait here |

`ioctl` deserves a note. Instead of adding one new system call for every operation on every device, a driver exposes one file descriptor and a set of numbered `ioctl` commands. That is why `strace` on a CUDA program shows mostly `ioctl` calls on `/dev/nvidiactl` and `/dev/nvidia0` (chapter 1.11).

#### Interrupts, the clock and idle

A **hardware interrupt** is a signal from a device, such as "disk request complete", "packet arrived" or "key pressed". It makes the CPU stop what it is doing, enter the kernel and run an **interrupt service routine**. Interrupts are asynchronous, so you cannot predict when one arrives. By the time a disk finishes, the process that asked for the data may no longer be running on that CPU.

Driver work is split so that interrupts stay disabled for as short a time as possible. The **top half** acknowledges the device quickly. The **bottom half**, made of softirqs, tasklets and work queues, does the real processing later, and it can be scheduled like threads.

Software also causes events of its own. A **trap** is a deliberate entry to the kernel, such as a system call. An **exception** is something like a divide by zero. A **fault** is a page fault, covered in section 8. A few interrupts cannot be masked. These are the non-maskable interrupts, such as a hardware watchdog that reboots a hung machine.

The time between an interrupt arriving and its handler running is the **interrupt latency**. It is a key concept for real-time systems, and for pinning GPU and NIC interrupts to the right cores (chapter 1.28).

#### Preemption

When you see high latency on a GPU node, interrupt latency is one place to look. **Preemption** is the ability to take the CPU away from something. User threads can always be preempted by the scheduler. Whether the kernel itself can be interrupted depends on a build option. With no preemption you get the best throughput and the worst latency. **Voluntary preemption**, the common server default, has the kernel check for preemption at certain points. Full preemption gives low latency for real-time use, through the `PREEMPT_RT` patch set. You can check the setting yourself with `uname -v` or in the kernel config.

### 2. What a process is

![What a process is: PID, address space, states, fork and exec, threads](/img/linux-prelims/02a-what-is-a-process.jpg)

*Figure: what a process is: identity, memory, file descriptors, states, fork and exec, threads.*

A **program** is a file on disk. A **process** is what the kernel makes when it runs that program. The kernel builds an environment around the program so it can execute. A process consists of:

- an **address space** (virtual memory: the program's code, libraries, heap, stacks, mapped files);
- one or more **threads**, each with a stack and a set of CPU registers (including the program counter);
- a table of **open file descriptors**;
- **credentials** (real, effective and saved user and group IDs, plus supplementary groups and capabilities, chapter 1.6);
- a **current working directory**, a **root directory**, a **umask**, an **environment** (the `KEY=value` strings) and **resource limits**;
- scheduling attributes (priority, nice value, CPU affinity);
- kernel bookkeeping: the **process ID (PID)**, **parent PID (PPID)**, state, accounting.

#### Threads

A **thread** is the unit the scheduler actually runs. Every process starts with one thread, the **main thread**, and it can create more. Threads inside a process share the address space and the file descriptors. Each thread still has its own stack and registers.

On Linux, threads and processes are both **tasks**. The kernel treats a thread as a process that shares resources with its siblings. It is created with clone() and sharing flags. If you start a multithreaded program, `ps -eLf` shows you its threads. Each thread has a **TID** (thread ID). The main thread's TID equals the process's PID.

A PyTorch training job shows all three at once. The launcher starts one **process per GPU**. Each process has a **main thread** that runs the Python interpreter, plus extra **threads** for CUDA callbacks, NCCL and autograd. Each `DataLoader` with `num_workers=N` forks **N more processes** for data loading. It uses processes rather than threads because Python's global interpreter lock limits CPU parallelism in threads.

#### Where processes come from: `fork` and `exec`

Every process on a Unix system begins the same way, and it is worth slowing down for, because the pattern explains a great deal of later behaviour. On Unix, a new process starts with **fork()**, which on Linux is a wrapper around `clone()`. `fork()` makes a near-exact **copy** of the caller. The copy has the same program, the same memory contents and the same open files, but a new PID.

The copy is cheap because Linux uses **copy-on-write**. Both processes first point at the same physical memory pages. A page is copied only when one of them writes to it. The original is the **parent**, and the copy is the **child**.

To run a different program, the child calls **exec** (the kernel call is `execve`). That replaces its memory with the new program and starts it. The PID stays the same. When a shell runs `ls`, it forks a child, the child execs `ls`, and the shell waits.

- **Children inherit almost everything.** A child gets the parent's environment variables, open file descriptors, working directory, `umask`, resource limits and signal dispositions. That is why `ulimit` in a shell affects every program started from it. It is also why a leaked file descriptor in a parent shows up in every child.
- **Every process has a parent**, shown as `PPID`. Run `pstree -p` or `ps fax` to draw the tree. Its root is **PID 1**, the first process the kernel starts. Today that is usually `systemd` (chapter 1.15). Inside a container, PID 1 is whatever the container's entrypoint is.
- **Every process ends with an exit status**, an integer where 0 means success and other values are errors. The shell's `$?` holds the status of the last command. A process killed by a signal has status `128 + signal number` as seen by a shell. So 137 means `SIGKILL` and 143 means `SIGTERM`. That is why "Exit code 137" in Kubernetes usually points to the kernel's out-of-memory killer or a forced kill.

#### Zombies and orphans

When a process exits, it releases its memory and files. The kernel keeps a small **process-table entry**, though, and that entry holds the exit status until the **parent** collects it with `wait()`. Until then the process is a **zombie** (state `Z`, shown as `<defunct>`).

A zombie consumes **no CPU and no memory**. It holds only a PID slot, and you can see it in `ps` if you look. You **cannot kill it**, because it is already dead. The fix is to make the parent call `wait()`. You can also restart or terminate the parent. The zombie is then adopted by PID 1, which reaps it. A few zombies are harmless. Thousands of them can exhaust the PID table.

Suppose, for example, a parent exits before its children do. Those children become **orphans**. The kernel re-parents them to PID 1, or to the nearest "subreaper", and that process must `wait()` for them.

This is why **PID 1 in a container matters**. If your container's PID 1 is a Python script that never reaps children, every orphaned subprocess becomes a permanent zombie. The standard fixes are to run a tiny init as PID 1, such as `tini`, `docker run --init`, or Kubernetes `shareProcessNamespace` with a proper init. The init forwards signals and reaps children (section 10).

#### Process states

Every task is in exactly one state at any moment, and the kernel writes that state down as a single letter. `ps` and `top` simply report the letter. In practice you only ever need a handful of them, but the ones you do need, you need badly.

| State | Letter | Meaning |
|---|---|---|
| Running / runnable | `R` | On a CPU now, or in the **run queue** waiting for one |
| Interruptible sleep | `S` | Waiting for an event (input, a timer, a child); can be woken by a signal. Most processes are here most of the time |
| Uninterruptible sleep | `D` | Waiting inside the kernel for hardware or a filesystem (typically disk or **network filesystem** I/O); signals, **including `SIGKILL`, are not acted on** until the wait finishes |
| Stopped | `T` | Suspended by `SIGSTOP`/`SIGTSTP` (or by a debugger); resumed by `SIGCONT` |
| Zombie | `Z` | Terminated, waiting for the parent to reap it |
| Idle kernel thread | `I` | Kernel worker with nothing to do (newer kernels) |

`ps` adds modifier characters: `s` session leader, `l` multithreaded, `+` in the foreground process group of its terminal, `<` high priority, `N` low priority.

**The `D` state causes the worst cluster days.** A process in `D` is waiting on a kernel operation that has not returned. The usual causes are a hung NFS, Lustre or GPFS mount, a failing disk, or a driver waiting for a GPU that has fallen off the bus.

You cannot kill it. `kill -9` is ignored until the I/O completes, and the process still counts in the load average. Fix the underlying cause first. Restore the server, fix the mount, reset the GPU or reboot. To see what the process is waiting for, read `cat /proc/<pid>/stack` (as root) or `/proc/<pid>/wchan`.

#### The run queue and the load average

Here is a scene that confuses almost everyone the first time. A node reports a load average of 90, dashboards turn red, and the CPUs sit idle. Nothing is computing, yet the machine looks busy. To understand how that is possible, you need to know what the number actually counts.

The scheduler keeps runnable tasks in **run queues** and gives each one a time slice. With more runnable tasks than cores, the extra tasks wait their turn. The **load average** is an exponentially smoothed count of tasks that are running or runnable. On Linux it also counts tasks in uninterruptible sleep (`D`). The kernel samples it over 1, 5 and 15 minutes, which are the three numbers in `uptime`.

- Compare it with the number of CPU threads (`nproc`). A load below that number means not all cores are busy. A load that stays above it means tasks are queuing.
- Because `D` tasks count, **a high load with idle CPUs means many tasks are stuck waiting for I/O**, not CPU contention. Look at `vmstat`'s `b` column and `wa`, and at `iostat`.
- A high load with a responsive system is often fine, because many short compute jobs share the cores. A high load with a sluggish system points to memory pressure and swapping (thrashing) or to I/O.
- Short-lived processes can start and exit between samples, so a busy build or web server may be under-reported.

### 3. Looking at processes from outside

![Observing processes with ps, top, pstree, /proc and lsof, process states, zombies and D-state hangs](/img/linux-prelims/09-process-monitoring.jpg)

*Figure: process tools, states, /proc layout, zombies and D-state hangs, with commands and troubleshooting.*

#### `ps`

When a job misbehaves, you usually start by asking what the process is doing right now. `ps` answers that with a snapshot. Its options are a historical tangle of UNIX, BSD and GNU styles. On Linux, some options need a leading dash and some must not have one. These are the invocations worth memorising:

```bash
ps aux                  # all processes, BSD style: user, %cpu, %mem, VSZ, RSS, state, command
ps -ef                  # all processes, UNIX style: shows PPID
ps fax                  # all processes as a forest (who descended from whom); add u for owners
ps -eLf                 # one line per thread (LWP = thread ID, NLWP = number of threads)
ps -o pid,ppid,user,stat,etime,pcpu,pmem,rss,wchan:32,comm -p 1234   # custom columns
ps -eo pid,ppid,user,vsize,pmem,pcpu,stat,wchan:32,comm --sort=-pcpu | head
ps -o pid,min_flt,maj_flt -p 1234     # page faults of one process (section 8)
ps -u alice            # processes of one user
ps -C python3          # by command name
ps axo stat,pid,comm | awk '$1 ~ /^D/'   # find processes in uninterruptible sleep
ps axo stat,ppid,pid,comm | awk '$1 ~ /^Z/'   # find zombies and their parents
```

Add `w` (up to three times) to widen the command column. `VSZ` is the virtual size, and `RSS` is the resident set, which is the physical RAM the process holds right now. Chapter 1.17 explains the difference.

To list threads inside a multithreaded process, such as `Xorg` or a multi-worker Python process, pass `ps m` (BSD style) or `ps m -o pid,tid,command`. See *How Linux Works* Listings 8-1 and 8-2. Lines with a dash (`-`) in the `PID` column are individual threads of the process above them. The `tid` column shows each thread's kernel Thread ID (`TID`).

#### What the default `ps` columns mean

```
$ ps
PID TTY STAT TIME COMMAND
520 p0 S 0:00 -bash
545 ? S 3:59 /usr/X11R6/bin/ctwm -W
548 ? S 0:10 xclock -geometry -0-0
2159 pd SW 0:00 /usr/bin/vi lib/addresses
31956 p3 R 0:00 ps
```

| Field | What it tells you |
|---|---|
| `PID` | The process ID, a number that identifies the running program. After a process ends, the kernel can reuse its number for a new process. |
| `TTY` | The terminal device where the process is running. |
| `STAT` | The process status: what the process is doing and where its memory resides. `S` means sleeping and `R` means running. The `ps(1)` manual page lists the other symbols. |
| `TIME` | The CPU time the process has used so far. This is not the wall-clock time since it started, because processes do not run constantly. |
| `COMMAND` | The command that started the program. A process can change this field, and the shell's glob expansion appears here instead of what you typed. |

#### `top`, `htop`, `atop`

`top` is the interactive display. Where `ps` gives you one snapshot, `top` keeps refreshing, so you can watch a machine change while you look at it. Its summary header shows a task line such as `Tasks: 244 total, 2 running, 242 sleeping, 0 stopped, 0 zombie`. It shows a CPU line such as `%Cpu(s): 31.7%us, 2.8%sy, 0.0%ni, 65.4%id, 0.2%wa, 0.0%hi, 0.0%si, 0.0%st`. It also shows `Mem:` (total, used, free, buffers) and `Swap:` (total, used, free, cached).

Below the header, a live table of processes refreshes every few seconds. Keys are case-sensitive, so you must type them exactly. For example, a key that works in one case may do nothing in the other:

| Key | Action |
|---|---|
| `P` / `M` / `T` | Sort by CPU / resident memory / cumulative CPU time |
| `1` | Toggle per-CPU rows (essential on many-core machines) |
| `H` | Show **threads** instead of processes |
| `u` | Filter by user |
| `k` | Send a signal to a process |
| `r` | Renice a process |
| `f` | Choose and order columns (e.g. add `nMaj`, `vMj`, major page faults) |
| `c` | Toggle full command line |
| `Space` | Refresh immediately |
| `q` | Quit |

`top -p PID1 -p PID2` follows specific processes. `top -b -n 1` is the batch form, which suits scripts. **`htop`** is friendlier. It adds colour, a tree view (`F5`), mouse support, and tagging many processes with Space. On the selected process it offers `s` (trace system calls), `l` (open files), `w` (full command line) and `x` (locks). `atop` records history to disk.

Keep in mind that `top` and the tools below show CPU use as a percentage of **one core**. A multi-threaded process can therefore show 800%.

#### `pgrep`, `pidof`, `pstree`, `fuser`

These tools find processes by name, by tree, or by what they hold open. For example, `pgrep -a python` lists every matching process with its full command line.

```bash
pgrep -a python                 # PIDs and full command lines matching a name
pgrep -u alice -f 'train.py'    # match against the whole command line
pidof sshd
pstree -ap 1234                 # tree under a PID, with arguments and PIDs
fuser -v /dev/nvidia0           # which processes have this file open
fuser -vn tcp 8080              # which process is listening on TCP port 8080
```

#### `/proc`: the kernel's window on every process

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
| `/proc/PID/stat`, `schedstat` | Raw numbers (times, state, priority, CPU) used by `ps`; scheduling statistics |
| `/proc/PID/task/TID/` | The same, per thread |
| `/proc/PID/wchan`, `stack` | What kernel function a sleeping task is waiting in; the kernel stack (root) |
| `/proc/PID/cgroup` | Which cgroups the process is in (section 9) |
| `/proc/PID/ns/` | Which namespaces it is in (chapter 1.19) |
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

Unix treats files, devices, pipes and sockets alike. So "open files" covers a lot, and **`lsof`** (list open files) is one of the most useful diagnostic tools you have.

Each line of its output has several columns. `COMMAND`, `PID` and `USER` say who holds the file. `FD` is a descriptor number with a mode, such as `3u` for read-write, or a role such as `cwd`, `rtd` for root, `txt` for program text, or `mem` for a memory-mapped library. `TYPE` says what kind of object it is, such as `REG` for a regular file, `DIR`, `CHR` for a character device, `IPv4` or `unix`. The last columns are `DEVICE`, `SIZE/OFF`, `NODE` (the inode number) and `NAME`.

```bash
sudo lsof -p 1234                 # everything one process has open
sudo lsof +D /var/log             # every open file under a directory (slow on big trees)
sudo lsof /dev/nvidia0            # who has the GPU device open
sudo lsof -i :8080                # what is using TCP/UDP port 8080
sudo lsof -iTCP -sTCP:LISTEN -P -n   # all listening TCP sockets, numeric
sudo lsof -u alice                # files opened by a user
sudo lsof +L1                     # files that are deleted but still open (space not freed)
```

The first is "**`df` shows the disk full but `du` cannot find the files**". A process still holds a deleted log open. `lsof +L1` finds it, and restarting that process frees the space.

The second is "**cannot unmount, device is busy**". Here `lsof` or `fuser -vm /mountpoint` shows who is inside. Run as root for complete output. `lsof` depends on kernel interfaces, so after a kernel and `lsof` update it may misbehave until you reboot into the new kernel.

#### Reading `lsof` output

`lsof` prints a lot of lines, so learning its columns matters more than reading every row. The excerpt below comes from the `systemd` init process and a running `vi` editor.

```text
# lsof
COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME
systemd 1 root cwd DIR 8,1 4096 2 /
systemd 1 root rtd DIR 8,1 4096 2 /
systemd 1 root txt REG 8,1 1595792 9961784 /lib/systemd/systemd
systemd 1 root mem REG 8,1 1700792 9961570 /lib/x86_64-linux-gnu/libm-2.27.so
systemd 1 root mem REG 8,1 121016 9961695 /lib/x86_64-linux-gnu/libudev.so.1
vi 1994 juser cwd DIR 8,1 4096 4587522 /home/juser
vi 1994 juser 3u REG 8,1 12288 786440 /tmp/.ff.swp
```

`TYPE` gives the kind of file, such as a regular file or a directory. `DEVICE` holds the major and minor numbers of the disk that stores it. `SIZE/OFF` is the file's size, `NODE` is its inode number, and `NAME` is its filename. The `lsof(1)` manual page lists every value you might see in each field. You can run `lsof` as a regular user, but you get more information as root.

#### `strace` and `ltrace`: what is this program actually doing?

If a program dies immediately, hangs, or "cannot find a file" with no useful message, tools that examine active processes will not help. You need to see what the program **asks of the kernel**. `strace` prints every system call with its arguments and return value. The trace starts just after the `fork`, so its first line is the `execve` of the program. Then comes a flurry of library loading, such as `openat` on `/etc/ld.so.cache` and `libc.so.6`, and `mmap`. After that you see the program's real work.

```bash
strace -o /tmp/ls.trace ls /nonexistent       # trace a command, save to a file
grep -n ENOENT /tmp/ls.trace | head           # the failed lookups
strace -f -o /tmp/trace -ff crummyd           # follow forks; -ff writes one file per process (trace.PID)
strace -p 1234                                # attach to a running process (Ctrl-C to detach)
strace -e trace=openat,connect -p 1234        # only selected calls
strace -c -p 1234                             # summary table of calls and time instead of a trace
strace -tt -T -p 1234                         # timestamps and time spent in each call
```

Here is how to read the output. A successful `open` returns a **file descriptor**, a small integer. Descriptors 0, 1 and 2 are standard input, output and error, so the first new descriptor you see is usually 3. A failure returns `-1`, followed by the error name and text, for example `openat(AT_FDCWD, "not_a_file", O_RDONLY) = -1 ENOENT (No such file or directory)`.

Missing files and wrong permissions (`EACCES`) are the most common reasons programs misbehave. So grepping a trace for `ENOENT` and `EACCES` solves a large share of mysteries, even for daemons.

A hung process shows which call it is stuck in, such as a `read` on a socket, a `futex` wait or a `connect`. That is half the diagnosis. `strace -p` on a hung training process quickly tells you whether it waits on the network or on a lock. `strace` slows the target considerably, so use it on production processes with care. It needs permission to trace the target, which means being the owner or root, subject to `ptrace_scope`.

`ltrace` does the same job for **shared-library calls** rather than kernel calls. There are many more of those, so you should filter the output, or you will drown in it. It does not work on statically linked programs. Chapter 1.11 goes deeper into both tools.

### 4. Signals

![Linux signals: SIGTERM, SIGKILL, SIGHUP, handlers and kill](/img/linux-prelims/04a-signals.jpg)

*Figure: common signals, default actions, handlers, kill usage and what cannot be caught.*

A **signal** is a small, asynchronous notification sent to a process. It says that something happened and asks the process to react. Signals are the simplest form of inter-process communication. They carry almost no information, only which event occurred.

Each signal has a **disposition** in each process. The process can take the **default action**, which is usually to terminate, and sometimes to write a core dump, ignore, stop or continue. It can also **ignore** the signal, or **catch** it by running a **handler** function.

Two signals can never be caught, ignored or blocked. They are **`SIGKILL`** and **`SIGSTOP`**, and the kernel acts on them directly. Every other signal can be handled. The table lists the ones you will meet most often.

| # | Name | Default action | Typical meaning and use |
|---|---|---|---|
| 1 | `SIGHUP` | Terminate | "Hang up": the controlling terminal closed. Many daemons reuse it to mean **reload configuration** (`systemctl reload`, `kill -HUP`) |
| 2 | `SIGINT` | Terminate | Keyboard interrupt (**Ctrl-C**) |
| 3 | `SIGQUIT` | Terminate + core | Keyboard quit (**Ctrl-\\**); gives a core dump or a stack trace in some runtimes |
| 4 | `SIGILL` | Terminate + core | Illegal CPU instruction (bad binary, e.g. built for a newer CPU) |
| 6 | `SIGABRT` | Terminate + core | Program called `abort()`, often a failed assertion |
| 7 | `SIGBUS` | Terminate + core | Bad memory access (alignment, truncated memory-mapped file, I/O error on mapped data) |
| 8 | `SIGFPE` | Terminate + core | Arithmetic error (divide by zero) |
| 9 | `SIGKILL` | Terminate | **Cannot be caught or ignored.** Immediate termination, no cleanup |
| 10 | `SIGUSR1` | Terminate | User-defined; often used to trigger a checkpoint or dump state |
| 11 | `SIGSEGV` | Terminate + core | Invalid memory reference (segmentation fault) |
| 12 | `SIGUSR2` | Terminate | User-defined |
| 13 | `SIGPIPE` | Terminate | Wrote to a pipe or socket whose reader has gone (why `yes \| head` ends quietly) |
| 14 | `SIGALRM` | Terminate | A timer set with `alarm()` expired |
| 15 | `SIGTERM` | Terminate | **Polite request to terminate.** The default of `kill`; programs should clean up and exit |
| 17 | `SIGCHLD` | Ignore | A child process stopped or terminated |
| 18 | `SIGCONT` | Continue | Resume a stopped process |
| 19 | `SIGSTOP` | Stop | **Cannot be caught.** Suspend the process |
| 20 | `SIGTSTP` | Stop | Terminal stop (**Ctrl-Z**); catchable |
| 21, 22 | `SIGTTIN`, `SIGTTOU` | Stop | Background process tried to read from or write to its terminal |
| 28 | `SIGWINCH` | Ignore | Terminal window resized |

The numbers are for x86 Linux, so use names in scripts. `kill -l` lists all of them.

#### Sending signals

```bash
kill 1234               # SIGTERM (15)
kill -TERM 1234         # same, by name
kill -9 1234            # SIGKILL, last resort
kill -HUP $(pidof sshd) # ask a daemon to reload
kill -STOP 2345         # freeze a process
kill -CONT 2345         # let it continue
kill -0 1234            # no signal sent: tests whether the process exists and you may signal it
pkill -u alice -TERM    # signal all of a user's processes
pkill -f 'train.py'     # match on the full command line
killall python3         # all processes with that exact name (careful on non-Linux systems)
kill -- -1234           # signal the whole PROCESS GROUP 1234 (note the minus)
```

**Escalate in order.** When you are tempted to reach for `kill -9`, try `SIGTERM` first, and give the program time to shut down. It can flush buffers, save a checkpoint, close files and remove lock files. Use `SIGKILL` only when the program does not respond.

A killed process gets no chance to clean up. That can leave lock files, half-written files and orphaned children. For GPU jobs it can also leave GPU memory that the driver must reclaim. A signal handled by a process in `D` state takes effect only when the process leaves that state.

#### Stopping, continuing and processes that resist

Stopping a process does not end it. `kill -STOP` freezes a process, which stays in memory and waits. `kill -CONT` lets it pick up where it left off. Pressing Ctrl-C in a terminal sends the INT (interrupt) signal, which is the same as ending the process with `kill -INT`.

#### Catching signals in shell scripts

A shell script handles signals with `trap`. A batch script can use it to clean up its scratch files, or to turn `SIGTERM` into a graceful stop.

```bash
#!/usr/bin/env bash
set -euo pipefail
workdir=$(mktemp -d)
cleanup() { echo "cleaning up $workdir"; rm -rf "$workdir"; }
trap cleanup EXIT                       # runs on any exit, including after errors
trap 'echo "got SIGTERM, stopping"; kill "$child" 2>/dev/null; wait "$child"; exit 143' TERM INT

sleep 1000 &                            # stand-in for a long-running command
child=$!
wait "$child"
```

A few details matter here. The `EXIT` pseudo-signal covers normal exits and error exits. `trap '' SIGHUP` ignores a signal, and `trap - SIGINT` restores the default.

There is one catch. A shell waiting on a foreground command defers its trap until that command finishes. So if you want the script to react promptly, start long-running children in the background and wait for them, as the script above does.

`exec` replaces the shell with the command, so signals go straight to it. Use `exec` as the last line of a container entrypoint script, so the real program receives `SIGTERM`. Section 10 has the details.

#### Core dumps

When a program dies from a signal marked "core" (`SIGSEGV`, `SIGABRT` and so on), the kernel can write its memory image to a **core file**. You analyse that file later with a debugger such as `gdb`.

Two settings control this. `ulimit -c` sets the core size limit, where 0 disables dumps. `/proc/sys/kernel/core_pattern` sets the path, or a pipe to a handler such as `systemd-coredump`. In that case you use `coredumpctl`.

On a shared cluster, keep core dumps off by default, and turn them on only when you are debugging a specific crash.

### 5. Shell job control

![Shell job control and resource limits: jobs, fg, bg, nohup, ulimit, prlimit](/img/linux-prelims/10c-jobcontrol-limits.jpg)

*Figure: job control, signals from the terminal, nohup/disown, soft and hard limits and prlimit.*

An interactive shell lets you manage several commands from one terminal. A **job** is a pipeline that the shell started. The shell puts the job's processes into a **process group**, and groups belong to a **session** tied to the controlling terminal. Exactly one process group is in the **foreground**. It receives keyboard signals such as Ctrl-C and Ctrl-Z, and it may read from the terminal. The others run in the **background**. The table lists the commands you use to move jobs between these states.

| Action | Command |
|---|---|
| Run in the background | `command &` |
| Suspend the foreground job | **Ctrl-Z** (sends `SIGTSTP`) |
| List jobs | `jobs -l` |
| Resume in the background | `bg %1` |
| Bring to the foreground | `fg %1` (`%1` job number, `%%` current, `%name` by command) |
| Kill a job | `kill %1` |
| Wait for background jobs | `wait` (all), `wait %1` |
| Start immune to hangups | `nohup command > out.log 2>&1 &` |
| Detach an already-running job from the shell | `disown -h %1` (or `disown -a`) |
| Run in a new session with no controlling terminal | `setsid command` |

Closing your terminal, or dropping your SSH session, sends the shell a `SIGHUP`. By default, for an interactive login shell (depending on `huponexit`), the shell forwards that signal to its jobs, and they terminate. This is the classic cause of "my job died when my VPN dropped". You have five remedies, listed here in order of preference.

1. **Run it in `tmux` (or `screen`)** (chapters 1.5 and 1.29). The multiplexer owns the terminal, survives your disconnection and lets you reattach. It suits interactive work best.
2. **Submit it to the scheduler** (`sbatch`, a Kubernetes Job). This is the right answer for anything that matters on a cluster. The job is no longer a child of your login shell at all.
3. **`nohup` or `setsid`** for a quick one-off: `nohup ./run.sh > run.log 2>&1 &`. The process ignores `SIGHUP`, and its output goes to the file. Otherwise the output goes to `nohup.out`.
4. **`disown`** for a job you forgot to protect: `Ctrl-Z`, `bg`, `disown -h`.
5. **A systemd service or timer** for anything permanent (chapter 1.15).

Two details catch people out. A background job that tries to read the terminal gets `SIGTTIN` and is stopped. That is why `command &` for an interactive program shows "Stopped (tty input)". Also, `command &` leaves the child attached to your shell's session. It is therefore *not* protected from `SIGHUP` unless you add `nohup` or `disown`.

Pick the remedy before you start the job, not after the connection drops.

#### Job control: useful, but easy to get lost in

#### Background processes and stray output

### 6. Priority: `nice`, `ionice`, CPU affinity

![Job control, nice and ionice priority, taskset CPU affinity and ulimit limits with commands and troubleshooting](/img/linux-prelims/10-job-control-priority.jpg)

*Figure: job control, nice and ionice, taskset affinity and ulimit/prlimit limits.*

When more tasks are runnable than there are cores, the scheduler decides who runs. Every task has a **priority**, but you cannot set it directly. You influence it through the **nice value**, a number from **-20 to +19** (default 0). A higher nice value makes the process nicer to others, so its priority drops. A normal user may only increase niceness. Only root can lower it below 0.

```bash
nice -n 15 ./long_job.sh           # start with low priority (nice 15)
renice -n 10 -p 3322               # make an existing process nicer
sudo renice -n -5 -p 3322          # more priority (root only; almost always a bad idea)
renice -n 19 -u alice              # all of one user's processes
ps -o pid,ni,pri,stat,comm -p 3322 # see NI (nice) and PRI (kernel priority)
```

`top` shows two numbers. `PR` is the kernel's current priority, where lower means more important in the display's scale. `NI` is your hint. The kernel combines nice with recent CPU use.

Nice values matter little on a lightly loaded machine, and a lot when a login node is shared. A user who runs a compile at nice 19 barely disturbs interactive users. Recent kernels apply nice per autogroup or cgroup, so the effect between sessions can be subtler than between processes in one session (chapter 1.18).

**I/O priority** is separate. Processes also queue for the disk, and `ionice` sets their class. **Idle** (`-c 3`) runs only when no one else needs the disk. **Best-effort** (`-c 2`) is the default. It has levels 0 to 7, and a lower number is more important. **Real-time** (`-c 1`) is served first and needs root. The setting takes effect only with I/O schedulers that honour priorities, such as BFQ. On NVMe, the `none` or `mq-deadline` schedulers may ignore it.

```bash
ionice -c 3 -p 89                       # idle I/O class for an existing process
ionice -c 3 nice -n 19 rsync -a src/ dst/   # polite background copy
ionice -p 89                            # show the current class
```

**CPU affinity** restricts which cores a task may run on. That is central for NUMA-aware GPU feeding (chapters 1.17 and 1.28).

```bash
taskset -cp 1234                  # show the CPU list of a process
taskset -c 0-7 ./prog             # start restricted to cores 0..7
taskset -cp 8-15 1234             # change a running process
numactl --cpunodebind=1 --membind=1 python train.py   # bind CPU and memory to NUMA node 1
```

Real-time scheduling policies, such as `chrt -f 50 cmd` (FIFO and round-robin), exist for latency-critical work. A runaway real-time task can starve the whole machine, though. So they are rare, and dangerous outside tuned systems.

#### Seeing priorities in `top`

```text
$ top
Tasks: 244 total, 2 running, 242 sleeping, 0 stopped, 0 zombie
Cpu(s): 31.7%us, 2.8%sy, 0.0%ni, 65.4%id, 0.2%wa, 0.0%hi, 0.0%si, 0.0%st
Mem: 6137216k total, 5583560k used, 553656k free, 72008k buffers
Swap: 4135932k total, 694192k used, 3441740k free, 767640k cached
PID USER PR NI VIRT RES SHR S %CPU %MEM TIME+ COMMAND
28883 bri 20 0 1280m 763m 32m S 58 12.7 213:00.65 chromium-browse
1175 root 20 0 210m 43m 28m R 44 0.7 14292:35 Xorg
4022 bri 20 0 413m 201m 28m S 29 3.4 3640:13 chromium-browse
```

`PR` is the kernel's current priority for the process. A higher number makes the kernel less likely to schedule that process when others need CPU time. The kernel can also change `PR` while the program runs, based on how much CPU the process has used. `NI` is the nice value, which is the setting you control. The kernel adds it to the current priority to pick the next time slot. Here every row shows `NI` as `0`, the default.

### 7. Limits: `ulimit` and `prlimit`

Two error messages account for a surprising number of GPU cluster tickets. One says "Too many open files", and the other says "Cannot allocate memory". Both appear while the machine has plenty of RAM and disk free. Neither is really about the machine. Both are about a per-process ceiling that was set long before the job started.

Each process has **resource limits**, called rlimits. Each limit has a *soft* value, which the kernel enforces, and a *hard* value, the ceiling the process may raise the soft limit to. Children inherit them. The table lists the limits you are most likely to hit.

| Limit | `ulimit` flag | Meaning |
|---|---|---|
| `nofile` | `-n` | Open file descriptors. Raise for servers and data loaders; exhaustion shows as "Too many open files" |
| `nproc` | `-u` | Processes/threads per user. Restrict on login nodes (fork bombs) |
| `memlock` | `-l` | Locked (pinned) memory. **Set to unlimited for RDMA/InfiniBand and CUDA pinned memory** |
| `stack` | `-s` | Stack size (MPI/Fortran codes sometimes need unlimited) |
| `core` | `-c` | Core file size |
| `cpu` | `-t` | CPU seconds before `SIGXCPU`/kill |
| `as` / `data` | `-v` / `-d` | Address space / data segment |
| `fsize` | `-f` | Largest file the process may create |

```bash
ulimit -a                       # show all soft limits of this shell
ulimit -Hn                      # show the hard limit for open files
ulimit -n 65536                 # raise the soft limit for this shell and its children
cat /proc/1234/limits           # limits of a running process
sudo prlimit --pid 1234 --nofile=65536:65536   # change a running process
```

**Where limits are set persistently.** For login sessions, PAM reads `/etc/security/limits.conf` and `/etc/security/limits.d/*.conf`. Each line has the form `user_or_@group  soft|hard  item  value`, for example `* soft memlock unlimited`.

For **systemd services**, `limits.conf` does *not* apply. You set `LimitNOFILE=`, `LimitMEMLOCK=infinity` and so on in the unit (chapter 1.15). For **containers**, the runtime sets the limits. You can pass them with `docker run --ulimit memlock=-1:-1`, and Kubernetes inherits them from the container runtime and node configuration.

For **Slurm jobs**, the limits propagate from the submitting environment unless `PropagateResourceLimits` says otherwise (chapter 6). A frequent bug looks like this. You raised `limits.conf`, but the job runs under a daemon, or under `sshd` with `UsePAM no`, that never reads it.

Limits apply per process, so they do not stop a user who runs many processes. For group-wide caps, use cgroups (section 9). Disk **quotas** are a separate, per-user filesystem mechanism (chapter 1.12).

### 8. First resource monitoring: CPU time, memory, I/O

![First resource monitoring: CPU time, memory and I/O per process with top, ps, pidstat, /proc, iostat and vmstat](/img/linux-prelims/11a-resource-monitoring.jpg)

*Figure: per-process CPU, memory and I/O monitoring, load average, iostat and vmstat, and how to read the numbers.*

#### Measuring CPU time: `time`

```bash
time ls /usr/lib
# real  0m0.442s   elapsed wall-clock time
# user  0m0.052s   CPU time spent running the program's own code
# sys   0m0.091s   CPU time the kernel spent on its behalf (system calls)
```

When you run `time`, read `real` first. `real - (user + sys)` is the time a job spends **not on a CPU**. That is time waiting for disk, network, locks or the scheduler. So when `real` is much larger than `user+sys`, the job is waiting. When `user+sys` is larger than `real`, the job used several cores.

Most shells have a built-in `time`. The external `/usr/bin/time -v command` prints much more, including peak resident memory, page faults, context switches and exit status.

```bash
/usr/bin/time -v python3 -c 'print(sum(range(10**7)))' 2>&1 | grep -E 'Elapsed|Maximum resident|faults|Voluntary|Involuntary|Exit'
```

#### Load averages with `uptime`

`uptime` prints the load average over the last 1, 5 and 15 minutes, after the time the system has been up. Here is a sample from a machine that had been idle for a long time.

```text
$ uptime
... up 91 days, ... load average: 0.08, 0.03, 0.01
```

If the load is high and the system drags, check memory. When memory runs short, the kernel can thrash, swapping pages to and from disk. Many processes then wait for memory while they stay ready to run, so the load stays high for longer. That is the point where memory, not the CPU, is the problem.

#### Memory in brief, and page faults

Chapter 1.17 is the full treatment. For now, hold one idea: the CPU's **memory management unit (MMU)** translates **virtual addresses**, which processes use, into **physical addresses**. It does this with page tables that the kernel maintains, in units called **pages**. A page is 4 KiB normally, and `getconf PAGE_SIZE` reports the size on your system.

- A **minor page fault** happens when the page is already in RAM. Examples are shared library code that another process already loaded, or a newly allocated page. The kernel only has to update the mapping. This is cheap, and thousands per second are normal.
- A **major page fault** means the page must be read from **disk**. That covers program code on first execution, or memory that was swapped out. It is slow. A burst when a program first runs is normal. A continuous stream means memory pressure, when the kernel spends its time moving pages to and from swap (thrashing).

```bash
free -h                             # total, used, free, shared, buff/cache, available
grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree|Dirty' /proc/meminfo
ps -o pid,min_flt,maj_flt,rss,comm -p 1234
/usr/bin/time cal >/dev/null        # e.g. 0.00user 0.00system 0:00.06elapsed ... (2major+254minor)pagefaults 0swaps
```

When you run `free`, read the **available** figure, not **free**. Linux deliberately uses spare RAM for the page cache and gives it back on demand, so a small "free" is normal. A system is short of memory when *available* is small **and** it is swapping (`vmstat` `si`/`so`) or taking many major faults.

#### `vmstat`: the whole machine in one line per interval

One rule matters more than the rest. **You should always start looking at the second line of output—the first line is an average for the entire uptime of the system since boot.**

```text
$ vmstat 2
procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----
 r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st
 2  0 320416 3027696 198636 1072568   0    0     1     1    2    0 15  2 83  0  0
 2  0 320416 3027288 198636 1072564   0    0     0  1182  407  636  2  1 97  0  0
```

| Column | Meaning |
|---|---|
| `r` | Runnable tasks (queued for CPU); compare to the number of cores |
| `b` | Tasks blocked in uninterruptible sleep (usually I/O) |
| `swpd`, `free`, `buff`, `cache` | Swap used, free memory, buffer and page-cache memory (KiB) |
| `si`, `so` | Memory swapped **in** from / **out** to disk per second. **Non-zero `so` sustained = trouble** |
| `bi`, `bo` | Blocks read from / written to block devices per second |
| `in`, `cs` | Interrupts and context switches per second |
| `us`, `sy`, `id`, `wa`, `st` | CPU percent in user code, kernel, idle, **waiting for I/O**, stolen by the hypervisor (VMs) |

Here is how you should read the patterns. All idle (`id` about 99, with no `si` or `so`) means the system is healthy. High `us` with low `wa` is CPU-bound compute. High `wa` and `b` mean I/O-bound work, so look at `iostat`.

Growing `so` with falling `free` or `cache` means memory is exhausted and the kernel is paging out. High `r` with high `us` plus `sy` means CPU contention. High `sy` and `cs` mean many system calls or lock contention. High `st` points to noisy neighbours on a shared VM.

#### Watching memory run out in `vmstat`

```text
procs -----------memory---------- ---swap-- -----io---- -system-- ----cpu----
r b swpd free buff cache si so bi bo in cs us sy id wa
1 0 320412 2861252 198920 1106804 0 0 0 0 2477 4481 25 2 72 0 1
0 3 320244 2727632 202104 1175420 20 0 1890 216 4631 8706 36 4 46 14
```

#### I/O: `iostat`, `iotop`, `pidstat`, `sar`

```bash
iostat                    # uptime average CPU and block device tps, kB_read/s, kB_wrtn/s
iostat -p ALL             # include all partitions (e.g., sda1, sda2, nvme0n1p1)
iostat -xz 2              # extended per-device stats every 2 s; -z hides idle devices
iostat -dp ALL 5          # per-partition, device report only
sudo iotop -oPa           # processes actually doing I/O, accumulated
pidstat -p 1329 1         # CPU of one process every second (UID, PID, %usr, %system, %guest, %CPU, CPU, Command)
pidstat -u -r -d -t 2     # CPU, memory, disk I/O, per thread, every 2 s
mpstat -P ALL 2           # per-core utilisation (spot one saturated core)
sar -u 1 5                # CPU; sar also records history (see below)
```

When you open `iostat -x`, you will see that `r/s` and `w/s` are requests per second, and `rkB/s` and `wkB/s` are throughput. `await` is the average time, in milliseconds, that a request spends queued and being serviced. It is the latency number to watch. `aqu-sz` is the average queue length. `%util` is the fraction of time the device was busy. It is meaningful for a single spinning disk, but misleading for NVMe or for arrays that handle many requests in parallel.

`pidstat` prints a scrolling trace over time, such as `pidstat -p 1329 1` (*How Linux Works* Section 8.5.6). Its columns are `UID`, `PID`, `%usr`, `%system`, `%guest`, `%CPU`, `CPU` and `Command`. It does not overwrite the screen the way `top` does. So you can watch a process move between CPU cores, for example from `CPU 1` to `CPU 3`, second by second.

### How it fails

1. **`kill -9` does nothing.** The process is in `D` state, which means it is waiting on the kernel. Typical causes are a hung NFS or Lustre mount, a dying disk, or a GPU in error. Fix the resource. As a last resort, reboot. To find such processes, run `ps axo stat,pid,wchan,comm | grep '^D'`.
2. **A process "cannot be killed" but shows `Z`.** It is already dead, and its parent has not called `wait()`. Restart or signal the parent. In containers, make PID 1 a reaping init.
3. **Orphans after the login node closes your session.** The job received `SIGHUP`. Use `tmux`, `nohup`, `setsid`, or submit the job to the scheduler.
4. **`Too many open files`.** The `nofile` limit is too low, and the default soft limit is 1024. Raise `LimitNOFILE` for a service, `limits.conf` for a login, or `--ulimit nofile` for a container. Check the current state with `ls /proc/PID/fd | wc -l` and `/proc/PID/limits`.
5. **`Cannot allocate memory` when pinning for RDMA or GPU.** The `memlock` limit is too low. Set it to unlimited with `limits.conf`, with `LimitMEMLOCK=infinity`, or with `--ulimit memlock=-1:-1` in a container.
6. **Pod takes 30 s to die and loses data.** `SIGTERM` never reaches the training process, because the shell wrapper is PID 1. Use `exec`, handle `SIGTERM`, or raise `terminationGracePeriodSeconds`.
7. **High load, idle CPUs.** If you see this, look at I/O first. Tasks in `D` count in the load average. Check `vmstat` `b` and `wa`, `iostat -x` `await`, and any stuck mounts.
8. **Container exit code 137.** That means `SIGKILL`. Either the cgroup's memory limit triggered an OOM kill (check `dmesg` and `memory.events`), or a grace-period timeout fired.
9. **Disk full but `du` shows free space.** You can find the cause: deleted files are still held open. Run `lsof +L1`, then restart the holder.
10. **A script's trap never fires.** A foreground command defers the trap. Background the command and `wait` for it. Or the child ignores the signal because it never received it. Use `exec`, or signal the process group with `kill -- -PGID`.
11. **Load average misleads.** Short-lived processes escape the sampling. Use `pidstat`, `perf` or `/proc/pressure/*` for finer data.
12. **Throttled containers with low CPU limits.** `nr_throttled` rises in `cpu.stat`. Raise or remove the CPU limits, or tune the period. Latency-sensitive services suffer most.
13. **`strace` attach denied.** `ptrace_scope` or a different owner blocks the attach. Run as root, or relax `kernel.yama.ptrace_scope` on a debugging host. That is a security trade-off.
14. **`nice` ineffective.** Tasks in the same cgroup share CPU, or autogroup applies. Nice only ranks tasks within a group. For priority between groups, use `cpu.weight` in cgroup v2, or systemd `CPUWeight=`.

### Checkpoint questions (20)

<details>
<summary>1. What are the main components of a Linux process, and how does a thread (`TID`) differ from a process (`PID`)?</summary>

A process has a virtual address space, one or more threads (each with its own stack and CPU registers), an open file descriptor table, credentials (`ruid`, `euid`, `suid`, groups, capabilities), a `cwd`, a `umask`, an environment block, `rlimits`, signal dispositions, and a `PID` and `PPID`. Linux schedules both processes and threads as kernel tasks, created with `clone()`. Threads inside a process share its address space and file descriptors. Separate processes have isolated address spaces.
</details>

<details>
<summary>3. Why does `fork()` use copy-on-write (CoW), and how do `fork()`, `execve()`, and `wait4()` work together?</summary>

Copy-on-write lets the child share the parent's physical pages, which are marked read-only after `fork()`. A `4 KiB` page is copied only when one of the processes writes to it. If the child calls `execve()` straight away to load a new binary, few pages need copying. When the child exits through `exit_group()`, the kernel sends `SIGCHLD` to the parent. The parent then reaps the exit status with `wait4()`.
</details>

<details>
<summary>4. What do the `ps` state letters `R`, `S`, `D`, `T`, `Z`, and `I` mean?</summary>

If you see `R` in `ps`, it means running on a CPU or waiting in the run queue. `S` means interruptible sleep, waiting for an event. `D` means uninterruptible sleep inside the kernel, waiting on hardware or storage I/O. `T` means stopped by `SIGSTOP`, `SIGTSTP` or `ptrace`. `Z` is a zombie, shown as `<defunct>`, which waits for its parent to call `wait()`. `I` is an idle kernel worker thread.
</details>

<details>
<summary>5. Why does `kill -9` (`SIGKILL`) fail to remove a process in state `D` or state `Z`, and how do you resolve each?</summary>

A process in `D` sits inside a kernel wait that has not returned, such as a hung NFS or Lustre mount or a dead disk or GPU. It does not act on pending signals until the call returns. Fix the storage or device, or reboot. A process in `Z` is already dead and holds only a PID-table slot. Make its parent call `wait()`, or kill or restart the parent so that `PID 1` adopts and reaps it.
</details>

<details>
<summary>6. What does Linux's load average (`uptime`) actually count, and how can load be `60` on a 16-core server while CPUs are `90%` idle?</summary>

On Linux, the 1-, 5- and 15-minute load averages count runnable tasks (`R`) and also tasks in uninterruptible sleep (`D`). If 60 processes are blocked in `D` on a stalled NFS or Lustre filesystem, the load climbs to `60`. The CPUs can still sit `90%` idle. In that case `vmstat` shows high `b` and `wa`.
</details>

<details>
<summary>9. Name three production problems solved immediately by `lsof` (`lsof +L1`, `lsof /dev/nvidia0`, `lsof -i :8080`).</summary>

Suppose the disk is full and `du` cannot explain it. `sudo lsof +L1` finds deleted files that a running process still holds open. This explains a full disk that `df` reports but `du` does not. `sudo lsof /dev/nvidia0`, or `fuser -v /dev/nvidia0`, identifies every process that holds a GPU open. `sudo lsof -i :8080` shows which process owns TCP or UDP port `8080`.
</details>

<details>
<summary>10. How do you use `strace` to diagnose a failing binary versus a hung multi-process daemon?</summary>

For a failing command, run `strace -o /tmp/trace cmd`, then `grep -E 'ENOENT|EACCES' /tmp/trace` to find the open that returned `-1`. For a daemon that forks children, run `strace -f -o /tmp/trace -ff daemon`. Or attach to a hung process with `strace -p PID`. Either way you see which system call each child is blocked in, such as `futex`, `read` or `connect`.
</details>

<details>
<summary>11. Contrast `SIGTERM` (`15`), `SIGKILL` (`9`), `SIGHUP` (`1`), `SIGINT` (`2`), `SIGTSTP` (`20`), and `SIGSTOP` (`19`).</summary>

`SIGTERM` (`15`) is the default of `kill`. It is a catchable request to shut down cleanly. `SIGKILL` (`9`) cannot be caught or ignored, and it ends the process at once with no cleanup. `SIGHUP` (`1`) reports a terminal hangup, or tells daemons to reload their configuration. `SIGINT` (`2`) is the keyboard interrupt from Ctrl-C. `SIGTSTP` (`20`) is the catchable terminal suspend from Ctrl-Z. `SIGSTOP` (`19`) is an uncatchable suspend, and `SIGCONT` (`18`) resumes a stopped process.
</details>

<details>
<summary>12. What happens to background jobs when your SSH session disconnects, and what are the five ways to keep work running?</summary>

When the SSH session closes, the login shell receives `SIGHUP` and forwards it to its child process groups. You can prevent the termination in five ways. Run inside `tmux` or `screen`. Submit a batch job through `sbatch` or Kubernetes. Start the command with `nohup cmd > out.log 2>&1 &` or `setsid`. Detach a running job with `disown -h %1`. Or run the work as a `systemd` service.
</details>

<details>
<summary>13. How do `nice`/`renice` (`-20` to `+19`) and `ionice` (`-c 1`, `-c 2`, `-c 3`) control CPU and disk priority?</summary>

For example, you can use `nice` and `renice` to set a task's CPU niceness, from `-20` (highest priority, root only) to `+19` (lowest priority, most polite to others). `ionice` sets the block I/O class under schedulers such as BFQ. `-c 1` is real-time and needs root. `-c 2` is best-effort, with levels `0` to `7` and a default of `4`. `-c 3` is idle, so disk I/O runs only when no other process requests disk access.
</details>

<details>
<summary>14. Why must `memlock` (`ulimit -l`) and `nofile` (`ulimit -n`) be raised on GPU compute nodes, and how do `limits.conf` and `systemd` differ?</summary>

InfiniBand or RoCE RDMA and CUDA pinned host memory must lock large buffers in RAM, so they need `memlock unlimited`. Distributed training opens thousands of sockets and dataset shards, so it needs `nofile 65536` or more. PAM applies `/etc/security/limits.conf` only to login sessions. `systemd` services ignore that file, and they need `LimitMEMLOCK=infinity` and `LimitNOFILE=65536` in the unit file.
</details>

<details>
<summary>15. In `time` output, what do `real`, `user`, and `sys` measure, and what is the difference between a minor and a major page fault?</summary>

`real` is wall-clock elapsed time. `user` is CPU time spent in user-space code. `sys` is CPU time the kernel spends on the process's behalf. A **minor page fault** maps a page that is already in RAM, or a freshly zeroed page, with no disk I/O. A **major page fault** blocks while the page is read from disk or swap.
</details>

<details>
<summary>16. In `vmstat 2`, why do you ignore the first line, and what do `r`, `b`, `si`, `so`, `bi`, `bo`, and `wa` tell you?</summary>

When you run `vmstat 2`, the first line is the average since boot. Line 2 onward shows live two-second intervals. `r` counts runnable tasks, and `b` counts tasks blocked in `D` state. `si` and `so` are KiB per second swapped in and out. A sustained non-zero `so` means memory is thrashing. `bi` and `bo` are block device reads and writes. `wa` is the CPU percent spent waiting on I/O.
</details>

<details>
<summary>19. Why does a Kubernetes pod whose entrypoint is `#!/bin/sh` followed by `python train.py` ignore `SIGTERM` for 30 seconds and die with `137`?</summary>

Kubernetes sends `SIGTERM` only to `PID 1` in the container. When `/bin/sh` is `PID 1`, it does not forward `SIGTERM` to the `python` child. After `terminationGracePeriodSeconds` (`30 s`), Kubernetes sends `SIGKILL`, which gives exit `137`. End the script with `exec python train.py` so that `python` becomes `PID 1`. Running under `tini` or `--init` also reaps any orphaned data-loader workers.
</details>

