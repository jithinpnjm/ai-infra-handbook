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

#### What firmware does first

The first thing the CPU runs is the firmware. The firmware performs the **Power-On Self-Test (POST)**, which tests and initialises memory and enumerates the devices. It also gives option ROMs, such as RAID and network cards, a chance to run.

After that, it looks for boot code on the devices in the configured **boot order**.

#### BIOS (legacy) boot

With a BIOS and an **MBR**-partitioned disk, the firmware reads the **Master Boot Record**. That is the first 512-byte sector of the disk.

The MBR holds **446 bytes of boot code area**: about 440 bytes of executable code, a 4-byte disk signature and 2 spare bytes. After that come a **64-byte partition table** of four 16-byte entries, and the 2-byte magic signature `0x55AA`.

That is far too little space for almost any boot loader, so BIOS boot loaders work in stages. The tiny MBR code loads more code, called `core.img`, from the unused gap between the MBR and the first partition. This second piece understands filesystems, and it loads the rest.

On a BIOS system with a **GPT** disk, that gap holds the GPT entry array instead. So GRUB needs a small **BIOS boot partition** to store its core.

#### UEFI boot

**UEFI** stands for *Unified Extensible Firmware Interface*, and it works in a very different way.

The old way put executable boot code in raw sectors, outside any filesystem. UEFI replaces that with ordinary `.efi` files. You must install the UEFI build of GRUB, not the BIOS build.

- UEFI never looks at raw sectors. It reads the GPT partition table, and then it reads a VFAT (FAT32) filesystem called the **EFI System Partition (ESP)**. The ESP has partition type `EF00`, and it is normally mounted at **`/boot/efi`**.
- Boot loaders are `.efi` files inside `EFI/<vendor>/` on the ESP, such as `EFI/ubuntu/shimx64.efi` and `grubx64.efi`. The file `EFI/BOOT/BOOTX64.EFI` is the standard fallback path.
- Boot entries live in **NVRAM** variables, which are small settings kept in the firmware's own memory. You manage them with **`efibootmgr`**. Each entry has a number such as `Boot0003`, a label, and the path of an `.efi` file. `BootOrder` lists the sequence.
- A loader must be **registered** with the firmware, and the installer (`grub-install`) does that for you. This is why a disk copied to another machine can stay unbootable until its entries are recreated. The fallback path `EFI/BOOT/BOOTX64.EFI` can help in that case.
- The firmware has a built-in boot menu, usually reached with F11 or F12 (or Esc, F2, Del) at power-up. BMC consoles give you remote access to it. It can also network-boot with **PXE/HTTP boot**.
- **Secure Boot**: the firmware verifies `shim`, which verifies GRUB and the kernel. With lockdown active the kernel refuses unsigned out-of-tree modules such as an unsigned `nvidia.ko` (`Required key not available`).
- Fixes for a refused module: sign the module with a Machine Owner Key (`mokutil --import`), use vendor-signed packages, or disable Secure Boot.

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

#### Why the boot loader exists

When the firmware hands over, the kernel file is sitting on a disk, and nothing on the machine can read that disk yet. The kernel's device drivers and filesystem code are not available, because the kernel is the very thing that has not started.

So a boot loader carries its own small disk and filesystem drivers, which use the firmware's disk services. It finds the files it needs by reading the filesystem itself.

The boot loader must do four things.

- It must find and load the kernel image and the initramfs.
- It must pass **kernel parameters**.
- It must let you choose among kernels or edit the parameters.
- It can optionally boot other operating systems.

#### Boot loaders in common use

Several boot loaders are in common use. **GRUB 2** is the near-universal Linux default, and it supports both BIOS and UEFI. **systemd-boot** is a simple UEFI boot manager that some distributions use.

**PXELINUX** and **iPXE** boot nodes over the network. **Linux Kernel EFISTUB** lets UEFI firmware load the kernel straight from the ESP, with no separate boot loader. This chapter concentrates on GRUB 2.

#### GRUB 2 in use

You reach the menu by holding **Shift** at power-up on BIOS systems, or by tapping **Esc** on UEFI systems. On cloud and virtual machines the menu is often hidden. It may be reachable only through the serial console, and it may need `GRUB_TIMEOUT_STYLE=menu` set.

This menu is your main repair tool on a machine that will not boot. Inside the menu, four keys and options matter.

- **Enter** boots the highlighted entry.
- **`e`** lets you edit that entry's commands for this boot only. This is the most convenient way to repair a bad boot temporarily. Ctrl-X or F10 boots the edited entry, and Esc returns you to the menu.
- **`c`** opens the GRUB **command line**.
- The advanced options submenu lists older kernels and recovery mode.

#### Reading a GRUB entry

After you press `e`, an entry looks like this.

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

The entry is written in GRUB's own language. It is not the Linux you know. `insmod` loads *GRUB* modules, which are unrelated to Linux kernel modules. `ls` lists *GRUB's* devices and files.

`linux` loads the kernel image and takes the parameters. `initrd` loads the initial RAM filesystem, and `boot` starts it.

#### The two meanings of root

The most confusing part is that **"root" has two meanings**, and both of them appear in the same entry.

In `set root=` and `search ... --set=root`, it is the **GRUB root**. That is the filesystem where GRUB looks for the kernel and initrd files. In `linux ... root=UUID=...`, it is a **kernel parameter** that names the Linux root filesystem.

#### GRUB device names

GRUB device names look like `(hd0)`, `(hd0,gpt2)` and `(hd0,msdos1)`. Each name gives the disk number, the partition table type and the partition number, in that order.

The numbering can change, so entries use `search` by UUID instead.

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

#### How the generator works

`grub-mkconfig` is a shell script. It runs every executable in **`/etc/grub.d/`** in numeric order (`00_header`, `10_linux`, `30_os-prober`, `40_custom`) and concatenates their output into one file.

GRUB never runs these scripts at boot. Running `grub-mkconfig` without `-o` just prints the result, which is a safe way to see what would be generated. `grub-reboot` boots a given entry once, and `grub-editenv list` shows the saved default. Back up `/boot/grub` and the ESP before you experiment.

### 4. The kernel starts

![What the kernel does when it starts](/img/linux-v2/08-kernel-start.jpg)

*Figure 1.14.4. The kernel start sequence and the kernel parameters that matter.*

In simple words, the kernel takes over once the boot loader has loaded it, and it sets up the hardware before it starts the first user program.

#### What the boot loader hands over

The boot loader finishes its work by putting two files into memory: the kernel and the initramfs.

The **kernel image** comes from `/boot/vmlinuz-<version>`, and it is a compressed image called `bzImage`. Its first part is a small program that sets up a minimal hardware state and decompresses the rest into memory. The boot loader also loads the **initramfs** from `/boot/initrd.img-<version>` or `initramfs-<version>.img`. It passes the **command line** along with both.

In `/boot`, `vmlinuz-*` is the kernel, `initrd.img-*` and `initramfs-*.img` hold the initial RAM filesystem, and `config-*` holds the kernel build configuration. Loadable modules for each kernel sit in `/lib/modules/<version>/`.

Several kernel versions normally coexist, so you can boot an older one when a new one fails. A full `/boot` is a classic cause of failed kernel installs. Prune the old kernels with `sudo apt autoremove --purge` or `dnf remove --oldinstallonly`.

