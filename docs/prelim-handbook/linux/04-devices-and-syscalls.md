---
id: "ph-linux-04"
title: "Devices, /proc and system calls"
sidebar_label: "4. Devices and syscalls"
sidebar_position: 4
description: "Device files, sysfs, procfs, udev, and how a program runs: ELF, system calls, libraries and strace."
---

# Devices, /proc and system calls

## Interview quick pass

**Device model (30 sec).** Linux exposes devices through driver interfaces: `/dev` provides device nodes, `sysfs` exposes the kernel device hierarchy and attributes, `procfs` exposes process/kernel state, and udev reacts to device events to create stable names and permissions. Prefer persistent identifiers (UUID, WWN, by-id) over enumeration names such as `/dev/sdX`.

**Program-to-kernel path (30 sec).** A process normally calls a library API; the library issues a system call, which crosses into kernel mode and invokes the relevant subsystem/driver. Use `strace` to see system calls and errors, `ltrace` for dynamic-library calls, and `readelf`/ `ldd` to inspect ELF dependencies (do not run `ldd` on untrusted binaries).

**Useful commands:** `lsblk -o NAME,TYPE,SIZE,FSTYPE,UUID,MODEL`, `udevadm monitor --kernel --udev`, `udevadm info --query=all --name=/dev/...`, `lspci -nnk`, `lsmod`, `strace -f -ttT -p PID`.


## 1.10 Devices, udev, sysfs and procfs

### 1. Device files: hardware as files

![Device files, common /dev nodes and sysfs](/img/linux-prelims/46a-device-files-sysfs.jpg)

*Figure: block vs character devices, major/minor, common device files and sysfs.*


Think about what a program must do to talk to a hard disk. One option is to learn that disk's own protocol. The other is to open a file and write bytes to it. The second is the Unix way, and Linux follows it, which is why so much of this chapter looks familiar.

Unix exposes most hardware through the same file interface you use for ordinary files, and that is one of its oldest and most useful tricks. A device file lives in `/dev` and looks like any other file. You can list it, read it, write to it, and check who may use it. When you open it, though, the kernel hands your reads and writes to a device driver instead of a disk filesystem. The file is a doorway, and the driver is the room behind it.

The null device shows the idea in a single line:

```bash
echo blah > /dev/null      # the kernel's null driver accepts and discards the data
```

The data vanishes, and no error comes back. The null driver accepts everything and keeps nothing.

A device file is a convenience, and a big one. Any program that can read and write files can talk to many devices, and some devices work with ordinary tools such as `cat`, `dd` and `less`. A plain read and write interface cannot express everything a device can do, though. The rest goes through the `ioctl` system call, as the NVIDIA driver does, or through `sysfs` attributes.

#### Types and numbers

Run `ls -l` on a few device files and look at the first character of the mode. That one letter tells you what kind of file you have:

```text
brw-rw---- 1 root disk 8, 1 Sep  6 08:37 /dev/sda1
crw-rw-rw- 1 root root 1, 3 Sep  6 08:37 /dev/null
crw-rw-rw- 1 root root 195, 0 Sep 6 08:37 /dev/nvidia0
prw-r--r-- 1 root root    0 Mar  3 19:17 /run/fifo
srw-rw-rw- 1 root root    0 Dec 18 07:43 /dev/log
```

Four types appear in that output, and each one behaves differently. Disks use the block type. The GPU node `/dev/nvidia0` in the listing is a character device.

| First char | Type | Meaning |
|---|---|---|
| `b` | **Block device** | Data is accessed in fixed-size blocks, with random access by block number; the kernel can cache and reorder it. Disks, partitions, loop devices, device-mapper volumes. |
| `c` | **Character device** | A stream of bytes, no fixed size and no going back. Terminals, `/dev/null`, `/dev/random`, GPUs' control nodes, many drivers' `ioctl` interfaces. |
| `p` | Named pipe (FIFO) | Like a pipe, but with a name: another process is at the other end, not a driver. |
| `s` | Unix domain socket | An inter-process communication endpoint (`/dev/log`, `/run/docker.sock`). Usually found outside `/dev`. |

For block and character devices, the two numbers where a file size would normally be are the **major** and **minor** device numbers. For example, `8, 1` identifies `/dev/sda1`. Those two numbers, and not the file name, are how the kernel knows which device it is talking to.

The major number selects the driver, which is the device class. The minor number selects the instance within that driver. It helps to think of the major number as a building and the minor number as a room inside it. For a disk, minor 0 is the whole disk, and minors 1, 2 and so on are its partitions. A second disk gets a different major number or a different block of minors.

The file in `/dev` is only a labelled pointer. Its owner, group and permission bits decide who may use the device. You can see the loaded drivers and their major numbers in `/proc/devices`.

Network interfaces are the notable exception. `eth0`, `ens3` and `ib0` have no device file, so they are not in `/dev`. The kernel offers them through the socket API and netlink instead.

#### Naming: why enumeration order is a trap

Here is a story you will hear on almost every storage team. A server has three data disks, and the kernel names them `sda`, `sdb` and `sdc`. One morning `sdb` fails. The machine reboots, and the old `sdc` comes back as `sdb`. An `fstab` entry that said `/dev/sdb1` now mounts the wrong disk, or none at all.

Nothing broke inside the filesystem. The name moved. Traditional names such as `/dev/sda` and `/dev/sdb` are assigned in the order the kernel's drivers find devices. That order can change between boots, or after a disk is added or fails.

So never write `sdX` names in persistent configuration. Use stable identifiers instead. The filesystem UUID or label works well, as in `UUID=...`, which chapter 1.12 covers. An LVM or device-mapper name such as `/dev/mapper/vg-lv` also works. You can also use the persistent symbolic links that udev creates under `/dev/disk/`; section 6 explains them.

The same idea applies to network interfaces. Modern systems use predictable names such as `enp3s0`. GPUs need care too. The `nvidia0` and `nvidia1` indices can be reordered, so refer to a GPU by its UUID, which `nvidia-smi -L` prints, or by its PCI bus ID when it matters.

### 2. The common device files

A log line scrolls past with `nvme0n1p1` in it, and you need to know what it is before the next line arrives. Device names follow conventions, and learning them turns a wall of text into something you can read at a glance.

The table below is the lookup you will come back to. Once you see the pattern, you will rarely need it.

