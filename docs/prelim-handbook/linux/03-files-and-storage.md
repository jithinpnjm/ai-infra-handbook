---
id: "ph-linux-03"
title: "Files, filesystems and storage"
sidebar_label: "3. Files and storage"
sidebar_position: 3
description: "Paths, inodes and links, disks, partitions, filesystems, mounting, LVM, RAID and NVMe."
---
# Files, filesystems and storage

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Storage path (30–45 sec).** A pathname resolves through dentries to an inode; the inode carries metadata and references data blocks. The VFS provides a common interface over filesystems, which sit above block devices, partitions, device-mapper/LVM or RAID, and physical storage. Mounts attach a filesystem into the namespace. Keep filesystem capacity, inode exhaustion, block-device latency and application-level I/O queues as separate failure domains.

**First checks:** `df -hT` for capacity/filesystem type, `df -i` for inode exhaustion, `du -xhd1` for directory usage, `findmnt`/ `lsblk -f` for mount topology, `iostat -xz 1` for device latency/queueing, and `lsof +L1` for deleted-but-open files.

**Production caution:** before repair, formatting, RAID changes or `fsck`, identify the exact device and confirm it is unmounted or in the correct maintenance state. Never infer that a disk is safe to modify from its Linux device name alone.

## 1.3 Files and the directory hierarchy: paths, links, inodes

### 1. Paths: how you name a file

Your script works in your terminal, then fails when cron runs it from somewhere else. The reason is almost always the path.
Every file or directory on Linux is reached through a **path**: a string of names separated by `/`. There is one tree with a single top, the **root directory**, written `/`. Unlike some other operating systems, there are no drive letters. Additional disks and network filesystems are *attached into the same tree* at chosen directories called mount points. Chapter 1.12 covers mount points in detail.

### 2. The standard layout: where things live

You log into an unfamiliar GPU node and someone asks where the Slurm configuration lives. You could search the whole disk and hope. You could also learn the layout once and know the answer on every machine you ever touch. That is what the standard behind this section gives you.
The Filesystem Hierarchy Standard, or FHS, describes where each directory of a Linux system belongs. The Linux Foundation maintains it at `https://refspecs.linuxfoundation.org/fhs.shtml`. You now know how to examine files, change directories and read manual pages, so you are ready to explore the system. The FHS tells you where to look before you search.

### 3. File types and what `ls -l` really shows

![Paths, file types, inodes and timestamps](/img/linux-prelims/40a-paths-types-inodes.jpg)
*Figure: paths, ls -l file types, inode contents, timestamps and names vs inodes.*
Picture the first time you run `ls -l` on a directory you have never seen. Each line starts with a character that looks like noise: a dash, a `d`, an `l`, a `c`. The kernel knows several kinds of file, and that first character tells you which kind you are looking at. Learn the set once, and every listing on every machine becomes readable.
```
$ ls -l /etc/hostname /usr/bin/ls /dev/null /dev/nvme0n1 /run/munge/munge.socket.2 /bin
-rw-r--r-- 1 root root   12 Oct 23 10:02 /etc/hostname
-rwxr-xr-x 1 root root 142K Mar 14  2025 /usr/bin/ls
crw-rw-rw- 1 root root 1, 3 Oct 23 09:58 /dev/null
brw-rw---- 1 root disk 259, 0 Oct 23 09:58 /dev/nvme0n1
srwxrwxrwx 1 munge munge 0 Oct 23 09:58 /run/munge/munge.socket.2
lrwxrwxrwx 1 root root    7 Mar 14  2025 /bin -> usr/bin
```

### 4. Inodes: what a file really is

Here are two puzzles you will meet in your first month. You rename a file that is huge, and the command returns at once. You delete a file that a program still has open, and the disk can stay full. Both behaviours come from the inode.
A file in Linux is not its name. For every file, the filesystem keeps an object called an **inode**, short for index node. Think of the inode as the file's record card, kept by the filesystem rather than by the name. The inode holds everything about the file except its name and its data:

### How it fails

Most filesystem failures look like something other than a filesystem problem. That is what makes them expensive, because an hour goes by while you look in the wrong place. Each failure below gives you the symptom you see, the cause behind it, how to confirm the cause, and the fix.
#### 1. "No space left on device" but `df -h` shows free space

**Common failure patterns**

## 1.12 Disks, partitions and filesystems

### 1. The storage stack in one picture

Suppose a training job reads its dataset slowly, while the same read on another node flies. No error message points anywhere. The place to start is the path between the application and the disk. Every `read()` or `write()` call passes through many layers. Each layer can cache, reorder, merge, delay or fail the request. That is why "the disk is fine" and "the application is slow" can both be true.
Three principles carry through the rest of the chapter.

