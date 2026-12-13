---
id: "tr-linux-04"
title: "Devices, /proc and system calls"
sidebar_label: "4. Devices and syscalls"
sidebar_position: 4
description: "Device files, sysfs, procfs, udev, and how a program runs: ELF, system calls, libraries and strace, with GPU node failure cases."
---

# Devices, /proc and system calls

## 1.10 Devices, udev, sysfs and procfs

### Basics before you start

In simple words, this part is about how Linux shows hardware to programs. Six ideas come up again and again, so learn them first.

- **Device file.** A special file in `/dev` that stands in for a piece of hardware. You read and write it like a normal file, but the kernel sends the work to a driver. Example: `echo hi > /dev/null` works, and the data goes nowhere.
- **Major and minor numbers.** Two numbers the kernel keeps where a normal file shows its size. The major number picks the driver. The minor number picks one device that driver manages. Example: `ls -l /dev/sda1` shows `8, 1`, which means the SCSI disk driver, partition 1.
- **Driver.** Kernel code that knows how to talk to one kind of hardware. Example: the NVIDIA driver handles `/dev/nvidia0`.
- **udev.** A user-space daemon that runs when hardware appears. It sets the device name, the owner, the permissions and any extra links. Example: `udevadm monitor` shows these events as they happen.
- **sysfs.** The `/sys` folder tree, where the kernel shows each device as a directory with small text files. Example: `cat /sys/block/sda/size` prints the disk size in 512-byte sectors.
- **procfs.** The `/proc` folder, where the kernel shows process and system state as text files. Example: `cat /proc/meminfo` prints memory counters.

### 1. Device files: hardware as files

![Device files](/img/tr/linux-04/01-device-files.jpg)

*Figure 1.10.1. Block and character devices, major and minor numbers, and the common files in /dev.*

Unix exposes most hardware through the same file interface you use for ordinary files. A device file lives in `/dev` and looks like any other file: you can list it, read it, write to it, and check who may use it. When you open it, though, the kernel hands your reads and writes to a device driver instead of a disk filesystem. The file is a doorway, and the driver is the room behind it.

```bash
echo blah > /dev/null      # the kernel's null driver accepts and discards the data
```

Any program that can read and write files can talk to many devices, and some work with ordinary tools such as `cat`, `dd` and `less`. A plain read and write interface cannot express everything a device can do, though. The rest goes through the `ioctl` system call, as the NVIDIA driver does, or through `sysfs` attributes.

#### Types and numbers

```text
brw-rw---- 1 root disk 8, 1 Sep  6 08:37 /dev/sda1
crw-rw-rw- 1 root root 1, 3 Sep  6 08:37 /dev/null
crw-rw-rw- 1 root root 195, 0 Sep 6 08:37 /dev/nvidia0
prw-r--r-- 1 root root    0 Mar  3 19:17 /run/fifo
srw-rw-rw- 1 root root    0 Dec 18 07:43 /dev/log
```

| First char | Type | Meaning |
|---|---|---|
| `b` | **Block device** | Data accessed in fixed-size blocks, with random access by block number; the kernel can cache and reorder it. Disks, partitions, loop devices, device-mapper volumes. |
| `c` | **Character device** | A stream of bytes, no fixed size and no going back. Terminals, `/dev/null`, `/dev/random`, GPUs' control nodes, many drivers' `ioctl` interfaces. |
| `p` | Named pipe (FIFO) | Like a pipe, but with a name. |
| `s` | Unix domain socket | An inter-process communication endpoint (`/dev/log`, `/run/docker.sock`). Usually found outside `/dev`. |

For block and character devices, the two numbers where a file size would normally be are the **major** and **minor** device numbers. For example, `8, 1` identifies `/dev/sda1`. Those numbers, not the file name, are how the kernel knows which device it is talking to. The major number selects the driver (the device class), and the minor number selects the instance within that driver. For a disk, minor 0 is the whole disk, and minors 1, 2 and so on are its partitions. The file's owner, group and permission bits decide who may use the device. Loaded drivers and their major numbers are listed in `/proc/devices`.

Network interfaces are the exception: `eth0`, `ens3` and `ib0` have no device file. The kernel offers them through the socket API and netlink instead.

#### Naming: why enumeration order is a trap

A server has three data disks named `sda`, `sdb` and `sdc`. One morning `sdb` fails, the machine reboots, and the old `sdc` comes back as `sdb`. An `fstab` entry that said `/dev/sdb1` now mounts the wrong disk, or none at all. Nothing broke inside the filesystem: the name moved. Names such as `/dev/sda` are assigned in the order the kernel's drivers find devices, which can change between boots or when a disk is added or fails.

So never write `sdX` names in persistent configuration. Use the filesystem UUID or label (`UUID=...`, chapter 1.12), an LVM or device-mapper name such as `/dev/mapper/vg-lv`, or the persistent symbolic links udev creates under `/dev/disk/` (section 5). The same applies to network interfaces (use predictable names such as `enp3s0`) and GPUs: `nvidia0` and `nvidia1` indices can be reordered, so refer to a GPU by its UUID (`nvidia-smi -L`) or PCI bus ID.

### 2. The common device files

| Device file(s) | Meaning |
|---|---|
| `/dev/sd*` (`sda`, `sda1`) | SCSI/SATA/SAS/USB disks. Letters per disk, numbers per partition. List with `lsscsi`, `lsblk`. |
| `/dev/nvme*` (`nvme0n1`, `nvme0n1p1`) | NVMe SSDs: controller `nvme0`, namespace `n1`, partition `p1`. List with `nvme list` or `lsblk`. |
| `/dev/vd*`, `/dev/xvd*` | Virtio and Xen virtual disks in VMs. (On GCP and AWS you may see `nvme*` for persistent disks too.) |
| `/dev/dm-*`, `/dev/mapper/*` | Device-mapper block devices: LVM volumes, dm-crypt (LUKS), multipath (chapter 1.13). |
| `/dev/md*` | Linux software RAID (`md`) arrays. |
| `/dev/loop*` | Loop devices: a file used as a block device (`losetup`; container image layers, snaps). |
| `/dev/sr*` | CD and DVD optical drives (read-only access). |
| `/dev/tty*`, `/dev/pts/*`, `/dev/tty` | Terminals: `ttyN` virtual consoles, `pts/N` pseudoterminals (every SSH or terminal-emulator session), and `/dev/tty` (the controlling terminal of the current process). |
| `/dev/ttyS*`, `/dev/ttyUSB*`, `/dev/ttyACM*` | Serial ports and USB serial adapters (BMC serial-over-LAN consoles, switch consoles, microcontrollers). `COM1` is `/dev/ttyS0`. Access usually requires the `dialout` group; talk with `screen /dev/ttyUSB0 115200`. |
| `/dev/null`, `/dev/zero` | Discard sink; endless zero bytes. |
| `/dev/random`, `/dev/urandom` | Kernel random number generator (on current kernels both are cryptographically secure and non-blocking once seeded; `getrandom()` is the preferred API). |
| `/dev/mem`, `/dev/kmem`, `/dev/port` | Raw memory and I/O ports; heavily restricted or absent for security. |
| `/dev/fuse` | The interface for user-space filesystems (SSHFS, rclone mount). |
| `/dev/kvm`, `/dev/vhost-*`, `/dev/vfio/*` | Hardware virtualisation and device-passthrough interfaces. |
| `/dev/nvidia0 ... N`, `/dev/nvidiactl`, `/dev/nvidia-uvm`, `/dev/nvidia-modeset`, `/dev/nvidia-caps/*` | The NVIDIA driver's nodes: one per GPU, a control node, unified-memory nodes, mode-setting, and MIG/capability nodes. Created by the driver module and by `nvidia-modprobe`. |
| `/dev/infiniband/uverbs*`, `rdma_cm`, `umad*` | RDMA user-space verbs, connection manager and management nodes used by InfiniBand/RoCE stacks and MPI/NCCL. |
| `/dev/gdrdrv` | GPUDirect RDMA helper device (when the module is loaded). |
| `/dev/shm`, `/dev/pts`, `/dev/mqueue` | Not devices: tmpfs/devpts/mqueue filesystems mounted under `/dev`. Containers mount their own. |
| `/dev/disk/by-*`, `/dev/block/MAJ:MIN` | udev-maintained symbolic links (section 5). |
| `/dev/stdin`, `/dev/stdout`, `/dev/stderr`, `/dev/fd/N` | Symbolic links into `/proc/self/fd`; how `<(command)` process substitution appears as a file name. |

### 3. sysfs: the kernel's device model as a tree

![sysfs](/img/tr/linux-04/02-sysfs.jpg)

*Figure 1.10.2. /sys/devices is the true tree; bus, class and block are views.*

Reading `/sys/class/net/eth0/speed` gives you the link speed, and no program had to ask the NIC for it: the kernel keeps the value in a file. **sysfs**, mounted at `/sys`, is a virtual filesystem that exists only in memory, and the kernel uses it to expose its device model. Every device, bus, driver and class appears as a directory. Each **attribute** appears as a small file, usually holding one value.

**`/sys/devices`** is the true tree, and it follows how hardware is attached. A SATA disk `/dev/sda` might live at `/sys/devices/pci0000:00/0000:00:17.0/ata3/host0/target0:0:0/0:0:0:0/block/sda`. That long path tells you which PCI controller and which ATA or SCSI port the device sits on, read from the wide part to the narrow part. Inside it, `cat dev` prints `8:0` and `cat size` prints the disk's total 512-byte sector count. Each partition has its own subdirectory with its own `dev`, `partition`, `size`, `start` and `stat`. The `/dev` file *uses* the device, and the sysfs path *describes and manages* it.

**`/sys/bus`, `/sys/class` and `/sys/block`** are convenient views of the same tree, symbolic links into `/sys/devices` organised by bus, by function and by block-ness (`ls -l /sys/block` shows the real paths). Within a device directory, `dev` gives `MAJOR:MINOR`, `uevent` lists event properties, `subsystem` links to the bus or class, and `driver` links to the bound driver.

Paths below are relative to `/sys`.

| Path | What it tells you or lets you set |
|---|---|
| `block/sda/size`, `block/sda/queue/{rotational,scheduler,nr_requests,read_ahead_kb,max_sectors_kb}` | Size in 512-byte sectors; whether it is spinning; the I/O scheduler (writable: `echo none > .../scheduler`); queue tuning |
| `block/nvme0n1/device/{model,serial,firmware_rev,numa_node}` | NVMe identity and NUMA locality |
| `class/net/eth0/{address,mtu,speed,duplex,operstate,carrier,statistics/*}` | Link state and counters; `device ->` shows which PCI device the NIC is |
| `class/infiniband/mlx5_0/ports/1/{state,phys_state,rate,lid,sm_lid}` | InfiniBand port state ("4: ACTIVE"), link rate, LID |
| `bus/pci/devices/0000:3b:00.0/{vendor,device,class,numa_node,local_cpulist,current_link_speed,current_link_width,max_link_speed,max_link_width,driver,iommu_group,reset,remove,rescan}` | PCI identity, locality, **PCIe link training result**, bound driver, IOMMU group, hot-remove and reset |
| `bus/pci/devices/.../{sriov_totalvfs,sriov_numvfs,driver_override}` | SR-IOV virtual functions (writable); force a driver for passthrough |
| `bus/pci/rescan` | Re-enumerate the PCI bus after a hot-plug or reset |
| `class/hwmon/hwmon*/{name,temp*_input,fan*_input}`, `class/thermal/thermal_zone*/temp` | Sensor values (millidegrees for temperatures) |
| `devices/system/cpu/cpu*/{online,topology/*,cpufreq/*,cache/index*/}` | CPU hotplug, topology, frequency scaling governor, caches |
| `devices/system/node/node*/{cpulist,meminfo,distance,hugepages/*}` | **NUMA** topology: CPUs and memory per node, distances, hugepage pools |
| `kernel/mm/transparent_hugepage/{enabled,defrag}` | THP controls (chapter 1.17) |
| `module/nvidia/parameters/*`, `module/*/version` | Module parameters and versions |
| `fs/cgroup/*` | cgroup v2 tree (chapter 1.18) |
| `class/dmi/id/{product_name,sys_vendor,bios_version,board_serial}` | Hardware identity (what `dmidecode` prints) |

```bash
cat /sys/block/sda/dev                                  # 8:0, the major:minor of /dev/sda
readlink -f /sys/block/sda                              # the real hardware path
cat /sys/bus/pci/devices/0000:3b:00.0/numa_node         # which NUMA node a PCI device (GPU/NIC) is on
cat /sys/class/net/eth0/speed /sys/class/net/eth0/operstate
cat /sys/bus/pci/devices/0000:3b:00.0/current_link_speed /sys/bus/pci/devices/0000:3b:00.0/max_link_width
echo none | sudo tee /sys/block/nvme0n1/queue/scheduler  # change I/O scheduler (not persistent)
```

