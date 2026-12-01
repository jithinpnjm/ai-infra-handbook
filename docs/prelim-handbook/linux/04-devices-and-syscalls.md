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

Know the patterns that appear in incident logs; use lsblk, ls -l /dev and udevadm info for the actual device.

| Device path | Meaning / operational relevance |
|---|---|
| /dev/sd*, /dev/nvme*, /dev/vd* | SCSI/SATA/USB, NVMe namespaces, and virtio disks |
| /dev/dm-*, /dev/mapper/*, /dev/md* | Device-mapper (LVM, dm-crypt, multipath) and software RAID |
| /dev/loop* | File-backed block devices; images and snaps |
| /dev/tty*, /dev/pts/* | Virtual consoles, serial ports and pseudoterminals |
| /dev/null, /dev/zero, /dev/urandom, /dev/full | Discard, zero stream, kernel random source and deliberate ENOSPC testing |
| /dev/fuse, /dev/kvm, /dev/vfio/* | User-space filesystems, virtualisation and device passthrough |
| /dev/nvidia*, /dev/infiniband/* | GPU and RDMA interfaces; runtimes/device plugins must expose the required nodes and permissions |

Network interfaces are not device nodes; they use the socket API and netlink. Paths such as /dev/shm, /dev/pts and /dev/mqueue are mount points, not hardware devices.

### 4. sysfs: the kernel's device model as a tree

**sysfs** (/sys) exposes the kernel's device model: devices, buses, classes, drivers and selected attributes. It is a virtual filesystem, not persistent storage. The same device can be viewed through /sys/devices (hardware hierarchy), /sys/bus, /sys/class and /sys/block (convenient links).

| Path | Why it matters |
|---|---|
| /sys/bus/pci/devices/<BDF>/ | PCI IDs, bound driver, NUMA node, IOMMU group and PCIe link speed/width |
| /sys/class/net/<IF>/ | Link state, MTU, speed, carrier and interface counters |
| /sys/block/<DEV>/queue/ | Block queue and scheduler attributes |
| /sys/devices/system/node/node*/ | NUMA CPU/memory topology |
| /sys/class/infiniband/<HCA>/ports/ | RDMA port state and link rate |
| /sys/module/<MODULE>/parameters/ | Loaded module parameters |

```bash
readlink -f /sys/block/nvme0n1
cat /sys/bus/pci/devices/0000:3b:00.0/{numa_node,local_cpulist,current_link_speed,current_link_width}
cat /sys/class/net/eth0/{operstate,speed,mtu}
cat /sys/block/nvme0n1/queue/scheduler
```

Some attributes are writable, but a write can change live hardware/kernel behaviour. Changes are usually not persistent and can disrupt production. Understand the attribute, record the old value, and use the owning configuration mechanism (udev, module options, kernel command line or a service) when persistence is required. Do not copy generic tuning values between hardware models.

### 5. procfs and `sysctl`

![procfs, sysctl, hardware inventory and driver binding](/img/linux-prelims/47a-procfs-inventory-drivers.jpg)

*Figure: procfs counters, sysctl and hardware inventory.*

**procfs** (/proc) exposes process and system state. Numeric directories such as /proc/<PID> describe processes; top-level files expose kernel-wide counters and configuration.