#### What the kernel does on start

The kernel then works through its start-up in rough order. It inspects the **CPUs** and the **memory**, discovers **buses** and **devices**, binds the drivers that are built in (the others are modules), **mounts the root filesystem** and starts the first user-space process.

The kernel writes its messages to the kernel ring buffer. These are the lines to look for.

```bash
journalctl -k | head -50                  # or dmesg
dmesg --level=err,warn                    # problems only
dmesg | grep -iE 'Command line|iommu|nvidia|firmware|secure|ACPI|NUMA|hugepage|nvme|mlx'
journalctl -k | grep -E 'Run /init|Freeing unused|mounted filesystem|systemd\[1\]'    # key milestones
```

#### The milestones to recognise

The milestones are the signposts of a healthy start, in order.

- The `Command line:` line repeats the parameters the boot loader handed to the kernel.
- `sd 0:0:0:0: [sda] Attached SCSI disk` is your first evidence that a disk is visible, before any filesystem is mounted.
- `Run /init as init process` marks the start of the initramfs.
- After that come `EXT4-fs (sda1): mounted filesystem ...` and systemd's first message, which means user space has started.

#### Built in or modules

Some drivers are compiled into the kernel, and others are modules, which are separate files loaded on demand. Modules keep the kernel small, but a driver that the root disk needs must be available before the root is mounted. That is the reason for the initramfs in section 5.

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

#### Making a change permanent

To **make a change permanent**, edit `GRUB_CMDLINE_LINUX` in `/etc/default/grub`, run `update-grub` or `grub2-mkconfig`, reboot, and verify with `cat /proc/cmdline`.

On the RHEL family, use `grubby --update-kernel=ALL --args="..."`, and `--remove-args` to take them out.

Some cloud images have `/etc/default/grub.d/*.cfg` files that override yours, so check which file wins. Try a parameter on one boot first, and make it permanent only after the node comes up correctly.

### 5. The initial RAM filesystem (initramfs)

![initramfs: the bridge to the real root](/img/linux-v2/09-initramfs.jpg)

*Figure 1.14.5. Why initramfs exists, what it does, and when to rebuild it.*

In simple words, the initramfs is a small temporary root filesystem that holds the drivers needed to find the real root.

#### The chicken-and-egg problem

The kernel now faces a chicken-and-egg problem. To mount the real root filesystem, it needs a driver for the disk controller (NVMe, RAID, fibre-channel HBA) and the module for the filesystem.

It may also need to assemble RAID or LVM, unlock LUKS, or bring up the network for iSCSI or NFS. These are usually modules, and modules are files that live on the filesystem the kernel has not mounted yet. Compiling all of that into the kernel would make it huge.

#### How the initramfs solves it

So distributions ship a **generic kernel with most drivers as modules**, and they use an **initramfs** to bridge the gap. The initramfs is a small compressed **cpio archive**. The boot loader loads it into memory, and the kernel unpacks it as a **temporary root filesystem in RAM**, a tmpfs or rootfs.

The kernel then runs `/init` from it. The programs and modules inside do exactly what is needed to find, assemble, unlock and mount the real root. Then **`switch_root`** replaces the temporary root with the real one, and execs the real `init`.

The older "initrd" was a block-device image. The name `initrd` survives in file names and commands, but today it is an initramfs.

#### The tools for each family

The two families of distributions use different tools. Debian and Ubuntu use `initramfs-tools`, while RHEL, Fedora and SUSE use `dracut`. The table compares the commands for each.

| | Debian/Ubuntu: `initramfs-tools` | RHEL/Fedora/SUSE: `dracut` |
|---|---|---|
| Rebuild current | `sudo update-initramfs -u` | `sudo dracut -f` |
| Rebuild all/for a kernel | `update-initramfs -u -k all`, `-k 5.15.0-91-generic` | `dracut -f --regenerate-all`, `dracut -f /boot/initramfs-X.img X` |
| List contents | `lsinitramfs /boot/initrd.img-$(uname -r) \| less` | `lsinitrd /boot/initramfs-$(uname -r).img \| less` |
| Config | `/etc/initramfs-tools/{initramfs.conf,modules,hooks/,scripts/}` | `/etc/dracut.conf.d/*.conf` (`add_drivers+=" nvme "`, `omit_dracutmodules+=" plymouth "`) |
| Debug shell | `break=premount` (or `break=mount`, `break=bottom`) on the cmdline | `rd.break`, `rd.break=pre-mount`, `rd.shell`, `rd.debug`, `rd.break=cmdline` |

#### When you must rebuild

You must **rebuild the initramfs whenever something it needs changes**. Rebuild after you add a kernel module that boot needs, such as a storage driver or a NIC for netboot.

Rebuild after you change `mdadm.conf`, `crypttab` or LVM settings. Rebuild after you install or update the NVIDIA driver on systems that load it early, although DKMS hooks do this for you. Rebuild after you move the root to a new disk.

#### What goes wrong without a rebuild

Missing a rebuild causes familiar symptoms. The system boots on the old kernel but not the new one, the RAID array arrives as `md127`, or the boot drops you to an `(initramfs)` prompt.

#### A quick check

**A quick check:** `lsinitramfs /boot/initrd.img-$(uname -r) | grep -E 'nvme|raid|dm_|mlx|nfs'` shows whether the image holds the modules you expect, and you do not need to reboot to run it.

#### Host-only and generic images

Host-only and generic images matter for a golden image. `dracut` builds a small **host-only** image by default, which contains only the drivers of the machine that built it.

That is the wrong choice for a golden image that must boot on different hardware. Use `dracut --no-hostonly`, or set `hostonly="no"` in `dracut.conf.d`. In `initramfs-tools`, set `MODULES=most` to build a **generic** image.

#### Dropped to an initramfs shell

**Dropped to an initramfs shell.** The prompt reads `(initramfs)` or `dracut:/#`. The message on screen says which device was not found, so read it before you type anything.

The usual causes are a wrong `root=` UUID or a changed disk, a missing storage, RAID or LVM module, a LUKS passphrase that was never given, or a slow USB or network disk that needs `rootwait`.

From the shell, run `cat /proc/cmdline`, `ls /dev/disk/by-uuid`, `blkid`, `lsmod`, `dmesg | tail`, `modprobe nvme`, `mdadm --assemble --scan`, `lvm vgchange -ay` and `mount /dev/... /root`. Then type `exit` to continue the boot. Fix the cause, such as the parameter or the missing module, and rebuild the image.

### 6. `init`: the first user-space process

![PID 1 and boot targets](/img/linux-v2/10-pid1-targets.jpg)

*Figure 1.14.6. What PID 1 does, what happens if it dies, and the common targets.*

In simple words, `init` is the first program that runs as a normal user program, and it is the parent of everything else.

#### What the kernel asks of init

The kernel has one job left, and it is the smallest and most important one. It starts a single program, `/sbin/init`, or the program named by `init=`. If that fails, the kernel tries several standard locations. It panics if none of them works.

A kernel panic is the kernel's emergency stop. It halts the machine because it cannot continue safely.

#### Why init matters most

**`init` always has PID 1, and it is the only process the kernel watches. If it dies, the kernel panics.** That sentence explains a whole family of boot failures.