Changes made by writing to sysfs are not persistent. They last until reboot or until the device is reset. To persist them, use udev rules (`ATTR{...}=...`), `systemd-tmpfiles` (`w /sys/...`), kernel command-line options, or module parameters in `/etc/modprobe.d/`.

### 4. procfs and `sysctl`

![procfs and sysctl](/img/tr/linux-04/03-procfs-sysctl.jpg)

*Figure 1.10.3. Live kernel views in /proc and tunables in /proc/sys.*

`/proc` began with process information (numeric directories, chapter 1.8) and later grew to hold system-wide state.

| Path | Contents |
|---|---|
| `/proc/cpuinfo` | Per-CPU model, flags, frequency (`lscpu` formats it) |
| `/proc/meminfo`, `/proc/vmstat`, `/proc/buddyinfo`, `/proc/slabinfo` | Memory statistics (chapter 1.17) |
| `/proc/loadavg`, `/proc/uptime`, `/proc/stat`, `/proc/pressure/*` | Load, uptime, CPU time counters, PSI |
| `/proc/interrupts`, `/proc/softirqs`, `/proc/irq/N/smp_affinity{,_list}` | Interrupt counts per CPU; **interrupt-to-core affinity** (pin a NIC or GPU interrupt) |
| `/proc/devices`, `/proc/partitions`, `/proc/diskstats` | Registered major numbers, partitions, disk counters |
| `/proc/modules` (= `lsmod`), `/proc/driver/nvidia/*` | Modules; NVIDIA driver version and per-GPU information |
| `/proc/mounts`, `/proc/self/mountinfo` | Mounted filesystems |
| `/proc/net/*` | Network tables (`dev`, `tcp`, `route`, `arp`, `snmp`) |
| `/proc/cmdline`, `/proc/version`, `/proc/config.gz` | Kernel command line; version; build configuration (if enabled) |
| `/proc/sys/` | **Tunable kernel parameters**, one file per value |

#### `/proc/sys` and `sysctl`

Everything under `/proc/sys` is a live kernel setting: no configuration file, only the values the kernel is using right now. Read with `cat`, change by writing:

```bash
cat /proc/sys/net/ipv4/ip_forward
echo 1 | sudo tee /proc/sys/net/ipv4/ip_forward      # immediate, lost at reboot
```

The **`sysctl`** command shows the same tree with dots in place of slashes:

```bash
sysctl net.ipv4.ip_forward                  # read
sudo sysctl -w net.ipv4.ip_forward=1        # write (runtime only)
sysctl -a | grep -i hugepages               # search all parameters
sudo sysctl --system                        # apply all configuration files now
```

Put settings in `/etc/sysctl.d/NN-name.conf` (or `/etc/sysctl.conf`) to make them survive a reboot. `systemd-sysctl` applies them at boot, later files override earlier ones, and vendor defaults live in `/usr/lib/sysctl.d/`:

```text
# /etc/sysctl.d/90-gpu-node.conf
vm.swappiness = 1
vm.max_map_count = 1048576
kernel.numa_balancing = 0
net.core.rmem_max = 268435456
net.core.wmem_max = 268435456
```

Parameter groups: `kernel.*` (pid_max, panic behaviour, `kernel.yama.ptrace_scope`, `kernel.core_pattern`), `vm.*` (swappiness, dirty ratios, overcommit, `nr_hugepages`, `max_map_count`), `net.*` (buffers, congestion control, forwarding, conntrack), `fs.*` (`file-max`, `inotify.max_user_watches`).

Change **one thing at a time**, with a measurable reason, and write down the old value. Some values only take effect on new connections or processes. A few depend on a module being loaded (`net.bridge.*` needs `br_netfilter`), and without it a boot-time sysctl can fail silently. Tuned values for GPU and HPC nodes appear in chapters 1.22 and 1.28.

### 5. udev: from hardware events to device files

![udev](/img/tr/linux-04/04-udev.jpg)

*Figure 1.10.4. From uevent to a device file: rules, order and persistent names.*

#### The problem and the design

When you plug in a USB drive, the kernel notices the new hardware, but it does not decide what the device should be called, who may open it, or which extra names should point at it. Those are policy decisions, and policy does not belong in the kernel. So the kernel emits an event, and a user-space daemon, `systemd-udevd`, reads the event, applies a set of rules, and leaves the device in its final state.

Device files are needed very early in boot, but udev itself needs some to start. The answer is **devtmpfs**, an in-memory filesystem mounted on `/dev` early in boot. The kernel creates a node there for every device it discovers, defaulting to `root:root` and mode 0600 or 0660. udev does not create the nodes: it adjusts them by setting owner, group and mode, creating extra symbolic links, importing properties and running actions.

The kernel event is a **uevent**, a set of `KEY=value` properties:

```text
ACTION=add
DEVPATH=/devices/pci0000:00/0000:00:1a.0/usb1/1-1/1-1.2/1-1.2:1.0/host4/target4:0:0/4:0:0:3/block/sde
DEVTYPE=disk
MAJOR=8
MINOR=64
SEQNUM=2752
SUBSYSTEM=block
```

`ACTION` is `add`, `remove`, `change`, `bind`, `unbind`, `move`, `online` or `offline`. A `change` event announces media changes, resizes and many driver state changes.

#### Rules

Rules files end in `.rules`, and udev reads them from `/usr/lib/udev/rules.d/` (vendor defaults), `/etc/udev/rules.d/` (administrator rules and overrides; a file with the same name as a vendor file masks it) and `/run/udev/rules.d/`.

udev merges all the files and processes them in lexical order of file name, which is why they carry numeric prefixes such as `60-persistent-storage.rules`, `70-uaccess.rules` and `99-local.rules`. A lower number runs first, so a higher number gets the last word. Unlike a firewall, udev does not stop at the first match, except where a rule uses `GOTO` or `:=`. Every matching rule can add to the state of the event.

A rule is one line of comma-separated **matches** and **assignments**. Matches use `==` and `!=`. Assignments use `=` (set, replacing earlier values), `+=` (add), and `:=` (set and forbid later changes). Right-hand sides may use shell-style patterns: `*`, `?`, `[ ]` and `|`.

| Match key | Matches |
|---|---|
| `ACTION` | `add`, `remove`, `change` ... |
| `KERNEL` | The kernel's device name (`sd*`, `nvme[0-9]n[0-9]`, `loop*`) |
| `SUBSYSTEM`, `SUBSYSTEMS` | The device's subsystem; `SUBSYSTEMS` also checks parents |
| `DRIVER`, `DRIVERS` | The driver bound to it (or a parent) |
| `ATTR{name}`, `ATTRS{name}` | A sysfs attribute of the device (or of any parent, for `ATTRS`). `ATTRS` is the one you usually want when matching on hardware |
| `ENV{key}` | A property of the event (including those imported by other rules) |
| `TAG`, `TEST{...}` | A tag; whether a file exists |
| `PROGRAM`, `RESULT` | Run a program and match its output |

Assignments do the work. `NAME` applies only to network devices, because the kernel names device nodes itself. `SYMLINK+=` adds extra names. `OWNER`, `GROUP` and `MODE` set permissions. `TAG+=` adds a tag. `ENV{key}=` sets a property. `ATTR{name}=` writes a sysfs attribute. `RUN+=` runs a program after processing. `IMPORT{program}=` runs a program and imports its `KEY=value` output as properties. `GOTO` and `LABEL` jump within the file. Substitutions include `%k` (kernel name), `%n` (device number), `%p` (device path), `%M`/`%m` (major/minor), `$attr{file}`, `$env{key}`, `$devnode`, and `%%` for a literal `%`.

#### Reading a vendor rule

The default persistent-name rules identify a disk and create `by-id` links:

```text
# 60-persistent-storage.rules (simplified)
# 1. Ask ata_id for the serial number of whole ATA disks, import the answer as properties:
KERNEL=="sd*[!0-9]|sr*", ENV{ID_SERIAL}!="?*", SUBSYSTEMS=="scsi", ATTRS{vendor}=="ATA", IMPORT{program}="ata_id --export $devnode"
# 2. Once ID_SERIAL is set, create the by-id symlink:
KERNEL=="sd*|sr*", ENV{DEVTYPE}=="disk", ENV{ID_SERIAL}=="?*", SYMLINK+="disk/by-id/$env{ID_BUS}-$env{ID_SERIAL}"
```

Rule 1 matches a whole-disk device (name starts with `sd`, no digit) that has no `ID_SERIAL` yet, behind the SCSI layer as an ATA device. It runs `ata_id --export` and imports properties such as `ID_TYPE=disk`, `ID_MODEL=...`, `ID_SERIAL=...` and `ID_BUS=ata`. Rule 2 matches any disk with `ID_SERIAL` set and adds a symlink: `/dev/disk/by-id/scsi-SATA_WDC_..._WD-WMAV2FU80671 -> ../../sda`, with `-part1 -> ../../sda1` for the partition. This match, import, then act pattern repeats throughout the udev rule set.

#### `udevadm` and device monitoring

| Command | Use |
|---|---|
| `udevadm info --query=all --name=/dev/sda` (or `-p /sys/block/sda`) | Everything udev knows: `P:` sysfs path, `N:` node name, `S:` symlinks, `E:` properties. Add `-a` to walk the device's sysfs attributes and its parents' (the values you can match with `ATTRS{}`). |
| `udevadm monitor` | Watch events live. Shows `KERNEL` (from the kernel) and `UDEV` (after processing) lines; use `--kernel`, `--udev`, `--property`, `--subsystem-match=scsi`. |
| `udevadm test /sys/block/sda` | Simulate processing a device and print which rules ran and what they did. |
| `udevadm trigger [--action=add\|change] [--subsystem-match=...]` | Replay events for existing devices (apply new rules). |
| `udevadm control --reload` / `--log-level=debug` | Reload rules; raise logging. |
| `udevadm settle` | Wait until all queued events have been processed (use in scripts after triggering). |

```bash
udevadm info --query=property --name=/dev/nvme0n1 | grep -E 'ID_MODEL|ID_SERIAL|ID_PATH'
udevadm info -a -n /dev/ttyUSB0 | grep -E 'ATTRS\{(idVendor|idProduct|serial)\}'
sudo udevadm monitor --udev --subsystem-match=block     # then plug/attach a disk in another window
```

When you insert a USB flash drive with `udevadm monitor` running, you see two waves. The first is `KERNEL[...] add /devices/pci0000:00/... (usb)`, then `(scsi)` and `(block)`, as the kernel's drivers discover the device. The second is `UDEV [...] add ... (block)`, after `systemd-udevd` finishes the matching rules and creates the `/dev/disk/by-*` symlinks.

#### Persistent device names under `/dev/disk`

| Directory | Names by | Use |
|---|---|---|
| `/dev/disk/by-id/` | Bus, vendor, model, serial (`nvme-Samsung_SSD_..._S4EV...`, `wwn-0x500...`) | Identify a **physical** drive wherever it is plugged in; essential in RAID and replacement procedures |
| `/dev/disk/by-path/` | Hardware path (PCI slot and port) | Identify a **slot**; stable when you swap a drive in the same slot |
| `/dev/disk/by-uuid/` | Filesystem UUID | The recommended `fstab` key |
| `/dev/disk/by-label/`, `by-partuuid/`, `by-partlabel/` | Filesystem label; GPT partition UUID or name | Friendly alternatives |

`lsblk -o NAME,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINT` shows several of these at once, and `blkid` prints UUIDs and types.

### 6. Hardware inventory: PCI, USB, CPU, memory, firmware

![Hardware inventory and drivers](/img/tr/linux-04/05-hardware-drivers.jpg)

*Figure 1.10.5. Inventory commands, driver ownership, bind and unbind, and hardware errors.*

| Tool | Shows |
|---|---|
| `lspci` / `lspci -nn` / `lspci -tv` / `lspci -vvv -s 3b:00.0` | PCI devices; vendor:device IDs (`[10de:2330]` is NVIDIA); the **tree** with bridges and switches; the verbose view with **link status** (`LnkCap`, `LnkSta`, `Speed 16GT/s, Width x16`), **AER** error counters, `Kernel driver in use` |
| `lsusb`, `lsusb -t` | USB devices and the USB tree |
| `lscpu`, `lscpu -e` | CPU model, sockets, cores, threads, **NUMA nodes and which CPUs are in each**, caches, virtualisation support |
| `numactl -H` / `lstopo` (from `hwloc`) | NUMA distances and the **full topology** (cores, caches, memory, PCI devices, GPUs, NICs) |
| `free -h`, `dmidecode -t memory` | Memory sizes; DIMM slots, speeds, serial numbers |
| `lsblk`, `lsscsi`, `nvme list`, `smartctl` | Storage |
| `ip -br link`, `ethtool -i eth0`, `ibstat`, `ibv_devinfo`, `rdma link` | NICs, driver and firmware versions, link speed; InfiniBand/RoCE |
| `dmidecode`, `lshw -short`, `/sys/class/dmi/id/*` | Firmware (SMBIOS/DMI) tables: manufacturer, product, serials, BIOS version; a complete hardware listing |
| `ipmitool`, `redfishtool`/BMC web interface | Out-of-band hardware data |
| `nvidia-smi`, `nvidia-smi -L`, `nvidia-smi topo -m`, `nvidia-smi -q` | GPUs, UUIDs, driver and CUDA versions, **topology matrix**, ECC, clocks, power, throttle reasons |
| `dmesg`, `journalctl -k`, `journalctl -k -b -1` | The **kernel ring buffer**: driver messages from boot and hot events, the first place to look when hardware misbehaves; `-b -1` is the previous boot |