| Device file(s) | Meaning |
|---|---|
| `/dev/sd*` (`sda`, `sda1`) | SCSI/SATA/SAS/USB disks (`sd` = "SCSI disk" because the kernel talks SCSI to most storage). Letters per disk, numbers per partition. List with `lsscsi`, `lsblk`. |
| `/dev/nvme*` (`nvme0n1`, `nvme0n1p1`) | NVMe SSDs: controller `nvme0`, namespace `n1`, partition `p1`. List with `nvme list` (package `nvme-cli`) or `lsblk`. |
| `/dev/vd*`, `/dev/xvd*` | Virtio and Xen virtual disks in VMs. (On GCP and AWS you may see `nvme*` for persistent disks too.) |
| `/dev/dm-*`, `/dev/mapper/*` | Device-mapper block devices: LVM volumes, dm-crypt (LUKS), multipath, software RAID layers (chapter 1.13). |
| `/dev/md*` | Linux software RAID (`md`) arrays. |
| `/dev/loop*` | Loop devices: a file used as a block device (`losetup`; container image layers, snaps). |
| `/dev/sr*` | CD and DVD optical drives (`/dev/sr0`, `/dev/sr1`, read-only access; to write discs, user-space tools like `wodim` use the generic SCSI device `/dev/sg*`, section 7); older PATA optical drives may show up as `/dev/hd*`. |
| `/dev/hd*` | Old PATA (Parallel ATA) hard disks (`/dev/hda` primary master, `/dev/hdb` primary slave, `/dev/hdc` secondary master, `/dev/hdd` secondary slave on older kernels/hardware); if a modern SATA disk shows up as `hd*`, its controller is running in a slow legacy compatibility mode. |
| `/dev/tty*`, `/dev/pts/*`, `/dev/tty` | Terminals: `ttyN` (`tty1`, `tty2`, ...) virtual consoles, `pts/N` (`pts/0`, `pts/3`) pseudoterminals (every SSH or GUI terminal-emulator session), and `/dev/tty` (the controlling terminal of the current process). |
| `/dev/ttyS*`, `/dev/ttyUSB*`, `/dev/ttyACM*` | Serial ports and USB serial adapters: Windows `COM1` is `/dev/ttyS0` and `COM2` is `/dev/ttyS1`, while plug-in USB serial and modem/microcontroller adapters appear as `/dev/ttyUSB0`, `/dev/ttyACM0`, `/dev/ttyUSB1`, `/dev/ttyACM1` (BMC serial-over-LAN consoles, switch consoles, microcontrollers). Access usually requires the `dialout` group; talk with `screen /dev/ttyUSB0 115200`. |
| `/dev/null`, `/dev/zero` | Discard sink; endless zero bytes. |
| `/dev/random`, `/dev/urandom` | Kernel random number generator (on current kernels both are cryptographically secure and non-blocking once seeded; `getrandom()` is the preferred API). |
| `/dev/full` | Always reports "no space left" (testing). |
| `/dev/mem`, `/dev/kmem`, `/dev/port` | Raw memory and I/O ports; heavily restricted or absent for security. |
| `/dev/fuse` | The interface for user-space filesystems (SSHFS, rclone mount, containers' overlay helpers). |
| `/dev/kvm`, `/dev/vhost-*`, `/dev/vfio/*` | Hardware virtualisation and device-passthrough interfaces (virtualisation chapters). |
| `/dev/nvidia0 ... N`, `/dev/nvidiactl`, `/dev/nvidia-uvm`, `/dev/nvidia-uvm-tools`, `/dev/nvidia-modeset`, `/dev/nvidia-caps/*` | The NVIDIA driver's nodes: one per GPU, a control node, unified-memory nodes, mode-setting, and MIG/capability nodes. Created by the driver module and by `nvidia-modprobe`. |
| `/dev/infiniband/uverbs*`, `rdma_cm`, `umad*`, `issm*` | RDMA user-space verbs, connection manager and management datagram nodes used by InfiniBand/RoCE stacks and MPI/NCCL. |
| `/dev/gdrdrv` | GPUDirect RDMA helper device (when the module is loaded). |
| `/dev/shm`, `/dev/pts`, `/dev/mqueue` | Not devices: tmpfs/devpts/mqueue filesystems mounted under `/dev` (shared memory, pseudoterminals, POSIX message queues). Containers mount their own. |
| `/dev/disk/by-*`, `/dev/block/MAJ:MIN`, `/dev/char/MAJ:MIN` | udev-maintained symbolic links (section 6). |
| `/dev/stdin`, `/dev/stdout`, `/dev/stderr`, `/dev/fd/N` | Symbolic links into `/proc/self/fd`; how `<(command)` process substitution appears as a file name. |

### 4. sysfs: the kernel's device model as a tree

Open `/sys/class/net/eth0/speed` on a healthy server and you get a number. That number is the link speed, and no program had to ask the NIC for it. The kernel simply keeps the value in a file. This is sysfs, the second of our three windows into a Linux machine.

`/dev` lets programs use a device, but it says little about the device itself. **sysfs**, mounted at `/sys`, works differently. It is a virtual filesystem that exists only in memory, and the kernel uses it to expose its device model. Every device, bus, driver and class appears as a directory. Each **attribute** appears as a small file, usually holding one value. Programs are the main readers of sysfs, but you will read it by hand all the time.

Start reading at the top of the tree. Most of what you need lives under `/sys/devices`.

**`/sys/devices`** is the true tree, and it follows how hardware is attached. The SATA disk `/dev/sda` might live at `/sys/devices/pci0000:00/0000:00:17.0/ata3/host0/target0:0:0/0:0:0:0/block/sda`, or at `.../0000:00:1f.2/host0/target0:0:0/0:0:0:0/block/sda`.

That path is long on purpose. It tells you which PCI controller and which ATA or SCSI port the device sits on. Read it the way you read a postal address, from the wide part to the narrow part. The device is the room at the end of a chain of buses and ports.

Listing that directory with `ls` shows files and subdirectories such as `alignment_offset`, `bdi`, `capability`, `dev`, `device`, `discard_alignment`, `events`, `events_async`, `events_poll_msecs`, `ext_range`, `holders`, `inflight`, `power`, `queue`, `range`, `removable`, `ro`, `sda1`, `sda2`, `sda5`, `size`, `slaves`, `stat`, `subsystem`, `trace`, and `uevent`. Most of these files are meant for programs rather than people. For example, `cat dev` prints `8:0`, and `cat size` prints the disk's total 512-byte sector count.

Each partition, such as `sda1` or `sda2`, has its own subdirectory. That subdirectory holds its own `dev`, `partition`, `size`, `start`, `stat` and `uevent` files. The `/dev` file *uses* the device. The sysfs path *describes and manages* it.

**`/sys/bus`, `/sys/class` and `/sys/block`** are convenient views of the same tree. They are symbolic links into `/sys/devices`, organised by bus, by function and by block-ness. Run `ls -l /sys/block` to reveal the real paths behind the shortcuts.

The attribute files inside a device directory each answer one small question. The `dev` file gives the `MAJOR:MINOR` pair. `uevent` lists the event properties. `subsystem` links to the bus or class, and `driver` links to the bound driver. You will also find `power/`, `size`, and `queue/` for block devices, plus bus-specific files.

The table groups the useful attributes by area. Every path in it is relative to `/sys`.

| Path | What it tells you or lets you set |
|---|---|
| `block/sda/size`, `block/sda/queue/{rotational,scheduler,nr_requests,read_ahead_kb,max_sectors_kb}` | Size in 512-byte sectors; whether it is spinning; the I/O scheduler (writable: `echo none > .../scheduler`); queue tuning |
| `block/nvme0n1/device/{model,serial,firmware_rev,numa_node}` | NVMe identity and NUMA locality |
| `class/net/eth0/{address,mtu,speed,duplex,operstate,carrier,statistics/*}`, `class/net/eth0/device -> ../../../0000:3b:00.0` | Link state and counters; which PCI device the NIC is |
| `class/infiniband/mlx5_0/ports/1/{state,phys_state,rate,lid,sm_lid}` | InfiniBand port state ("4: ACTIVE"), link rate, LID |
| `bus/pci/devices/0000:3b:00.0/{vendor,device,class,subsystem_vendor,numa_node,local_cpulist,current_link_speed,current_link_width,max_link_speed,max_link_width,driver,iommu_group,enable,reset,remove,rescan}` | PCI identity, locality, **PCIe link training result**, bound driver, IOMMU group, hot-remove and reset |
| `bus/pci/devices/.../{sriov_totalvfs,sriov_numvfs,driver_override}` | SR-IOV virtual functions (writable); force a driver for passthrough |
| `bus/pci/rescan`, `bus/pci/devices/.../remove` | Re-enumerate the PCI bus after a hot-plug or reset; remove a device |
| `class/hwmon/hwmon*/{name,temp*_input,fan*_input,power*_input}`, `class/thermal/thermal_zone*/temp` | Sensor values (millidegrees for temperatures) |
| `devices/system/cpu/cpu*/{online,topology/*,cpufreq/*,cache/index*/}` | CPU hotplug, topology, frequency scaling governor, caches |
| `devices/system/node/node*/{cpulist,meminfo,distance,hugepages/*}` | **NUMA** topology: which CPUs and memory belong to each node, distances, hugepage pools |
| `kernel/mm/transparent_hugepage/{enabled,defrag}`, `kernel/mm/hugepages/*` | THP and hugepage controls (chapter 1.17) |
| `module/nvidia/parameters/*`, `module/*/version` | Module parameters and versions |
| `fs/cgroup/*` | cgroup v2 tree (chapter 1.18) |
| `firmware/dmi/*`, `class/dmi/id/{product_name,sys_vendor,bios_version,board_serial}` | Hardware identity (what `dmidecode` prints) |

The commands below read and write a few of these values. Each comment says what the value means.

```bash
cat /sys/block/sda/dev                                  # 8:0, the major:minor of /dev/sda
readlink -f /sys/block/sda                              # the real hardware path
cat /sys/bus/pci/devices/0000:3b:00.0/numa_node         # which NUMA node a PCI device (GPU/NIC) is on
cat /sys/class/net/eth0/speed /sys/class/net/eth0/operstate
cat /sys/bus/pci/devices/0000:3b:00.0/current_link_speed /sys/bus/pci/devices/0000:3b:00.0/max_link_width
echo none | sudo tee /sys/block/nvme0n1/queue/scheduler  # change I/O scheduler (not persistent)
```

**Changes made by writing to sysfs are not persistent.** They last until reboot, or until the device is reset. To make them persist, use udev rules (`ATTR{...}=...`), `systemd-tmpfiles` (`w /sys/...`), kernel command-line options, or module parameters in `/etc/modprobe.d/`.

Decide how each sysfs change will persist before you make it, because a plain write is lost at the next reboot.

### 5. procfs and `sysctl`

![procfs, sysctl, hardware inventory and driver binding](/img/linux-prelims/47a-procfs-inventory-drivers.jpg)

*Figure: procfs and sysctl, PCI/USB/CPU inventory tools, driver bind/unbind and rescans.*

Where do you look for a machine's pulse? The load average, the memory counters, the interrupts each CPU is serving. All of that lives in `/proc`, the third window, and much of it changes every second.

`/proc` is the older virtual filesystem of the two. It began with process information and later grew to hold everything else. The numeric directories hold per-process information, which chapter 1.8 covers. The rest of `/proc` holds system-wide state, as the table shows.

| Path | Contents |
|---|---|
| `/proc/cpuinfo` | Per-CPU model, flags, frequency (`lscpu` formats it) |
| `/proc/meminfo`, `/proc/vmstat`, `/proc/buddyinfo`, `/proc/slabinfo`, `/proc/pagetypeinfo` | Memory statistics (chapter 1.17) |
| `/proc/loadavg`, `/proc/uptime`, `/proc/stat`, `/proc/pressure/*` | Load, uptime, CPU time counters, PSI |
| `/proc/interrupts`, `/proc/softirqs`, `/proc/irq/N/smp_affinity{,_list}` | Interrupt counts per CPU; **interrupt-to-core affinity** (set a mask to pin a NIC or GPU interrupt) |
| `/proc/devices`, `/proc/misc`, `/proc/partitions`, `/proc/diskstats` | Registered major numbers, partitions, disk counters |
| `/proc/modules` (= `lsmod`), `/proc/kallsyms`, `/proc/driver/nvidia/*` | Modules; symbols; NVIDIA driver version and per-GPU information (`/proc/driver/nvidia/version`, `gpus/*/information`) |
| `/proc/mounts`, `/proc/self/mountinfo` | Mounted filesystems |
| `/proc/net/*` | Network tables (`dev`, `tcp`, `route`, `arp`, `snmp`) |
| `/proc/cmdline`, `/proc/version`, `/proc/config.gz` | Kernel command line; version; build configuration (if enabled) |
| `/proc/sys/` | **Tunable kernel parameters**, one file per value |

#### `/proc/sys` and `sysctl`

Everything under `/proc/sys` is a live kernel setting. There is no configuration file here, only the values the kernel is using right now. You read one with `cat`, and you change it by writing to it:

```bash
cat /proc/sys/net/ipv4/ip_forward
echo 1 | sudo tee /proc/sys/net/ipv4/ip_forward      # immediate, lost at reboot
```

The **`sysctl`** command shows the same tree with dots in place of slashes. The path is relative to `/proc/sys`:

```bash
sysctl net.ipv4.ip_forward                  # read
sudo sysctl -w net.ipv4.ip_forward=1        # write (runtime only)
sysctl -a | grep -i hugepages               # search all parameters
sysctl vm.swappiness vm.dirty_ratio kernel.pid_max fs.file-max net.core.rmem_max
sudo sysctl --system                        # apply all configuration files now
```

**Persistence.** A write to the live tree is lost at the next reboot, so put settings in `/etc/sysctl.conf`, or preferably in files named `/etc/sysctl.d/NN-name.conf`. The `systemd-sysctl` service applies them at boot. Later files override earlier ones. Vendor defaults live in `/usr/lib/sysctl.d/`:

```text
# /etc/sysctl.d/90-gpu-node.conf
vm.swappiness = 1
vm.max_map_count = 1048576
kernel.numa_balancing = 0
net.core.rmem_max = 268435456
net.core.wmem_max = 268435456
```

Parameters fall into groups. `kernel.*` covers pid_max, panic behaviour, `kernel.yama.ptrace_scope` and `kernel.core_pattern`. `vm.*` covers swappiness, dirty ratios, overcommit, `nr_hugepages` and `max_map_count`. `net.*` covers buffers, congestion control, forwarding and conntrack. `fs.*` covers `file-max` and `inotify.max_user_watches`. `dev.*` is the last group.

Change **one thing at a time**, and have a measurable reason for each change. Remember that some values only take effect on new connections or processes. A few settings depend on a module being loaded. For example, `net.bridge.*` needs `br_netfilter`. Without that module, a boot-time sysctl can fail silently. Tuned values for GPU and HPC nodes appear in chapters 1.22 and 1.28.

Before you change a parameter, write down why you are changing it and what the value was before.

### 6. udev: from hardware events to device files

![Device files, sysfs, procfs and udev: event flow, rules, udevadm, lspci, lsusb and driver binding](/img/linux-prelims/22-device-files-udev.jpg)

*Figure: device files in /dev, sysfs and procfs, udev event flow and rules, hardware inventory and driver binding.*

#### The problem and the design

Plug in a USB drive and watch what happens next. The kernel notices the new hardware, but it does not decide what the device should be called, who may open it, or which extra names should point at it. Those are policy decisions, and policy does not belong in the kernel.

So the kernel emits an event, and a user-space daemon does the rest. That daemon is `systemd-udevd` (historically `udevd`). It reads the event, applies a set of rules, and leaves the device in its final state.

There is a bootstrap problem. Device files are needed very early in boot, but udev itself needs some device files to start. The answer is devtmpfs, an in-memory filesystem mounted on `/dev` early in boot. The kernel creates a node there for every device it discovers. Those nodes default to `root:root` ownership and mode 0600 or 0660.

The kernel also notifies udev. udev does not create the nodes. It adjusts them by setting owner, group and mode. It also creates extra symbolic links, imports properties and runs actions.

When you read the diagram, start at the top and work down. The hardware and the kernel act first. udev and its rules then decide the final state of the node. Subscribers react last.

The kernel event is a **uevent**. It is a set of `KEY=value` properties, for example:

```text
ACTION=add
DEVPATH=/devices/pci0000:00/0000:00:1a.0/usb1/1-1/1-1.2/1-1.2:1.0/host4/target4:0:0/4:0:0:3/block/sde
DEVTYPE=disk
MAJOR=8
MINOR=64
SEQNUM=2752
SUBSYSTEM=block
```

`ACTION` is `add`, `remove`, `change`, `bind`, `unbind`, `move`, `online` or `offline`. A `change` event is how media changes, resizes and many driver state changes are announced.

#### Rules

Rules files end in `.rules`, and udev reads them from three places. The first is `/usr/lib/udev/rules.d/` (older systems use `/lib/udev/rules.d/`), which holds the vendor defaults. The second is `/etc/udev/rules.d/`, which holds administrator rules and overrides. A file there with the same name as a vendor file masks that vendor file. The third is `/run/udev/rules.d/`.

udev merges all the files and processes them in lexical order of file name. That is why the files carry numeric prefixes, such as `60-persistent-storage.rules`, `70-uaccess.rules` and `99-local.rules`. A lower number runs first, so a higher number gets the last word.

Within that order, udev matches each event against every rule from start to finish. Unlike a firewall, it does not stop at the first match, except where a rule uses `GOTO` or the `:=` operator. Every matching rule can add to the state of the event.

A rule is one line of comma-separated **matches** and **assignments**. The matches ask a question about the device, and the assignments decide what happens to it. Matches use `==` for equal and `!=` for not equal. Assignments use `=` to set a value, which replaces earlier values. They use `+=` to add a value, and `:=` to set a value and forbid later changes. The right-hand side may use shell-style patterns: `*`, `?`, `[ ]` and `|` for alternatives.

Common **match keys**:

| Key | Matches |
|---|---|
| `ACTION` | `add`, `remove`, `change` ... |
| `KERNEL` | The kernel's device name (`sd*`, `nvme[0-9]n[0-9]`, `loop*`) |
| `SUBSYSTEM`, `SUBSYSTEMS` | The device's subsystem; `SUBSYSTEMS` also checks parents |
| `DRIVER`, `DRIVERS` | The driver bound to it (or a parent) |
| `ATTR{name}`, `ATTRS{name}` | A sysfs attribute of the device (or of any parent, for `ATTRS`) |
| `ENV{key}` | A property of the event (including those imported by other rules) |
| `TAG`, `TEST{...}` | A tag; whether a file exists |
| `PROGRAM`, `RESULT` | Run a program and match its output |

Each key tests one property of the event or the device. `ATTR` reads a sysfs value on the device itself. `ATTRS` also checks the parent devices, which is why it is the key you usually want when you match on hardware.

Assignments do the work. `NAME` applies only to network devices, because the kernel names device nodes itself. `SYMLINK+=` adds extra names. `OWNER`, `GROUP` and `MODE` set permissions. `TAG+=` adds a tag. `ENV{key}=` sets a property. `ATTR{name}=` writes a sysfs attribute. `RUN+=` runs a program after processing. `IMPORT{program}=` runs a program and imports its `KEY=value` output as properties. `GOTO` and `LABEL` jump within the file, and `OPTIONS+=` sets options.

Right-hand strings can use substitutions. `%k` gives the kernel name, `%n` the device number, `%p` the device path, and `%M` and `%m` the major and minor numbers. `$attr{file}` or `%s{file}` reads a sysfs attribute. `$env{key}` or `%E{key}` reads a property. `$major`, `$minor`, `$result`, `$parent`, `$devnode` and `$name` are also available. Write `%%` or `$$` for a literal `%` or `$`.

**Reading a vendor rule.** The default persistent-name rules identify a disk and create `by-id` links. Here is a simplified version:

```text
# 60-persistent-storage.rules (simplified)
# 1. Ask ata_id for the serial number of whole ATA disks, import the answer as properties:
KERNEL=="sd*[!0-9]|sr*", ENV{ID_SERIAL}!="?*", SUBSYSTEMS=="scsi", ATTRS{vendor}=="ATA", IMPORT{program}="ata_id --export $devnode"
# 2. Once ID_SERIAL is set, create the by-id symlink:
KERNEL=="sd*|sr*", ENV{DEVTYPE}=="disk", ENV{ID_SERIAL}=="?*", SYMLINK+="disk/by-id/$env{ID_BUS}-$env{ID_SERIAL}"
```

Rule 1 matches a whole-disk device. Its name starts with `sd` and has letters but no digit. It has no `ID_SERIAL` yet, because `!="?*"` means not set. It must be an ATA device behind the SCSI layer.

The rule then runs `IMPORT{program}="ata_id --export $devnode"`, or `$tempnode`. Running `/lib/udev/ata_id --export /dev/sda` on the command line prints `ID_TYPE=disk`, `ID_MODEL=WDC_WD3200AAJS-...`, `ID_SERIAL=WDC_WD3200AAJS-_WD-WMAV2FU80671`, `ID_REVISION=01.03A01`, and `ID_BUS=ata`.

Rule 2 matches any disk that has `ID_SERIAL` set. It then adds a symlink, `SYMLINK+="disk/by-id/$env{ID_BUS}-$env{ID_SERIAL}"`. The result is `/dev/disk/by-id/scsi-SATA_WDC_WD3200AAJS-_WD-WMAV2FU80671 -> ../../sda`. The partition gets a link too, ending in `-part1 -> ../../sda1`. This match, import, then act pattern repeats throughout the udev rule set.

You may wonder how to tell a conditional from a directive. Conditionals use two equal signs (`==`) or a bang followed by an equal sign (`!=`). Directives use a single equal sign (`=`), a plus and an equal sign (`+=`), or a colon and an equal sign (`:=`).

#### `udevadm` and device monitoring (*How Linux Works* Sections 3.5.3–3.5.4)

`udevadm` is the tool for inspecting and debugging udev. It answers a different question on each of its subcommands, and the table below lines them up.

| Command | Use |
|---|---|
| `udevadm info --query=all --name=/dev/sda` (or `-p /sys/block/sda`) | Everything udev knows: `P:` sysfs path, `N:` node name, `S:` symlinks, `E:` properties. Add `-a` (`--attribute-walk`) to list the device's sysfs attributes and its parents' (the values you can match with `ATTRS{}`). |
| `udevadm monitor` | Watch events live (insert/remove devices). Shows `KERNEL` (from the kernel) and `UDEV` (after processing) lines; use `--kernel`, `--udev`, `--property`, `--subsystem-match=scsi`. |
| `udevadm test /sys/block/sda` | Simulate processing a device and print which rules ran and what they did. (`udevadm test-builtin` for built-in helpers.) |
| `udevadm trigger [--action=add\|change] [--subsystem-match=... --attr-match=...]` | Replay events for existing devices (apply new rules). |
| `udevadm control --reload` / `--log-level=debug` | Reload rules; raise logging. |
| `udevadm settle` | Wait until all queued events have been processed (use in scripts after triggering). |

The commands below run on a disposable VM. Each line marked `` has not been run on hardware yet.

```bash
udevadm info --query=property --name=/dev/nvme0n1 | grep -E 'ID_MODEL|ID_SERIAL|ID_PATH'
udevadm info -a -n /dev/ttyUSB0 | grep -E 'ATTRS\{(idVendor|idProduct|serial)\}'
sudo udevadm monitor --udev --subsystem-match=block     # then plug/attach a disk in another window
udevadm monitor --kernel --subsystem-match=scsi         # filter for kernel SCSI uevents only
```

When you run `udevadm monitor` and insert a USB flash drive (*How Linux Works* Section 3.5.3), you see two waves of lines. They tell the story of the device in the order it happens.

The first wave is `KERNEL[658299.569485] add /devices/pci0000:00/... (usb)`, then `(scsi)` and `(block)`. These appear as the kernel's drivers discover the device. The second wave is `UDEV  [658300.625456] add /devices/pci0000:00/... (block)`. It appears after `systemd-udevd` finishes the matching rules and creates the `/dev/disk/by-*` symlinks. You can filter the events with `--kernel`, `--udev`, `--property`, or `--subsystem-match=scsi`.

#### Persistent device names under `/dev/disk`

udev creates these links for block devices, and they are the names you want in scripts and in `fstab` when you must refer to a device by path. A filesystem UUID is usually the best choice of all.

Each directory answers a different question, so pick the one that matches the question you have:

| Directory | Names by | Use |
|---|---|---|
| `/dev/disk/by-id/` | Bus, vendor, model, serial (`nvme-Samsung_SSD_..._S4EV...`, `wwn-0x500...`) | Identify a **physical** drive wherever it is plugged in; essential in RAID and replacement procedures |
| `/dev/disk/by-path/` | Hardware path (PCI slot and port) | Identify a **slot**; stable when you swap a drive in the same slot |
| `/dev/disk/by-uuid/` | Filesystem UUID | The recommended `fstab` key |
| `/dev/disk/by-label/`, `by-partuuid/`, `by-partlabel/` | Filesystem label; GPT partition UUID or name | Friendly alternatives |

`lsblk -o NAME,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINT` shows several of these at once, and `blkid` prints UUIDs and types.

### 8. Hardware inventory: PCI, USB, CPU, memory, firmware

Someone hands you a node and asks a simple question: what is in this machine? You have ten minutes and no documentation. The tools in this section answer that question, and they answer it in a form you can compare across hundreds of nodes. The table lists them, and each row answers a different question. Start from the question you have.

| Tool | Shows |
|---|---|
| `lspci` / `lspci -nn` / `lspci -tv` / `lspci -vvv -s 3b:00.0` | PCI devices; vendor:device IDs (`[10de:2330]` is NVIDIA); the **tree** with bridges and switches; the verbose view with **capabilities and link status** (`LnkCap`, `LnkSta`, `Speed 16GT/s, Width x16`), **AER** (advanced error reporting) counters, `Kernel driver in use`, `Kernel modules` |
| `lsusb`, `lsusb -t` | USB devices and the USB tree |
| `lscpu`, `lscpu -e` | CPU model, sockets, cores, threads, **NUMA nodes and which CPUs are in each**, caches, flags, virtualisation support |
| `numactl -H` / `lstopo` (from `hwloc`) | NUMA distances and the **full topology** (cores, caches, memory, PCI devices, GPUs, NICs); `lstopo --of ascii/png` |
| `free -h`, `dmidecode -t memory` | Memory sizes; DIMM slots, speeds, serial numbers |
| `lsblk`, `lsscsi`, `nvme list`, `smartctl` | Storage |
| `ip -br link`, `ethtool -i eth0`, `ethtool eth0`, `ibstat`, `ibv_devinfo`, `rdma link` | NICs, driver and firmware versions, link speed; InfiniBand/RoCE |
| `dmidecode`, `lshw -short`, `/sys/class/dmi/id/*` | Firmware (SMBIOS/DMI) tables: manufacturer, product, serials, BIOS version, slots; a complete hardware listing |
| `ipmitool`, `redfishtool`/BMC web interface | Out-of-band hardware data (BMC chapters in Part 6/8) |
| `nvidia-smi`, `nvidia-smi -L`, `nvidia-smi topo -m`, `nvidia-smi -q` | GPUs, UUIDs, driver and CUDA versions, **topology matrix**, ECC, clocks, power, throttle reasons |
| `dmesg`, `journalctl -k`, `journalctl -k -b -1` | The **kernel ring buffer**: driver messages from boot and from hot events (the first place to look when hardware misbehaves); `-b -1` is the previous boot |

The commands below pull the most common facts from a node. Each one is a quick check you can run on its own.

```bash
lspci -nn | grep -iE 'nvidia|mellanox|infiniband|ethernet|non-volatile'
lspci -tv | head -60                                     # the PCIe tree
sudo lspci -vvv -s 3b:00.0 | grep -E 'LnkCap|LnkSta|Kernel driver|NUMA|AER'
lscpu | grep -E 'Model name|Socket|NUMA|Thread|Core'
sudo dmidecode -s system-product-name; sudo dmidecode -s bios-version
sudo dmesg --level=err,warn | tail -40
nvidia-smi topo -m
```

**Reading `nvidia-smi topo -m`.** The matrix shows how each pair of GPUs and NICs is connected. `NV#` means that many NVLink lanes, and it is the fastest path. `PIX` means at most one PCIe bridge. `PXB` means several PCIe bridges with no host bridge. `PHB` means a path through a PCIe host bridge, which is a route via the CPU. `NODE` means across the interconnect within a NUMA node. `SYS` means across the inter-socket link, the slowest path. `X` marks the device itself.

The matrix also lists each device's **CPU affinity** and **NUMA affinity**. Communication libraries use this information to choose paths, and you use it to place processes. Chapters 1.17 and 1.28, along with the NCCL chapters, cover this in depth.

Before you place a process, check the matrix, so the job uses the fastest path between its GPUs and NICs.

### 9. Drivers, binding and rescans

Every device in a machine needs code that understands it. That code is the driver, and the kernel has to decide which driver owns which device, often within milliseconds of boot.

A **driver** claims a device by matching the device's ID tables. Those tables might hold a PCI vendor and device pair, a USB class, or a device-tree compatible string. The kernel's **modalias** mechanism lets udev load the right module automatically. When a device appears, its uevent carries a `MODALIAS` value, and udev runs `modprobe` for it. Look at each piece on a real system:

```bash
cat /sys/bus/pci/devices/0000:3b:00.0/modalias           # pci:v000010DEd00002330sv...
readlink /sys/bus/pci/devices/0000:3b:00.0/driver        # the bound driver, e.g. .../drivers/nvidia
lsmod | grep -E '^nvidia|^mlx5|^ib_'                     # loaded modules (chapter 1.22)
modinfo mlx5_core | head                                 # what a module is, its parameters and aliases
ls /sys/bus/pci/drivers/nvidia                           # devices bound to that driver
```

You can bind and unbind drivers through sysfs. This is how **VFIO passthrough** and driver swaps work, and the virtualisation chapters cover them. The exact values must be checked for your kernel.

Never do this to a device your system is using. The sequence below is illustrative only:

```bash
# detach a PCI device from its driver and hand it to vfio-pci (illustrative; run only on a device you can spare)
echo 0000:3b:00.0 | sudo tee /sys/bus/pci/devices/0000:3b:00.0/driver/unbind
echo vfio-pci     | sudo tee /sys/bus/pci/devices/0000:3b:00.0/driver_override
echo 0000:3b:00.0 | sudo tee /sys/bus/pci/drivers_probe
```

Other operations belong to the same family. `echo 1 > .../remove` followed by `echo 1 > /sys/bus/pci/rescan` re-enumerates the bus after a surprise removal. `echo 1 > .../reset` performs a function-level reset. `echo N > .../sriov_numvfs` creates N virtual functions, as the SR-IOV chapters describe. **Hot-removing or resetting a device with processes using it hangs or crashes those processes.**

Drain the node before you run any of these operations.

### How it fails

Use this list when something breaks. Find the symptom you are seeing, read the cause it names, and check that cause before you change anything. Pattern matching is the fastest route to a diagnosis, and it is also the fastest route to the wrong one if you skip the check.

1. **A disk name changed after reboot, and `fstab` mounted the wrong disk.** The `sdX` names depend on order. Use UUIDs, labels, `by-id` links or LVM names instead.
2. **`/dev/nvidia*` is missing, or it exists but `nvidia-smi` fails.** The module may not be loaded, or it may have failed. Secure boot, a kernel and driver mismatch, or a missing DKMS build can cause that. The nodes may not have been created, or the driver and library versions may disagree. Check `lsmod`, `dmesg`, `ls -l /dev/nvidia*` and `journalctl -k`.
3. **The GPU is visible on the host but invisible in the container.** The runtime may not be configured, because the toolkit is missing. The device nodes may not have been injected, or the device cgroup may deny them. The user may also lack permission on the node.
4. **A udev rule does nothing.** The rule may not match, so check it with `udevadm info -a` and `udevadm test`. The prefix order may be wrong, which lets a later vendor rule override yours. There may be a syntax error. The rules may not have been reloaded, or the events may not have been retriggered. The device may also have been created before the rule existed, in which case run `udevadm trigger`.
5. **Permissions reset to 0660 after a driver reload or reboot.** The cause is a `chmod` where a udev rule belongs.
6. **`dd` overwrote the wrong device.** `dd` asks for no confirmation, so you must check the target first. Check `lsblk`, use `by-id` paths, and write to files first.
7. **NIC names change after you add a card or update firmware.** Predictable naming depends on the slot or the firmware index. For critical interfaces, pin the name by MAC address with a `.link` file.
8. **A PCIe device runs at reduced width or speed.** Reseat the card or riser, check the BIOS lane configuration, and update the firmware. Compare the result against `max_link_*`.
9. **The GPU fell off the bus, or it reports Xid 79 or Xid 48/63/64 ECC events.** The cause is a hardware, power or thermal issue. Check `dmesg`, cooling and power, run diagnostics, then reset or RMA the card. The GPU health chapters cover this.
10. **Sysctl or sysfs tuning disappears after reboot.** Writes to `/proc/sys` and `/sys` last only until reboot. To keep them, add a file under `/etc/sysctl.d/*.conf`, a udev rule, a tmpfiles entry, a kernel command-line option or a module option.
11. **A boot-time sysctl is not applied.** The parameter belongs to a module that is not loaded yet when `systemd-sysctl` runs. Load the module early through `/etc/modules-load.d/`, or apply the setting from a unit that runs after the module loads.
12. **A script hangs while reading a device or `/sys` file.** Some attributes block on a broken device. Wrap such probes with `timeout`, so you do not wait on them forever.
13. **Device nodes appear, but the right driver does not bind.** The module may be missing from the initramfs, or a blacklist entry may block it. Firmware may be missing too, so check `dmesg | grep -i firmware`. Chapters 1.14 and 1.22 cover this.
14. **`udevadm settle` times out during boot or in scripts.** A rule may run a slow program, or a device may keep generating events. When you see it, check `udevadm monitor` and the udev journal, `journalctl -u systemd-udevd`.

When a symptom matches one of these, start with the cause it names, not with the fix that feels fastest. Guessing at the wrong layer costs more time than reading the list.

### Checkpoint questions (20)

Imagine you are on call, and someone asks you each of these questions in turn. For example, you might be asked why `fstab` mounted the wrong disk. Answer in your own words, using the facts you have learned.

<details>
<summary>1. What is a device file in `/dev`, what do `b`, `c`, `p`, and `s` mean, and how does the kernel use major and minor numbers?</summary>

A device file is an inode in `/dev` that sends file operations (`open`, `read`, `write`, `ioctl`) to a kernel device driver instead of to a disk file. `b` is a block device, which has fixed-size addressable blocks and is cached. `c` is a character device, which is an unbuffered byte stream or an `ioctl` interface. `p` is a named pipe (FIFO), and `s` is a Unix domain socket. The kernel identifies block and character devices by two numbers. The **major** number names the driver class, which is listed in `/proc/devices`. The **minor** number names the specific drive, partition or GPU instance.
</details>

<details>
<summary>2. Why do network interfaces (`eth0`, `enp3s0`, `ib0`) have no device nodes in `/dev`?</summary>

Network interfaces carry many connections and protocol stacks at the same time. That does not fit a sequential single-file `read` and `write` stream. So the kernel exposes them through the socket API (`socket`, `bind`, `sendto`) and through `netlink` instead.
</details>

<details>
<summary>3. Why must you never put `/dev/sda1` or `/dev/sdb1` directly into `/etc/fstab`, and what four stable alternatives exist?</summary>

Consider a server where one drive fails and the others are renumbered. The kernel assigns `sda`, `sdb` and `sdc` in enumeration order. That order can change across reboots, or when a drive fails or is hot-plugged. Then `/dev/sdb1` points at a different disk. Use one of four stable identifiers instead. You can use `UUID=...` from `/dev/disk/by-uuid/`, `LABEL=...` from `/dev/disk/by-label/`, a `/dev/disk/by-id/...` path built from bus, model, serial or WWN, or an LVM or device-mapper path such as `/dev/mapper/vg-lv`.
</details>

<details>
<summary>4. How does `mknod` work, why should `/home` and `/tmp` be mounted with `nodev`, and why did `devtmpfs` + `udev` replace static `/dev` trees?</summary>

`sudo mknod /tmp/mynull c 1 3` creates a character device node with major `1` and minor `3`. Mounting user-writable filesystems with `nodev` stops the kernel from honouring device nodes created there. Without it, a user could make a node for `/dev/sda` if permissions were misconfigured. Modern kernels mount `devtmpfs` on `/dev` at boot, and it creates default nodes as hardware is discovered. `systemd-udevd` then applies the naming and permission rules in user space.
</details>

<details>
<summary>5. What is the difference between `/dev/sda` and `/sys/devices/.../block/sda`?</summary>

`/dev/sda` is the block device node that programs open to read and write disk sectors. The `/sys/devices/.../block/sda` directory, which `/sys/block/sda` links to, is different. It is the `sysfs` directory that exposes the kernel's device model and management attributes. Those attributes include `dev`, `size`, `ro`, `queue/scheduler`, `queue/rotational` and `uevent`, plus the partition subdirectories `sda1` and `sda2`.
</details>

<details>
<summary>6. How do `/sys/devices`, `/sys/bus`, `/sys/class`, and `/sys/block` relate to each other?</summary>

`/sys/devices` is the true physical hierarchy. It follows how buses, bridges and ports are wired together. `/sys/bus` groups devices by bus type, such as `pci`, `scsi`, `usb` and `nvme`. `/sys/class` groups them by function, such as `net`, `block`, `infiniband` and `hwmon`. `/sys/block` lists block devices. The last three are symbolic-link views that point back into `/sys/devices`.
</details>

<details>
<summary>7. Which `sysfs` files tell you a PCI device's NUMA node, local CPU cores, and PCIe link training speed and width?</summary>

Under `/sys/bus/pci/devices/<BDF>/`, the file `numa_node` gives the NUMA node index. The file `local_cpulist` lists the local CPU cores. The files `current_link_speed` and `current_link_width` show the negotiated speed and lane width. Compare them with `max_link_speed` and `max_link_width` to see the rated values.
</details>

<details>
<summary>8. How does `sysctl` map to `/proc/sys/`, and how do you make a kernel parameter change survive a reboot?</summary>

`sysctl` turns dots into slashes under `/proc/sys/`. So `net.ipv4.ip_forward` is `/proc/sys/net/ipv4/ip_forward`. Running `sudo sysctl -w key=val` changes only the live value in memory. To survive a reboot, write `key = val` into a file such as `/etc/sysctl.d/90-custom.conf`, and apply it with `sudo sysctl --system`.
</details>

<details>
<summary>9. Trace the full event path from plugging in a USB disk to `/dev/disk/by-id/...` appearing.</summary>

The USB and SCSI drivers enumerate the device first. The kernel then creates the `/dev/sdX` node in `devtmpfs`, with default `root` ownership, and emits a `uevent` with `ACTION=add`, `DEVPATH`, `SUBSYSTEM=block`, `MAJOR` and `MINOR`. `systemd-udevd` evaluates all the `.rules` files in lexical order. It runs helpers such as `ata_id` or `scsi_id` through `IMPORT{program}`, and sets `OWNER`, `GROUP` and `MODE`. It creates the `/dev/disk/by-id/` and `by-uuid/` symlinks, then broadcasts the processed `UDEV` event to subscribers.
</details>

<details>
<summary>10. How does `udev` order rule files across `/usr/lib/udev/rules.d/` and `/etc/udev/rules.d/`, and does it stop at the first matching rule?</summary>

`udev` merges rule files from `/usr/lib/udev/rules.d/`, `/run/udev/rules.d/` and `/etc/udev/rules.d/`. It sorts them lexically by file name, so `60-...` runs before `90-...`. A file in `/etc/udev/rules.d/` with the same name masks the vendor file in `/usr/lib/udev/rules.d/`. Unlike a firewall, `udev` evaluates **every** matching rule from start to finish, unless `GOTO` or `:=` is used.
</details>

<details>
<summary>11. In a `udev` rule, distinguish `==` and `!=` from `=`, `+=`, and `:=`.</summary>

The operators `==` and `!=` are conditional tests. All of them must match for the rule to apply. The operators `=`, `+=` and `:=` are assignments that perform actions. `=` sets a value and overwrites previous values. `+=` appends to a multi-value list, such as `SYMLINK+=`. `:=` sets a value and locks it, so no later rule can change it.
</details>

<details>
<summary>12. How do you inspect a device's matchable attributes, test a new `udev` rule, and apply it without rebooting?</summary>

Run `udevadm info -a -n /dev/sdX` to walk the device's `ATTRS{...}` and those of its parent devices. Simulate the rules with `sudo udevadm test /sys/block/sdX`. To apply changes live, run `sudo udevadm control --reload`, then `sudo udevadm trigger --subsystem-match=block --action=change`.
</details>

<details>
<summary>13. When should you use `/dev/disk/by-id/`, `/dev/disk/by-path/`, and `/dev/disk/by-uuid/`?</summary>

Use `by-id`, which is built from the model and serial or WWN, to identify one physical drive wherever it sits. Use `by-path`, which is built from the PCI slot and port, to identify a drive bay or slot across drive swaps. Use `by-uuid`, the filesystem UUID, in `/etc/fstab`. The right filesystem then mounts regardless of controller or slot changes.
</details>

<details>
<summary>14. What are the three layers of the Linux SCSI subsystem, and how do USB drives and SATA drives end up as `/dev/sd*`?</summary>

The top layer holds the class drivers: `sd` for disks, `sr` for optical drives, `st` for tape and `sg` for generic access. The middle layer is the SCSI core. The bottom layer holds the host-adapter drivers. USB mass storage uses a translator driver, `usb-storage`, which wraps SCSI commands inside USB packets. SATA uses `libata` to translate between SCSI commands and native ATA commands. Both reach the top-level `sd` driver, which presents them as `/dev/sd*`.
</details>

<details>
<summary>15. What does `[2:0:0:3]` mean in `lsscsi`, and why does `lsscsi -g` show `/dev/sg*` alongside `/dev/sd*` and `/dev/sr*`?</summary>

`[2:0:0:3]` means host adapter `2`, bus channel `0`, target ID `0`, and logical unit number (`LUN`) `3`. The LUN could be the fourth slot of a multi-card USB reader. `/dev/sg*` is the SCSI generic character device. It lets user-space programs, such as `smartctl`, `wodim` and the `sg3_utils` tools, send raw SCSI commands straight to the hardware, without going through the block driver.
</details>

<details>
<summary>16. Why are `iflag=direct` and `oflag=direct` important when using `dd` to test storage, and what precautions prevent `dd` disasters?</summary>

The `direct` flags bypass the kernel page cache. That way `dd` measures real device I/O rather than RAM copy speed. `dd` overwrites raw block devices without asking, so always verify the target name with `lsblk`. Make sure you never write to a mounted filesystem, and double-check whether `if=` or `of=` is the input.
</details>

<details>
<summary>17. Explain the `nvidia-smi topo -m` labels `NV#`, `PIX`, `PXB`, `PHB`, `NODE`, and `SYS`.</summary>

`NV#` means the devices connect through `#` NVLink lanes, which is the highest bandwidth. `PIX` crosses at most one PCIe switch. `PXB` crosses several PCIe switches without crossing a host bridge. `PHB` crosses a PCIe host bridge within one NUMA node. `NODE` crosses NUMA nodes within a socket. `SYS` crosses the inter-socket SMP link, which is the slowest.
</details>

<details>
<summary>18. What `/dev` nodes does the NVIDIA GPU driver use, and why is `nvidia-persistenced` needed on headless servers?</summary>

The driver uses `/dev/nvidia0` through `/dev/nvidiaN-1`, one node per GPU. It also uses `/dev/nvidiactl`, `/dev/nvidia-uvm`, `/dev/nvidia-uvm-tools`, `/dev/nvidia-modeset`, and `/dev/nvidia-caps/*` for MIG and NVSwitch. On a headless server, `nvidia-persistenced` keeps the GPU driver initialized when no process has `/dev/nvidia*` open. That avoids multi-second initialization delays and keeps the device nodes present.
</details>

<details>
<summary>19. How does a container get access to GPUs and InfiniBand RDMA devices on a Linux host?</summary>

The container runtime does this, through `nvidia-container-toolkit` with CDI, or through the Kubernetes device plugin. It bind-mounts the required `/dev/nvidia*` and `/dev/infiniband/*` character nodes into the container's `/dev`, such as `uverbs*` and `rdma_cm`. It grants major and minor access in the container's device cgroup, which uses an eBPF program under cgroup v2. It also mounts the matching host `libcuda.so` user-space libraries.
</details>

<details>
<summary>20. How do you unbind a PCI device from its host driver and bind it to `vfio-pci` via `sysfs`?</summary>

First make sure you have stopped every process that uses the device. Then write its PCI BDF, `0000:3b:00.0`, to `/sys/bus/pci/devices/0000:3b:00.0/driver/unbind`. Write `vfio-pci` to `/sys/bus/pci/devices/0000:3b:00.0/driver_override`. Last, write `0000:3b:00.0` to `/sys/bus/pci/drivers_probe`.
</details>

## 1.11 How a program runs: system calls, libraries, ELF, strace and ldd

### 1. From keystroke to `main()`

![From keystroke to main(): fork, exec, loader and the process address space](/img/linux-prelims/48a-process-address-space.jpg)

*Figure: fork/exec/loader flow and the process address space, /proc/PID/maps.*


Suppose a program fails before it prints its first log line. None of your own code has run yet, so the fault must sit in the machinery that starts it. To find the broken step, you need the whole sequence in order. It starts when you type `./train` in a shell. The diagram below shows every hand-off, from the shell to the kernel, then to the dynamic linker, and finally to your program.

Read the diagram from top to bottom. Each arrow is one hand-off, and each hand-off is a place where a failure can start. A useful picture is a stage crew. The kernel, the ELF loader and `ld.so` set the stage, and only then does `main` walk on.

1. **The shell forks.** The child process calls **`execve(path, argv, envp)`** (chapter 1.8). On success, `execve` never returns, because the process image has been replaced by the new program.

2. **The kernel checks the file.** It confirms that the file exists and that this user may execute it. It also confirms that the filesystem is not mounted `noexec`. Then it reads the first bytes to pick a format handler. A file that begins with `#!` is run by the interpreter named after those characters, and the script is passed as an argument (chapter 1.9). A file that begins with the ELF magic bytes `\x7fELF` goes to the ELF handler. Other formats can be registered through **`binfmt_misc`**. Examples are ARM binaries run under QEMU emulation, Java `.jar` files, and Windows executables run under Wine. A file that no handler recognises fails with **"Exec format error"**.

3. **The ELF loader maps the file into memory.** It does not read the whole file. It creates memory mappings for each `LOAD` segment. Code is mapped as read and execute, and initialised data is mapped as read and write. A zero-filled **BSS** area holds the uninitialised globals.

   The loader then builds an initial **stack**. The stack holds `argc`, `argv`, `envp` and an **auxiliary vector**. That vector carries system values such as the page size, the location of the vDSO, the entry point, and random bytes for ASLR. Last, the loader picks a starting point for the **heap**.

4. **A dynamically linked program names its interpreter.** Its ELF headers contain a `PT_INTERP` entry. On x86-64 glibc systems, that entry is `/lib64/ld-linux-x86-64.so.2`. The kernel maps the interpreter too, and execution starts **in the dynamic linker**, not in your program. This is the first surprise for most people: your program is not the first code to run.

5. **The dynamic linker (`ld.so`) loads and wires the libraries.** It reads the `DT_NEEDED` list of libraries. It finds each one with the search order from chapter 1.7: `RPATH` or `RUNPATH`, then `LD_LIBRARY_PATH`, then `/etc/ld.so.cache`, then the default directories. It maps each library with `mmap`.

   Next it **relocates** them. Your program and its libraries refer to each other's functions and variables by name. The linker fills in the real addresses for those names.

   Functions usually get **lazy binding**. Calls go through the **PLT**, the procedure linkage table, and the **GOT**, the global offset table. The real address is looked up the first time the function is called. You can set `LD_BIND_NOW=1` or link with `-z now` to resolve everything at start-up. That makes errors appear immediately, and it is a hardening practice known as "full RELRO". Last, the linker runs each library's **constructors**, which are its initialisation functions.

6. **Control moves to `_start`.** The program's entry point `_start` calls the C library's `__libc_start_main`. That function sets up the C runtime and then calls **`main(argc, argv, envp)`**. When `main` returns, the library runs the `atexit` handlers, flushes the stdio buffers, and calls `exit_group(status)`.

7. **The kernel tears the process down.** It closes files, releases memory and signals the parent. It keeps the exit status as a zombie until the parent reaps it (chapter 1.8).

You can watch all of this yourself. The command `strace -f ./train 2>&1 | head -100` shows the `execve`, then the `openat` of `/etc/ld.so.cache` and of each library, the `mmap` calls and `mprotect`, and then the program's own work.

Two kinds of program skip parts of this sequence. A statically linked program skips steps 4 and 5, because all of its library code is inside the executable. It needs no `ld.so` and no `.so` files, so it can run in an empty container image. Position-independent executables (PIE) and shared libraries can load at a random base address on each run. This is ASLR, address-space layout randomisation, and it makes memory-corruption exploits harder. That is why the addresses in `ldd` and `/proc/PID/maps` change between runs.

Before you blame your code for a startup failure, find out which of these seven steps failed. The failing step tells you which tool to reach for next.

### 2. The ELF file format

![ELF, process address space, shared libraries, system calls and strace](/img/linux-prelims/23-elf-syscalls-strace.jpg)

*Figure: ELF format, process address space, shared libraries, system calls and reading strace output.*

The first time a binary from a colleague's laptop dies on a Grace node, the message is short: "Exec format error". Nothing in the program's own logic explains it, because the problem sits in the file's headers. Behind those headers sits the file format itself, and the format has a name. It is ELF, which stands for Executable and Linkable Format, and it covers executables, shared libraries, object files and core dumps on Linux and most Unix systems.

Every program you run, and every shared library it loads, is stored in that same format. Windows uses a different format called PE, and macOS uses Mach-O. One file format for so many jobs is a gift to anyone debugging. When a binary misbehaves, its ELF headers are the first place to look, because they answer the questions you would otherwise guess at.

One ELF file can be read in two ways. The first view belongs to the **linker**, and tools such as `objdump` use it. In this view, the file is a set of **sections**. `.text` holds the machine code, and `.rodata` holds constants. `.data` holds initialised variables. `.bss` holds uninitialised variables, and it takes no space in the file. `.symtab` and `.strtab` hold the full symbol table, while `.dynsym` and `.dynstr` hold the dynamic symbols. `.dynamic` holds the dynamic-linking information. `.plt` and `.got` are the lazy-binding tables. `.eh_frame` holds unwinding information, and `.debug_*` holds debug info when it is present.

The second view belongs to the **kernel loader**, which sees the file as a set of **segments**, also called program headers. The `LOAD` segments are the ones mapped into memory. `INTERP` gives the interpreter path. `DYNAMIC` holds the linking data, and `TLS` holds thread-local storage. `GNU_STACK` says whether the stack is executable, and it should not be. `GNU_RELRO` marks memory that becomes read-only after relocation.

#### Reading an ELF file

```bash
file /bin/ls                       # "ELF 64-bit LSB pie executable, x86-64, dynamically linked, interpreter /lib64/ld-linux-x86-64.so.2 ... stripped"
readelf -h /bin/ls                 # ELF header: type (DYN for PIE/shared lib, EXEC, REL), machine, entry point
readelf -l /bin/ls                 # program headers (segments), INTERP, flags
readelf -S /bin/ls | head -40      # section headers
readelf -d /bin/ls                 # dynamic section: NEEDED libraries, RPATH/RUNPATH, SONAME, BIND_NOW
readelf --dyn-syms /bin/ls | head  # symbols it imports and exports
nm -D /lib/x86_64-linux-gnu/libc.so.6 | grep -w malloc   # exported dynamic symbols ('T' = defined code, 'U' = undefined/needed)
objdump -d /bin/true | head -40    # disassembly
objdump -T /usr/lib/x86_64-linux-gnu/libz.so.1 | head   # dynamic symbols with versions
ldd /bin/ls                        # resolved libraries (the loader's view; see section 5 caveat)
strings -n 8 /bin/ls | head        # printable strings in the binary (version strings, paths, error messages)
```

These commands pull out the facts that matter for a binary. Check the **architecture** first. Compare `x86-64` with `aarch64`, because a wrong-architecture binary on Grace/ARM nodes fails with "Exec format error". Next, check whether the binary is linked dynamically or statically. Then look at the **interpreter** path, because a binary built against musl or an unusual loader will not start on glibc.

Then look at the **NEEDED** libraries and their **version requirements**, which `readelf -V` shows (section 5). Check the **RPATH** and **RUNPATH** entries too. Finally, see whether the binary is **stripped**, which means it has no symbols and is harder to profile (chapter 1.24). Also check whether it is **PIE**.

#### Symbols, stripping and debug info

A **symbol** is a name, for a function or a variable, together with an address. Static symbols in `.symtab` are only for debugging and link-time work, and `strip` can remove them. **Dynamic symbols** in `.dynsym` are what the dynamic linker needs, so they stay in the binary.

**Debug info** maps addresses back to source lines and variables. It is written in the DWARF format when you compile with `-g`. Often it ships separately, in `-dbg` or `-debuginfo` packages, or through `debuginfod`. Profilers and debuggers need symbols to show function names. Without them, you see hexadecimal addresses or `[unknown]` (section 8).

When you build software for production, compile with `-g` and keep the debug info, even if you ship stripped binaries. That keeps a profile readable later, when something goes wrong in the field. A stripped binary and a lost debug package turn a five-minute question into a long afternoon.

### 3. The process address space

Every process sees its own flat virtual address space. A process can report a huge virtual size while using very little RAM, and that gap confuses people until they know the layout. The loader and the allocator organise that space, and you need to know its layout when a process uses too much memory. On x86-64 Linux, the regions run from low addresses to high, as the table shows.

| Region | What lives there | Notes |
|---|---|---|
| Text | Program code (read+execute) | Shared between processes running the same binary |
| Data / BSS | Initialised and zero-filled globals | |
| **Heap** | Memory from `malloc` for small requests; grows up using the **`brk`** system call | One contiguous region that moves its end |
| **mmap area** | Shared libraries, memory-mapped files, large `malloc`s, thread stacks, anonymous mappings | Created with **`mmap`**; the allocator uses it for big requests (default threshold around 128 KiB, dynamic) because freeing a mapping really returns memory to the kernel |
| vDSO / vvar | Kernel-supplied pages for fast calls (`gettimeofday`, `clock_gettime`) | Mapped into every process |
| **Stack** | Function call frames, local variables | Grows down; each thread has its own; size limited by `ulimit -s` (8 MiB default) |
| Kernel | Not accessible from user mode | |

Notice which regions grow and in which direction. The heap moves its end up through `brk`. The stack grows down, and each thread gets its own. The mmap area holds the big allocations, and freeing a mapping returns that memory to the kernel at once.

You can see this layout for any running process, with no special tool. `cat /proc/PID/maps` lists each address range with its permissions, such as `r-xp`, and also its offset, device, inode and path. `pmap -x PID` adds the resident size. `[heap]`, `[stack]`, `[vdso]` and every library appear in the output.

The process tools show two different sizes. Virtual size (VSZ or VIRT) is the sum of all the mappings. Resident size (RSS) is the part that is actually in RAM. The two differ because the kernel allocates memory lazily. Reserving address space costs nothing, and a physical page is assigned only on first touch. This behaviour is **demand paging**, covered in chapter 1.8 section 8 and in chapter 1.17.

A small experiment makes this concrete. The program below reserves 1 GiB of virtual memory, then touches it one page at a time:

```c
#include <stdio.h>
#include <sys/mman.h>

int main(void) {
    size_t size = 1UL << 30;                         /* 1 GiB */
    void *p = mmap(NULL, size, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);   /* anonymous: RAM-backed, no file */
    if (p == MAP_FAILED) { perror("mmap"); return 1; }
    puts("reserved 1 GiB of address space; RSS is still tiny. Press Enter to touch it...");
    getchar();
    for (size_t i = 0; i < size; i += 4096)          /* one byte per 4 KiB page */
        ((char *)p)[i] = 'A';                        /* each first touch is a minor page fault */
    puts("touched every page; RSS is now about 1 GiB. Press Enter to exit...");
    getchar();
    munmap(p, size);
    return 0;
}
```

Compile it with `cc -O0 -o mapdemo mapdemo.c` and run it. In a second terminal, watch `top` or `ps -o pid,vsz,rss -p PID`. `VIRT` jumps by 1 GiB straight away, but `RES` stays near zero until you touch the pages. Then `strace ./mapdemo` shows the `mmap` call, and `/usr/bin/time -v` reports roughly 262,144 minor page faults. That gap between the promise and the delivery is the whole idea of demand paging. It is also why a memory leak is judged by RSS and by cgroup memory accounting, not by virtual size.

`malloc` is a library function, not a system call. Think of the C allocator as a wholesaler. It gets large chunks from the kernel with `brk` or `mmap`, either glibc `malloc` or `jemalloc` and `tcmalloc` when they are preloaded. It then splits those chunks into smaller pieces. Small objects live in the heap, and large ones get their own `mmap`.

Freed memory is often not returned to the operating system right away. Fragmentation and arenas keep it inside the process. So RSS can stay high long after the objects are freed.

Python behaves the same way. Its allocator requests large **arenas** from the OS. One surviving small object in an arena keeps the whole arena from being given back. That is why the memory of a long-running data loader does not drop after you `del` a large list or call `gc.collect()`.

You have several ways to reduce this. You can recycle processes by restarting workers periodically, using `maxtasksperchild`. You can preload `jemalloc` or `tcmalloc` with `LD_PRELOAD`. You can tune `MALLOC_ARENA_MAX` and `MALLOC_TRIM_THRESHOLD_`, or call `malloc_trim`. Memory accounting and the OOM killer are covered in chapter 1.17.

Before you call a process a leak, watch its RSS over time. Virtual size on its own tells you very little.

### 4. System calls

![System calls, shared libraries and strace in practice](/img/linux-prelims/49a-syscalls-libs-strace.jpg)

*Figure: syscall mechanics, shared libraries and ld.so, strace and ltrace usage.*

A program that opens a file, sends a packet or asks the GPU to do work crosses the same line every time. That line is the system call boundary. Once you can see it, most questions about what a program is doing become answerable. This section explains the crossing, then shows how to read it in `strace`.

#### The mechanism

Picture a program that wants one byte written to a file. It cannot touch the disk, the network or the GPU directly. It asks the kernel to do the work, and it does so through a system call. A **system call** is the controlled entry into the kernel. The C library offers a **wrapper function** for each one, such as `open()`, `read()`, `write()` or `mmap()`. The wrapper places the call **number** and the arguments in specific CPU registers. Then it runs a special instruction: `syscall` on x86-64, or `svc` on ARM64.

The CPU switches to kernel mode at a fixed entry point. The kernel looks up the call number in its **system call table**, then checks the arguments and the permissions. It does the work, which may block the task for a while. Last, it puts a result in a register and returns to user mode.

Errors follow a fixed pattern. The kernel returns a negative error number, and the C wrapper converts that into **`-1` and sets the variable `errno`**. Common values include `ENOENT`, `EACCES`, `EINTR`, `EAGAIN` and `ENOMEM`. Use `strerror(errno)`, `perror()` or `man errno` to turn the number into plain text. Four rules of thumb help when you read this kind of output.

- **System calls are a stable, documented API.** You will find them in section 2 of the manual, for example `man 2 open`. Linux has roughly 450 to 500 documented calls, and that number grows over time. Early Unix had a few dozen. The kernel maintainers add few calls and build richer interfaces in libraries instead.

- **A library call is not a system call.** `printf`, `malloc`, `fopen`, `strlen` and `qsort` are library functions, documented in manual section 3. Some of them make system calls and some do not. `printf` buffers its output and eventually calls `write`, but `strlen` never enters the kernel. `strace` shows system calls, and `ltrace` shows dynamic library calls.

- **Each call has a cost.** A mode switch takes on the order of a hundred nanoseconds to microseconds, depending on the CPU and the mitigations. Blocking calls also cause a context switch. Millions of calls per second add up. That is why tools batch their work, using large buffers, `readv` and `writev`, `io_uring` and memory mapping. It is also why a data loader that makes 4 KiB reads is slow.

- **The vDSO handles a few hot calls in user space.** It serves `clock_gettime`, `gettimeofday` and `getcpu` entirely in user space, from memory the kernel provides. So those calls appear in no `strace` output.

#### Common calls and what they tell you

When you run `strace`, the output is a stream of these calls. The table lists the ones you will meet most often and what each one tells you. Use it as a lookup, not as a list to memorise.

| You see in `strace` | It means |
|---|---|
| `execve`, `brk`, `mmap`, `mprotect`, `openat("/etc/ld.so.cache")`, `openat(".../libc.so.6")` | Start-up and library loading |
| `openat(AT_FDCWD, "path", O_RDONLY) = 3` | Opened a file, descriptor 3 |
| `openat(..., "x") = -1 ENOENT (No such file or directory)` | The program looked for a file that does not exist (the most common cause of mysterious failures) |
| `... = -1 EACCES (Permission denied)` | Permissions, SELinux/AppArmor, or a noexec mount |
| `read(3, "...", 4096) = 4096`, `write(1, "...", n)` | I/O; the size argument shows the I/O size (tiny sizes = inefficiency) |
| `futex(0x..., FUTEX_WAIT_PRIVATE, ...)` | A thread is waiting for a lock or condition variable |
| `epoll_wait`, `poll`, `select`, `ppoll`, `accept`, `recvfrom` | Waiting for network or other events |
| `connect(3, {sa_family=AF_INET, sin_port=htons(443), ...})`, `sendto`, `recvmsg` | Network activity: where, which port |
| `ioctl(3, ...)` | Device control: GPU, terminal, network; for NVIDIA `ioctl` on `/dev/nvidiactl` and `/dev/nvidia0` |
| `clone(...)`/`clone3` | A thread or process is created |
| `wait4(-1, ...)`, `--- SIGCHLD ---` | Waiting for children; a signal arrived |
| `nanosleep`, `clock_nanosleep` | A deliberate sleep |
| `exit_group(0)` | The program exiting |

Start with the failures. A `-1 ENOENT` on an `openat` often explains a mysterious failure, because the program looked for a file that is not there. Then look at the sizes. A `read` with a tiny size argument points to I/O that could be batched. A `futex` line means a thread is waiting for a lock. It does not mean the program is broken.

When a program fails silently, read the last few failing calls in `strace` before you change any code. The trace usually names the missing thing in plain sight.

### 5. Shared libraries in depth

You install a library, and the file sits right there on disk, yet the program still says it cannot open it. That is the kind of puzzle this section prepares you for. A shared library is code that many programs use without each one carrying its own copy. That saving comes with its own management costs and a tangled linking procedure.

Chapter 1.7 covered how libraries are built and how `ld.so` searches for them. This section is about keeping them under control, and you can do that if you know four things. The source for this material is *How Linux Works* Section 15.1.3. First, you need to list the shared libraries an executable needs, with `ldd` or `readelf -d`. Second, you need to know how the executable looks for them: `DT_RPATH`, `LD_LIBRARY_PATH`, `DT_RUNPATH`, `/etc/ld.so.cache`, `/lib` and `/usr/lib`. Third, you need to link against a library at compile time, using `-L`, `-l` and `-Wl,-rpath`. Fourth, you need to know the common pitfalls. This section covers what makes a library file name work, how a program says which version it needs, and what goes wrong.

#### Names: soname, real name, linker name

A shared library has three names, and symbolic links tie them together.

```text
libfoo.so          linker name        used at BUILD time (-lfoo); usually a symlink, shipped in the -dev package
libfoo.so.1        soname             recorded in programs that link against it (DT_NEEDED); the compatibility contract
libfoo.so.1.2.3    real name          the actual file
```

The number in the soname is the ABI version. ABI stands for application binary interface, and the number changes when the library breaks compatibility. Programs record the **soname**. So a bug-fix release `1.2.4` can replace `1.2.3` without relinking anything. A rewrite becomes `libfoo.so.2` and installs alongside, so old programs keep using `.1`. The `ldconfig` tool creates the soname symlinks and the cache. That is why one machine can hold `libcudnn.so.8` and `libcudnn.so.9` side by side, and `libcudart.so.11.0` and `libcudart.so.12` too.

### 6. Watching a program: `strace` and `ltrace` in practice

When a program fails or hangs, and its logs say nothing useful, `strace` is usually the first tool to reach for. You can see the process in `ps`, but you get no error, no stack and no clue why it stopped moving. Chapter 1.8 introduced `strace` in section 3. It prints the system calls the program makes, one line per call, so the kernel boundary where it stopped becomes visible. Start with a broad trace, then narrow it down to the calls that matter. The commands below follow that routine.

```bash
strace -f -o /tmp/t.out -tt -T ./prog args        # follow forks/threads, timestamps, time spent in each call
strace -f -e trace=file ./prog                    # only calls that take file names (open, stat, execve ...)
strace -f -e trace=network ./prog                 # socket, connect, send, recv ...
strace -f -e trace=process ./prog                 # fork, clone, execve, wait, exit
strace -f -e trace=openat,connect,execve ./prog   # a custom set
strace -e 'trace=!futex,clock_nanosleep' -f -p PID   # everything except noisy calls
strace -c -f -p PID                               # summary table; stop with Ctrl-C
strace -s 200 ./prog                              # show up to 200 chars of string arguments (default 32)
strace -yy -e trace=network -p PID                # decode file descriptors to paths / socket addresses
strace -k -e trace=openat ./prog                  # add a user-space stack trace (if strace built with libunwind)
sudo strace -f -p $(pgrep -n python) -e trace=ioctl,futex   # a running training process
```

Each line in that block answers a different question. Filters keep the output small, and the summary and timing flags show where the time goes. Once you have a trace, read it with one question in mind. The examples below cover the questions that come up most often.

- **The program cannot find its config.** Search the trace for failures with `grep -n 'ENOENT\|EACCES' /tmp/t.out | tail`. The last failed `openat` before the error message is almost always the culprit.

- **Which library did it load, and from where?** Run `grep openat /tmp/t.out | grep '\.so'`. The output lists each shared library the program opened, with its path.

- **Where is it hung?** Attach with `strace -p PID` and read the last line. A `futex(..., FUTEX_WAIT...)` means a thread is waiting on a lock. An `epoll_wait(...)` or `poll` means it is waiting for events. A `read(5, ` with no return means it is blocked reading a pipe or socket. An `ioctl(…/dev/nvidia…)` means it is inside the GPU driver. Use `-f` to see every thread, and run `ls -l /proc/PID/fd/N` to learn what descriptor 5 is.

- **Why is it slow?** `strace -c` shows the time spent in each call type. A huge count of `read` calls with a small size argument means unbuffered I/O. Many failed `stat` or `openat` calls mean the program is searching paths. Add `-T` to see which individual call blocked.

- **Short-lived processes and fork storms.** Use `strace -f -e trace=execve` to catch them. For a system-wide view, use `execsnoop` from BCC or bpftrace.

`strace` works through the `ptrace` interface. The kernel stops the target at **every** system call, on entry and on exit, and wakes `strace` each time. That happens even for calls you filtered out of the output. A program that makes millions of calls per second can slow down by one to two orders of magnitude. One measurement found that a `dd` copy of 1 KiB blocks ran about 70 times slower under `strace`. The tracing also changes the timing you are trying to measure. So use `strace` for short periods on production processes, and prefer `-e trace=` filters together with `-c`.

For work where the rate matters, use low-overhead tracers that buffer events in the kernel. They include `perf trace`, `perf stat -e 'syscalls:*'`, Ftrace, and BPF tools such as `syscount`, `opensnoop`, `execsnoop` and `bpftrace` one-liners (chapter 1.24). Other systems have their own equivalents: `truss` on Solaris and AIX, `ktrace` on BSD, and `dtruss` on macOS.

**`ltrace`** traces the calls a program makes into dynamic libraries, such as `malloc`, `printf` or `SSL_read`. For example, `ltrace -f -e 'malloc+free' ./prog` follows `malloc` and `free`, and `ltrace -c ./prog` prints a summary. Library calls far outnumber system calls, so filter aggressively. `ltrace` does not work on statically linked programs, and it can be fragile with modern PIE binaries.

### How it fails

Most of these failures show up with a clear message. The message rarely says which layer is at fault, though, so each item below gives you the cause and then the first thing to check.

1. **"cannot open shared object file".** The library is missing, is not in the cache, is not on the search path, or has the wrong architecture. Check it with `ldd` or `readelf -d`, `ldconfig -p`, and `LD_DEBUG=libs`.

2. **"version `GLIBC_x' not found".** The binary is newer than the OS. Build it on an older base, or upgrade the OS or the container base.

3. **Two copies of a library, and the wrong one loads.** The cause is the precedence of `LD_LIBRARY_PATH` and `RPATH`. Use `LD_DEBUG=libs` and `/proc/PID/maps` to see which copy loaded. Then remove the wrong copy or reorder the paths.

4. **The job works as root but fails as a user, or the reverse.** The environment differs. `sudo` may drop `LD_LIBRARY_PATH`, and the permissions on a library directory may differ too. A `noexec` mount of `/tmp` is another cause, because a library or binary extracted there cannot run. Set `TMPDIR` to a directory that allows execution.

5. **`LD_PRELOAD` breaks everything.** A preloaded library for the wrong architecture, or one with missing symbols, can break every program. Unset the variable first, and then debug.

6. **The process starts and exits at once, with no message.** Run `strace -f` to see the last failed call and the exit status. Then check `echo $?`. Status 127 means not found, and 126 means not executable. Status 139 is 128 + 11, which is `SIGSEGV`. Status 132 means `SIGILL`.

7. **A segfault in a library after an update.** The program and the library share a soname, but their ABIs no longer match. Rebuild the program, or pin the library to the version it expects.

8. **`strace` makes the bug disappear, or makes it appear.** The tracing changes the timing, so you should switch to a lighter tracer.

9. **`strace` hangs the process or the system.** The overhead can land on a hot path, or you can attach to a process in an uninterruptible state. Be careful with `-p`, and detach with Ctrl-C when you are done.

10. **The profile shows `[unknown]` everywhere.** The causes are stripped binaries, JIT code, or missing frame pointers. Get symbols or perf maps, or switch the stack-walking method.

11. **`ldd` says "not a dynamic executable".** That is fine for a statically linked binary. It can also mean the file is a script or another format.

12. **A static binary still tries `dlopen`.** Name-service lookups (NSS) and `iconv` load libraries at run time, even in static glibc builds. In a minimal container, those loads can fail.

13. **Memory looks leaked after you free it.** The allocator keeps the memory, through arenas and fragmentation. Measure RSS against the live objects. Then try `malloc_trim`, `jemalloc`, or recycling the workers.

14. **Many `ENOENT` results in `strace`, and a slow start.** The program searches many directories, such as a long `PATH`, `LD_LIBRARY_PATH` or `PYTHONPATH`, on a slow filesystem. Shorten the search lists.

Pick the failure that matches your symptom, and run its first check before you change anything.

### Checkpoint questions (20)

<details>
<summary>1. List in order what happens between `execve("./train")` and the first line of `main()`.</summary>

The shell calls `fork()`, and the child calls `execve()`. The kernel verifies permissions and checks the `\x7fELF` header. The ELF loader maps the `LOAD` segments (`.text`, `.data`, `.bss`), then sets up the stack (`argc`, `argv`, `envp`, `auxv`) and the heap. It also maps the dynamic linker named in `PT_INTERP` (`/lib64/ld-linux-x86-64.so.2`). Execution then begins in `ld.so`. That loads the `DT_NEEDED` libraries, performs relocations with PLT/GOT lazy binding, and runs the library constructors. Finally, control jumps to `_start`, which calls `__libc_start_main` to set up `stdio` and `atexit`, and then calls `main()`.
</details>

<details>
<summary>2. What is `PT_INTERP`, and why does running a glibc binary on Alpine Linux (`musl`) print "not found" even when the binary file is right there?</summary>

`PT_INTERP` is the ELF program header that gives the path to the dynamic linker, such as `/lib64/ld-linux-x86-64.so.2`. Alpine uses musl, and it only has `/lib/ld-musl-x86_64.so.1`. So the kernel cannot find the interpreter named in `PT_INTERP` when a glibc binary runs there. The `execve()` call then returns `ENOENT`, which prints "No such file or directory", even though the binary itself is right there.
</details>

<details>
<summary>3. What is `binfmt_misc`, and what causes `Exec format error`?</summary>

`binfmt_misc` is a kernel facility. It registers user-space interpreters or emulators, such as `qemu-user-static` for ARM64 binaries on x86-64, Java `.jar` runners, or Wine. It matches a file by its magic bytes or its extension. `Exec format error`, which is `ENOEXEC`, appears when `execve()` gets a binary for the wrong CPU architecture. For example, an `x86-64` binary on an `aarch64` Grace node triggers it. It also appears for an executable text script that lacks a valid `#!` shebang.
</details>

<details>
<summary>4. What is the difference between ELF sections and ELF segments, and which tools inspect each?</summary>

Sections are the view that the linker and debuggers use. Examples are `.text`, `.rodata`, `.data`, `.bss`, `.symtab`, `.dynsym` and `.dynamic`, and you inspect them with `readelf -S` and `objdump`. Segments are the view that the kernel loader uses. They are the program headers, such as `LOAD`, `INTERP`, `DYNAMIC` and `GNU_RELRO`, and `readelf -l` shows them. Each segment says which byte ranges to `mmap()` into memory, and with which `r-x` or `rw-` permissions.
</details>

<details>
<summary>5. How does lazy binding work via the PLT and GOT, and what does `LD_BIND_NOW=1` (or `-z now`) change?</summary>

With lazy binding, a call to a shared-library function jumps to a stub in the Procedure Linkage Table (`PLT`). The stub reads the target address from the Global Offset Table (`GOT`). On the first call, the `GOT` entry points back into `ld.so`, which resolves the symbol and patches the `GOT`. If you set `LD_BIND_NOW=1`, or link with `-Wl,-z,now` for full `RELRO`, the behaviour changes. The linker then resolves every symbol at startup, before `main()` runs, and it marks the `GOT` read-only.
</details>

<details>
<summary>6. What are the regions of a Linux process's virtual address space, and how does `malloc()` use `brk()` versus `mmap()`?</summary>

From low to high addresses, the regions are: text (`r-x`), data and BSS (`rw-`), the heap, which grows upward through `brk()`, the `mmap` region, `vDSO` and `vvar`, and the main stack. The stack grows downward and is limited by `ulimit -s` `8 MiB`. Kernel space comes last. `malloc()` serves small allocations from heap arenas that come from `brk()`. For large allocations, it uses anonymous `mmap()`, with a default threshold of about `128 KiB`. That lets `munmap()` return large blocks straight to the kernel.
</details>

<details>
<summary>7. Why does `mapdemo.c` show `VIRT = 1 GiB` and `RSS ≈ 0` after `mmap()`, and why does touching every `4 KiB` page cause `262,144` minor page faults?</summary>

`mmap()` reserves virtual address space in the page tables, but it allocates no physical RAM frames. That is **demand paging**. So `VIRT` shows 1 GiB while `RSS` stays near zero. The loop writes one byte every `4,096` bytes across the 1 GiB. If you divide 1,073,741,824 by 4,096, you get 262,144 pages. Each first touch triggers a **minor page fault**, and the kernel then allocates and maps a zeroed physical RAM page.
</details>

<details>
<summary>8. Why does a Python data-loader worker's `RSS` often remain high even after `del` and `gc.collect()`, and how do you mitigate it?</summary>

Python's object allocator and glibc `malloc` both manage memory in large arenas. If even one small object is still alive inside an arena, the allocator cannot return that arena's pages to the OS. You can reduce this in three ways. Recycle the worker processes periodically, using `maxtasksperchild` or `persistent_workers` tuning. Preload `libjemalloc.so.2` or `libtcmalloc.so.4`. Or tune `MALLOC_ARENA_MAX` or `MALLOC_TRIM_THRESHOLD_`.
</details>

<details>
<summary>9. How does a system call transition from a C library wrapper to the kernel and back, and why are `clock_gettime` and `gettimeofday` invisible in `strace`?</summary>

The C wrapper places the syscall number and the arguments in CPU registers, then executes `syscall` on `x86-64` or `svc` on `ARM64`. That traps into ring 0. On failure, the kernel returns `-errno`. The wrapper then sets the thread-local `errno` and returns `-1`. The hot timekeeping calls, `clock_gettime`, `gettimeofday` and `getcpu`, run in user space through the **`vDSO`** page that the kernel maps. They never switch modes, so `ptrace` and `strace` never see them.
</details>

<details>
<summary>10. Distinguish a shared library's linker name, soname, and real name (`libfoo.so`, `libfoo.so.1`, `libfoo.so.1.2.3`).</summary>

`libfoo.so` is the **linker name**. It is a symlink, shipped in the `-dev` or `-devel` package, that `ld` uses when you compile with `-lfoo`. `libfoo.so.1` is the **soname**. It encodes the major ABI version, it is recorded inside the `DT_NEEDED` entries of executables, and `ldconfig` manages it. `libfoo.so.1.2.3` is the **real name**, the actual shared object file on disk.
</details>

<details>
<summary>11. What causes `version 'GLIBC_2.34' not found` and `version 'GLIBCXX_3.4.30' not found`, and how do you prevent each?</summary>

`GLIBC_2.34 not found` means the binary was compiled on a distribution with glibc 2.34 or newer, and it is now running on an older OS. For example, build on the oldest OS you support, such as inside `manylinux` containers, to prevent it. `GLIBCXX_3.4.30 not found` usually happens when a conda environment, or a vendor directory in `LD_LIBRARY_PATH`, supplies an older `libstdc++.so.6`. That older copy shadows the newer `libstdc++.so.6` on the host.
</details>

<details>
<summary>12. How do `RPATH` and `RUNPATH` differ with respect to `LD_LIBRARY_PATH`, and how do `$ORIGIN` and `patchelf` work?</summary>

`DT_RPATH` is searched **before** `LD_LIBRARY_PATH`, while `DT_RUNPATH` is searched **after** it. Both come before `/etc/ld.so.cache` and the `/lib` and `/usr/lib` directories. `$ORIGIN` expands to the directory that holds the executable or the `.so` file itself. You write it as `-Wl,-rpath,'$ORIGIN/../lib'`, and it lets bundles such as Python wheels move around. `patchelf --set-rpath` edits the path inside a compiled ELF file that already exists.
</details>

<details>
<summary>13. What do `LD_PRELOAD` and `LD_DEBUG=libs` do, and why should you never run `ldd` on an untrusted binary?</summary>

`LD_PRELOAD=/path/lib.so` loads that library before all the others, so its symbols override the standard ones. People use it for `jemalloc` or `tcmalloc`, or for profiling. Setuid binaries ignore it. `LD_DEBUG=libs ./prog` prints every directory and file that `ld.so` searches. Some `ldd` implementations run the binary through the dynamic loader. So if you run `ldd` on an untrusted ELF file, it can execute arbitrary code. Use `readelf -d prog | grep NEEDED` or `objdump -p prog` instead.
</details>

<details>
<summary>14. Why can `strace` slow a syscall-heavy process down by `10x` to `70x`, and what are the low-overhead alternatives?</summary>

`strace` uses `ptrace`. That stops the target process and switches context to `strace` twice per system call, once on entry and once on exit. You still pay this cost even when `-e` filters the calls out. For low-overhead production tracing, use buffering in the kernel and aggregation with eBPF. The tools are `perf trace`, `perf stat -e 'syscalls:*'`, `syscount`, `opensnoop`, `execsnoop` and `bpftrace`.
</details>

<details>
<summary>15. What do `strace` flags `-f`, `-ff`, `-c`, `-T`, `-tt`, `-s 200`, and `-yy` do?</summary>

`-f` traces child processes and threads. `-ff -o prefix` writes one file for each PID or TID. `-c` prints a summary table of total time, calls and errors for each syscall. `-T` prints the time spent inside each syscall. `-tt` prints microsecond wall-clock timestamps. `-s 200` raises the printed string length from 32 to 200 bytes. `-yy` decodes file descriptors into paths and socket IP:port endpoints.
</details>

<details>
<summary>16. Contrast mutexes, spin locks, and hybrid `futex` locks, and explain false sharing (`SP` Chapter 5).</summary>

A spin lock burns CPU cycles, polling in user space until it gets the lock. A sleeping mutex blocks the waiting thread, so the thread leaves the CPU. A Linux `pthread_mutex` is a hybrid **futex**, which stands for *fast userspace mutex*. It first tries an atomic compare-and-swap in user space. It spins briefly if the owner is running, and it calls the `futex()` syscall to sleep only under contention. **False sharing** happens when threads on different cores change independent variables that sit in the same `64`-byte CPU cache line. Each change forces cache-coherency invalidation traffic.
</details>

<details>
<summary>17. How do you read a CPU flame graph (`perf record -F 99 -g`), and how does off-CPU analysis (`offcputime`) complement it?</summary>

In a CPU flame graph, you read each box as a stack frame. The y-axis shows call depth, with ancestors below and children above. The x-axis width is proportional to the fraction of on-CPU samples. The boxes are sorted alphabetically, not by time. Wide plateaus at the top edge show where the CPU spends its cycles directly. Off-CPU analysis fills the gap. It traces scheduler context switches to measure where threads spend time blocked on I/O, on locks (`futex`), or in sleeps.
</details>

<details>
<summary>18. List the nine thread states in Gregg's thread-state analysis model and how you apply the USE method to a thread pool and file descriptors.</summary>

The nine thread states are: User on-CPU, Kernel on-CPU, Runnable (waiting on run queue), Anonymous Paging/Swapping, Disk I/O, Network I/O, Sleeping, Lock wait, and Idle. For a **thread pool**, Utilization is busy threads divided by pool size, Saturation is the request queue length, and Errors are rejected tasks. For **file descriptors**, Utilization is open FDs divided by the `nofile` limit. Saturation is the number of threads waiting for an FD. Errors show up as `EMFILE`, "Too many open files".
</details>

<details>
<summary>19. What causes `[unknown]` frames and truncated call stacks in `perf` profiles, and how do you fix both?</summary>

`[unknown]` frames appear in two cases. The first is stripped symbol tables. Fix it by installing the `-dbgsym` or `-debuginfo` packages, or by compiling with `-g`. The second is code that is JIT-compiled at run time. Fix it with `/tmp/perf-<PID>.map`, with `perf-map-agent`, or with Python 3.12 `-X perf`. If you see truncated stacks, they come from compilers that omit the frame-pointer register with `-fomit-frame-pointer`. Compile with `-fno-omit-frame-pointer` to fix them. In Java, use `-XX:+PreserveFramePointer`. Or use `perf record --call-graph dwarf`.
</details>

<details>
<summary>20. Distinguish `libcuda.so.1` from `libcudart.so.12`, and explain what `CUDA error: no kernel image is available for execution on the device` means.</summary>

`libcuda.so.1` is the user-space half of the **NVIDIA driver**. It is installed on the host, and the container runtime injects it into containers along with `/dev/nvidia*`. `libcudart.so.12`, with `libcublas`, `libcudnn` and `libnccl`, is the **CUDA runtime and toolkit**. It ships inside the container image or the Python wheel. The error `no kernel image is available for execution on the device` means the binary's fatbin has no compiled `cubin` or `PTX` code for your GPU's compute capability, such as `sm_80` or `sm_90`. For example, you rebuild with the right `TORCH_CUDA_ARCH_LIST` or `-gencode` flags.
</details>