### 2. Disks and their behaviour

![Disks and their behaviour, and creating filesystems](/img/linux-prelims/41a-disks-mkfs.jpg)
*Figure: HDD, SSD and NVMe behaviour, mkfs, UUIDs and labels.*
Before you plan anything, look at what kind of disk you have, because the disk type decides how your data behaves under load. An archive you append to once a week and a dataset many jobs read at once ask very different things of storage. Each type has its own strengths and weaknesses, so read both columns of the table below.

### 3. Partitioning

![From disks to filesystems: block devices, MBR versus GPT, partitioning, mkfs, UUIDs, fstab and safe change checklist](/img/linux-prelims/17-disks-partitions-fs.jpg)
*Figure: block devices, MBR versus GPT, partitioning tools, mkfs, mounting, UUIDs, fstab and a safe change checklist.*
You slot a brand-new NVMe drive into a node, and it does not appear where you expected. Before the machine can use the drive, someone must draw boundaries on it. Those boundaries live on the disk itself, not in the kernel's imagination.
```

Always verify the device name twice (`lsblk -o NAME,SIZE,MODEL,SERIAL`), and unmount anything on it. Back up the old table first (`sfdisk -d /dev/sdb > sdb.table`, `sgdisk --backup=sdb.gpt /dev/sdb`). Deleting a partition makes its data very hard to recover, so slow down for that step. If a device name looks unfamiliar, stop and check it before you run anything destructive.

### 4. Creating filesystems

Picture the moment after someone ran `mkfs` against the wrong device. The old data's map is gone, and with it the previous contents. That is the step in this chapter you must never rush.
A **filesystem** turns a block device into named files and directories. A partition table only draws boundaries. A filesystem is a **database**. It tracks which blocks belong to which file, who owns the file, its permissions and times. It also keeps this map consistent through crashes. That is why partitioning and filesystem creation are separate tools and separate steps.

### How it fails

Storage failures repeat. If you see one of these symptoms on your node, start at the matching item. The list names the ones you will meet most, with the cause and the first fix for each.
1. **Device names changed after reboot, so the wrong disk was mounted.** `sdX` names come from enumeration order. Use UUID, label or `by-id` instead.

**Common failure patterns**
1. **Device names changed after reboot, so the wrong disk was mounted.** `sdX` names come from enumeration order. Use UUID, label or `by-id` instead.
2. **Boot drops to emergency mode after an `fstab` edit.** The cause is usually a typo, a missing device or a wrong UUID. Test with `mount -a` and `findmnt --verify` before you reboot, and add `nofail` for optional devices.
3. **"No space left on device" with free bytes.** Check inodes (`df -i`), a read-only remount, a quota, a wrong or absent mount, reserved blocks and deleted-but-open files.
4. **Filesystem went read-only.** The cause is an I/O error or a journal abort (`errors=remount-ro`). Check `dmesg` and SMART, unmount, run `fsck`, and replace the disk. Do not simply run `mount -o remount,rw` and carry on.
5. **`fsck` on a mounted filesystem** corrupts it. Run it only on an unmounted filesystem, or on a read-only root in rescue mode.

## 1.13 LVM, RAID and NVMe

### 1. Logical Volume Manager (LVM)

![LVM and md software RAID](/img/linux-prelims/44a-lvm-raid.jpg)
*Figure: PV/VG/LV, snapshots, online extend, md RAID levels and degraded arrays.*
#### The problem LVM solves
```bash
sudo pvs; sudo vgs; sudo lvs            # concise listings
sudo pvdisplay; sudo vgdisplay; sudo lvdisplay    # detailed
sudo lvs -o +devices,segtype,lv_size    # show which PVs back each LV and the segment type
sudo lsblk -f                           # tree: disk > partition > LVM > filesystem and mountpoint
sudo vgs -o +pv_count,lv_count,vg_free_count
```

**Common failure patterns**
1. **The LV was extended, but the filesystem was not grown.** You run `df` and the size has not changed. Use `lvextend -r`, or run `xfs_growfs` or `resize2fs` yourself.
2. **Shrinking in the wrong order corrupts the filesystem.** Shrink the filesystem first, then the LV. XFS cannot shrink at all.
3. **`lvremove vg lv` with a space removes more than you intended.** Type `VG/LV` with a slash, and read each prompt.
4. **A thin pool filled to 100%, in data or metadata.** The volumes go read-only or become corrupt. Monitor `Data%` and `Meta%`, enable autoextend, and do not over-provision beyond what you can add.
5. **A snapshot filled up and became invalid.** Size snapshots carefully, monitor them, and remove them promptly.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