```bash
lspci -nn | grep -iE 'nvidia|mellanox|infiniband|ethernet|non-volatile'
lspci -tv | head -60                                     # the PCIe tree
sudo lspci -vvv -s 3b:00.0 | grep -E 'LnkCap|LnkSta|Kernel driver|NUMA|AER'
lscpu | grep -E 'Model name|Socket|NUMA|Thread|Core'
sudo dmidecode -s system-product-name; sudo dmidecode -s bios-version
sudo dmesg --level=err,warn | tail -40
nvidia-smi topo -m
```

#### Reading the topology matrix

The `nvidia-smi topo -m` matrix shows how each pair of GPUs and NICs is connected. `NV#` means that many NVLink lanes, the fastest path. `PIX` means at most one PCIe bridge. `PXB` means several PCIe bridges with no host bridge. `PHB` means a path through a PCIe host bridge (via the CPU). `NODE` means across the interconnect within a NUMA node. `SYS` means across the inter-socket link, the slowest path. `X` marks the device itself. The matrix also lists each device's **CPU affinity** and **NUMA affinity**, which communication libraries use to choose paths and which you use to place processes (chapters 1.17 and 1.28).

### 7. Drivers, binding and rescans

A **driver** claims a device by matching the device's ID tables (a PCI vendor and device pair, a USB class, a device-tree compatible string). The kernel's **modalias** mechanism lets udev load the right module automatically: a device's uevent carries a `MODALIAS` value, and udev runs `modprobe` for it.

```bash
cat /sys/bus/pci/devices/0000:3b:00.0/modalias           # pci:v000010DEd00002330sv...
readlink /sys/bus/pci/devices/0000:3b:00.0/driver        # the bound driver, e.g. .../drivers/nvidia
lsmod | grep -E '^nvidia|^mlx5|^ib_'                     # loaded modules (chapter 1.22)
modinfo mlx5_core | head                                 # what a module is, its parameters and aliases
ls /sys/bus/pci/drivers/nvidia                           # devices bound to that driver
lspci -k -s 3b:00.0                                      # the driver actually bound, from lspci
```

You can bind and unbind drivers through sysfs, which is how **VFIO passthrough** and driver swaps work. Never do this to a device your system is using. Illustrative sequence:

```bash
# detach a PCI device from its driver and hand it to vfio-pci (run only on a device you can spare)
echo 0000:3b:00.0 | sudo tee /sys/bus/pci/devices/0000:3b:00.0/driver/unbind
echo vfio-pci     | sudo tee /sys/bus/pci/devices/0000:3b:00.0/driver_override
echo 0000:3b:00.0 | sudo tee /sys/bus/pci/drivers_probe
```

Related operations: `echo 1 > .../remove` followed by `echo 1 > /sys/bus/pci/rescan` re-enumerates the bus after a surprise removal, `echo 1 > .../reset` performs a function-level reset, and `echo N > .../sriov_numvfs` creates N virtual functions. **Hot-removing or resetting a device with processes using it hangs or crashes those processes**, so drain the node first.

### 8. GPU device nodes in containers

![GPU device nodes in containers](/img/tr/linux-04/11-gpu-device-nodes.jpg)

*Figure 1.10.6. Host driver, device nodes, container runtime, device plugin and the symptoms of each break.*

A GPU reaches a container through a chain of four layers. The driver creates the device nodes on the host. The scheduler and device plugin decide which GPU a pod may use. The container runtime copies the right nodes and libraries into the container. The device cgroup then decides whether the container may open them. A failure at any layer looks the same from inside the pod: `nvidia-smi` fails. So debug from the bottom up, starting on the host.

#### Check the host first

```bash
lsmod | grep -E '^nvidia'          # driver modules loaded
ls -l /dev/nvidia*                 # one node per GPU, plus control nodes
cat /proc/driver/nvidia/version    # version of the loaded kernel module
nvidia-smi -L                      # GPUs the driver can see
```

A healthy host lists `nvidia0` to `nvidiaN-1`, plus `nvidiactl`, `nvidia-uvm`, `nvidia-uvm-tools`, `nvidia-modeset` and the `nvidia-caps` directory. The `nvidia-uvm` node matters most people forget. Without it, `nvidia-smi` may still work while CUDA calls fail with an unknown error. `sudo nvidia-modprobe -u -c=0` loads that node if it is missing.

When the module will not load on a Secure Boot machine, the reason is usually a signature check:

```text
$ sudo modprobe nvidia
modprobe: ERROR: could not insert 'nvidia': Key was rejected by service
```

The fix is to enroll the module-signing key or sign the module, not to disable the check on a production node.

#### Permissions on the device node

A process that opens `/dev/nvidia0` needs read and write access through the node's owner, group and mode, and the user it runs as must be in that group. Check all three.

```bash
ls -l /dev/nvidia0                                # owner, group, mode
id inference                                      # groups the service user belongs to
sudo -u inference test -w /dev/nvidia0 || echo "no write access"
```

A denied open returns `EACCES`, and the application usually reports it as `Permission denied` or as an NVML initialisation error. Never fix this with a one-time `chmod`, because the next reboot or driver reload puts the mode back. Set the owner, group and mode with a udev rule (section 5), and run the service under a group that the rule grants.

#### Visibility inside the container

Each layer leaves its own evidence. Check them in this order.

```bash
kubectl describe node gpu-node-03 | grep -A6 Allocatable   # is nvidia.com/gpu advertised?
kubectl get pods -n gpu-operator                           # is the device plugin running?
sudo nvidia-container-cli info                             # what the runtime hook sees on the host
grep -n nvidia /etc/containerd/config.toml                 # is the NVIDIA runtime wired in?
kubectl get runtimeclass                                   # does a RuntimeClass named nvidia exist?
kubectl exec -it infer-0 -- ls -l /dev/nvidia*             # what the container actually received
```

The messages below mark which layer broke.

| Message | What it means |
|---|---|
| `0/3 nodes are available: 3 Insufficient nvidia.com/gpu` | The scheduler sees no free GPU resource. Either every GPU is allocated, or the device plugin does not advertise any. |
| `could not select device driver "" with capabilities: [[gpu]]` | The Docker runtime has no GPU hook configured (`nvidia-ctk runtime configure`). |
| `No devices were found` | The container started with no `/dev/nvidia*` nodes injected. |
| `Failed to initialize NVML: Insufficient Permissions` | The nodes exist, but the device cgroup or node permissions deny access. |
| `Failed to initialize NVML: Driver/library version mismatch` | The host driver and the container's `libnvidia-ml` come from different versions. |

On cgroup v2 the device allow-list is not a text file you can read. It is an eBPF program attached to the container's cgroup. So compare what the container sees under `/dev` with what the runtime was asked to inject, instead of looking for the list itself.

#### Device plugin and runtime configuration

The device plugin is the component that tells the kubelet a node owns GPUs. It advertises `nvidia.com/gpu` and, when a pod is placed, returns the device nodes to mount. With the GPU Operator, the operator installs the driver, toolkit, device plugin and monitoring. Check the operator's pods first. Editing `containerd` config by hand on a node the operator manages will be reverted on the next sync.

If the node is not managed that way, the container runtime needs the NVIDIA hook. `nvidia-ctk runtime configure --runtime=containerd` writes that entry, and a pod then selects it with `runtimeClassName: nvidia`. Drain the node before you restart `containerd`, because a restart affects every container on the node.

#### Udev races and driver updates

Three things go wrong after a driver update, and none of them shows up as a failed package install.

- **A local rule masks the vendor rule.** A file in `/etc/udev/rules.d/` with the same name as a vendor file replaces that file completely. A rule you wrote two years ago can silently keep the old mode after the vendor ships a new one.
- **The old module is still loaded.** A package upgrade replaces files on disk, but the kernel keeps the old module until the module is reloaded or the node reboots. Libraries from the new version then disagree with the old module, and NVML reports a version mismatch.
- **Nodes are not ready when workloads start.** A boot script that starts GPU pods before udev finishes can see nodes with the wrong mode for a short time. Wait for the event queue before you start work.

```bash
ls /usr/lib/udev/rules.d/ /etc/udev/rules.d/ | grep -i nvidia    # same file name in both?
sudo udevadm settle --timeout=30 && echo "udev queue empty"     # safe to start GPU workloads
```

### 9. A PCI device that disappears or runs slow

Sometimes the GPU is not on the PCI bus at all. The kernel never sees the card, so no driver can help. The first question is whether the device is still listed.

```bash
lspci -nn | grep -i nvidia                                  # is the GPU still on the PCI bus?
sudo dmesg -T | grep -iE 'nvrm|xid|aer|pcieport' | tail -20 # GPU and PCIe error reports
sudo lspci -vvv -s 3b:00.0 | grep -E 'LnkSta|UESta|CESta'   # link state and error status bits
cat /sys/bus/pci/devices/0000:3b:00.0/current_link_width    # negotiated width
cat /sys/bus/pci/devices/0000:3b:00.0/max_link_width        # rated width
```

An empty `lspci` result means the device has left the bus. `NVRM: Xid 79` in `dmesg` is the NVIDIA driver's report that the GPU has fallen off the bus. AER lines are PCIe error reports from the bus itself. `UESta` bits show uncorrectable errors, and `CESta` bits show correctable ones that the hardware fixed. A current width below the maximum width means the link trained at reduced lanes, which usually points to a seating or riser problem.

Before you try to bring the device back, drain the node. A `rescan` or a `remove` changes the bus while the workloads still use it, and the processes using the device can hang. Once the node is empty, a rescan can recover a device that dropped out for a transient reason:

```bash
echo 1 | sudo tee /sys/bus/pci/rescan
lspci -nn | grep -i nvidia
```

If the card does not come back, or returns and fails again, treat it as hardware. Check the BMC system event log (`sudo ipmitool sel list`), the power and cooling, and the card's seating, then open a replacement case with the vendor.

### How it fails

1. **A disk name changed after reboot, and `fstab` mounted the wrong disk.** `sdX` names depend on order. Use UUIDs, labels, `by-id` links or LVM names.
2. **`/dev/nvidia*` is missing, or it exists but `nvidia-smi` fails.** The module may not be loaded or may have failed (Secure Boot, a kernel and driver mismatch, a missing DKMS build), or the driver and library versions disagree. Check `lsmod`, `dmesg`, `ls -l /dev/nvidia*` and `journalctl -k`.
3. **The GPU is visible on the host but invisible in the container.** The runtime or toolkit is not configured, the device nodes were not injected, the device cgroup denies them, or the user lacks permission on the node.
4. **A udev rule does nothing.** It may not match (check with `udevadm info -a` and `udevadm test`), the prefix order may let a later vendor rule override yours, there may be a syntax error, the rules may not have been reloaded, or the device was created before the rule existed (run `udevadm trigger`).
5. **Permissions reset to 0660 after a driver reload or reboot.** A `chmod` was used where a udev rule belongs.
6. **`dd` overwrote the wrong device.** `dd` asks for no confirmation. Check `lsblk`, use `by-id` paths, and write to files first.
7. **NIC names change after you add a card or update firmware.** For critical interfaces, pin the name by MAC address with a `.link` file.
8. **A PCIe device runs at reduced width or speed.** Reseat the card or riser, check the BIOS lane configuration, update firmware, and compare against `max_link_*`.
9. **The GPU fell off the bus, or reports Xid 79 or Xid 48/63/64 ECC events.** A hardware, power or thermal issue. Check `dmesg`, cooling and power, run diagnostics, then reset or RMA the card.
10. **Sysctl or sysfs tuning disappears after reboot.** Persist with `/etc/sysctl.d/*.conf`, a udev rule, a tmpfiles entry, a kernel command-line option or a module option.
11. **A boot-time sysctl is not applied.** The parameter belongs to a module that is not loaded yet when `systemd-sysctl` runs. Load the module early through `/etc/modules-load.d/`, or apply the setting from a unit that runs after it.
12. **A script hangs while reading a device or `/sys` file.** Some attributes block on a broken device. Wrap such probes with `timeout`.
13. **Device nodes appear, but the right driver does not bind.** The module may be missing from the initramfs, blacklisted, or its firmware is missing (`dmesg | grep -i firmware`).
14. **`udevadm settle` times out during boot or in scripts.** A rule may run a slow program, or a device keeps generating events. Check `udevadm monitor` and `journalctl -u systemd-udevd`.
15. **The pod sees no `/dev/nvidia*`, but the host has them.** Three layers must cooperate: the device plugin advertises and allocates the GPU, the runtime hook injects the nodes and libraries, and the device cgroup allows them. Check the layers in the order given in section 8.
16. **`nvidia-smi` or CUDA fails only after a driver update.** A local udev file masks the new vendor rule, or the old kernel module is still loaded until the node reboots. Compare `/proc/driver/nvidia/version` with the installed package (section 8).
17. **The GPU is bound to `nouveau`, not `nvidia`.** The open-source driver claimed the card first. Blacklist it, rebuild the initramfs and reboot (section 7).
18. **A GPU disappeared from `lspci`.** The card left the PCIe bus. Read `dmesg` for AER and Xid 79, drain the node, and only then try a rescan (section 9).