The duties of `init` are to set up the system, mount filesystems, start services, and **adopt and reap orphaned processes**, which section 1.8 covers. Adopt means taking in a child whose parent has died. Reap means collecting its exit status so it can leave the process table.

#### Which init you have

Today `/sbin/init` is almost always a link to **systemd**, which replaced the older **SysV init**. Check with `ps -p 1 -o comm=`.

#### systemd, in one screen

systemd treats everything as a **unit**: services, sockets, mounts, devices, timers, slices and **targets**. A unit is one thing that systemd manages.

A **target** groups units and replaces a runlevel (`systemctl get-default`, typically `multi-user.target`). Think of a target as a named goal, such as "the system is ready for logins".

Dependencies such as `Requires=`, `Wants=` and `After=` let systemd start units **in parallel**. Each service runs in its own **cgroup**, so every one of its processes is tracked and can be killed reliably. A cgroup is a Linux group that keeps a set of processes together.

Unit files live in `/etc/systemd/system` (yours, overrides the others), `/usr/lib/systemd/system` (packages) and `/run/systemd/system` (runtime). Leave `KillUserProcesses=no` in `logind.conf`, because `yes` would kill `tmux` sessions at logout. Chapter 1.15 covers systemd in full.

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

#### Boot time

**Boot time** can be analysed with `systemd-analyze blame` and `systemd-analyze critical-chain`. Large GPU servers spend minutes in firmware, doing memory training and option ROM scanning, before Linux starts at all. So measure boot end to end, from BMC power-on to SSH.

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

### Checkpoint questions (20)

<details>
<summary>1. List the seven stages of the Linux boot process from power-on to login prompt.</summary>

Firmware (`POST`, picks a boot device), boot loader (loads `vmlinuz` and `initramfs` with the kernel parameters), kernel (decompresses itself, initializes CPUs, memory and built-in drivers), `initramfs` (`/init` loads storage modules and mounts the real root read-only), `switch_root` and `/sbin/init` as `PID 1`, `systemd` (mounts `/etc/fstab`, starts services toward the default target), and finally `getty` and `sshd` accept logins.
</details>

<details>
<summary>2. What is inside the 512-byte Master Boot Record (MBR), why must BIOS boot loaders be multi-stage, and what is a BIOS boot partition?</summary>

The MBR holds `446` bytes of boot code, a `64`-byte partition table (four entries) and the 2-byte `0x55AA` signature. That code cannot hold a filesystem-aware loader, so stage 1 (`boot.img`) loads `core.img` from the gap after the MBR. On a GPT disk booted in legacy BIOS mode the GPT occupies that gap, so GRUB stores `core.img` in a dedicated 1–2 MiB `BIOS boot` partition.
</details>

<details>
<summary>3. How does UEFI boot differ from legacy BIOS boot, where is the ESP mounted, and how do you inspect or change UEFI boot order from Linux?</summary>

UEFI firmware reads GPT and FAT32 natively and runs `.efi` binaries from the **EFI System Partition (ESP)**, mounted at `/boot/efi` (for example `EFI/ubuntu/shimx64.efi` or the fallback `EFI/BOOT/BOOTX64.EFI`). Boot entries live in NVRAM. Inspect them with `efibootmgr -v`, reorder with `efibootmgr -o ...`, and set a one-time next boot with `efibootmgr -n 0003`.
</details>

<details>
<summary>4. How do you check whether a running Linux node booted in UEFI mode or legacy BIOS mode, and whether Secure Boot is enabled?</summary>

Run `[ -d /sys/firmware/efi ]`. That directory exists only when the machine booted through UEFI. To check Secure Boot, run `sudo mokutil --sb-state`, or `efibootmgr -v`.
</details>

<details>
<summary>5. Explain the UEFI Secure Boot chain (`shim` -> `GRUB` -> kernel -> modules) and why an unsigned NVIDIA driver (`nvidia.ko`) fails under Secure Boot.</summary>

The firmware verifies the Microsoft-signed `shimx64.efi`. Shim verifies `grubx64.efi` and the kernel against the distribution's key or an enrolled Machine Owner Key (`MOK`). With lockdown active, the kernel refuses unsigned out-of-tree DKMS modules such as `nvidia.ko` (`Required key not available`). Fixes: sign the modules with a MOK enrolled through `mokutil --import`, use vendor-signed driver packages, or disable Secure Boot.
</details>

<details>
<summary>6. Name six BIOS/UEFI firmware settings that must be verified on a production GPU server.</summary>

Virtualization (`VT-x`/`AMD-V`) and IOMMU (`VT-d`/`AMD-Vi`); Above-4G Decoding and Resizable BAR; `SR-IOV`; NUMA or Sub-NUMA Clustering mode; a High-Performance power profile (`C-states` and PCIe `ASPM` disabled); and serial console redirection (`115200 8N1`) with the PXE or UEFI boot order.
</details>

<details>
<summary>7. What are the two different meanings of `root` inside a GRUB 2 `menuentry`?</summary>

In `set root='hd0,gpt2'`, or in `search --fs-uuid --set=root ...`, `root` is GRUB's own working filesystem. GRUB looks there for `/boot/vmlinuz-*` and `/boot/initrd.img-*`. In `linux /boot/vmlinuz-... root=UUID=...`, `root=` is a Linux kernel command-line parameter. It tells the kernel and the initramfs which filesystem to mount as the Linux `/` directory.
</details>

<details>
<summary>8. Why must you never edit `/boot/grub/grub.cfg` directly, and what is the safe workflow on Ubuntu/Debian versus RHEL/Rocky?</summary>

A kernel package install or update overwrites it. Edit `/etc/default/grub` and `/etc/grub.d/`, then regenerate: `sudo update-grub` on Ubuntu and Debian, `sudo grub2-mkconfig -o /boot/grub2/grub.cfg` on RHEL or Rocky, or set kernel arguments with `grubby --update-kernel=ALL --args="..."`.
</details>

<details>
<summary>9. How do you recover from a `grub rescue>` prompt, and how do you reinstall GRUB from a live rescue ISO?</summary>

At `grub rescue>`, run `ls` to find the partition that holds `/boot/grub`, then `set root=(hd0,gpt2)` and `set prefix=(hd0,gpt2)/boot/grub`, then `insmod normal` and `normal`. For a permanent repair from a live ISO, mount root (plus `/boot` and `/boot/efi`) at `/mnt`, bind-mount `/dev`, `/proc`, `/sys` and `/run`, `chroot /mnt`, and run `grub-install` and `update-grub`.
</details>

<details>
<summary>10. Why does the kernel command line include `ro`, and how does `console=tty0 console=ttyS0,115200n8` decide which console is `/dev/console`?</summary>

`ro` mounts root read-only first so `fsck` can check it safely before `systemd` remounts it read-write. With several `console=` options the kernel prints to all of them, and the last one (`ttyS0,115200n8` here) becomes `/dev/console`, the primary console for `init` output and emergency shells.
</details>

<details>
<summary>11. What is the `initramfs`, how do you inspect and rebuild it on Ubuntu vs RHEL, and when is a rebuild mandatory?</summary>