| Path | Useful signal |
|---|---|
| /proc/cpuinfo, /proc/meminfo, /proc/vmstat | CPU and memory details (often easier via lscpu and free) |
| /proc/loadavg, /proc/stat, /proc/pressure/* | Load, CPU accounting and PSI |
| /proc/interrupts, /proc/softirqs | Interrupt distribution and softirq activity |
| /proc/diskstats, /proc/partitions | Block-device counters and partition inventory |
| /proc/modules, /proc/devices | Loaded modules and registered device major numbers |
| /proc/mounts, /proc/self/mountinfo | Mount state |
| /proc/cmdline, /proc/version | Boot arguments and running kernel |
| /proc/sys/ | Live kernel tunables |

sysctl is the supported interface to many /proc/sys parameters:

```bash
sysctl net.ipv4.ip_forward vm.swappiness fs.file-max
sudo sysctl -w net.ipv4.ip_forward=1       # runtime change only
sudo sysctl --system                      # apply configured files
```

Runtime writes are lost at reboot. Persist only a justified change in /etc/sysctl.d/NN-name.conf; systemd-sysctl applies it during boot. Some parameters depend on modules being loaded first. Change one value at a time, record the previous value, and validate the effect. Do not treat example tuning values as universal GPU-node defaults.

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

udev rules in /usr/lib/udev/rules.d/, /run/udev/rules.d/ and /etc/udev/rules.d/ are merged and processed in lexical filename order. A same-named file in /etc masks the vendor file. Matching does not stop at the first rule: later matching rules can change properties.

A rule combines **match conditions** with **assignments**:

- Match: ACTION, KERNEL, SUBSYSTEM, DRIVER, ATTR{...}, ATTRS{...}, ENV{...}.
- Assign: SYMLINK+=, OWNER=, GROUP=, MODE=, ENV{...}=, RUN+=.
- == and != test; = sets; += appends; := sets and prevents later changes.

Prefer matching stable hardware attributes (often parent attributes via ATTRS) rather than transient kernel names. Keep rules narrow and idempotent; avoid slow or long-running commands in udev rules.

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

Use udevadm to inspect, test and observe events:

| Command | Purpose |
|---|---|
| udevadm info --query=all --name=/dev/nvme0n1 | Device properties, symlinks and sysfs path |
| udevadm info -a -n /dev/sdX | Walk device and parent attributes for rule matching |
| udevadm monitor --kernel --udev --property | Compare kernel events with processed udev events |
| udevadm test /sys/block/sdX | Simulate rule evaluation |
| udevadm control --reload | Reload rules |
| udevadm trigger --subsystem-match=block | Reprocess existing devices; use narrowly |
| udevadm settle | Wait for queued events to finish |

A device event typically flows from hardware enumeration to a kernel uevent, then through systemd-udevd rule processing, symlink/permission updates and subscribers. Use udevadm monitor to identify which stage is missing.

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

Use the tool that matches the hardware layer; capture the output for fleet comparisons.

| Tool | What to inspect |
|---|---|
| lspci -nnk, lspci -tv, lspci -vv -s BDF | PCI IDs, topology, driver binding, negotiated PCIe link and AER |
| lsusb -t | USB topology |
| lscpu -e, numactl -H, lstopo | CPU, NUMA and PCI locality |
| dmidecode, free -h | Firmware/platform identity, DIMMs and memory |
| lsblk, nvme list, smartctl | Storage inventory and health |
| ethtool -i IF, ethtool IF, rdma link, ibv_devinfo | NIC driver, firmware, link and RDMA state |
| nvidia-smi -L, nvidia-smi -q, nvidia-smi topo -m | GPU identity, health, ECC, clocks and topology |
| dmesg, journalctl -k | Kernel driver and hardware errors |

For GPU/NIC performance, compare PCIe LnkSta with LnkCap, check NUMA locality, and inspect nvidia-smi topo -m. NV# indicates NVLink connectivity; PIX/PXB/PHB describe PCIe paths; NODE/SYS indicate wider NUMA/socket paths. A slower-than-expected path can affect NCCL, RDMA and data movement.

### 9. Drivers, binding and rescans

A driver claims a device by matching identifiers (for PCI, vendor/device IDs). The kernel exposes the current binding under /sys/bus/<bus>/devices/<device>/driver; modinfo, lsmod and dmesg help diagnose missing modules, firmware or binding failures.

```bash
lspci -nnk -s 3b:00.0                       # device and driver in use
readlink /sys/bus/pci/devices/0000:3b:00.0/driver
cat /sys/bus/pci/devices/0000:3b:00.0/modalias
modinfo nvidia | head
journalctl -k -b | grep -iE 'firmware|nvidia|pci|aer'
```

Sysfs supports bind/unbind, reset, remove, rescan and SR-IOV controls. These are disruptive operations, not routine diagnostics. Unbinding or resetting a GPU/NIC/storage controller can terminate workloads, remove the management network or crash the host. Drain the node, verify device ownership and out-of-band access, and follow the platform runbook before any such change. Device passthrough and SR-IOV details belong in the virtualisation chapters.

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

### Checkpoint questions (12)

Imagine you are on call, and someone asks you each of these questions in turn. For example, you might be asked why `fstab` mounted the wrong disk. Answer in your own words, using the facts you have learned.

<details>
<summary>1. What is a device file in `/dev`, what do `b`, `c`, `p`, and `s` mean, and how does the kernel use major and minor numbers?</summary>

A device file is an inode in `/dev` that sends file operations (`open`, `read`, `write`, `ioctl`) to a kernel device driver instead of to a disk file. `b` is a block device, which has fixed-size addressable blocks and is cached. `c` is a character device, which is an unbuffered byte stream or an `ioctl` interface. `p` is a named pipe (FIFO), and `s` is a Unix domain socket. The kernel identifies block and character devices by two numbers. The **major** number names the driver class, which is listed in `/proc/devices`. The **minor** number names the specific drive, partition or GPU instance.
</details>

<details>
<summary>2. Why must you never put `/dev/sda1` or `/dev/sdb1` directly into `/etc/fstab`, and what four stable alternatives exist?</summary>

Consider a server where one drive fails and the others are renumbered. The kernel assigns `sda`, `sdb` and `sdc` in enumeration order. That order can change across reboots, or when a drive fails or is hot-plugged. Then `/dev/sdb1` points at a different disk. Use one of four stable identifiers instead. You can use `UUID=...` from `/dev/disk/by-uuid/`, `LABEL=...` from `/dev/disk/by-label/`, a `/dev/disk/by-id/...` path built from bus, model, serial or WWN, or an LVM or device-mapper path such as `/dev/mapper/vg-lv`.
</details>

<details>
<summary>3. What is the difference between `/dev/sda` and `/sys/devices/.../block/sda`?</summary>

`/dev/sda` is the block device node that programs open to read and write disk sectors. The `/sys/devices/.../block/sda` directory, which `/sys/block/sda` links to, is different. It is the `sysfs` directory that exposes the kernel's device model and management attributes. Those attributes include `dev`, `size`, `ro`, `queue/scheduler`, `queue/rotational` and `uevent`, plus the partition subdirectories `sda1` and `sda2`.
</details>

<details>
<summary>4. How do `/sys/devices`, `/sys/bus`, `/sys/class`, and `/sys/block` relate to each other?</summary>

`/sys/devices` is the true physical hierarchy. It follows how buses, bridges and ports are wired together. `/sys/bus` groups devices by bus type, such as `pci`, `scsi`, `usb` and `nvme`. `/sys/class` groups them by function, such as `net`, `block`, `infiniband` and `hwmon`. `/sys/block` lists block devices. The last three are symbolic-link views that point back into `/sys/devices`.
</details>

<details>
<summary>5. Which `sysfs` files tell you a PCI device's NUMA node, local CPU cores, and PCIe link training speed and width?</summary>

Under `/sys/bus/pci/devices/<BDF>/`, the file `numa_node` gives the NUMA node index. The file `local_cpulist` lists the local CPU cores. The files `current_link_speed` and `current_link_width` show the negotiated speed and lane width. Compare them with `max_link_speed` and `max_link_width` to see the rated values.
</details>

<details>
<summary>6. How does `sysctl` map to `/proc/sys/`, and how do you make a kernel parameter change survive a reboot?</summary>

`sysctl` turns dots into slashes under `/proc/sys/`. So `net.ipv4.ip_forward` is `/proc/sys/net/ipv4/ip_forward`. Running `sudo sysctl -w key=val` changes only the live value in memory. To survive a reboot, write `key = val` into a file such as `/etc/sysctl.d/90-custom.conf`, and apply it with `sudo sysctl --system`.
</details>

<details>
<summary>7. Trace the full event path from plugging in a USB disk to `/dev/disk/by-id/...` appearing.</summary>

The USB and SCSI drivers enumerate the device first. The kernel then creates the `/dev/sdX` node in `devtmpfs`, with default `root` ownership, and emits a `uevent` with `ACTION=add`, `DEVPATH`, `SUBSYSTEM=block`, `MAJOR` and `MINOR`. `systemd-udevd` evaluates all the `.rules` files in lexical order. It runs helpers such as `ata_id` or `scsi_id` through `IMPORT{program}`, and sets `OWNER`, `GROUP` and `MODE`. It creates the `/dev/disk/by-id/` and `by-uuid/` symlinks, then broadcasts the processed `UDEV` event to subscribers.
</details>

<details>
<summary>8. How does `udev` order rule files across `/usr/lib/udev/rules.d/` and `/etc/udev/rules.d/`, and does it stop at the first matching rule?</summary>

`udev` merges rule files from `/usr/lib/udev/rules.d/`, `/run/udev/rules.d/` and `/etc/udev/rules.d/`. It sorts them lexically by file name, so `60-...` runs before `90-...`. A file in `/etc/udev/rules.d/` with the same name masks the vendor file in `/usr/lib/udev/rules.d/`. Unlike a firewall, `udev` evaluates **every** matching rule from start to finish, unless `GOTO` or `:=` is used.
</details>

<details>
<summary>9. How do you inspect a device's matchable attributes, test a new `udev` rule, and apply it without rebooting?</summary>

Run `udevadm info -a -n /dev/sdX` to walk the device's `ATTRS{...}` and those of its parent devices. Simulate the rules with `sudo udevadm test /sys/block/sdX`. To apply changes live, run `sudo udevadm control --reload`, then `sudo udevadm trigger --subsystem-match=block --action=change`.
</details>

<details>
<summary>10. When should you use `/dev/disk/by-id/`, `/dev/disk/by-path/`, and `/dev/disk/by-uuid/`?</summary>

Use `by-id`, which is built from the model and serial or WWN, to identify one physical drive wherever it sits. Use `by-path`, which is built from the PCI slot and port, to identify a drive bay or slot across drive swaps. Use `by-uuid`, the filesystem UUID, in `/etc/fstab`. The right filesystem then mounts regardless of controller or slot changes.
</details>

<details>
<summary>11. Explain the `nvidia-smi topo -m` labels `NV#`, `PIX`, `PXB`, `PHB`, `NODE`, and `SYS`.</summary>

`NV#` means the devices connect through `#` NVLink lanes, which is the highest bandwidth. `PIX` crosses at most one PCIe switch. `PXB` crosses several PCIe switches without crossing a host bridge. `PHB` crosses a PCIe host bridge within one NUMA node. `NODE` crosses NUMA nodes within a socket. `SYS` crosses the inter-socket SMP link, which is the slowest.
</details>

<details>
<summary>12. How does a container get access to GPUs and InfiniBand RDMA devices on a Linux host?</summary>

The container runtime does this, through `nvidia-container-toolkit` with CDI, or through the Kubernetes device plugin. It bind-mounts the required `/dev/nvidia*` and `/dev/infiniband/*` character nodes into the container's `/dev`, such as `uverbs*` and `rdma_cm`. It grants major and minor access in the container's device cgroup, which uses an eBPF program under cgroup v2. It also mounts the matching host `libcuda.so` user-space libraries.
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

![ELF format, sections, segments and dynamic linking](/img/linux-prelims/23-elf-syscalls-strace.jpg)

*Figure: ELF structure, program headers, libraries and system calls.*

**ELF (Executable and Linkable Format)** is the Linux binary format for executables, shared libraries, object files and core dumps. When a binary fails to start, inspect its architecture, interpreter and library dependencies before debugging application code.

ELF has two useful views:

- **Sections** serve linkers/debuggers: `.text` (code), `.rodata` (constants), `.data`/`.bss` (globals), symbol tables and debug information.
- **Program segments** serve the kernel loader: `LOAD` segments are mapped into memory; `INTERP` names the dynamic linker; `GNU_STACK` and `GNU_RELRO` describe security-related memory properties.

```bash
file ./app                         # architecture, PIE, interpreter, static/dynamic
readelf -h ./app                   # ELF type and machine architecture
readelf -l ./app                   # LOAD and INTERP program headers
readelf -d ./app                   # NEEDED libraries, RPATH/RUNPATH
readelf -V ./app                   # symbol version requirements
readelf -S ./app | grep -E 'debug|symtab'
```

A binary built for the wrong architecture fails with `Exec format error`. A missing `PT_INTERP` loader can produce `No such file or directory` even when the binary exists (for example, glibc binary on a minimal musl image). Keep debug symbols or separate debuginfo packages for production profiling; stripping a binary without retaining symbols makes post-incident analysis harder.

### 3. The process address space

A process has its own **virtual address space**. Typical regions include code, data/BSS, heap, memory-mapped files and shared libraries, thread stacks, vDSO/vvar and kernel space. The heap may grow through `brk`; mappings are created with `mmap`. Each thread has its own stack.

Inspect the live layout with:

```bash
cat /proc/PID/maps                 # mappings, permissions, backing file
pmap -x PID                        # mapping sizes and resident memory
grep -E 'Vm(Size|RSS|Data|Stk)' /proc/PID/status
```

**VIRT/VSZ** is mapped virtual address space; **RSS** is resident physical memory. A large mapping does not imply the same amount of RAM is resident: demand paging allocates physical pages when touched. `malloc()` is a library allocator, not a syscall; it obtains arenas from the kernel using `brk` or `mmap`, and freed memory may remain in allocator arenas. This explains why a Python worker's RSS may stay high after objects are deleted or garbage collection runs. Diagnose with RSS and cgroup memory, not VIRT alone; worker recycling or allocator changes are workload-specific mitigations.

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

A dynamically linked executable records required libraries in its `DT_NEEDED` entries. The dynamic linker (`ld.so`) resolves them using the executable's RPATH/RUNPATH, `LD_LIBRARY_PATH`, the loader cache and default library directories. The detailed search order and configuration are covered in the earlier shared-library section (chapter 1.7); here, focus on production diagnosis.

A library commonly has three names:

```text
libfoo.so          linker name: used at build time with -lfoo
libfoo.so.1        soname: ABI compatibility name recorded in DT_NEEDED
libfoo.so.1.2.3    real name: actual library file
```

A missing soname, incompatible ABI, wrong architecture or unintended `LD_LIBRARY_PATH` entry can prevent startup or load the wrong library. Use `readelf -d`, `readelf -V`, `ldconfig -p` and `LD_DEBUG=libs` to investigate. `ldd` is convenient for trusted binaries, but do not run it on untrusted executables; inspect dependencies with `readelf -d` or `objdump -p` instead.

### 6. Watching a program: `strace` and `ltrace` in practice

When an application hangs, fails silently or cannot find a file, `strace` shows the system-call boundary. Start with a short, filtered trace:

```bash
strace -f -ttT -o /tmp/trace.log ./app args   # follow children, timestamp and syscall duration
strace -f -e trace=file ./app                # file/path operations
strace -f -e trace=network ./app             # socket/connect/send/receive
strace -f -e trace=process ./app             # fork/clone/exec/wait
strace -c -p PID                             # syscall count/time summary; Ctrl-C to stop
strace -yy -e trace=network -p PID            # decode FDs and socket endpoints
grep -E 'ENOENT|EACCES|ECONN|ETIMEDOUT' /tmp/trace.log
```

Interpret common patterns:

- `ENOENT`: missing config, executable, library or path component.
- `EACCES`: permissions, security policy or `noexec` mount.
- `futex(...WAIT...)`: waiting on a lock/condition; correlate with thread stacks.
- `epoll_wait`/`poll`: waiting for an event; inspect the socket or FD.
- `ioctl` on `/dev/nvidia*`: GPU driver interaction; correlate with kernel logs and NVIDIA Xid events.
- Long syscall duration (`-T`): blocked I/O, network, lock or driver path; the syscall name alone is not root cause.

`strace` uses ptrace and can heavily perturb syscall-intensive workloads. Keep production traces short and filtered; for high-rate or lower-overhead observation, use perf/eBPF tools such as `syscount`, `opensnoop` and `execsnoop`. `ltrace` observes dynamic-library calls, but is less reliable with static binaries and some modern PIE applications.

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

### Checkpoint questions (12)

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
<summary>5. Why does a Python data-loader worker's `RSS` often remain high even after `del` and `gc.collect()`, and how do you mitigate it?</summary>

Python's object allocator and glibc `malloc` both manage memory in large arenas. If even one small object is still alive inside an arena, the allocator cannot return that arena's pages to the OS. You can reduce this in three ways. Recycle the worker processes periodically, using `maxtasksperchild` or `persistent_workers` tuning. Preload `libjemalloc.so.2` or `libtcmalloc.so.4`. Or tune `MALLOC_ARENA_MAX` or `MALLOC_TRIM_THRESHOLD_`.
</details>

<details>
<summary>6. How does a system call transition from a C library wrapper to the kernel and back, and why are `clock_gettime` and `gettimeofday` invisible in `strace`?</summary>

The C wrapper places the syscall number and the arguments in CPU registers, then executes `syscall` on `x86-64` or `svc` on `ARM64`. That traps into ring 0. On failure, the kernel returns `-errno`. The wrapper then sets the thread-local `errno` and returns `-1`. The hot timekeeping calls, `clock_gettime`, `gettimeofday` and `getcpu`, run in user space through the **`vDSO`** page that the kernel maps. They never switch modes, so `ptrace` and `strace` never see them.
</details>

<details>
<summary>7. Distinguish a shared library's linker name, soname, and real name (`libfoo.so`, `libfoo.so.1`, `libfoo.so.1.2.3`).</summary>

`libfoo.so` is the **linker name**. It is a symlink, shipped in the `-dev` or `-devel` package, that `ld` uses when you compile with `-lfoo`. `libfoo.so.1` is the **soname**. It encodes the major ABI version, it is recorded inside the `DT_NEEDED` entries of executables, and `ldconfig` manages it. `libfoo.so.1.2.3` is the **real name**, the actual shared object file on disk.
</details>

<details>
<summary>8. What causes `version 'GLIBC_2.34' not found` and `version 'GLIBCXX_3.4.30' not found`, and how do you prevent each?</summary>

`GLIBC_2.34 not found` means the binary was compiled on a distribution with glibc 2.34 or newer, and it is now running on an older OS. For example, build on the oldest OS you support, such as inside `manylinux` containers, to prevent it. `GLIBCXX_3.4.30 not found` usually happens when a conda environment, or a vendor directory in `LD_LIBRARY_PATH`, supplies an older `libstdc++.so.6`. That older copy shadows the newer `libstdc++.so.6` on the host.
</details>

<details>
<summary>9. What do `LD_PRELOAD` and `LD_DEBUG=libs` do, and why should you never run `ldd` on an untrusted binary?</summary>

`LD_PRELOAD=/path/lib.so` loads that library before all the others, so its symbols override the standard ones. People use it for `jemalloc` or `tcmalloc`, or for profiling. Setuid binaries ignore it. `LD_DEBUG=libs ./prog` prints every directory and file that `ld.so` searches. Some `ldd` implementations run the binary through the dynamic loader. So if you run `ldd` on an untrusted ELF file, it can execute arbitrary code. Use `readelf -d prog | grep NEEDED` or `objdump -p prog` instead.
</details>

<details>
<summary>10. Why can `strace` slow a syscall-heavy process down by `10x` to `70x`, and what are the low-overhead alternatives?</summary>

`strace` uses `ptrace`. That stops the target process and switches context to `strace` twice per system call, once on entry and once on exit. You still pay this cost even when `-e` filters the calls out. For low-overhead production tracing, use buffering in the kernel and aggregation with eBPF. The tools are `perf trace`, `perf stat -e 'syscalls:*'`, `syscount`, `opensnoop`, `execsnoop` and `bpftrace`.
</details>

<details>
<summary>11. What do `strace` flags `-f`, `-ff`, `-c`, `-T`, `-tt`, `-s 200`, and `-yy` do?</summary>

`-f` traces child processes and threads. `-ff -o prefix` writes one file for each PID or TID. `-c` prints a summary table of total time, calls and errors for each syscall. `-T` prints the time spent inside each syscall. `-tt` prints microsecond wall-clock timestamps. `-s 200` raises the printed string length from 32 to 200 bytes. `-yy` decodes file descriptors into paths and socket IP:port endpoints.
</details>

<details>
<summary>12. Distinguish `libcuda.so.1` from `libcudart.so.12`, and explain what `CUDA error: no kernel image is available for execution on the device` means.</summary>

`libcuda.so.1` is the user-space half of the **NVIDIA driver**. It is installed on the host, and the container runtime injects it into containers along with `/dev/nvidia*`. `libcudart.so.12`, with `libcublas`, `libcudnn` and `libnccl`, is the **CUDA runtime and toolkit**. It ships inside the container image or the Python wheel. The error `no kernel image is available for execution on the device` means the binary's fatbin has no compiled `cubin` or `PTX` code for your GPU's compute capability, such as `sm_80` or `sm_90`. For example, you rebuild with the right `TORCH_CUDA_ARCH_LIST` or `-gencode` flags.
</details>