### Checkpoint questions (23)

<details>
<summary>1. What is a device file in `/dev`, what do `b`, `c`, `p`, and `s` mean, and how does the kernel use major and minor numbers?</summary>

A device file is an inode in `/dev` that sends file operations (`open`, `read`, `write`, `ioctl`) to a kernel driver instead of a disk file. `b` is a block device (fixed-size addressable blocks, cached), `c` a character device (an unbuffered byte stream or an `ioctl` interface), `p` a named pipe, `s` a Unix domain socket. The **major** number names the driver class (listed in `/proc/devices`), and the **minor** number names the specific drive, partition or GPU instance.
</details>

<details>
<summary>2. Why do network interfaces (`eth0`, `enp3s0`, `ib0`) have no device nodes in `/dev`?</summary>

Network interfaces carry many connections and protocol stacks at once, which does not fit a sequential single-file `read` and `write` stream. The kernel exposes them through the socket API (`socket`, `bind`, `sendto`) and `netlink` instead.
</details>

<details>
<summary>3. Why must you never put `/dev/sda1` or `/dev/sdb1` directly into `/etc/fstab`, and what four stable alternatives exist?</summary>

The kernel assigns `sda`, `sdb`, `sdc` in enumeration order, which can change across reboots or when a drive fails or is hot-plugged, so `/dev/sdb1` may point at a different disk. Use `UUID=...` (`/dev/disk/by-uuid/`), `LABEL=...` (`by-label`), a `/dev/disk/by-id/...` path built from bus, model, serial or WWN, or an LVM or device-mapper path such as `/dev/mapper/vg-lv`.
</details>

<details>
<summary>4. How does `mknod` work, why should `/home` and `/tmp` be mounted with `nodev`, and why did `devtmpfs` + `udev` replace static `/dev` trees?</summary>

`sudo mknod /tmp/mynull c 1 3` creates a character device node with major `1` and minor `3`. Mounting user-writable filesystems with `nodev` stops the kernel from honouring device nodes created there, so a user cannot make a node for `/dev/sda`. Modern kernels mount `devtmpfs` on `/dev` at boot and create default nodes as hardware is discovered, and `systemd-udevd` applies naming and permission rules in user space.
</details>

<details>
<summary>5. What is the difference between `/dev/sda` and `/sys/devices/.../block/sda`?</summary>

`/dev/sda` is the block device node that programs open to read and write disk sectors. `/sys/devices/.../block/sda` (linked from `/sys/block/sda`) is the `sysfs` directory exposing the device model and management attributes (`dev`, `size`, `ro`, `queue/scheduler`, `queue/rotational`, `uevent`, and the partition subdirectories).
</details>

<details>
<summary>6. How do `/sys/devices`, `/sys/bus`, `/sys/class`, and `/sys/block` relate to each other?</summary>

`/sys/devices` is the true physical hierarchy, following how buses, bridges and ports are wired. `/sys/bus` groups devices by bus type (`pci`, `scsi`, `usb`, `nvme`), `/sys/class` by function (`net`, `block`, `infiniband`, `hwmon`), and `/sys/block` lists block devices. The last three are symbolic-link views into `/sys/devices`.
</details>

<details>
<summary>7. Which `sysfs` files tell you a PCI device's NUMA node, local CPU cores, and PCIe link training speed and width?</summary>

Under `/sys/bus/pci/devices/<BDF>/`: `numa_node`, `local_cpulist`, and `current_link_speed` and `current_link_width`. Compare the latter with `max_link_speed` and `max_link_width` for the rated values.
</details>

<details>
<summary>8. How does `sysctl` map to `/proc/sys/`, and how do you make a kernel parameter change survive a reboot?</summary>

`sysctl` turns dots into slashes under `/proc/sys/`, so `net.ipv4.ip_forward` is `/proc/sys/net/ipv4/ip_forward`. `sudo sysctl -w key=val` changes only the live value. To survive a reboot, write `key = val` into `/etc/sysctl.d/90-custom.conf` and apply with `sudo sysctl --system`.
</details>

<details>
<summary>9. Trace the full event path from plugging in a USB disk to `/dev/disk/by-id/...` appearing.</summary>

The USB and SCSI drivers enumerate the device. The kernel creates the `/dev/sdX` node in `devtmpfs` with default `root` ownership and emits a `uevent` (`ACTION=add`, `DEVPATH`, `SUBSYSTEM=block`, `MAJOR`, `MINOR`). `systemd-udevd` evaluates all `.rules` files in lexical order, runs helpers such as `ata_id` or `scsi_id` through `IMPORT{program}`, sets `OWNER`, `GROUP` and `MODE`, creates the `/dev/disk/by-id/` and `by-uuid/` symlinks, then broadcasts the processed `UDEV` event to subscribers.
</details>

<details>
<summary>10. How does `udev` order rule files across `/usr/lib/udev/rules.d/` and `/etc/udev/rules.d/`, and does it stop at the first matching rule?</summary>

`udev` merges rule files from `/usr/lib/udev/rules.d/`, `/run/udev/rules.d/` and `/etc/udev/rules.d/` and sorts them lexically by file name, so `60-...` runs before `90-...`. A file in `/etc/udev/rules.d/` with the same name masks the vendor file. `udev` evaluates **every** matching rule, unless `GOTO` or `:=` is used.
</details>

<details>
<summary>11. In a `udev` rule, distinguish `==` and `!=` from `=`, `+=`, and `:=`.</summary>

`==` and `!=` are conditional tests, and all must match for the rule to apply. `=`, `+=` and `:=` are assignments. `=` sets a value and overwrites earlier ones, `+=` appends to a multi-value list such as `SYMLINK+=`, and `:=` sets a value and locks it so no later rule can change it.
</details>

<details>
<summary>12. How do you inspect a device's matchable attributes, test a new `udev` rule, and apply it without rebooting?</summary>

`udevadm info -a -n /dev/sdX` walks the device's `ATTRS{...}` and its parents'. `sudo udevadm test /sys/block/sdX` simulates the rules. Apply live with `sudo udevadm control --reload`, then `sudo udevadm trigger --subsystem-match=block --action=change`.
</details>

<details>
<summary>13. When should you use `/dev/disk/by-id/`, `/dev/disk/by-path/`, and `/dev/disk/by-uuid/`?</summary>

`by-id` (model and serial or WWN) identifies one physical drive wherever it sits. `by-path` (PCI slot and port) identifies a drive bay or slot across drive swaps. `by-uuid` (the filesystem UUID) belongs in `/etc/fstab`, so the right filesystem mounts regardless of controller or slot changes.
</details>

<details>
<summary>14. What are the three layers of the Linux SCSI subsystem, and how do USB drives and SATA drives end up as `/dev/sd*`?</summary>

The top layer holds class drivers (`sd` disks, `sr` optical, `st` tape, `sg` generic), the middle layer is the SCSI core, and the bottom layer holds the host-adapter drivers. USB mass storage uses `usb-storage` to wrap SCSI commands inside USB packets. SATA uses `libata` to translate between SCSI and native ATA commands. Both reach the `sd` driver, which presents them as `/dev/sd*`.
</details>

<details>
<summary>15. What does `[2:0:0:3]` mean in `lsscsi`, and why does `lsscsi -g` show `/dev/sg*` alongside `/dev/sd*` and `/dev/sr*`?</summary>

`[2:0:0:3]` is host adapter `2`, bus channel `0`, target ID `0`, and logical unit number (`LUN`) `3` (for example the fourth slot of a multi-card USB reader). `/dev/sg*` is the SCSI generic character device, which lets user-space programs such as `smartctl`, `wodim` and `sg3_utils` send raw SCSI commands to the hardware without going through the block driver.
</details>

<details>
<summary>16. Why are `iflag=direct` and `oflag=direct` important when using `dd` to test storage, and what precautions prevent `dd` disasters?</summary>

The `direct` flags bypass the kernel page cache, so `dd` measures real device I/O rather than RAM copy speed. `dd` overwrites raw block devices without asking, so verify the target with `lsblk`, never write to a mounted filesystem, and double-check which of `if=` and `of=` is the input.
</details>

<details>
<summary>17. Explain the `nvidia-smi topo -m` labels `NV#`, `PIX`, `PXB`, `PHB`, `NODE`, and `SYS`.</summary>

`NV#` is `#` NVLink lanes, the highest bandwidth. `PIX` crosses at most one PCIe switch. `PXB` crosses several PCIe switches without a host bridge. `PHB` crosses a PCIe host bridge within one NUMA node. `NODE` crosses the interconnect within a NUMA node. `SYS` crosses the inter-socket SMP link, the slowest.
</details>

<details>
<summary>18. What `/dev` nodes does the NVIDIA GPU driver use, and why is `nvidia-persistenced` needed on headless servers?</summary>

One node per GPU (`/dev/nvidia0` through `nvidiaN-1`), plus `/dev/nvidiactl`, `/dev/nvidia-uvm`, `/dev/nvidia-uvm-tools`, `/dev/nvidia-modeset`, and `/dev/nvidia-caps/*` for MIG and NVSwitch. On a headless server, `nvidia-persistenced` keeps the driver initialized when no process has `/dev/nvidia*` open, avoiding multi-second initialization delays and keeping the device nodes present.
</details>

<details>
<summary>19. How does a container get access to GPUs and InfiniBand RDMA devices on a Linux host?</summary>

The container runtime does it, through `nvidia-container-toolkit` with CDI, or the Kubernetes device plugin. It bind-mounts the required `/dev/nvidia*` and `/dev/infiniband/*` nodes (`uverbs*`, `rdma_cm`) into the container's `/dev`, grants major and minor access in the container's device cgroup (an eBPF program under cgroup v2), and mounts the matching host `libcuda.so` user-space libraries.
</details>

<details>
<summary>20. How do you unbind a PCI device from its host driver and bind it to `vfio-pci` via `sysfs`?</summary>

Stop every process using the device. Write its BDF (`0000:3b:00.0`) to `/sys/bus/pci/devices/0000:3b:00.0/driver/unbind`, write `vfio-pci` to `.../driver_override`, then write the BDF to `/sys/bus/pci/drivers_probe`.
</details>

<details>
<summary>21. Name the three layers that must cooperate before a container can use a GPU on a Kubernetes node.</summary>

The device plugin advertises the GPU to the kubelet and returns the device nodes when a pod is placed. The container runtime hook injects the `/dev/nvidia*` nodes and driver libraries into the container. The device cgroup must allow the major and minor numbers. The scheduler only sees the GPU because the device plugin advertised it, so a missing advertisement looks like a scheduling problem.
</details>

<details>
<summary>22. A driver update left an old `/etc/udev/rules.d/71-nvidia.rules` in place. Why does the new vendor rule have no effect, and how do you check?</summary>

A file in `/etc/udev/rules.d/` with the same name as a file in `/usr/lib/udev/rules.d/` masks the vendor file completely, so only the old local rule runs. Compare the two files with `ls` and `cat`, then move the local file aside or rewrite it under a different name such as `90-site-nvidia.rules`, reload the rules and trigger the device.
</details>

<details>
<summary>23. `lspci` lists no NVIDIA device, and `dmesg` shows `NVRM: Xid 79`. What should you do before you write to `/sys/bus/pci/rescan`?</summary>

Drain the node first, because a rescan changes the bus while workloads may still use the device. Read the AER lines, the power and cooling state and the BMC event log. Rescan only on an empty node. If the card does not return, or returns and fails again, the problem is hardware, so replace or RMA the card.
</details>

## 1.11 How a program runs: system calls, libraries, ELF, strace and ldd

### Basics before you start

In simple words, this part explains what happens between typing a command and seeing its first output line. Seven ideas make the rest easier to follow.