A compressed `cpio` archive that the kernel unpacks into a temporary RAM root. `/init` loads the storage, RAID, LVM, LUKS and network drivers, mounts the real root and calls `switch_root`. Inspect it with `lsinitramfs` (Ubuntu) or `lsinitrd` (RHEL), rebuild with `update-initramfs -u` or `dracut -f`. Rebuild after changing `mdadm.conf`, `crypttab`, the LVM root layout, driver blacklists such as `nouveau`, or any boot-critical storage or network module.
</details>

<details>
<summary>12. What is the difference between a host-only `initramfs` and a generic `initramfs`, and which one is required for cluster golden images?</summary>

Host-only (the `dracut` default) bundles only the modules the building machine needs, so booting it on a node with a different NVMe or RAID controller fails with `Unable to mount root fs`. Generic (`dracut --no-hostonly`, or `MODULES=most` in `initramfs-tools`) includes all standard storage and network drivers. Cluster golden images need the generic kind.
</details>

<details>
<summary>13. Summarize SysV `init` runlevels (`0`–`6`), `/etc/inittab`, and `/etc/rc<N>.d/` `S`/`K` symlinks, and why `systemd` replaced them.</summary>

Runlevels `0` to `6` (`0` halt, `1` single-user, `3` multi-user, `5` graphical, `6` reboot), the default in `/etc/inittab`, sequential scripts in `/etc/init.d/` linked in `/etc/rc<N>.d/` as `S<NN>name` (start) or `K<NN>name` (kill). `systemd` replaced it with dependency-driven parallel startup, `cgroup` process tracking and unified units.
</details>

<details>
<summary>14. Why does a node hang for 90 seconds (`1min 30s`) at boot and drop into emergency mode after a disk change, and how do you fix and prevent it?</summary>

An `/etc/fstab` entry points to a `UUID` or device that no longer exists. `systemd` waits the default 90-second device timeout (`A start job is running for dev-disk-by-uuid-...`), then enters emergency mode. Fix: `mount -o remount,rw /` and correct or comment out the line. Prevent: `nofail,x-systemd.device-timeout=5s` on optional data mounts.
</details>

<details>
<summary>15. How do you reset a lost root password from the GRUB menu on Ubuntu and RHEL, and how do you secure a server against unauthorized console resets?</summary>

Ubuntu: append `init=/bin/bash` or `systemd.unit=rescue.target`, then `mount -o remount,rw /` and `passwd root`. RHEL: append `rd.break`, then `mount -o remount,rw /sysroot && chroot /sysroot`, `passwd root`, `touch /.autorelabel` for SELinux, and `exit` twice. Guard with BMC and physical console security, a GRUB password, a UEFI setup password and LUKS.
</details>

<details>
<summary>16. Trace the PXE network boot sequence across DHCP, TFTP/HTTP, and NFS-root.</summary>

The NIC's PXE firmware broadcasts `DHCPDISCOVER` with its architecture tag. The DHCP server replies with an IP, the `next-server` (TFTP server) and a `filename` (`pxelinux.0`, `grubnetx64.efi` or `ipxe.efi`). The firmware downloads and runs that loader over TFTP (UDP `69`), which fetches its config, `vmlinuz` and `initrd.img` over TFTP or HTTP and boots with `ip=dhcp root=/dev/nfs nfsroot=...`. The `initramfs` then configures the NIC through DHCP, mounts the NFS root read-only, overlays `tmpfs` on writable paths, and calls `switch_root`.
</details>

<details>
<summary>17. How does an ISC `dhcpd` server distinguish legacy BIOS PXE clients from UEFI PXE clients (RFC 4578)?</summary>

The PXE client sends option 60, `vendor-class-identifier`, and it starts with `PXEClient:Arch:XXXXX`. The code `00000` means legacy x86 BIOS, and for those clients the server returns `filename "pxelinux.0"`. The codes `00007` and `00009` mean x86_64 UEFI, and for those the server returns `filename "grubnetx64.efi"` or `"ipxe.efi"`.
</details>

<details>
<summary>18. What are three ways to collect the MAC addresses of 100 new cluster nodes without opening the server cases?</summary>

Query each node's BMC over IPMI or Redfish (`ipmitool lan print`); read the top-of-rack switch's forwarding table by port with `snmpwalk`; or power nodes on one at a time, `5 to 10 seconds` apart, while tailing the `DHCPDISCOVER` lines in the DHCP log.
</details>

<details>
<summary>19. Why must cluster node boots be staggered by at least `1 to 2 seconds`, and how should a shared NFS-root image handle writable directories and logs?</summary>

Simultaneous power-on causes an inrush surge that can trip rack PDUs, and simultaneous PXE boots flood the UDP-based DHCP and TFTP servers, which lack flow control (`PXE-E53`, TFTP timeouts). On a shared read-only NFS-root image, mount size-limited `tmpfs` on `/tmp`, `/var/run`, `/var/lock`, `/var/cache` and `/var/tmp`, forward logs to a central server, and assign hostnames from DHCP.
</details>

<details>
<summary>20. Before rebooting a GPU node after a kernel upgrade, what five checks verify that the node and its GPUs will come back online cleanly?</summary>

(1) `/boot` has free space and `vmlinuz-<new>` and `initrd.img-<new>` exist and are non-empty. (2) `dkms status` shows `nvidia.ko` and `mlx5_core.ko` built for `<new>`. (3) With Secure Boot on (`mokutil --sb-state`), the new modules are signed (`modinfo -F signer`). (4) `/etc/default/grub` and `grub.cfg` keep `iommu`, the `nouveau` blacklist and `console=ttyS0`, and the previous kernel stays as a fallback. (5) `findmnt --verify` passes on `/etc/fstab`.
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

#### The operating system in one picture

The kernel is the program that is always running. It manages the hardware and shares it among processes.

Linux uses a **monolithic kernel**, which means scheduling, memory management, filesystems, network protocols and device drivers all run together in one privileged program. Other designs exist. Microkernels keep very little inside the kernel, and unikernels compile the application and the kernel together. Linux's kernel is still extensible, through loadable modules (chapter 1.22).

Around the kernel sit **system libraries**. The C library, `libc`, wraps system calls in a friendlier interface. Programs normally reach the kernel through libraries, but they can also invoke system calls directly, as some language runtimes, such as Go's, do.

#### Kernel mode and user mode

If every program could run any instruction, one bad pointer could reach into another job's memory, or stop the disk controller halfway through a write. The CPU avoids that with two modes.

In **privileged mode** (kernel mode), every instruction and all the hardware are accessible. In **unprivileged mode** (user mode), a privileged instruction raises an exception. The kernel turns that exception into an error, typically "permission denied" or a crash. On x86 this is implemented with protection **rings**. Ring 0 is the kernel and ring 3 is user code.

Processes run in user mode. When a process needs privileged work, mainly I/O, it asks the kernel with a **system call**.

Switching between the two modes is a **mode switch**. Switching from one thread to another is a **context switch**, in which the CPU registers are swapped. Every system call causes a mode switch. Calls that block, such as waiting for disk or network, also cause a context switch. That lets another thread use the CPU while the first one waits.