- **Program.** A set of instructions saved in a file, such as `/usr/bin/ls` or `train.py`. A program does nothing until it runs.
- **Process.** A running copy of a program, with its own memory, its own open files and its own process ID (PID). Example: `ps -p $$` shows the process for your current shell.
- **Binary.** A program in machine code, the form the CPU runs directly. A binary is built for one CPU type, such as x86-64 or aarch64. Example: `file /usr/bin/ls` reports "ELF 64-bit ... x86-64".
- **Library.** Code that many programs share, stored as a `.so` file. Example: `ldd /usr/bin/ls` lists `libc.so.6`, the C library.
- **System call.** The controlled door a program uses to ask the kernel for work, such as opening a file or starting a network connection. Example: `strace -e trace=openat ls` shows each `openat` that `ls` makes.
- **ELF.** The file format most Linux binaries and libraries use. It holds the code, the list of libraries needed, and the start address. Example: the first four bytes of the file are `\x7fELF`.
- **Dynamic linker.** A small program that loads shared libraries before your code starts. On 64-bit glibc systems it is `/lib64/ld-linux-x86-64.so.2`. Example: `readelf -l /usr/bin/ls | grep interpreter` names it.

### 1. From keystroke to `main()`

![From keystroke to main](/img/tr/linux-04/06-keystroke-to-main.jpg)

*Figure 1.11.1. fork, execve, the ELF file, the dynamic linker and main.*

If a program fails before it prints its first log line, none of your code has run yet, so the fault sits in the machinery that starts it. Each hand-off below is a place where a failure can start.

1. **The shell forks.** The child calls **`execve(path, argv, envp)`** (chapter 1.8). On success it never returns, because the process image has been replaced by the new program.

2. **The kernel checks the file.** It confirms that the file exists, that this user may execute it, and that the filesystem is not mounted `noexec`. Then it reads the first bytes to pick a format handler. A file beginning with `#!` is run by the named interpreter (chapter 1.9). A file beginning with the ELF magic bytes `\x7fELF` goes to the ELF handler. Other formats can be registered through **`binfmt_misc`** (ARM binaries under QEMU, Java `.jar` files, Windows executables under Wine). A file no handler recognises fails with **"Exec format error"**.

3. **The ELF loader maps the file into memory.** It creates memory mappings for each `LOAD` segment: code as read and execute, initialised data as read and write, and a zero-filled **BSS** area for uninitialised globals. It then builds an initial **stack** holding `argc`, `argv`, `envp` and an **auxiliary vector** (page size, location of the vDSO, entry point, random bytes for ASLR), and picks a starting point for the **heap**.

4. **A dynamically linked program names its interpreter.** Its ELF headers contain a `PT_INTERP` entry, on x86-64 glibc systems `/lib64/ld-linux-x86-64.so.2`. The kernel maps the interpreter too, and execution starts **in the dynamic linker**, not in your program.

5. **The dynamic linker (`ld.so`) loads and wires the libraries.** It reads the `DT_NEEDED` list and finds each library with the search order from chapter 1.7 (`RPATH` or `RUNPATH`, then `LD_LIBRARY_PATH`, then `/etc/ld.so.cache`, then the default directories), and maps each with `mmap`. It then **relocates** them, filling in the real addresses of the functions and variables your program and its libraries refer to by name. Functions usually get **lazy binding**: calls go through the **PLT** (procedure linkage table) and **GOT** (global offset table), and the real address is looked up on first call. `LD_BIND_NOW=1` or linking with `-z now` resolves everything at start-up, which makes errors appear immediately and is a hardening practice known as "full RELRO". Last, the linker runs each library's **constructors**.

6. **Control moves to `_start`,** which calls the C library's `__libc_start_main`, which sets up the C runtime and calls **`main(argc, argv, envp)`**. When `main` returns, the library runs the `atexit` handlers, flushes stdio buffers, and calls `exit_group(status)`.

7. **The kernel tears the process down.** It closes files, releases memory and signals the parent. It keeps the exit status as a zombie until the parent reaps it (chapter 1.8).

You can watch all of this with `strace -f ./train 2>&1 | head -100`: the `execve`, the `openat` of `/etc/ld.so.cache` and each library, the `mmap` and `mprotect` calls, and then the program's own work.

Two kinds of program skip parts of the sequence. A statically linked program skips steps 4 and 5 because all its library code is inside the executable, so it needs no `ld.so` and can run in an empty container image. Position-independent executables (PIE) and shared libraries load at a random base address on each run (ASLR, which makes memory-corruption exploits harder), which is why addresses in `ldd` and `/proc/PID/maps` change between runs. When a program fails at startup, find out which of these seven steps failed.

### 2. The ELF file format

"Exec format error" says nothing about your program's logic, because the problem sits in the file's headers. **ELF** (Executable and Linkable Format) is the format of executables, shared libraries, object files and core dumps on Linux. When a binary misbehaves, its ELF headers are the first place to look. (Windows uses PE, and macOS uses Mach-O.)

One ELF file can be read in two ways. The **linker** view (used by `objdump`) is a set of **sections**: `.text` (machine code), `.rodata` (constants), `.data` (initialised variables), `.bss` (uninitialised variables, taking no space in the file), `.symtab`/`.strtab` (full symbol table), `.dynsym`/`.dynstr` (dynamic symbols), `.dynamic` (dynamic-linking information), `.plt`/`.got` (lazy-binding tables), `.eh_frame` (unwinding information), and `.debug_*`. The **kernel loader** view is a set of **segments** (program headers): `LOAD` (mapped into memory), `INTERP` (interpreter path), `DYNAMIC` (linking data), `TLS` (thread-local storage), `GNU_STACK` (whether the stack is executable, which it should not be), and `GNU_RELRO` (memory made read-only after relocation).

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
ldd /bin/ls                        # resolved libraries (the loader's view)
strings -n 8 /bin/ls | head        # printable strings (version strings, paths, error messages)
```

What to check: the **architecture** (`x86-64` versus `aarch64`; a wrong-architecture binary on Grace/ARM nodes fails with "Exec format error"), whether it is dynamically or statically linked, the **interpreter** path (a binary built against musl or an unusual loader will not start on glibc), the **NEEDED** libraries and their **version requirements** (`readelf -V`), the **RPATH** and **RUNPATH** entries, whether it is **stripped** (no symbols, harder to profile, chapter 1.24), and whether it is **PIE**.

#### Symbols, stripping and debug info

A **symbol** is a name (a function or variable) with an address. Static symbols in `.symtab` are for debugging and link-time work, and `strip` can remove them. **Dynamic symbols** in `.dynsym` are what the dynamic linker needs, so they stay. **Debug info** (DWARF, from `-g`) maps addresses back to source lines and variables, and often ships separately in `-dbg` or `-debuginfo` packages or through `debuginfod`. Profilers need symbols to show function names, and without them you see hexadecimal addresses or `[unknown]`. For production, compile with `-g` and keep the debug info even if you ship stripped binaries.

### 3. The process address space

![The process address space](/img/tr/linux-04/07-address-space.jpg)

*Figure 1.11.2. Text, data, heap, mmap area, stack and kernel space; virtual versus physical memory.*

Every process sees its own flat virtual address space, and a process can report a huge virtual size while using very little RAM. On x86-64 Linux, the regions run from low to high addresses:

| Region | What lives there | Notes |
|---|---|---|
| Text | Program code (read+execute) | Shared between processes running the same binary |
| Data / BSS | Initialised and zero-filled globals | |
| **Heap** | Memory from `malloc` for small requests; grows up using **`brk`** | One contiguous region that moves its end |
| **mmap area** | Shared libraries, memory-mapped files, large `malloc`s, thread stacks, anonymous mappings | Created with **`mmap`**; the allocator uses it for big requests (default threshold around 128 KiB) because freeing a mapping returns memory to the kernel |
| vDSO / vvar | Kernel-supplied pages for fast calls (`gettimeofday`, `clock_gettime`) | Mapped into every process |
| **Stack** | Function call frames, local variables | Grows down; each thread has its own; limited by `ulimit -s` (8 MiB default) |
| Kernel | Not accessible from user mode | |

`cat /proc/PID/maps` lists each address range with its permissions (`r-xp`), offset, device, inode and path, and `pmap -x PID` adds the resident size. `[heap]`, `[stack]`, `[vdso]` and every library appear.

Virtual size (VSZ or VIRT) is the sum of all the mappings. Resident size (RSS) is the part actually in RAM. They differ because the kernel allocates memory lazily: reserving address space costs nothing, and a physical page is assigned only on first touch (**demand paging**, chapter 1.17). A small experiment makes this concrete:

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

Compile with `cc -O0 -o mapdemo mapdemo.c` and watch `top` or `ps -o pid,vsz,rss -p PID` from a second terminal. `VIRT` jumps by 1 GiB at once, but `RES` stays near zero until you touch the pages, and `/usr/bin/time -v` reports roughly 262,144 minor page faults. That is why a memory leak is judged by RSS and cgroup memory accounting, not virtual size.

`malloc` is a library function, not a system call. The allocator (glibc `malloc`, or `jemalloc` and `tcmalloc` if preloaded) gets large chunks from the kernel with `brk` or `mmap` and splits them into smaller pieces: small objects live in the heap, large ones get their own `mmap`. Freed memory is often not returned to the OS right away, because fragmentation and arenas keep it inside the process, so RSS can stay high long after the objects are freed. Python behaves the same way: it requests large **arenas** from the OS, and one surviving small object keeps the whole arena from being given back, which is why a long-running data loader's memory does not drop after `del` or `gc.collect()`. Mitigations: recycle workers (`maxtasksperchild`), preload `jemalloc` or `tcmalloc` with `LD_PRELOAD`, tune `MALLOC_ARENA_MAX` and `MALLOC_TRIM_THRESHOLD_`, or call `malloc_trim`.

### 4. System calls

![System calls](/img/tr/linux-04/08-system-calls.jpg)

*Figure 1.11.3. From a libc wrapper to the kernel handler and back, with errno and common calls.*

A program cannot touch the disk, the network or the GPU directly. It asks the kernel through a **system call**, the controlled entry into the kernel. The C library offers a **wrapper function** for each one (`open()`, `read()`, `write()`, `mmap()`), which places the call **number** and arguments in specific CPU registers and runs a special instruction (`syscall` on x86-64, `svc` on ARM64). The CPU switches to kernel mode at a fixed entry point. The kernel looks up the number in its **system call table**, checks the arguments and permissions, does the work (which may block the task), puts a result in a register and returns to user mode.

Errors follow a fixed pattern. The kernel returns a negative error number, and the C wrapper converts it into **`-1` and sets `errno`** (`ENOENT`, `EACCES`, `EINTR`, `EAGAIN`, `ENOMEM`). `strerror(errno)`, `perror()` or `man errno` turn it into text.

- **System calls are a stable, documented API** (manual section 2, for example `man 2 open`). Linux has roughly 450 to 500 of them. The kernel maintainers add few and build richer interfaces in libraries.
- **A library call is not a system call.** `printf`, `malloc`, `fopen`, `strlen` and `qsort` are library functions (manual section 3). `printf` buffers and eventually calls `write`, but `strlen` never enters the kernel. `strace` shows system calls, and `ltrace` shows dynamic library calls.
- **Each call has a cost.** A mode switch takes on the order of a hundred nanoseconds to microseconds, and blocking calls also cause a context switch. That is why tools batch their work (large buffers, `readv`/`writev`, `io_uring`, memory mapping), and why a data loader that makes 4 KiB reads is slow.
- **The vDSO handles a few hot calls in user space.** `clock_gettime`, `gettimeofday` and `getcpu` are served from memory the kernel provides, so they appear in no `strace` output.

#### Common calls and what they tell you

| You see in `strace` | It means |
|---|---|
| `execve`, `brk`, `mmap`, `mprotect`, `openat("/etc/ld.so.cache")`, `openat(".../libc.so.6")` | Start-up and library loading |
| `openat(AT_FDCWD, "path", O_RDONLY) = 3` | Opened a file, descriptor 3 |
| `openat(..., "x") = -1 ENOENT (No such file or directory)` | The program looked for a file that does not exist (the most common cause of mysterious failures) |
| `... = -1 EACCES (Permission denied)` | Permissions, SELinux/AppArmor, or a noexec mount |
| `read(3, "...", 4096) = 4096`, `write(1, "...", n)` | I/O; the size argument shows the I/O size (tiny sizes = inefficiency) |
| `futex(0x..., FUTEX_WAIT_PRIVATE, ...)` | A thread is waiting for a lock or condition variable |
| `epoll_wait`, `poll`, `select`, `accept`, `recvfrom` | Waiting for network or other events |
| `connect(3, {sa_family=AF_INET, sin_port=htons(443), ...})`, `sendto`, `recvmsg` | Network activity: where, which port |
| `ioctl(3, ...)` | Device control: GPU, terminal, network (for NVIDIA, `ioctl` on `/dev/nvidiactl` and `/dev/nvidia0`) |
| `clone(...)`/`clone3` | A thread or process is created |
| `wait4(-1, ...)`, `--- SIGCHLD ---` | Waiting for children; a signal arrived |
| `exit_group(0)` | The program exiting |

Start with the failures (a `-1 ENOENT` on an `openat`), then the sizes (a `read` with a tiny size argument points to I/O that could be batched). A `futex` line means a thread is waiting for a lock, which does not mean the program is broken. When a program fails silently, read the last few failing calls in `strace` before you change any code.

### 5. Shared libraries in depth

![Shared libraries](/img/tr/linux-04/09-shared-libraries.jpg)

*Figure 1.11.4. Static and dynamic linking, sonames, the loader search order and the missing-library fix.*

A shared library is code that many programs use without each carrying its own copy. Chapter 1.7 covered how libraries are built and how `ld.so` searches for them. To keep them under control you need to: list what an executable needs (`ldd` or `readelf -d`), know how it looks for them (`DT_RPATH`, `LD_LIBRARY_PATH`, `DT_RUNPATH`, `/etc/ld.so.cache`, `/lib` and `/usr/lib`), link against a library at compile time (`-L`, `-l`, `-Wl,-rpath`), and know the common pitfalls.

#### Names: soname, real name, linker name

```text
libfoo.so          linker name        used at BUILD time (-lfoo); usually a symlink, shipped in the -dev package
libfoo.so.1        soname             recorded in programs that link against it (DT_NEEDED); the compatibility contract
libfoo.so.1.2.3    real name          the actual file
```

The number in the soname is the ABI version, and it changes when the library breaks compatibility. Programs record the **soname**, so a bug-fix release `1.2.4` can replace `1.2.3` without relinking anything, and a rewrite becomes `libfoo.so.2` and installs alongside, so old programs keep using `.1`. `ldconfig` creates the soname symlinks and the cache. That is why one machine can hold `libcudnn.so.8` and `libcudnn.so.9` side by side.

### 6. Watching a program: `strace` and `ltrace` in practice

![strace in practice](/img/tr/linux-04/10-strace.jpg)

*Figure 1.11.5. One strace line, common commands, timing options and the cost of tracing.*

When a program fails or hangs and its logs say nothing useful, `strace` is usually the first tool to reach for. It prints the system calls the program makes, one line per call. Start with a broad trace, then narrow it down.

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
sudo strace -f -p $(pgrep -n python) -e trace=ioctl,futex   # a running training process
```

- **The program cannot find its config.** `grep -n 'ENOENT\|EACCES' /tmp/t.out | tail`: the last failed `openat` before the error message is almost always the culprit.
- **Which library did it load, and from where?** `grep openat /tmp/t.out | grep '\.so'`.
- **Where is it hung?** Attach with `strace -p PID` and read the last line. `futex(..., FUTEX_WAIT...)` means a thread is waiting on a lock. `epoll_wait` or `poll` means it is waiting for events. `read(5, ` with no return means it is blocked reading a pipe or socket (`ls -l /proc/PID/fd/5` tells you what). `ioctl(…/dev/nvidia…)` means it is inside the GPU driver. Use `-f` to see every thread.
- **Why is it slow?** `strace -c` shows time per call type. A huge count of `read` calls with a small size means unbuffered I/O, and many failed `stat` or `openat` calls mean the program is searching paths. Add `-T` to see which individual call blocked.
- **Short-lived processes and fork storms.** `strace -f -e trace=execve`, or `execsnoop` from BCC or bpftrace for a system-wide view.

`strace` works through `ptrace`. The kernel stops the target at **every** system call, on entry and exit, even for calls you filtered out of the output, so a program making millions of calls per second can slow down by one to two orders of magnitude (a `dd` copy of 1 KiB blocks ran about 70 times slower in one measurement). It also changes the timing you are measuring. Use it briefly on production processes, and prefer `-e trace=` filters with `-c`. For rate-sensitive work use low-overhead tracers that buffer events in the kernel: `perf trace`, `perf stat -e 'syscalls:*'`, Ftrace, and BPF tools such as `syscount`, `opensnoop`, `execsnoop` and `bpftrace` one-liners (chapter 1.24).

**`ltrace`** traces calls into dynamic libraries such as `malloc`, `printf` or `SSL_read`: `ltrace -f -e 'malloc+free' ./prog`, `ltrace -c ./prog`. Library calls far outnumber system calls, so filter aggressively. It does not work on statically linked programs and can be fragile with modern PIE binaries.

### 7. Library, architecture and glibc failures on GPU nodes

Most GPU workloads ship as a container image, a Python wheel or a binary copied from a build machine. Each of these carries assumptions about the host: which CPU type it runs on, which glibc the host provides, and which NVIDIA driver libraries are present. When one assumption is wrong, the process fails before it does any real work. The messages are short, and each one points to a specific cause.

#### The NVIDIA libraries: driver side and toolkit side

Two groups of libraries meet in a GPU process, and they come from different places. The **driver** libraries, such as `libcuda.so.1` and `libnvidia-ml.so.1`, belong to the host's NVIDIA driver package. The container runtime injects them into the container at start, so the image should not carry its own copy. The **toolkit** libraries, such as `libcudart.so.12`, `libcublas`, `libcudnn` and `libnccl`, come with the image or the wheel. A problem in either group looks like a missing library, but the fix differs.

```bash
ldd /opt/infer/bin/server | grep -E 'not found|cuda|nvidia'   # what the loader resolved, and what is missing
ldconfig -p | grep -E 'libcuda\.so|libnvidia-ml'              # what the loader cache knows about
cat /proc/driver/nvidia/version                               # kernel module version actually loaded
echo $LD_LIBRARY_PATH | tr ':' '\n'                            # extra search directories
readelf -d /opt/infer/bin/server | grep -E 'NEEDED|RPATH|RUNPATH'   # what the binary asks for
```

Sample output from a server that cannot start:

```text
$ ldd /opt/infer/bin/server | grep -E 'not found|cuda'
	libcudart.so.12 => /opt/infer/lib/libcudart.so.12 (0x00007f2a1c000000)
	libcuda.so.1 => not found
$ ldconfig -p | grep libcuda.so
(no output)
```

The toolkit library resolved, because it ships next to the binary. The driver library did not resolve, because the runtime did not inject it, or the host's driver libraries are not in the loader cache. Do not copy a `libcuda.so` into the image to make the error go away. The copy would not match the kernel module on the host. Fix the injection path instead: check that the container runtime hook is configured (section 8 of 1.10), then run `ldconfig` on the host and confirm that `ldconfig -p` lists `libcuda.so.1`.

A different message appears when the driver is too old for the toolkit:

```text
CUDA driver version is insufficient for CUDA runtime version
```

Read the header of `nvidia-smi`. It shows the driver version and the highest CUDA version that driver supports. If the image needs a newer CUDA than that, upgrade the driver or use an image built for the older CUDA version. Compatibility packages can cover some gaps on datacenter GPUs, but check NVIDIA's compatibility matrix for your exact driver and GPU before you rely on one.

#### The loader search order, in practice

The dynamic linker checks these places in order, and the first match wins: `DT_RPATH` (only when the binary has no `RUNPATH`), then `LD_LIBRARY_PATH`, then `DT_RUNPATH`, then `/etc/ld.so.cache`, then the default directories. A stale copy of a library in an early place shadows the correct copy later. `LD_DEBUG=libs` prints every search, so use it when two copies exist.

```bash
LD_DEBUG=libs /opt/infer/bin/server 2>&1 | grep 'find library=libcuda' | head -20
```

#### glibc is too old for the binary

A binary built on a newer distribution records the glibc symbol versions it needs. On an older host, the loader stops with a version error:

```text
$ ./preproc
./preproc: /lib/x86_64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found (required by ./preproc)
$ ldd --version | head -1
ldd (Ubuntu GLIBC 2.35-0ubuntu3.8) 2.35
```

To see which version a binary needs before you ship it, list the symbol versions it references:

```bash
objdump -T ./preproc | grep -o 'GLIBC_[0-9.]*' | sort -uV | tail -1   # the newest glibc it needs
ldd --version | head -1                                               # the newest glibc the host has
```

If the first number is higher than the second, the binary will not start here. Build it on the oldest distribution you support, or run it inside a container whose base image has a new enough glibc. Do not copy a newer `libc.so.6` onto the host. That breaks every program on the machine.

#### Wrong CPU architecture

An x86-64 binary cannot run on an aarch64 (ARM) host, such as a Grace node, and the reverse is also true. The shell reports this as `Exec format error`.

```text
$ ./infer-server
bash: ./infer-server: cannot execute binary file: Exec format error
$ file infer-server
infer-server: ELF 64-bit LSB executable, ARM aarch64, version 1 (SYSV), dynamically linked, interpreter /lib/ld-linux-aarch64.so.1
$ uname -m
x86_64
```

The binary's ELF header names the architecture, and `uname -m` names the host's. If they differ, rebuild for the host or pull the image for the right architecture. Multi-architecture container images pick the right variant automatically, but a binary copied in by hand does not.

#### The error messages at a glance

| Message | Likely cause | First check |
|---|---|---|
| `error while loading shared libraries: libX.so.N: cannot open shared object file` | The loader cannot find that soname | `ldd` and `ldconfig -p` |
| `version 'GLIBC_2.34' not found (required by ./app)` | The binary is newer than the host's glibc | `objdump -T`, `ldd --version` |
| `Exec format error` | Wrong architecture, or a script with no `#!` line | `file` and `uname -m` |
| `libcuda.so.1: cannot open shared object file` | Driver libraries were not injected into the container | Container runtime hook, `ldconfig -p` |
| `CUDA driver version is insufficient for CUDA runtime version` | Driver older than the toolkit | Header of `nvidia-smi` |
| `Driver/library version mismatch` | Library and loaded kernel module are different versions | `/proc/driver/nvidia/version` and the reboot state |
| `undefined symbol: ...` | A library with the wrong ABI version is loaded | `LD_DEBUG=libs` to see which copy loaded |

### 8. Reading strace output for hangs and failures

![Reading strace output](/img/tr/linux-04/12-reading-strace.jpg)

*Figure 1.11.6. strace patterns that explain a failure or a hang.*

Section 6 showed how to attach `strace`. This section is about what the lines mean, because a few patterns cover most real incidents.

| Pattern | What it means | What to do next |
|---|---|---|
| `openat(..., "x") = -1 ENOENT` | A path the program expects does not exist | Check the path it used, and any relative path that depends on the working directory |
| `... = -1 EACCES` | Permission denied on a file, a socket or a noexec mount | Check the owner, group and mode, the user, and the mount options |
| `read(N, ... ) = -1 EAGAIN` on a non-blocking socket | Normal: no data yet | Only a problem when the same call repeats in a tight loop, which burns CPU |
| `clone(...) = -1 EAGAIN` | The process or thread limit was reached | Check `pids.max` in the cgroup and `ulimit -u` |
| `futex(0x..., FUTEX_WAIT_PRIVATE, 2, NULL)` | A thread is waiting for a lock with no timeout | Find which thread holds the lock, or check whether it died |
| `poll(...)` or `epoll_wait(...)` with a timeout | Idle, waiting for events | Normal unless the events never come |
| `connect(...) = -1 EINPROGRESS`, then `ETIMEDOUT` | The packets were dropped, usually by a firewall or a wrong route | Check routes, security groups and firewall rules on both ends |
| `connect(...) = -1 ECONNREFUSED` | The host answered, but nothing listens on that port | Check the service and its bind address |
| `openat(...) = -1 EMFILE` | Too many open files in the process | Check `ulimit -n` and the process's open descriptors |

The first three patterns come from a file or a lock. The last three come from a network connection or a resource limit. A quick `ECONNREFUSED` and a slow `ETIMEDOUT` point to different fixes, so read the errno name before you guess.

```bash
sudo strace -f -tt -T -p 31442 -e trace=futex,poll,epoll_wait,read,connect 2>&1 | head -40
sudo strace -f -tt -e trace=connect -p 31442                    # where it connects, and the errno it gets
```

The `-tt` timestamps help you match a hang with the logs. The `-T` option shows how long each call took, so a call that waited 120 seconds stands out at once.

### How it fails