Each switch costs a little time, so the kernel offers ways to avoid them on hot paths. Some "system calls", such as reading the clock, are served entirely in user space through the **vDSO**. **Kernel bypass** technologies (DPDK, RDMA verbs, GPUDirect) let user space talk to a device directly, which matters on GPU clusters. The Meltdown mitigation, kernel page-table isolation (KPTI), made mode switches more expensive on affected CPUs.

#### System calls

In simple words, a system call is the door a program uses to ask the kernel for something it cannot do on its own, such as reading a file.

A system call is a small, well-defined request to the kernel. There are hundreds of them. Each has a manual page in section 2, a simple interface, and an error code on failure.

Errors come back through `errno`, as `ENOENT` ("no such file or directory"), `EACCES`, `EINTR` and so on. These are the ones worth remembering.

| System call | What it does |
|---|---|
| `read`, `write` | Move bytes to or from a file descriptor (file, pipe, socket, device) |
| `open`/`openat`, `close` | Open and close a file, returning a **file descriptor** (a small integer) |
| `fork`, `clone` | Create a new process (or, with flags, a thread or a process in new namespaces) |
| `execve` (the `exec` family) | Replace the running program with a different one |
| `wait`/`waitpid` | Collect a child's exit status |
| `kill` | Send a signal |
| `ioctl` | A catch-all control call, used heavily by device drivers (the NVIDIA driver is driven mostly through `ioctl` on `/dev/nvidia*`) |
| `mmap`, `brk` | Map files or anonymous memory into the address space; grow the heap |
| `futex` | The kernel half of a user-space lock; blocked threads wait here |

#### Why ioctl matters

`ioctl` deserves a note. Instead of adding one new system call for every operation on every device, a driver exposes one file descriptor and a set of numbered `ioctl` commands. That is why `strace` on a CUDA program shows mostly `ioctl` calls on `/dev/nvidiactl` and `/dev/nvidia0`.

#### Interrupts, the clock and idle

In simple words, the hardware taps the kernel on the shoulder when it needs attention, and the kernel also keeps a regular heartbeat.

A **hardware interrupt** is a signal from a device, such as "disk request complete" or "packet arrived". It makes the CPU stop what it is doing, enter the kernel and run an **interrupt service routine**.

Driver work is split so that interrupts stay disabled for as short a time as possible. The **top half** acknowledges the device quickly. The **bottom half**, made of softirqs, tasklets and work queues, does the real processing later. The time between an interrupt arriving and its handler running is the **interrupt latency**, which matters for real-time work and for pinning GPU and NIC interrupts to the right cores.

The kernel also keeps a **clock tick**, a periodic timer interrupt commonly 250 times per second (`CONFIG_HZ`). Each tick updates the time, expires timers, accounts CPU usage and lets the scheduler preempt a running thread.

Ticks disturb applications slightly ("OS jitter"), so modern kernels are **tickless** when idle (`NO_HZ`) and can omit the tick for a CPU that runs a single task (`nohz_full`), a setting used on latency-sensitive nodes.

#### Preemption

**Preemption** is the ability to take the CPU away from something. User threads can always be preempted. Whether the kernel itself can be interrupted depends on a build option: none (best throughput, worst latency), **voluntary** (the common server default) or full (low latency, the `PREEMPT_RT` patch set). Check with `grep CONFIG_PREEMPT /boot/config-$(uname -r)`.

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

#### Threads

In simple words, a thread is one line of work inside a process, and a process can have several lines of work that share the same memory.

A **thread** is the unit the scheduler actually runs. Every process starts with one thread, the **main thread**, and it can create more.

Threads inside a process share the address space and the file descriptors, and each thread has its own stack and registers. Threads can communicate through shared memory, so a multithreaded program can use several cores without copying data between processes. The price is careful locking.

On Linux, threads and processes are both **tasks**: a thread is a process that shares resources with its siblings, created with `clone()` and sharing flags. `ps -eLf` shows threads. Each thread has a **TID**, and the main thread's TID equals the process's PID.

#### A PyTorch example

A PyTorch training job shows all three at once. The launcher starts one **process per GPU**. Each process has a **main thread** that runs the Python interpreter, plus extra **threads** for CUDA callbacks, NCCL and autograd. Each `DataLoader` with `num_workers=N` forks **N more processes** for data loading.

It uses processes rather than threads because Python's global interpreter lock limits CPU parallelism in threads.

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

#### Reading the load

When you read the load on a server, a few checks help.

- Compare it with the number of CPU threads (`nproc`). A load below that number means not all cores are busy. A load that stays above it means tasks are queuing.
- Because `D` tasks count, **a high load with idle CPUs means many tasks are stuck waiting for I/O**, not CPU contention. Look at `vmstat`'s `b` column and `wa`, and at `iostat`.
- A high load with a responsive system is often fine, because many short compute jobs share the cores. A high load with a sluggish system points to memory pressure and swapping (thrashing) or to I/O.
- Short-lived processes can start and exit between samples, so a busy build or web server may be under-reported.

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

#### Reading the ps columns

Add `w` (up to three times) to widen the command column. `VSZ` is the virtual size, and `RSS` is the resident set, which is the physical RAM the process holds right now. Chapter 1.17 explains the difference.

`TIME` is the CPU time the process has used so far, not the wall-clock time since it started. `STAT` is the process state from the table in section 2.

To inspect one process, give its PID, or use `ps u $$`, because `$$` expands to the PID of the current shell.

#### Threads in ps

To list threads inside a multithreaded process, pass `ps m` (BSD style) or `ps m -o pid,tid,command`. Lines with a dash (`-`) in the `PID` column are individual threads of the process above them. The `tid` column shows each thread's kernel Thread ID (`TID`).

#### `top`, `htop`, `atop`

In simple words, `top` is a live view that refreshes, so you can watch a machine change.

`top` keeps refreshing, so you can watch a machine change. Its header shows task counts (running, sleeping, stopped, zombie), a CPU line (`us`, `sy`, `ni`, `id`, `wa`, `st`) and memory and swap totals. Below it a live table of processes refreshes every few seconds. Keys are case-sensitive.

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

`top -b -n 1` is the batch form, which suits scripts. **`htop`** is friendlier (tree view with `F5`, and on a selected process `s` traces system calls and `l` lists open files). `atop` records history to disk.

Keep in mind that `top` and the tools below show CPU use as a percentage of **one core**. A multi-threaded process can therefore show 800%.

#### `pgrep`, `pidof`, `pstree`, `fuser`

These tools find processes by name, by tree, or by what they hold open.

```bash
pgrep -a python                 # PIDs and full command lines matching a name
pgrep -u alice -f 'train.py'    # match against the whole command line
pidof sshd
pstree -ap 1234                 # tree under a PID, with arguments and PIDs
fuser -v /dev/nvidia0           # which processes have this file open
fuser -vn tcp 8080              # which process is listening on TCP port 8080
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

#### Two classic cases

Two classic cases come up again and again.

The first is "**`df` shows the disk full but `du` cannot find the files**". A process still holds a deleted log open. `lsof +L1` finds it, and restarting that process frees the space.

The second is "**cannot unmount, device is busy**". Here `lsof` or `fuser -vm /mountpoint` shows who is inside. Run as root for complete output. `lsof` depends on kernel interfaces, so after a kernel and `lsof` update it may misbehave until you reboot into the new kernel.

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

#### Reading a trace

A successful `open` returns a **file descriptor**, a small integer. Descriptors 0, 1 and 2 are standard input, output and error, so the first new descriptor you see is usually 3.

A failure returns `-1`, followed by the error name and text, for example `openat(AT_FDCWD, "not_a_file", O_RDONLY) = -1 ENOENT (No such file or directory)`.

Missing files and wrong permissions (`EACCES`) are the most common reasons programs misbehave. So grepping a trace for `ENOENT` and `EACCES` solves a large share of mysteries, even for daemons.

#### Reading a hung process

A hung process shows which call it is stuck in, such as a `read` on a socket, a `futex` wait or a `connect`. That is half the diagnosis. `strace -p` on a hung training process quickly tells you whether it waits on the network or on a lock.

`strace` slows the target considerably, so use it on production processes with care. It needs permission to trace the target, which means being the owner or root, subject to `ptrace_scope`.

`ltrace` does the same job for **shared-library calls** rather than kernel calls. There are many more of those, so you should filter the output, or you will drown in it. It does not work on statically linked programs.

### 4. Signals

![Linux signals](/img/linux-v2/03-signals.jpg)

*Figure 1.8.2. The common signals, which can be caught, and the right order to stop a process.*

In simple words, a signal is a short notice that tells a process something has happened, and the process decides how to react.

A **signal** is a small, asynchronous notification sent to a process. It says that something happened and asks the process to react. Signals are the simplest form of inter-process communication. They carry almost no information, only which event occurred.

Ctrl-C and Ctrl-Z are both signals. Each sends the program a short message, and the program decides how to respond.

#### Who sends signals

The kernel sends some signals, for example after a bad memory access, when a child exits, or on Ctrl-C from the terminal. Other processes send signals with `kill`, and a process can send one to itself. A process may signal another process only if both have the same owner. Root may signal anyone.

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

#### What a killed process loses

A killed process gets no chance to clean up. That can leave lock files, half-written files and orphaned children. For GPU jobs it can also leave GPU memory that the driver must reclaim. A signal sent to a process in `D` state takes effect only when the process leaves that state.

#### Stopping is not ending

Stopping a process does not end it. `kill -STOP` freezes a process, which stays in memory and waits. `kill -CONT` lets it pick up where it left off.

Some processes choose a non-terminating response to `SIGTERM`, get wedged while handling the signal, or simply ignore it. A plain `kill` can therefore leave a process running. `SIGKILL` cannot be ignored, because the kernel ends the process and removes it from memory by force, so use it only as a last resort.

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

The `EXIT` pseudo-signal covers normal exits and error exits. `trap '' SIGHUP` ignores a signal, and `trap - SIGINT` restores the default.

There is one catch. A shell waiting on a foreground command defers its trap until that command finishes. So if you want the script to react promptly, start long-running children in the background and wait for them, as the script above does.

`exec` replaces the shell with the command, so signals go straight to it. Use `exec` as the last line of a container entrypoint script, so the real program receives `SIGTERM`. Section 10 has the details.

#### Core dumps

When a program dies from a signal marked "core" (`SIGSEGV`, `SIGABRT` and so on), the kernel can write its memory image to a **core file**. You analyse that file later with a debugger such as `gdb`.

Two settings control this. `ulimit -c` sets the core size limit, where 0 disables dumps. `/proc/sys/kernel/core_pattern` sets the path, or a pipe to a handler such as `systemd-coredump`. In that case you use `coredumpctl`.

Core files from large training processes can run to many gigabytes. For that reason clusters usually keep the limit at 0 and enable dumps on purpose, only when you are debugging a specific crash.

### 5. Shell job control

![Shell job control](/img/linux-v2/13-job-control.jpg)

*Figure 1.8.4. Foreground, background and stopped jobs, and how to keep a job alive after logout.*

In simple words, job control is how one terminal runs several commands, and how those commands react when you close the terminal.

You start a long command over SSH, the VPN hiccups, the session drops, and the job dies with the terminal. Or you press Ctrl-Z in front of a long task, and the shell says `Stopped`. Both events come from the same small mechanism.

#### Jobs, groups and sessions

An interactive shell lets you manage several commands from one terminal. A **job** is a pipeline that the shell started. The shell puts the job's processes into a **process group**, and groups belong to a **session** tied to the controlling terminal.

Exactly one process group is in the **foreground**. It receives keyboard signals such as Ctrl-C and Ctrl-Z, and it may read from the terminal. The others run in the **background**.

The table lists the commands you use to move jobs between these states.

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

#### Why closing the terminal kills jobs

Closing your terminal, or dropping your SSH session, sends the shell a `SIGHUP`. By default, for an interactive login shell (depending on `huponexit`), the shell forwards that signal to its jobs, and they terminate. This is the classic cause of "my job died when my VPN dropped".

#### Five remedies

You have five remedies, listed here in order of preference.

1. **Run it in `tmux` (or `screen`)** (chapters 1.5 and 1.29). The multiplexer owns the terminal, survives your disconnection and lets you reattach. It suits interactive work best.
2. **Submit it to the scheduler** (`sbatch`, a Kubernetes Job). This is the right answer for anything that matters on a cluster. The job is no longer a child of your login shell at all.
3. **`nohup` or `setsid`** for a quick one-off: `nohup ./run.sh > run.log 2>&1 &`. The process ignores `SIGHUP`, and its output goes to the file. Otherwise the output goes to `nohup.out`.
4. **`disown`** for a job you forgot to protect: `Ctrl-Z`, `bg`, `disown -h`.
5. **A systemd service or timer** for anything permanent (chapter 1.15).

#### Two details that catch people out

Two details catch people out.

A background job that tries to read the terminal gets `SIGTTIN` and is stopped. That is why `command &` for an interactive program shows "Stopped (tty input)".

Also, `command &` leaves the child attached to your shell's session. It is therefore *not* protected from `SIGHUP` unless you add `nohup` or `disown`. Pick the remedy before you start the job, not after the connection drops.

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

#### I/O priority

**I/O priority** is separate. Processes also queue for the disk, and `ionice` sets their class.

- **Idle** (`-c 3`) runs only when no one else needs the disk.
- **Best-effort** (`-c 2`) is the default. It has levels 0 to 7, and a lower number is more important.
- **Real-time** (`-c 1`) is served first and needs root.

The setting takes effect only with I/O schedulers that honour priorities, such as BFQ. On NVMe, the `none` or `mq-deadline` schedulers may ignore it.

For example `ionice -c 3 nice -n 19 rsync -a src/ dst/` is a polite background copy.

#### CPU affinity

**CPU affinity** restricts which cores a task may run on. That is central for NUMA-aware GPU feeding (chapters 1.17 and 1.28).

```bash
taskset -cp 1234                  # show the CPU list of a process
taskset -c 0-7 ./prog             # start restricted to cores 0..7
taskset -cp 8-15 1234             # change a running process
numactl --cpunodebind=1 --membind=1 python train.py   # bind CPU and memory to NUMA node 1
```

#### Real-time policies

Real-time scheduling policies, such as `chrt -f 50 cmd` (FIFO and round-robin), exist for latency-critical work. A runaway real-time task can starve the whole machine, though. So they are rare, and dangerous outside tuned systems.

On a shared node, lower the nice value of batch work before you reach for anything stronger.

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

#### Where limits are set

**Where limits are set persistently.** For login sessions, PAM reads `/etc/security/limits.conf` and `/etc/security/limits.d/*.conf`. Each line has the form `user_or_@group  soft|hard  item  value`, for example `* soft memlock unlimited`.

For **systemd services**, `limits.conf` does *not* apply. You set `LimitNOFILE=`, `LimitMEMLOCK=infinity` and so on in the unit (chapter 1.15).

For **containers**, the runtime sets the limits. You can pass them with `docker run --ulimit memlock=-1:-1`, and Kubernetes inherits them from the container runtime and node configuration.

For **Slurm jobs**, the limits propagate from the submitting environment unless `PropagateResourceLimits` says otherwise (chapter 6). A frequent bug looks like this. You raised `limits.conf`, but the job runs under a daemon, or under `sshd` with `UsePAM no`, that never reads it.

#### Per process, not per user

Limits apply per process, so they do not stop a user who runs many processes. For group-wide caps, use cgroups (section 9). Disk **quotas** are a separate, per-user filesystem mechanism (chapter 1.12). Before you raise a limit, check which layer actually sets it for the job.

### 8. First resource monitoring: CPU time, memory, I/O

![Reading CPU, memory and I/O numbers](/img/linux-v2/20-resource-numbers.jpg)

*Figure 1.8.9. First numbers to read for CPU, memory and I/O.*

In simple words, a process competes for three things, CPU, memory and I/O, and each monitoring tool answers one narrow question about them.

When a job that should take minutes takes most of the morning, the tools in this section each answer one narrow question about where the time went. Together they cover the three resources that processes compete for.

Those resources are **CPU, memory and I/O**. The kernel is a resource too, since it creates processes and talks to other processes. The default settings are sensible. Use these tools to understand what the kernel is doing, and tune only when a measurement shows a real problem. The method is covered in chapter 1.23.

#### Measuring CPU time: `time`

In simple words, `time` tells you whether a program was busy on the CPU or was waiting for something else.

```bash
time ls /usr/lib
# real  0m0.442s   elapsed wall-clock time
# user  0m0.052s   CPU time spent running the program's own code
# sys   0m0.091s   CPU time the kernel spent on its behalf (system calls)
```

When you run `time`, read `real` first. `real - (user + sys)` is the time a job spends **not on a CPU**. That is time waiting for disk, network, locks or the scheduler.

So when `real` is much larger than `user+sys`, the job is waiting. When `user+sys` is larger than `real`, the job used several cores.

Most shells have a built-in `time`. The external `/usr/bin/time -v command` prints much more, including peak resident memory, page faults, context switches and exit status.

```bash
/usr/bin/time -v python3 -c 'print(sum(range(10**7)))' 2>&1 | grep -E 'Elapsed|Maximum resident|faults|Voluntary|Involuntary|Exit'
```

#### Load averages with `uptime`

In simple words, `uptime` gives you three load numbers, one for the last minute, five minutes and fifteen minutes, so you can see whether a spike is new or long running.

`uptime` prints the load average over the last 1, 5 and 15 minutes, for example `load average: 0.08, 0.03, 0.01`.

On a one-core machine, a load near `1` means one process uses the CPU nearly all of the time (run `top` to find it). On a two-core machine, a load of `1` means only one core is busy, and `2` means both have just enough work.

A high load does not always mean trouble. If the system still responds well, leave it alone. If the load is high and the system drags, check memory. When memory runs short, the kernel can thrash, swapping pages to and from disk, and many processes wait for memory while staying ready to run. At that point memory, not the CPU, is the problem.

#### Memory in brief, and page faults

Chapter 1.17 is the full treatment. The CPU's **memory management unit (MMU)** translates **virtual addresses**, which processes use, into **physical addresses**, in units called **pages** (4 KiB normally). The kernel allocates pages **on demand**. When a program touches an address that is not mapped yet, the CPU raises a **page fault**, and the kernel fixes things up.

Two kinds of page fault matter here.

- A **minor page fault** happens when the page is already in RAM. Examples are shared library code that another process already loaded, or a newly allocated page. The kernel only has to update the mapping. This is cheap, and thousands per second are normal.
- A **major page fault** means the page must be read from **disk**. That covers program code on first execution, or memory that was swapped out. It is slow. A burst when a program first runs is normal. A continuous stream means memory pressure, when the kernel spends its time moving pages to and from swap (thrashing).

```bash
free -h                             # total, used, free, shared, buff/cache, available
grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree|Dirty' /proc/meminfo
ps -o pid,min_flt,maj_flt,rss,comm -p 1234
```

When you run `free`, read the **available** figure, not **free**. Linux deliberately uses spare RAM for the page cache and gives it back on demand, so a small "free" is normal.

A system is short of memory when *available* is small **and** it is swapping (`vmstat` `si`/`so`) or taking many major faults.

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

#### A healthy start looks different from a memory problem

When a big program starts, `free` drops and `bi` jumps as code pages are faulted in from disk, but `si` and `so` stay at `0` while RAM is sufficient.

Running out of memory looks different. Buffer and cache sizes shrink, then `so` starts to move, system time rises, and more processes stay blocked in `b`. Watch the trend across several lines of output, not one number.

#### I/O: `iostat`, `iotop`, `pidstat`, `sar`

In simple words, these tools show which disk is busy, which process is using it, and how the numbers looked in the past.

Many of these I/O tools are not installed by default. You get `iostat`, `pidstat`, `sar` and `mpstat` from the `sysstat` package, and `iotop` from its own package.

Without options, `iostat` shows averages since boot, with an `avg-cpu:` block and a `Device` block (`tps`, `kB_read/s`, `kB_wrtn/s`). Pass `-p ALL` to include partitions.

```bash
iostat -xz 2              # extended per-device stats every 2 s; -z hides idle devices
sudo iotop -oPa           # processes actually doing I/O, accumulated
pidstat -u -r -d -t 2     # CPU, memory, disk I/O, per thread, every 2 s
mpstat -P ALL 2           # per-core utilisation (spot one saturated core)
sar -u 1 5                # CPU; sar also records history (see below)
```

In `iostat -x`, `r/s` and `w/s` are requests per second, and `rkB/s` and `wkB/s` are throughput. `await` is the average time, in milliseconds, that a request spends queued and being serviced. It is the latency number to watch. `aqu-sz` is the average queue length.

`%util` is the fraction of time the device was busy. It is meaningful for a single spinning disk, but misleading for NVMe or for arrays that handle many requests in parallel.

`iotop` is a `top`-like display of I/O per thread. `pidstat` prints a scrolling trace over time, so you can watch a process move between CPU cores second by second.

**`sar`** is fed by a collector cron job or systemd timer, so you can look back: what was the CPU doing at 03:10 last night? Use `sar -u -f /var/log/sa/sa23`, or `sar -r` for memory.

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


### Checkpoint questions (20)

<details>
<summary>1. What are the main components of a Linux process, and how does a thread (`TID`) differ from a process (`PID`)?</summary>

A process has a virtual address space, one or more threads (each with its own stack and registers), a file descriptor table, credentials, a `cwd`, a `umask`, an environment, `rlimits`, signal dispositions, and a `PID` and `PPID`. Linux schedules both processes and threads as kernel tasks created with `clone()`. Threads share the address space and file descriptors. Separate processes are isolated.
</details>

<details>
<summary>2. What is the difference between a mode switch and a context switch, and how do `vDSO` and `KPTI` affect them?</summary>

A mode switch moves the CPU between user mode (ring 3) and kernel mode (ring 0) within the same thread, as in a non-blocking system call. A context switch saves one thread's registers and loads another's. The `vDSO` serves calls such as `clock_gettime` in user space, avoiding mode switches. `KPTI`, the Meltdown mitigation, adds page-table and TLB overhead to both kinds of switch.
</details>

<details>
<summary>3. Why does `fork()` use copy-on-write (CoW), and how do `fork()`, `execve()`, and `wait4()` work together?</summary>

The child shares the parent's physical pages, marked read-only after `fork()`, and a `4 KiB` page is copied only when one side writes to it. If the child calls `execve()` straight away, few pages are copied. When the child exits, the kernel sends `SIGCHLD` and the parent reaps the exit status with `wait4()`.
</details>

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
<summary>7. How do you view individual threads of a process with `ps` and `top`?</summary>

`ps -eLf` or `ps m -o pid,tid,command` (each thread under its `PID`, with `TID` or `LWP`). In `top`, press `H` for threads and `1` for per-CPU rows.
</details>

<details>
<summary>8. What information lives in `/proc/<pid>/status`, `/proc/<pid>/fd/`, `/proc/<pid>/limits`, and `/proc/<pid>/wchan`?</summary>

`status` shows state, UIDs, thread count, `VmRSS`, `VmSwap` and context switches. `fd/` holds a symlink for every open file descriptor. `limits` shows soft and hard `rlimits`. `wchan` (with `stack`) shows the kernel function where a sleeping task is blocked, so read those to see where a process is stuck.
</details>

<details>
<summary>9. Name three production problems solved immediately by `lsof` (`lsof +L1`, `lsof /dev/nvidia0`, `lsof -i :8080`).</summary>

`lsof +L1` finds deleted files that a running process still holds open, which explains a full disk that `df` reports but `du` does not. `lsof /dev/nvidia0` (or `fuser -v`) identifies every process holding a GPU. `lsof -i :8080` shows which process owns port `8080`.
</details>

<details>
<summary>10. How do you use `strace` to diagnose a failing binary versus a hung multi-process daemon?</summary>

For a failing command, run `strace -o /tmp/trace cmd`, then `grep -E 'ENOENT|EACCES' /tmp/trace` to find the open that returned `-1`. For a daemon that forks children, run `strace -f -o /tmp/trace -ff daemon`. Or attach to a hung process with `strace -p PID`. Either way you see which system call each child is blocked in, such as `futex`, `read` or `connect`.
</details>

<details>
<summary>11. Contrast `SIGTERM` (`15`), `SIGKILL` (`9`), `SIGHUP` (`1`), `SIGINT` (`2`), `SIGTSTP` (`20`), and `SIGSTOP` (`19`).</summary>

`SIGTERM` (`15`) is the default of `kill`, a catchable request to shut down cleanly. `SIGKILL` (`9`) cannot be caught and ends the process with no cleanup. `SIGHUP` (`1`) reports a terminal hangup, or tells daemons to reload. `SIGINT` (`2`) is Ctrl-C. `SIGTSTP` (`20`) is the catchable Ctrl-Z suspend, `SIGSTOP` (`19`) is an uncatchable suspend, and `SIGCONT` (`18`) resumes.
</details>

<details>
<summary>12. What happens to background jobs when your SSH session disconnects, and what are the five ways to keep work running?</summary>

When the SSH session closes, the login shell receives `SIGHUP` and forwards it to its child process groups. You can prevent the termination in five ways. Run inside `tmux` or `screen`. Submit a batch job through `sbatch` or Kubernetes. Start the command with `nohup cmd > out.log 2>&1 &` or `setsid`. Detach a running job with `disown -h %1`. Or run the work as a `systemd` service.
</details>

<details>
<summary>13. How do `nice`/`renice` (`-20` to `+19`) and `ionice` (`-c 1`, `-c 2`, `-c 3`) control CPU and disk priority?</summary>

`nice` and `renice` set CPU niceness from `-20` (highest priority, root only) to `+19` (most polite). `ionice` sets the block I/O class under schedulers such as BFQ: `-c 1` real-time (root), `-c 2` best-effort (levels `0` to `7`, default `4`), `-c 3` idle (runs only when nobody else wants the disk).
</details>

<details>
<summary>14. Why must `memlock` (`ulimit -l`) and `nofile` (`ulimit -n`) be raised on GPU compute nodes, and how do `limits.conf` and `systemd` differ?</summary>

RDMA and CUDA pinned host memory lock large buffers in RAM, so they need `memlock unlimited`. Distributed training opens thousands of sockets and shards, so it needs `nofile 65536` or more. PAM applies `limits.conf` only to login sessions. `systemd` services need `LimitMEMLOCK=infinity` and `LimitNOFILE=65536` in the unit.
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
<summary>17. How do `iostat -p ALL`, `iotop`, `pidstat -p PID 1`, and `sar` complement each other?</summary>

`iostat -p ALL` shows throughput and `await` per device and partition. `iotop` attributes live disk bandwidth to individual threads. `pidstat -p PID 1` prints a scrolling per-second history of one process. `sar` records historical counters under `/var/log/sa/`.
</details>

<details>
<summary>18. How does `cgroup v2` differ from `cgroup v1`, and what do `memory.max`, `cpu.max`, and `pids.max` enforce?</summary>

`cgroup v1` has a separate hierarchy per controller. `cgroup v2` has one unified hierarchy under `/sys/fs/cgroup/`, and each process sits in one leaf cgroup. Exceeding `memory.max` triggers reclaim and the cgroup OOM killer (`oom_kill` in `memory.events`, exit `137`). Exceeding `cpu.max` (`"50000 100000"` is `0.5` cores) throttles the group and raises `nr_throttled`. `pids.max` caps the number of tasks, and `fork()` fails at the limit.
</details>

<details>
<summary>19. Why does a Kubernetes pod whose entrypoint is `#!/bin/sh` followed by `python train.py` ignore `SIGTERM` for 30 seconds and die with `137`?</summary>

Kubernetes sends `SIGTERM` only to `PID 1` in the container. When `/bin/sh` is `PID 1`, it does not forward `SIGTERM` to the `python` child. After `terminationGracePeriodSeconds` (`30 s`), Kubernetes sends `SIGKILL`, which gives exit `137`. End the script with `exec python train.py` so that `python` becomes `PID 1`. Running under `tini` or `--init` also reaps any orphaned data-loader workers.
</details>

<details>
<summary>20. How do you configure a Slurm batch script to save a checkpoint automatically 3 minutes before the job's walltime expires?</summary>

Add `#SBATCH --signal=B:USR1@180`, so that Slurm sends `SIGUSR1` to the batch shell 180 seconds before the time limit. Register `trap 'kill -USR1 "$pid"; wait "$pid"' USR1`. Run `python train.py &`, then `wait "$pid"`. The shell then catches `SIGUSR1` at once and forwards it to the training process.
</details>