1. **"cannot open shared object file".** The library is missing, not in the cache, not on the search path, or the wrong architecture. Check with `ldd` or `readelf -d`, `ldconfig -p`, and `LD_DEBUG=libs`.
2. **"version `GLIBC_x' not found".** The binary is newer than the OS. Build on an older base, or upgrade the OS or container base.
3. **Two copies of a library, and the wrong one loads.** The precedence of `LD_LIBRARY_PATH` and `RPATH`. Use `LD_DEBUG=libs` and `/proc/PID/maps` to see which loaded, then remove the wrong copy or reorder the paths.
4. **Works as root but fails as a user, or the reverse.** `sudo` may drop `LD_LIBRARY_PATH`, library directory permissions may differ, or a `noexec` mount of `/tmp` blocks a library or binary extracted there. Set `TMPDIR` to a directory that allows execution.
5. **`LD_PRELOAD` breaks everything.** A preloaded library for the wrong architecture, or with missing symbols, can break every program. Unset it first.
6. **The process starts and exits at once, with no message.** Run `strace -f` to see the last failed call, then check `echo $?`: 127 means not found, 126 not executable, 139 is 128 + 11 (`SIGSEGV`), 132 means `SIGILL`.
7. **A segfault in a library after an update.** Same soname but the ABIs no longer match. Rebuild the program, or pin the library version.
8. **`strace` makes the bug disappear, or appear.** The tracing changes the timing, so switch to a lighter tracer.
9. **`strace` hangs the process or system.** The overhead lands on a hot path, or you attached to a process in an uninterruptible state. Detach with Ctrl-C when done.
10. **The profile shows `[unknown]` everywhere.** Stripped binaries, JIT code, or missing frame pointers. Get symbols or perf maps, or switch the stack-walking method.
11. **`ldd` says "not a dynamic executable".** Fine for a static binary; it can also mean a script or another format.
12. **A static binary still tries `dlopen`.** Name-service lookups (NSS) and `iconv` load libraries at run time even in static glibc builds, and in a minimal container those loads can fail.
13. **Memory looks leaked after you free it.** The allocator keeps it through arenas and fragmentation. Measure RSS against live objects, then try `malloc_trim`, `jemalloc`, or recycling workers.
14. **Many `ENOENT` results in `strace`, and a slow start.** The program searches many directories (a long `PATH`, `LD_LIBRARY_PATH` or `PYTHONPATH`) on a slow filesystem. Shorten the search lists.
15. **A service fails with a shared-library error, but the same binary runs in your shell.** systemd does not read your login profile, so a `LD_LIBRARY_PATH` set in `.bashrc` is absent. Set the variable in the unit file with `Environment=`, or fix the binary's RUNPATH.
16. **`Driver/library version mismatch` after a driver package upgrade.** The new user-space libraries load against the old kernel module still in memory. Drain the node, then reboot or reload the module.
17. **`Exec format error` on a copied artifact.** A binary built for x86-64 was copied to an aarch64 node, or the reverse. Check with `file` and `uname -m`.
18. **`connect` waits about two minutes, then fails with `ETIMEDOUT`.** A firewall drops the SYN packets. A fast `ECONNREFUSED` means the host answered and nothing listens on the port.

### Checkpoint questions (23)

<details>
<summary>1. List in order what happens between `execve("./train")` and the first line of `main()`.</summary>

The shell calls `fork()`, and the child calls `execve()`. The kernel verifies permissions and checks the `\x7fELF` header. The ELF loader maps the `LOAD` segments (`.text`, `.data`, `.bss`), sets up the stack (`argc`, `argv`, `envp`, `auxv`) and heap, and maps the dynamic linker named in `PT_INTERP`. Execution begins in `ld.so`, which loads the `DT_NEEDED` libraries, performs relocations with PLT/GOT lazy binding, and runs the library constructors. Control then jumps to `_start`, which calls `__libc_start_main` to set up `stdio` and `atexit`, and then `main()`.
</details>

<details>
<summary>2. What is `PT_INTERP`, and why does running a glibc binary on Alpine Linux (`musl`) print "not found" even when the binary file is right there?</summary>

`PT_INTERP` is the ELF program header that gives the path to the dynamic linker, such as `/lib64/ld-linux-x86-64.so.2`. Alpine uses musl and only has `/lib/ld-musl-x86_64.so.1`, so the kernel cannot find the interpreter and `execve()` returns `ENOENT` ("No such file or directory") even though the binary is there.
</details>

<details>
<summary>3. What is `binfmt_misc`, and what causes `Exec format error`?</summary>

`binfmt_misc` is a kernel facility that registers user-space interpreters or emulators (`qemu-user-static` for ARM64 binaries on x86-64, Java `.jar` runners, Wine), matched by magic bytes or extension. `Exec format error` (`ENOEXEC`) appears when `execve()` gets a binary for the wrong CPU architecture (an `x86-64` binary on an `aarch64` Grace node), or an executable text script without a valid `#!` shebang.
</details>

<details>
<summary>4. What is the difference between ELF sections and ELF segments, and which tools inspect each?</summary>

Sections are the view the linker and debuggers use (`.text`, `.rodata`, `.data`, `.bss`, `.symtab`, `.dynsym`, `.dynamic`), inspected with `readelf -S` and `objdump`. Segments are the view the kernel loader uses, the program headers (`LOAD`, `INTERP`, `DYNAMIC`, `GNU_RELRO`), shown by `readelf -l`. Each segment says which byte ranges to `mmap()` into memory, and with which `r-x` or `rw-` permissions.
</details>

<details>
<summary>5. How does lazy binding work via the PLT and GOT, and what does `LD_BIND_NOW=1` (or `-z now`) change?</summary>

A call to a shared-library function jumps to a stub in the Procedure Linkage Table (`PLT`), which reads the target address from the Global Offset Table (`GOT`). On the first call the `GOT` entry points back into `ld.so`, which resolves the symbol and patches the `GOT`. With `LD_BIND_NOW=1`, or `-Wl,-z,now` for full `RELRO`, the linker resolves every symbol at startup, before `main()`, and marks the `GOT` read-only.
</details>

<details>
<summary>6. What are the regions of a Linux process's virtual address space, and how does `malloc()` use `brk()` versus `mmap()`?</summary>

From low to high: text (`r-x`), data and BSS (`rw-`), the heap (grows upward through `brk()`), the `mmap` region, `vDSO` and `vvar`, and the main stack (grows downward, limited by `ulimit -s` `8 MiB`), with kernel space last. `malloc()` serves small allocations from heap arenas that come from `brk()`, and large ones (default threshold about `128 KiB`) from anonymous `mmap()`, so `munmap()` can return large blocks straight to the kernel.
</details>

<details>
<summary>7. Why does `mapdemo.c` show `VIRT = 1 GiB` and `RSS ≈ 0` after `mmap()`, and why does touching every `4 KiB` page cause `262,144` minor page faults?</summary>

`mmap()` reserves virtual address space but allocates no physical RAM frames (**demand paging**), so `VIRT` shows 1 GiB while `RSS` stays near zero. The loop writes one byte every `4,096` bytes, and 1,073,741,824 / 4,096 = 262,144 pages. Each first touch triggers a **minor page fault**, and the kernel allocates and maps a zeroed physical page.
</details>

<details>
<summary>8. Why does a Python data-loader worker's `RSS` often remain high even after `del` and `gc.collect()`, and how do you mitigate it?</summary>

Python's object allocator and glibc `malloc` manage memory in large arenas, and one surviving small object stops the allocator returning the arena's pages to the OS. Recycle workers periodically (`maxtasksperchild`, `persistent_workers` tuning), preload `libjemalloc.so.2` or `libtcmalloc.so.4`, or tune `MALLOC_ARENA_MAX` or `MALLOC_TRIM_THRESHOLD_`.
</details>

<details>
<summary>9. How does a system call transition from a C library wrapper to the kernel and back, and why are `clock_gettime` and `gettimeofday` invisible in `strace`?</summary>

The wrapper places the syscall number and arguments in CPU registers and executes `syscall` (`x86-64`) or `svc` (`ARM64`), which traps into ring 0. On failure the kernel returns `-errno`, and the wrapper sets the thread-local `errno` and returns `-1`. `clock_gettime`, `gettimeofday` and `getcpu` run in user space through the **`vDSO`** page the kernel maps, never switching modes, so `ptrace` and `strace` never see them.
</details>

<details>
<summary>10. Distinguish a shared library's linker name, soname, and real name (`libfoo.so`, `libfoo.so.1`, `libfoo.so.1.2.3`).</summary>

`libfoo.so` is the **linker name**, a symlink shipped in the `-dev` package that `ld` uses for `-lfoo`. `libfoo.so.1` is the **soname**, encoding the major ABI version, recorded in executables' `DT_NEEDED` entries and managed by `ldconfig`. `libfoo.so.1.2.3` is the **real name**, the actual file on disk.
</details>

<details>
<summary>11. What causes `version 'GLIBC_2.34' not found` and `version 'GLIBCXX_3.4.30' not found`, and how do you prevent each?</summary>

`GLIBC_2.34 not found` means the binary was compiled against glibc 2.34 or newer and is running on an older OS. Prevent it by building on the oldest OS you support (for example inside `manylinux` containers). `GLIBCXX_3.4.30 not found` usually happens when a conda environment or a vendor directory in `LD_LIBRARY_PATH` supplies an older `libstdc++.so.6` that shadows the newer one on the host.
</details>

<details>
<summary>12. How do `RPATH` and `RUNPATH` differ with respect to `LD_LIBRARY_PATH`, and how do `$ORIGIN` and `patchelf` work?</summary>

`DT_RPATH` is searched **before** `LD_LIBRARY_PATH`, `DT_RUNPATH` **after** it, and both come before `/etc/ld.so.cache` and `/lib` and `/usr/lib`. `$ORIGIN` expands to the directory holding the executable or `.so` itself (`-Wl,-rpath,'$ORIGIN/../lib'`), letting bundles such as Python wheels move around. `patchelf --set-rpath` edits the path inside an existing compiled ELF file.
</details>

<details>
<summary>13. What do `LD_PRELOAD` and `LD_DEBUG=libs` do, and why should you never run `ldd` on an untrusted binary?</summary>

`LD_PRELOAD=/path/lib.so` loads that library before all others so its symbols override standard ones (used for `jemalloc`, `tcmalloc` and profiling; setuid binaries ignore it). `LD_DEBUG=libs ./prog` prints every directory and file `ld.so` searches. Some `ldd` implementations run the binary through the dynamic loader, so `ldd` on an untrusted ELF file can execute arbitrary code. Use `readelf -d prog | grep NEEDED` or `objdump -p prog` instead.
</details>

<details>
<summary>14. Why can `strace` slow a syscall-heavy process down by `10x` to `70x`, and what are the low-overhead alternatives?</summary>

`strace` uses `ptrace`, which stops the target and switches context to `strace` twice per system call (entry and exit), even when `-e` filters the calls out of the output. For low-overhead production tracing, use buffering in the kernel and eBPF aggregation: `perf trace`, `perf stat -e 'syscalls:*'`, `syscount`, `opensnoop`, `execsnoop` and `bpftrace`.
</details>

<details>
<summary>15. What do `strace` flags `-f`, `-ff`, `-c`, `-T`, `-tt`, `-s 200`, and `-yy` do?</summary>

`-f` traces children and threads. `-ff -o prefix` writes one file per PID or TID. `-c` prints a summary table of total time, calls and errors per syscall. `-T` prints the time spent inside each syscall. `-tt` prints microsecond wall-clock timestamps. `-s 200` raises the printed string length from 32 to 200 bytes. `-yy` decodes file descriptors into paths and socket IP:port endpoints.
</details>

<details>
<summary>16. Contrast mutexes, spin locks, and hybrid `futex` locks, and explain false sharing.</summary>

A spin lock burns CPU cycles polling in user space until it gets the lock. A sleeping mutex blocks the waiting thread, so it leaves the CPU. A Linux `pthread_mutex` is a hybrid **futex** (*fast userspace mutex*): it first tries an atomic compare-and-swap in user space, spins briefly if the owner is running, and calls the `futex()` syscall to sleep only under contention. **False sharing** happens when threads on different cores change independent variables in the same `64`-byte CPU cache line, forcing cache-coherency invalidation traffic.
</details>

<details>
<summary>17. How do you read a CPU flame graph (`perf record -F 99 -g`), and how does off-CPU analysis (`offcputime`) complement it?</summary>

Each box is a stack frame, with call depth on the y-axis (ancestors below, children above) and width proportional to the fraction of on-CPU samples. Boxes are sorted alphabetically, not by time. Wide plateaus at the top edge show where the CPU spends cycles directly. Off-CPU analysis fills the gap by tracing scheduler context switches to measure where threads spend time blocked on I/O, locks (`futex`) or sleeps.
</details>

<details>
<summary>18. List the nine thread states in Gregg's thread-state analysis model and how you apply the USE method to a thread pool and file descriptors.</summary>

User on-CPU, Kernel on-CPU, Runnable (waiting on run queue), Anonymous Paging/Swapping, Disk I/O, Network I/O, Sleeping, Lock wait, and Idle. For a **thread pool**, utilization is busy threads divided by pool size, saturation is the request queue length, and errors are rejected tasks. For **file descriptors**, utilization is open FDs divided by the `nofile` limit, saturation is threads waiting for an FD, and errors are `EMFILE` ("Too many open files").
</details>

<details>
<summary>19. What causes `[unknown]` frames and truncated call stacks in `perf` profiles, and how do you fix both?</summary>

`[unknown]` frames come from stripped symbol tables (install `-dbgsym` or `-debuginfo` packages, or compile with `-g`) or JIT-compiled code (use `/tmp/perf-<PID>.map`, `perf-map-agent`, or Python 3.12 `-X perf`). Truncated stacks come from compilers omitting the frame-pointer register (`-fomit-frame-pointer`). Compile with `-fno-omit-frame-pointer`, use `-XX:+PreserveFramePointer` in Java, or use `perf record --call-graph dwarf`.
</details>

<details>
<summary>20. Distinguish `libcuda.so.1` from `libcudart.so.12`, and explain what `CUDA error: no kernel image is available for execution on the device` means.</summary>

`libcuda.so.1` is the user-space half of the **NVIDIA driver**, installed on the host and injected into containers by the runtime along with `/dev/nvidia*`. `libcudart.so.12`, with `libcublas`, `libcudnn` and `libnccl`, is the **CUDA runtime and toolkit**, shipped in the container image or Python wheel. The error means the binary's fatbin has no compiled `cubin` or `PTX` for your GPU's compute capability (such as `sm_80` or `sm_90`). Rebuild with the right `TORCH_CUDA_ARCH_LIST` or `-gencode` flags.
</details>

<details>
<summary>21. A service fails with `libcudart.so.12: cannot open shared object file`, but the same binary runs in your shell. What differs?</summary>

The service runs under systemd with a minimal environment. It does not read your login profile, so variables such as `LD_LIBRARY_PATH` that your shell sets are missing. Compare `systemctl show -p Environment <unit>` with `env` in your shell, and check the unit file's `Environment=` lines. The durable fix is a RUNPATH that points at the bundled library, or a unit file that sets the path explicitly.
</details>

<details>
<summary>22. Which `strace` results point at a missing file, a permission problem, a thread waiting on a lock, and a network timeout?</summary>

`openat(...) = -1 ENOENT` points at a missing file. `-1 EACCES` points at a permission problem or a noexec mount. `futex(..., FUTEX_WAIT_PRIVATE, ..., NULL)` with no timeout means a thread is waiting on a lock, possibly forever. `connect(...) = -1 EINPROGRESS` followed by `ETIMEDOUT` points at dropped packets, while an immediate `ECONNREFUSED` means nothing is listening on the port.
</details>

<details>
<summary>23. How do you separate a missing driver library (`libcuda.so.1`) from a toolkit library problem (`libcudart.so.12`)?</summary>

`libcuda.so.1` belongs to the host driver and should be injected into the container at start. Check it with `ldd ... | grep 'not found'` and `ldconfig -p | grep libcuda`, then look at the container runtime hook. `libcudart.so.12` comes with the image or wheel. Check where `ldd` resolves it, whether `RUNPATH` points at the bundled copy, and whether an older copy earlier in `LD_LIBRARY_PATH` shadows it.
</details>

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Use the method from this chapter: state the symptom, look wide, find the resource that is short, get evidence, fix the smallest thing, then check that the symptom is gone.

These four cases cover devices and program startup on a GPU or inference node. Read each output, and decide what the next command should be.

#### Case 1: a pod cannot see the GPU

Situation: an inference pod on `gpu-node-03` is Running, but `nvidia-smi` inside it fails. The pod requested one GPU. The host itself is healthy, and `nvidia-smi` works there.

What you check first:

1. `kubectl exec infer-0 -- nvidia-smi`, to confirm the symptom from inside the pod.
2. `kubectl exec infer-0 -- ls -l /dev/nvidia*`, to see which device nodes the container received.
3. `ssh gpu-node-03 ls -l /dev/nvidia0 /dev/nvidiactl`, to confirm the host has the nodes.
4. `ssh gpu-node-03 sudo nvidia-container-cli info`, to see whether the runtime hook works on the host.
5. `kubectl get runtimeclass` and `ssh gpu-node-03 grep -n nvidia /etc/containerd/config.toml`, to check that the NVIDIA runtime is wired in.

What the output tells you:

```text
$ kubectl exec infer-0 -- nvidia-smi
Failed to initialize NVML: Unknown Error
$ kubectl exec infer-0 -- ls -l /dev/nvidia* 
ls: cannot access '/dev/nvidia*': No such file or directory
$ ssh gpu-node-03 ls -l /dev/nvidia0 /dev/nvidiactl
crw-rw-rw- 1 root root 195,   0 Dec 12 06:01 /dev/nvidia0
crw-rw-rw- 1 root root 195, 255 Dec 12 06:01 /dev/nvidiactl
$ ssh gpu-node-03 sudo nvidia-container-cli info
NVRM version:   550.90.07
CUDA version:   12.4
Device Index:   0
$ kubectl get runtimeclass
No resources found
$ ssh gpu-node-03 grep -n nvidia /etc/containerd/config.toml
(no output)
```

The host has the nodes, and the hook works when you call it directly. The container received no nodes, and the cluster has no RuntimeClass named `nvidia`. The pod therefore runs under the default runtime, which never injects GPU devices, so the process fails with `Unknown Error`. The scheduler still placed the pod on this node, because the device plugin advertised the GPU. The layers that run after scheduling are not wired up.

The fix: if the GPU Operator manages this node, check its pods first (`kubectl get pods -n gpu-operator`), because hand edits will be reverted. If the node is managed by hand, drain it, run `sudo nvidia-ctk runtime configure --runtime=containerd`, restart `containerd`, then create the RuntimeClass, for example with `handler: nvidia`. Add `runtimeClassName: nvidia` to the pod spec, recreate the pod, and check again with `kubectl exec infer-0 -- nvidia-smi -L`. The output should list the GPU.

#### Case 2: a service fails to start with a shared-library error

Situation: the `inference-server` unit fails right after a TensorRT package upgrade. The same binary runs when you start it from your shell on the node.

What you check first:

1. `systemctl status inference-server`, to read the last error line.
2. `journalctl -u inference-server -n 20 --no-pager`, for the full start log.
3. `ldd /opt/infer/bin/server | grep 'not found'`, to see which library is missing.
4. `ldconfig -p | grep libnvinfer`, to see which versions the cache knows about.
5. `systemctl show -p Environment inference-server`, to check the environment the service really gets.

What the output tells you:

```text
$ systemctl status inference-server
● inference-server.service - Inference server
     Loaded: loaded (/etc/systemd/system/inference-server.service; enabled)
     Active: failed (Result: exit-code) since Sun 2026-12-13 07:12:44 UTC
    Process: 18841 ExecStart=/opt/infer/bin/server (code=exited, status=127)
$ journalctl -u inference-server -n 20 --no-pager | tail -2
inference-server[18841]: /opt/infer/bin/server: error while loading shared libraries: libnvinfer.so.8: cannot open shared object file: No such file or directory
$ ldd /opt/infer/bin/server | grep 'not found'
	libnvinfer.so.8 => not found
$ ldconfig -p | grep libnvinfer
	libnvinfer.so.10 (libc6,x86-64) => /usr/lib/x86_64-linux-gnu/libnvinfer.so.10
$ systemctl show -p Environment inference-server
Environment=
```

The package upgrade installed `libnvinfer.so.10`, but the binary was built against soname `.8`. The shell most likely works because your login profile sets an extra `LD_LIBRARY_PATH` that points at an older copy, and systemd does not read that profile. Confirm it by comparing `echo $LD_LIBRARY_PATH` in your shell with the unit's environment. The unit has no environment, so the loader finds only the new library. The exit status 127 matches "not found".

The fix: do not symlink `.8` to `.10`, because the ABI differs and the server may crash later. Restore a TensorRT package that provides `libnvinfer.so.8`, or rebuild the server against the installed version. If you need a short-term bridge, set the path in a drop-in with `sudo systemctl edit inference-server` and an `Environment=LD_LIBRARY_PATH=/opt/tensorrt-8/lib` line, then run `sudo systemctl daemon-reload` and `sudo systemctl restart inference-server`. Verify with `ldd` again before you call it fixed.

#### Case 3: a process hangs, and strace shows what it waits on

Situation: a training job has made no progress for 40 minutes. The process still runs, its CPU use is near zero, and the logs stopped at the same step.

What you check first:

1. `ps -o pid,stat,etime,cmd -p 31442`, to confirm the process is alive and sleeping.
2. `sudo strace -f -p 31442 -e trace=futex,read,wait4 -tt`, to see which calls the threads are stuck in.
3. `ls -l /proc/31442/fd/5`, to find out what descriptor 5 points at.
4. `ps -ef | grep 'train.py' | grep -v grep | wc -l`, to count the processes that should exist.
5. `dmesg -T | grep -i 'killed process' | tail -2`, to see whether the kernel killed something.

What the output tells you:

```text
$ ps -o pid,stat,etime,cmd -p 31442
  PID STAT     ELAPSED CMD
31442 S         03:12:44 python train.py --workers 8
$ sudo strace -f -p 31442 -e trace=futex,read,wait4 -tt
[pid 31442] 04:11:02.113 futex(0x7f3a2c0012d0, FUTEX_WAIT_PRIVATE, 0, NULL <unfinished ...>
[pid 31442] 04:11:02.114 read(5,
$ ls -l /proc/31442/fd/5
l-wx------ 1 train train 64 Dec 13 00:58 /proc/31442/fd/5 -> pipe:[918273]
$ ps -ef | grep 'train.py' | grep -v grep | wc -l
1
$ dmesg -T | grep -i 'killed process' | tail -2
[Sun Dec 13 01:03:19 2026] Out of memory: Killed process 31455 (python) total-vm:48213312kB, anon-rss:9104112kB
```

The main thread is blocked in `read(5, ...)` on a pipe. The process list shows one `train.py` process where there should be nine, the main process plus eight workers. The kernel log says the OOM killer ended a worker at 01:03. The main thread waits for data that will never arrive. The `futex` line with a `NULL` timeout is the same wait on a lock, with no deadline. Neither one is a bug in the kernel. The program waits for a peer that died.

The fix: stop the job, because it will not recover on its own. Restart it from the last checkpoint with fewer workers or a higher memory limit, for example `--workers 6`, and check the cgroup memory limit against the worker's peak use. In the data loader, set a `timeout` on the loader so a dead worker raises an error instead of an indefinite wait (PyTorch `DataLoader(timeout=...)`). Then confirm progress in the logs, and check `dmesg` after the next run.

#### Case 4: a device node has the wrong permissions after a udev rule change

Situation: after a driver package update, the inference service cannot open `/dev/nvidia0`. Its log says `Permission denied`. The node was `crw-rw-rw-` before the update.

What you check first:

1. `ls -l /dev/nvidia0`, to see the owner, group and mode now.
2. `id inference`, to see which groups the service user belongs to.
3. `sudo -u inference test -w /dev/nvidia0 || echo "no write access"`, to reproduce the failure as the service user.
4. `ls -l /usr/lib/udev/rules.d/ /etc/udev/rules.d/ | grep -i nvidia`, to compare the vendor rule with any local rule of the same name.
5. `cat /etc/udev/rules.d/71-nvidia.rules`, to read the local rule that is in effect.

What the output tells you:

```text
$ ls -l /dev/nvidia0
crw-rw---- 1 root root 195, 0 Dec 12 16:40 /dev/nvidia0
$ id inference
uid=1002(inference) gid=1002(inference) groups=1002(inference)
$ sudo -u inference test -w /dev/nvidia0 || echo "no write access"
no write access
$ ls -l /usr/lib/udev/rules.d/ /etc/udev/rules.d/ | grep -i nvidia
/usr/lib/udev/rules.d/:
-rw-r--r-- 1 root root 412 Nov 28 2026 71-nvidia.rules
/etc/udev/rules.d/:
-rw-r--r-- 1 root root  58 Nov 02 2024 71-nvidia.rules
$ cat /etc/udev/rules.d/71-nvidia.rules
KERNEL=="nvidia*", MODE="0660", GROUP="root"
```

The new vendor rule from the update is in `/usr/lib/udev/rules.d/`, but a local file with the same name in `/etc/udev/rules.d/` masks it. The local file is from 2024 and sets the group to `root`, so the service user, which is not in `root`, cannot open the node. A manual `chmod` would also have been undone by the next reboot, which is why the rule is the right place for the setting.

The fix: move the old local file aside with `sudo mv /etc/udev/rules.d/71-nvidia.rules /etc/udev/rules.d/71-nvidia.rules.bak`. If the site needs its own group, write a file with a different name, such as `/etc/udev/rules.d/90-site-nvidia.rules`, containing `KERNEL=="nvidia*", GROUP="video", MODE="0660"`, and add `inference` to the `video` group with `sudo usermod -aG video inference`. Then run `sudo udevadm control --reload` and `sudo udevadm trigger --action=change /dev/nvidia0`. Check `ls -l /dev/nvidia0` again, and rerun the `test -w` line as the service user. Restart the service only after both checks pass.
