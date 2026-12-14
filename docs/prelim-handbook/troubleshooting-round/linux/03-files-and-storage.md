---
id: "tr-linux-03"
title: "Files, filesystems and storage"
sidebar_label: "3. Files and storage"
sidebar_position: 3
description: "Paths, inodes and links, disks, partitions, filesystems, mounting, LVM, RAID and NVMe."
---

# Files, filesystems and storage

## 1.3 Files and the directory hierarchy: paths, links, inodes

### Basics before you start

In simple words, this part explains how Linux names things and how it keeps track of them. Once you know five words, the rest of the part is easier to follow.

- **File.** A named set of bytes on a disk. A file can hold text, a program, a picture or a model checkpoint.
- **Inode.** The record the filesystem keeps for each file. It holds the size, the owner, the permissions, the times and the place on disk where the data sits. It does not hold the name.
- **Path.** The address of a file, written as names joined by `/`. `/home/alice/train.py` is an absolute path, because it starts at the top of the tree.
- **Link.** A second way to reach a file. A hard link is a second name for the same inode. A symbolic link is a small file that holds another path.
- **Mount point.** An empty directory where another filesystem is attached. After you mount a disk on `/data`, its files appear under `/data`.

A tiny example:

```bash
echo hello > notes.txt
ls -li notes.txt
```

The first column is the inode number. A line such as `1837204 -rw-rw-r-- 1 alice alice 6 Dec 10 09:14 notes.txt` means the file has inode 1837204. The name `notes.txt` is only an entry in a directory that points at that inode.

A full disk can mean two different things: no bytes left, or no inodes left. A deleted file can still use space. A relative path can make a cron job fail when the same command works in your terminal. Each of these is a common cause of a storage incident, and the rest of this part shows how to check for each one.

### 1. Paths: how you name a file

Your script works in your terminal, then fails when cron runs it from somewhere else. The reason is almost always the path.

Every file or directory on Linux is reached through a **path**: a string of names separated by `/`. There is one tree with a single top, the **root directory**, written `/`. There are no drive letters. Additional disks and network filesystems are *attached into the same tree* at chosen directories called mount points (chapter 1.12).

An **absolute path** starts with `/` and means the same thing everywhere, such as `/home/alice/project/train.py`. A **relative path** does not start with `/`. It is read from the **current working directory** (`pwd`) of the process, so `project/train.py` depends on where the process started. The working directory is whatever the caller happened to be in. Cron jobs, systemd services, Slurm jobs and containers each start in a different directory, so automation should use absolute paths, or `cd` explicitly first.

The name `.` means "this directory", and `..` means "the parent directory". The root's parent is itself. `~` is shell shorthand for your home directory. The shell expands it, and the kernel never sees a tilde. In `/usr/lib`, `..` is `/usr`, `../bin` is `/usr/bin`, and `./X11` is `/usr/lib/X11`.

Names are **case-sensitive**: `Data` and `data` are two different names. A name may contain almost any byte except `/` and NUL. Linux imposes no encoding and no file-extension meaning, so `.py` is only a convention for humans and tools.

`realpath path` prints the absolute path with every symlink resolved. `basename` and `dirname` split a path into its last component and its directory prefix.

### 2. The standard layout: where things live

![Paths and the standard directory layout](/img/tr/linux-03/01-paths-layout.jpg)

*Figure 1.3.1. Absolute and relative paths, and what lives where in the standard layout.*

The Filesystem Hierarchy Standard (FHS) describes where each directory of a Linux system belongs. Learn it once and you know where to look on every machine. `man hier` describes it on your system.

| Directory | Purpose | What you will find on an AI node |
|---|---|---|
| `/bin`, `/sbin`, `/lib`, `/lib64` | essential commands and libraries; on modern distributions these are **symbolic links** into `/usr` | |
| `/usr` | the bulk of installed software, read-mostly | `/usr/bin` commands, `/usr/lib` libraries, `/usr/share` data and docs, `/usr/local` software you installed yourself, `/usr/src` kernel and driver sources |
| `/etc` | **system-wide configuration** (plain text) | `slurm/slurm.conf`, `ssh/sshd_config`, `fstab`, `hosts`, `docker/`, `kubernetes/`, `systemd/system/` |
| `/var` | **variable** data that changes while the system runs | `/var/log` logs, `/var/lib` application state (`docker`, `kubelet`, `containerd`), `/var/spool` queues, `/var/cache` caches |
| `/home` | users' personal files | code, notebooks, SSH keys; often on a shared filesystem in a cluster |
| `/tmp` | temporary files, may be cleared at boot or periodically | scratch space; usually small and shared |
| `/run` | runtime data since boot (an in-memory filesystem) | PID files, sockets (`/run/munge`, `/run/containerd`) |
| `/dev` | device files | `nvidia0`, `nvme0n1`, `null`, `zero`, `tty`, `shm/` |
| `/proc` | a **virtual** filesystem: the kernel's view of processes and system state | `/proc/cpuinfo`, `/proc/meminfo`, `/proc/<pid>/`, `/proc/driver/nvidia/` |
| `/sys` | a **virtual** filesystem exposing devices, drivers and kernel settings | `/sys/class/infiniband/`, `/sys/class/net/`, `/sys/fs/cgroup/`, `/sys/bus/pci/` |
| `/boot` | what is needed to start the machine | the kernel image (`vmlinuz-*`), initramfs, bootloader files |
| `/opt` | self-contained third-party software | vendor tools, sometimes CUDA or NVIDIA utilities |
| `/mnt`, `/media` | places to mount filesystems temporarily or removable media | |
| `/lost+found` | recovered file fragments after a filesystem check (on ext filesystems) | |

A **symbolic link** is a small file whose content is a path to something else (section 5). A **virtual** filesystem is built in memory by the kernel as you read it, instead of being stored on a disk.

Merged usr. On current Debian, Ubuntu, Rocky and RHEL, `/bin` is a symlink to `/usr/bin`, and the same holds for `/sbin` and `/lib`. So `/bin/ls` and `/usr/bin/ls` are the same file.

`/proc` and `/sys` are not on disk. The kernel generates them on demand, which is the "everything is a file" idea in its purest form. Reading `/proc/meminfo` runs kernel code and returns text. Writing to many files under `/sys` or `/proc/sys` changes live kernel settings at once, as `sysctl` does (chapter 1.22), so be careful with stray writes.

`/usr/local` and `/opt` are for local software, so package updates do not overwrite your work. CUDA installs into a versioned directory such as `/usr/local/cuda-12.4`, with a symlink `/usr/local/cuda` that points at the default version. Switching CUDA versions is just repointing that link.

A few directories cause more confusion than others.

- `/bin` holds ready-to-run programs such as `ls` and `cp`. `/sbin` holds system-administration programs such as `fdisk`, `iptables` and `reboot`. Regular users often do not have the `sbin` directories in their command path, so when a tool exists but your shell cannot find it, check the path before you reinstall anything.
- Static libraries are linked into a program at build time. Shared libraries, the `.so` files, are loaded at run time (chapter 1.11).
- `/tmp` is for small temporary files you do not care about. Most distributions clear it at boot, and some delete old files periodically, so never keep anything important there. Do not let it fill up either, because its space is often shared with something critical such as the root filesystem. `/var/tmp` is similar but is not wiped at boot.
- `/run` holds runtime data since boot: PID files, sockets and status records. A socket here is not a network port; it is a mailbox two local programs use to talk. `/var/run` is now normally a symlink to `/run`.
- `/usr` is not for individual users' personal files. Its subdirectories mirror the root (`/usr/bin`, `/usr/sbin`, `/usr/lib`). `/usr/include` holds C header files, `/usr/local` holds your own software, and `/usr/share` holds architecture-independent data such as `man`, `info` and `doc`.
- `/var` is where programs record information that changes over time: logs, caches, queues and spool files. If the content changes while the machine runs, it probably lives here.
- The kernel is normally `/boot/vmlinuz-<version>`. The boot loader loads it into memory, and the running system no longer uses the file. Loadable kernel modules, including the GPU driver, live under `/lib/modules/<kernel version>/`, so a module built for one kernel version is not found under another.

### 3. File types and what `ls -l` really shows

![Reading ls -l and file types](/img/tr/linux-03/02-ls-l-file-types.jpg)

*Figure 1.3.2. Reading an ls -l line field by field, the file types and the special permission bits.*

The first character of each `ls -l` line tells you the kind of file.

```
$ ls -l /etc/hostname /usr/bin/ls /dev/null /dev/nvme0n1 /run/munge/munge.socket.2 /bin
-rw-r--r-- 1 root root   12 Oct 23 10:02 /etc/hostname
-rwxr-xr-x 1 root root 142K Mar 14  2025 /usr/bin/ls
crw-rw-rw- 1 root root 1, 3 Oct 23 09:58 /dev/null
brw-rw---- 1 root disk 259, 0 Oct 23 09:58 /dev/nvme0n1
srwxrwxrwx 1 munge munge 0 Oct 23 09:58 /run/munge/munge.socket.2
lrwxrwxrwx 1 root root    7 Mar 14  2025 /bin -> usr/bin
```

| Char | Type | Meaning |
|---|---|---|
| `-` | regular file | bytes: text, a program, an image, a checkpoint |
| `d` | directory | a file that lists other names |
| `l` | symbolic link | a small file that contains another path |
| `c` | character device | stream-oriented device (terminals, `/dev/null`, `/dev/nvidia0`) |
| `b` | block device | storage-style device with addressable blocks (disks, partitions) |
| `s` | socket | an endpoint for local inter-process communication |
| `p` | named pipe (FIFO) | a pipe that has a name in the filesystem |

The columns after the type are: the nine **permission** characters such as `rwxr-xr-x` (chapter 1.6), the **link count** (section 4), the **owner**, the **group**, the **size** in bytes (or major and minor driver numbers for devices), the **modification time**, and the **name**, which shows `-> target` for symlinks. `ls -F` appends a mark to each name so directories and executables stand out.

When a name does not tell you enough, use `file`. It identifies a file from its *contents*, by looking for characteristic starting bytes called magic numbers. Make it your first step with any unknown file: `file model.bin`, `file /usr/bin/python3`, and `file run.sh`, which also reports CRLF line endings.

### 4. Inodes: what a file really is

![Inodes](/img/tr/linux-03/03-inodes.jpg)

*Figure 1.3.3. A directory maps names to inodes; the inode points to the data; deletion with an open file.*

Two puzzles show up in your first month. You rename a huge file and the command returns at once. You delete a file that a program still has open, and the disk stays full. Both come from the inode.

A file in Linux is not its name. For every file, the filesystem keeps an object called an **inode**. The inode holds everything about the file except its name and its data:

- The file type and permission bits.
- The owner and group IDs.
- The size and the timestamps.
- The **link count**: how many names point at this inode.
- Where the data blocks live on the device.

A **directory** is a special file that holds a table mapping names to inode numbers, and that is all it is. When you open `/home/alice/train.py`, the kernel walks the path one component at a time: it looks up `home` in the root directory's table to get an inode, then `alice` in that table, then `train.py`. The last lookup leads to the file's own inode and data blocks.

```bash
ls -li ~/project            # first column is the inode number
stat train.py               # all of the inode's metadata, in readable form
df -i /home                 # inode usage per filesystem (not just bytes!)
```

Several behaviours follow from this.

- **Renaming within one filesystem is instant**, whatever the size. Only the directory entry changes. Moving a file across filesystems is slower, because the data must be copied and the original deleted.
- **Deleting a file removes a name, not data.** `rm` calls `unlink`, which removes the entry and decrements the link count. The data is freed only when the link count reaches zero and no process still has the file open. A running program can keep using a deleted file (failure mode 4).
- **A filesystem has two independent capacities:** bytes of data blocks, and a number of inodes. Millions of tiny files can use up the inodes while plenty of bytes stay free. The result is "No space left on device" on a disk that looks half empty. Datasets of small images or text shards make this a real concern (failure mode 1).
- **A directory's link count.** A new empty directory has a link count of `2`: one for its name in its parent, one for its own `.` entry. Each subdirectory adds `1`, because it contains a `..` entry pointing back. A directory with five subdirectories has a link count of 2 + 5 = 7.

When a write fails even though free space looks fine, check `df -i` first.

### 5. Links: hard and symbolic

![Hard and symbolic links](/img/tr/linux-03/04-links.jpg)

*Figure 1.3.4. Hard links share an inode; symbolic links store a path.*

A hard link is a second label on the same record card. A symbolic link is a note that says where to find the card. Which one you choose decides what happens when you delete or move things later.

#### Hard links

A **hard link** is another directory entry pointing at the same inode. After `ln a.txt b.txt`, both names are equal and the link count is 2. Editing through either name changes the one set of data blocks. Deleting one name leaves the file intact under the other, and there is no "original".

```bash
echo hello > a.txt
ln a.txt b.txt              # hard link: same inode
ls -li a.txt b.txt          # identical inode numbers, link count 2
rm a.txt; cat b.txt         # still prints hello
```

Hard links have three limits, and each follows from the inode model.

1. They cannot cross filesystems. Inode numbers are unique only within one filesystem, so linking across mount points fails with Invalid cross-device link (`EXDEV`).
2. By default they cannot point to directories. The exception is `.` and `..`, which the filesystem manages itself to prevent directory-tree loops.
3. They need a Unix-style filesystem that keeps directory entries separate from inodes. VFAT stores metadata inside the directory entry, so `ln` fails there.

Hard links are widely used for space-efficient deduplication, with tools such as `rsnapshot` and `rsync --link-dest`, and inside container and package stores.

#### Symbolic (soft) links

A **symbolic link**, or symlink, is a tiny file of type `l` whose content is a path. The system resolves that path each time you use the link. It can point anywhere: to another directory, to another filesystem, or to a path that does not exist.

```bash
ln -s /usr/local/cuda-12.4 /usr/local/cuda     # needs root; "latest version" pointer
ls -l /usr/local/cuda                          # cuda -> /usr/local/cuda-12.4
readlink -f /usr/local/cuda                    # the final target, fully resolved
```

A symlink to a missing target is a **dangling link**. `ls -l` still shows it, but opening it fails with "No such file or directory". Relative targets are read relative to the link's own directory, not your current directory, so moving a relative symlink often breaks it. Linux uses symlinks everywhere: `/usr/bin/python3 -> python3.12`, the `/lib` merge, `latest` pointers for checkpoints and releases, and CUDA version switching.

Pitfalls that catch everyone once:

- **Argument order.** `ln -s TARGET LINKNAME` puts the target first. If you reverse the arguments and `LINKNAME` is an existing directory, `ln` quietly creates a link inside that directory, named after the target, and unless you used a full path it points at itself. If a symlink to a directory misbehaves, look inside the directory for stray links.
- **Forgetting `-s`** creates a hard link instead.
- **Chained links** are legal but a nuisance to trace. `readlink -f` follows the whole chain.
- **You cannot tell from the name** whether a link points to a file or a directory. You can easily edit what you believe is a private copy when it is really a link to the original.

Symlinks are useful when a program expects a file or directory at a fixed path, you cannot change the program, and you do not want a second copy.

| | Hard link | Symbolic link |
|---|---|---|
| Is | another name for the same inode | a separate small file containing a path |
| Across filesystems | no | yes |
| To directories | no (normally) | yes |
| If the original is deleted | still works | becomes dangling |
| Shows in `ls -l` as | an ordinary file with link count above 1 | `l`, with `->` target |
| Typical use | backups, deduplication | version pointers, convenience paths |

### 6. Names, extensions and finding things

Linux does not care about extensions, but tools and humans do. Stick to lowercase letters, digits, `-`, `_` and `.`. Avoid spaces and leading dashes, and never put a newline in a name. A name that starts with `.` is hidden from plain `ls` (use `ls -a`) and from the `*` glob. Common conventions: `.sh`, `.py`, `.conf`/`.yaml`, `.log`, `.tar.gz`, `.so`, `.service`, and `.pt` or `.safetensors` for model weights. Executability comes from the permission bit and a `#!` first line, not from the extension (chapter 1.9).

macOS's default filesystem, APFS, is case-insensitive, while Linux is case-sensitive. `Model.pt` and `model.pt` collide on a Mac but are two files on a server, a frequent source of "works on my laptop" bugs.

#### `find`: search by properties

`find` walks a directory tree and tests each file against the conditions you give it.

```bash
find /var/log -type f -name '*.log'                 # regular files named *.log (quote the pattern!)
find /data -type f -size +1G                        # files larger than 1 GiB
find /tmp -type f -mtime +7                         # modified more than 7 days ago
find . -type f -newer reference.txt                 # newer than another file
find . -type d -empty                               # empty directories
find /home -user alice -perm -o+w                   # owned by alice and world-writable
find . -name '*.pyc' -delete                        # act on every match (careful)
find . -type f -name '*.log' -exec gzip {} \;       # run a command per file
find . -type f -name '*.log' -exec gzip {} +        # batch many files per command (faster)
find . -type f -print0 | xargs -0 ls -l             # safe with spaces; xargs in chapter 1.4
```

Quote your patterns, such as `'*.log'`, so `find`, not the shell, interprets the `*` (chapter 1.2). Tests combine with an implicit AND. Use `-o` for OR and `\( ... \)` for grouping. Always run a `find` without `-delete` first and read the list it prints. An action applied to the wrong set of files is how data gets lost.

### How it fails

Most filesystem failures look like something other than a filesystem problem. Each one below gives the symptom, cause, diagnosis and fix.

#### 1. "No space left on device" but `df -h` shows free space

Symptom: writes fail with ENOSPC, yet `df -h` shows free space. Cause: the filesystem ran out of **inodes**, typically from millions of tiny files. Or a per-user or project quota was reached, or a container's writable layer is full. Diagnose: `df -h` **and** `df -i` on the path, `find /dir -xdev -type f | wc -l`, and `quota -s` where quotas are used. Fix: delete or pack the small files, recreate the filesystem with more inodes (`mkfs.ext4 -N`), use XFS (which allocates inodes dynamically), or move the data. Prevention: shard your datasets.

#### 2. A dangling symlink: `latest -> checkpoints/step_900` but the directory was cleaned

Symptom: `cat latest/model.pt` prints "No such file or directory", even though `ls -l latest` shows the link. Diagnose: `readlink latest`, then `ls -l $(readlink -f latest)`. List every broken symlink in a tree with `find . -xtype l`. Fix: repoint the link, and make retention scripts update the link before they delete its target. Test relative links after you move directories.

#### 3. "Invalid cross-device link" when hard-linking or renaming

Symptom: `ln` or `mv` fails with EXDEV, or a tool that renames files to publish them suddenly copies everything slowly. Cause: the source and destination are on different filesystems (a mount boundary, a different volume, an overlay). Hard links and atomic rename are impossible across filesystems. Diagnose: `df path1 path2`, or `stat -c %d path` for the device number. Fix: write the temporary file on the same filesystem as the final path, use symlinks, or accept a copy.

#### 4. The disk is full, but `du` cannot find the files: deleted but still open

Symptom: `df` shows 95% used, but `du -sh /*` totals much less. Cause: a large file was deleted while a process still had it open. The name is gone, but the space is not. Diagnose: `sudo lsof +L1`, or `ls -l /proc/<pid>/fd | grep deleted`. Fix: restart the process or signal it to reopen its log. `logrotate` with `copytruncate` or `postrotate` handles this properly. You can also truncate through the descriptor: `: > /proc/<pid>/fd/<n>`.

#### 5. An archive overwrote system files or exploded the working directory

Symptom: after `sudo tar -xf x.tar`, strange files appear in the current directory, or `/etc` has changed. Cause: a tarbomb, absolute paths in the archive, or root restoring the archived ownership. Diagnose: `tar -tf x.tar | head -50`. Fix: always list first. Extract with `-C` into an empty directory as a normal user, and use `--no-same-owner` and `--no-same-permissions`.

#### 6. `ls` or a job takes forever in a directory with millions of entries

Symptom: listing or globbing a dataset directory hangs, and `rm *` says "Argument list too long". Cause: large directories are slow to read and sort. On network filesystems every entry may cost a metadata round trip. A glob also expands into one huge command. Diagnose: `ls -f dir | wc -l` skips sorting and is much faster. `strace -c ls dir` shows the system call counts. Fix: use `find -print0 | xargs -0`, split the data across subdirectories (for example a hash prefix such as `aa/bb/file`), or use shards instead of loose files.

When a disk looks full, check inodes and deleted-but-open files before you delete anything.

### Checkpoint questions

<details>
<summary>12. What happens when you `rm` a file that a running process still has open, and how do you find and reclaim that space?</summary>

`rm` calls `unlink()`, which removes the directory entry and drops the link count to `0`. The kernel does not free the data blocks until the open file descriptor count also reaches `0`. Find these files with `sudo lsof +L1` or `ls -l /proc/<pid>/fd | grep deleted`. Free the space by restarting or signalling the process, or truncating `/proc/<pid>/fd/<n>`.
</details>

<details>
<summary>17. Why can a disk fail with No space left on device (`ENOSPC`) when `df -h` shows 40% free space, and how do you verify it?</summary>

Every ext4 filesystem has a fixed number of inodes alongside its data blocks. Millions of small dataset files can use up every inode while the data blocks stay half empty. Verify with `df -i`, and check `quota -s` for user or project quotas.
</details>

## 1.12 Disks, partitions and filesystems

### Basics before you start

In simple words, a disk is a box of blocks. Linux needs three layers before a program can save a file to it. You will see each layer's name in almost every storage incident.

- **Block device.** A device that Linux reads and writes in fixed-size blocks, such as the disk `/dev/nvme0n1`. A terminal is not a block device, because it sends a stream of characters.
- **Partition.** A slice of a disk that gets its own device name, such as `/dev/nvme0n1p1`. A small table at the start of the disk records where each slice begins and ends.
- **Filesystem.** The structure written inside a partition or a whole disk. It turns raw blocks into files and directories. Examples are ext4 and XFS. Making a filesystem erases what was there before.
- **Journal.** A log that the filesystem writes before it changes its own structures. If the machine crashes in the middle of a change, the journal lets the filesystem finish or undo that change in seconds, instead of scanning the whole disk.

A tiny example:

```bash
lsblk -f
```

```text
NAME         FSTYPE LABEL   UUID                                 MOUNTPOINT
nvme0n1
└─nvme0n1p1  ext4   scratch 3f2a7c10-9d4e-4b1a-8e55-2c7d0a9b61f4 /scratch
```

The disk `nvme0n1` has one partition, `nvme0n1p1`. The partition holds an ext4 filesystem labelled `scratch`, and it is mounted at `/scratch`.

Most storage incidents happen at one of these layers. The disk can fail, the partition table can be wrong, or the filesystem can be full, read-only or damaged. A good first step in any storage incident is to find out which layer is involved, and `lsblk -f` shows all three at once.

### 1. The storage stack in one picture

![The storage stack](/img/tr/linux-03/05-storage-stack.jpg)

*Figure 1.12.1. The storage stack and the tool that observes each layer.*

A training job reads its dataset slowly while the same read on another node flies, and no error points anywhere. Start with the path between the application and the disk. Every `read()` or `write()` passes through many layers, and each can cache, reorder, merge, delay or fail the request. That is why "the disk is fine" and "the application is slow" can both be true.

Three principles carry through the chapter.

1. **Filesystem latency is what applications feel.** The filesystem uses caching and buffering to hide the disk, so statistics collected at the disk alone can mislead you. Background flushing looks like bursts of slow disk I/O even though no application is waiting, and a cache hit never reaches the disk.
2. **Every layer changes the I/O.** The disk sees *physical* I/O while the application issued *logical* I/O, and they differ in size, count and timing.
3. **The bottleneck is rarely visible from the system call.** A `read()` that takes 400 ms could be an overloaded NVMe drive, a hung NFS server or a cold cache. You must look underneath the VFS.

### 2. Disks and their behaviour

The disk type decides how your data behaves under load.

### 3. Partitioning

![Partition tables MBR and GPT](/img/tr/linux-03/06-partition-tables.jpg)

*Figure 1.12.2. MBR versus GPT, the GPT disk layout and a safe partitioning workflow.*

A **partition** is a contiguous range of blocks on a disk. Its location is recorded in a **partition table**, also called a *disk label*, at a known place on the disk. The kernel shows each partition as its own block device, such as `/dev/sda1` or `/dev/nvme0n1p2`. Partitions can reserve space for separate purposes (OS, swap, data), so a full data area cannot stop the system. Today you often use one partition per disk, or none at all: a whole-disk filesystem, an LVM physical volume or a RAID member works too.

#### MBR and GPT

| | **MBR** ("msdos" label) | **GPT** (GUID Partition Table) |
|---|---|---|
| Location | First 512-byte sector (with the boot code) | A protective MBR, then a header and an entry array at the start, with a **backup copy at the end** of the disk |
| Max disk size | 2 TiB | Practically unlimited |
| Partition count | 4 primary; or 3 primary plus 1 **extended** containing **logical** partitions | 128 by default |
| Names/IDs | Numeric type codes only (83 Linux, 82 swap, 8e LVM, ee GPT protective, 0c FAT32) | Partition **names**, unique **GUIDs** (PARTUUID), type GUIDs |
| Boot | BIOS | UEFI (requires an **EFI System Partition**, a FAT filesystem); BIOS can boot GPT too with a small **BIOS boot partition** |
| Resilience | None | CRC checksums, two copies |

For anything new, use **GPT**. Keep MBR knowledge for old systems, USB sticks and some cloud images.

### 4. Creating filesystems

![Creating filesystems](/img/tr/linux-03/07-creating-filesystems.jpg)

*Figure 1.12.3. Filesystem types, mkfs commands and options, UUIDs and labels.*

A **filesystem** turns a block device into named files and directories. A partition table only draws boundaries. A filesystem is a **database** that tracks which blocks belong to which file, who owns it, its permissions and times, and keeps this map consistent through crashes. That is why partitioning and filesystem creation are separate steps. **Creating a filesystem destroys the previous contents**, so this is the step you must never rush.

#### Making one

```bash
sudo mkfs.ext4 -L scratch /dev/nvme1n1p1           # or:  mkfs -t ext4 ...
sudo mkfs.xfs  -L scratch /dev/nvme1n1p1
sudo mkfs.xfs -f -d su=256k,sw=4 /dev/md0          # align to a RAID stripe (stripe unit 256 KiB x 4 data disks)
sudo mkfs.ext4 -m 0 -i 65536 /dev/nvme1n1p1        # no root-reserved blocks; one inode per 64 KiB (fewer inodes for big files)
sudo mkfs.ext4 -T small /dev/sdc1                  # many small files: more inodes
```

`mkfs` is only a wrapper for programs named `mkfs.<fs>`: `mkfs -t ext4` runs `mkfs.ext4`, which is a link to `mke2fs`. Each filesystem has its own tools and manual page (`mke2fs(8)`, `mkfs.xfs(8)`). Defaults are sensible, so change them only with a reason. Record the **superblock backup locations** printed at creation (ext4), or find them later with `mkfs.ext4 -n /dev/...` (the `-n` only simulates, so never omit it).

Parameters that matter:

- **ext4 inode count** is fixed at creation (`-i bytes-per-inode`, `-N count`). A dataset of hundreds of millions of tiny files can exhaust inodes while bytes remain free (`df -i`). Lower `-i` for small-file workloads. XFS does not have this problem.
- **Reserved blocks**: ext4 reserves 5% for root by default, so a runaway user process cannot starve system daemons. On a large data disk, set 0 or 1% (`mkfs.ext4 -m 0`, or `tune2fs -m 1`).
- **XFS geometry** (`su`/`sw`, log size): align with RAID stripe settings. The defaults are usually right for NVMe.
- **Labels and UUIDs**: set a `-L` label for human reference. The UUID is generated automatically.
- **Lazy initialisation** (`lazy_itable_init`) makes `mkfs` on huge ext4 volumes return quickly, with background work finishing after the first mount. For benchmarking, disable it (`-E lazy_itable_init=0`).

### 5. Mounting

![Mounting and fstab](/img/tr/linux-03/08-mount-fstab.jpg)

*Figure 1.12.4. mount, options, the six fstab fields and how a bad line breaks boot.*

Mounting attaches a filesystem to a directory, the **mount point**, in the global tree. You need three things: the **source** (a device, UUID, label, remote path, or a pseudo name), the **type**, and the **mount point**, which must be an existing directory. `/mnt` is a conventional place for temporary mounts. Permanent filesystems get their own directories such as `/data` or `/scratch`.

Start with `findmnt`. It answers the question you ask most often: which filesystem holds this path?

```bash
mount                                  # everything mounted, with options (long; special filesystems included)
findmnt                                # the same as a tree; best tool
findmnt /data; findmnt -T /data/file   # which filesystem holds this path? (local or network?)
findmnt -o TARGET,SOURCE,FSTYPE,OPTIONS,SIZE,USE%
sudo mount /dev/nvme1n1p1 /data        # type is auto-detected
sudo mount -t xfs -o noatime /dev/nvme1n1p1 /data
sudo mount UUID=b600fe63-d2e9-461c-a5cd-d3b373a5e1d2 /data
sudo umount /data                      # by mount point (or device)
sudo umount -l /data                   # lazy: detach now, clean up when no longer busy (last resort)
```

`umount` fails with "target is busy" while any process has a file open, or has a current directory inside the mount. Find out who with `lsof +f -- /data` or `fuser -vm /data`, then end those processes or move them. Do not make `umount -f` or `-l` a habit, because a lazy unmount leaves processes using a detached filesystem. A **stuck network filesystem** is the exception, where a forced or lazy unmount may be the only way out (`D` state, chapter 1.8).

The kernel buffers writes, so a filesystem can have unwritten changes in memory. `umount` flushes them, and `sync` forces a flush of all filesystems.

#### Identifying filesystems: UUID and labels

Device names depend on probe order (chapter 1.10), so identify filesystems by **UUID** or **label**.

```bash
lsblk -f                                  # NAME FSTYPE LABEL UUID MOUNTPOINT
sudo blkid                                # /dev/sdb1: UUID="..." TYPE="ext4" PARTUUID="..."
sudo blkid -s UUID -o value /dev/sdb1     # just the UUID
sudo tune2fs -U random /dev/sdb1          # change an ext filesystem's UUID (e.g. after cloning a disk)
sudo xfs_admin -U generate /dev/sdb1      # XFS equivalent (unmounted)
```

UUIDs are the preferred key in `/etc/fstab` for plain partitions. Cloned disks have **identical UUIDs**, and mounting both causes confusion. XFS refuses to mount a second filesystem with the same UUID unless you pass `-o nouuid`.

#### Mount options

Options follow `-o`, separated by commas, and also go in `/etc/fstab`.

| Option | Meaning |
|---|---|
| `ro` / `rw` | Read-only / read-write |
| `noexec` | Forbid running programs from this filesystem (hardening for `/tmp`, `/home`, data disks; breaks scripts that execute from `/tmp`) |
| `nosuid`, `nodev` | Ignore setuid/setgid bits; ignore device files |
| `noatime` / `relatime` | Access-time updates: reads would otherwise cause writes. **`relatime`** (default) updates atime only if older than the modify time or more than a day old; **`noatime`** never updates (best for data disks) |
| `discard` | Issue TRIM on every delete (continuous); often worse than periodic **`fstrim`** (the weekly `fstrim.timer`); on some cloud and NVMe devices continuous discard hurts latency |
| `data=ordered` / `writeback` / `journal` (ext4) | Journaling mode: metadata after data (default), metadata only without ordering, or full data journaling (slower) |
| `errors=continue` / `remount-ro` / `panic` (ext) | What the kernel does on an error. `remount-ro` is a common safe choice; **a filesystem that has remounted itself read-only is a classic cause of "No space left" and "Read-only file system" errors** |
| `barrier` / `nobarrier` | Honour or skip write barriers (flush commands). Skipping risks corruption on power loss |
| `user` / `noauto` / `auto` | `fstab` conveniences: allow ordinary users to mount; skip at `mount -a` and boot |
| `nofail` | Do not fail the boot if this device is absent (essential for removable or optional data disks; otherwise systemd drops to emergency mode) |
| `x-systemd.device-timeout=`, `x-systemd.automount`, `_netdev` | systemd integration: wait time for the device; mount on first access; mark as network-dependent |
| `size=`, `nr_inodes=`, `mode=` | tmpfs limits and permissions |
| `uid=`, `gid=`, `umask=` | Ownership for filesystems without Unix permissions (FAT, NTFS, exFAT) |
| `usrquota,grpquota,prjquota` | Enable quotas |

Remount changes options on a mounted filesystem without unmounting it:

```bash
sudo mount -o remount,rw /           # make the root filesystem writable again after a rescue boot
sudo mount -o remount,noatime /data
```

#### `/etc/fstab`: mounts at boot

`/etc/fstab` lists the filesystems to mount at boot and holds the shortcuts for commands such as `mount /data`. Each line has **six fields**.

```text
# <source>                                   <mount point>  <type>  <options>              <dump> <fsck>
UUID=70ccd6e7-6ae6-44f6-812c-51aab8036d29    /              ext4    errors=remount-ro      0      1
UUID=592dcfd1-58da-4769-9ea8-5f412a896980    none           swap    sw                     0      0
UUID=3f2a...                                 /scratch       xfs     defaults,noatime,nofail 0     2
10.0.0.1:/export/home                        /home          nfs     rw,hard,_netdev,vers=4.2 0    0
```

1. **Source**: UUID (or `LABEL=`, `PARTUUID=`, a `/dev/mapper/...` LVM name, or `server:/path`).
2. **Mount point**.
3. **Type** (`swap` for swap).
4. **Options** (`defaults` = `rw,suid,dev,exec,auto,nouser,async`).
5. **dump** flag: for the obsolete `dump` tool; always `0`.
6. **fsck pass**: `1` for root, `2` for other local filesystems (checked after root), `0` to skip (network filesystems, swap, XFS). XFS and btrfs do their own recovery.

A bad `fstab` can stop a machine from booting. Back it up, edit it, then verify before you reboot:

```bash
sudo cp /etc/fstab /etc/fstab.bak
sudoedit /etc/fstab
sudo findmnt --verify --verbose          # syntax and source checks
sudo mount -a                            # mounts everything not noauto: errors appear NOW, not at 3 a.m.
sudo systemctl daemon-reload             # systemd regenerates mount units from fstab
```

You can also write **systemd mount units** (`data.mount`, `data.automount`). systemd generates units from `fstab` automatically at boot (`systemd-fstab-generator`). Boot hangs from "device not found" are covered in chapters 1.14 and 1.15.

#### Capacity: `df`, `du`, inodes, reserved blocks

Bytes and inodes are separate resources, and each can run out.

```bash
df -hT                                   # size/used/avail/use%, type, per mounted filesystem
df -h /data                              # only the filesystem holding /data (df . = the current directory's)
df -ih /data                             # INODE usage: separate resource from bytes
du -sh /data/*                           # directory totals (slow on big trees)
du -xhd1 /data | sort -h                 # one level deep, stay on this filesystem
ncdu -x /data                            # interactive disk-usage browser (install ncdu)
sudo lsof +L1                            # deleted files still held open (they still use space)
```

`df` reports 1 KiB blocks by default (`-k`), `-m` for MiB, `-h` for readable units. `Used + Available` is always less than `Size`, because **5 percent of the capacity is hidden in reserved blocks** on ext4 by default. Only root can allocate them, which keeps `sshd` and `journald` writing logs even when an ordinary user fills the disk to 100%.

`du` walks the directory tree and sums the blocks of files it can see. It **cannot see** files deleted but still held open, mount points hidden under other mounts, or the space used by filesystem metadata and journals. `du -s` prints only a total, and `du -s *` in a directory judges everything in it (it skips dot directories, so check those separately). A filesystem near 100% also gets slower, because finding free space takes more CPU and I/O and free extents become small and scattered, which is worse on copy-on-write filesystems.

"The disk is full" can mean several things. A single `ENOSPC` only proves that one write failed.

| Cause | Check | Typical fix |
|---|---|---|
| Data blocks exhausted | `df -h` | Delete or move data; grow the filesystem |
| **Inodes exhausted** (ext4; millions of small files) | `df -i` | Delete files; recreate the filesystem with more inodes; prefer XFS or bundled shards |
| Filesystem mounted **read-only** (error remount, dying disk) | `mount \| grep ' ro,'`, `dmesg` | Find the I/O error cause; repair; remount |
| **Quota** reached though the device has space | `quota -u`, `xfs_quota`, `repquota` | Raise the quota or clean up |
| The mount is **not mounted** and you wrote into a small directory on the root filesystem | `findmnt -T /path`; `df /path` | Mount it properly; move the stray data |
| Deleted files still open | `lsof +L1` | Restart the holder, or truncate through `/proc/PID/fd/N` |
| Reserved blocks for root (user sees full, root can still write) | `tune2fs -l \| grep Reserved` | Lower the reservation on data disks |

The classic production case: a log rotation deleted a huge file while a process still held it open, so `df` showed 100% while `du` found nothing. `lsof +L1` finds the file, and `ls -l /proc/PID/fd` shows the `(deleted)` marker.

### 6. Inside a traditional filesystem

![Inside a filesystem](/img/tr/linux-03/09-inside-filesystem.jpg)

*Figure 1.12.5. Superblock, block groups, inodes, extents and the journal.*

A Unix-style filesystem has two parts: a **pool of data blocks**, and a **database** that manages those blocks, centred on the **inode**. This structure explains `df -i`, hard links, `fsck` and many failure modes.

An **inode** is found by a number in an inode table, and describes one filesystem object: its **type**, **permissions and owner**, **size**, **timestamps**, **link count** and **where its data blocks are**. An inode does *not* contain the file's name. Names live in **directories**, which are files whose data is a list of `(name, inode number)` entries, including `.` and `..`.

To open `dir_1/file_2`, the kernel starts at the **root inode** (inode 2 on ext filesystems), reads that directory's data to find `dir_1` (say inode 12), confirms inode 12 is a directory, reads its data to find `file_2` (inode 14), then reads inode 14 to learn where the data blocks are. The dentry and inode caches (section 9) make this nearly free for hot paths.

Link counts. The link count is the number of directory entries that point at an inode. `rm` is really "unlink": it removes one directory entry and decrements the count. **When the count reaches zero and no process still has the file open, the inode and its blocks are freed**, which is why an open-but-deleted file still uses space. A directory's count is 2 plus the number of its subdirectories. Hard links cannot cross filesystems or point to directories. Symbolic links are small files that contain a path, can cross filesystems, and may dangle. `ls -i` shows inode numbers, `stat file` the whole inode, and `find / -xdev -samefile f` lists all names for a file.

Block allocation. A simple scheme is a **bitmap** with one bit per block. Modern designs use **extents**, a start block plus a length, so a large contiguous file needs a few pointers instead of millions. **Delayed allocation** picks blocks at flush time so writes can be grouped into contiguous runs. The filesystem is divided into **block groups** (ext4) or **allocation groups** (XFS), each with its own bitmaps and inode area, which keeps related data close together and on XFS lets allocation happen in parallel.

The superblock is the top-level record: filesystem type and geometry, block size, counts of blocks and inodes, where the inode tables are, feature flags and state. ext filesystems keep **backup copies** in other block groups. `dumpe2fs -h /dev/sdb1` and `tune2fs -l` show it on ext, and `xfs_info /data` on XFS.

Journaling. A **journal** (a log) records intended changes before they are applied. After a crash, the filesystem replays or discards the incomplete transaction in seconds, where a full scan took hours on terabyte-scale filesystems. ext4 journals metadata by default. `data=ordered` also forces data blocks out before the metadata that references them, and `data=journal` logs data too, which is slower because it writes twice. XFS journals metadata. A journal protects **consistency**, not your last few seconds of data: data in the page cache that was never `fsync`ed can still be lost.

Copy-on-write filesystems (btrfs, ZFS) never overwrite live blocks. They write new blocks, then update the references atomically. That gives consistency, cheap snapshots and sequential writes, at the cost of fragmentation as they fill.

Scrubbing and checksums. btrfs and ZFS checksum data and can **scrub** it, reading everything and verifying it, which finds silent corruption while redundancy can still repair it. ext4 and XFS checksum metadata, but not file data. For end-to-end integrity on those, you need application checksums or a device layer such as `dm-integrity`.

### 7. Checking and repairing filesystems

![Checking and repairing filesystems](/img/tr/linux-03/10-fsck-repair.jpg)

*Figure 1.12.6. When checks run, the safe repair sequence, e2fsck and xfs_repair.*

Errors come from hardware faults and from **unclean shutdowns** (power loss and crashes), which can leave the in-memory cache out of step with the disk. Journaling makes corruption rare, but you still need checks now and then.

The checker is **`fsck`**, a front end that runs the right tool for each type: `e2fsck` for ext, `xfs_repair` for XFS, `btrfs check`, `fsck.vfat`. Follow three rules.

- Never run a repairing `fsck` on a mounted filesystem. The kernel is changing the same structures, and the result is corruption. The exception is the root filesystem mounted read-only in rescue mode.
- Back up first if the data matters and the device may be failing. Consider imaging it with `ddrescue` and repairing the copy.
- Start with a **read-only check**: `fsck -n /dev/sdb1`, `e2fsck -fn`, or `xfs_repair -n`.

```bash
sudo umount /data
sudo e2fsck -f /dev/sdb1             # interactive, forced check (ext)
sudo e2fsck -p /dev/sdb1             # "preen": fix ordinary problems automatically, stop on serious ones (what boot does)
sudo e2fsck -fy /dev/sdb1            # answer yes to everything (last resort; may do harm on severe damage)
sudo e2fsck -b 32768 /dev/sdb1       # use a BACKUP superblock when the primary is corrupt
sudo mke2fs -n /dev/sdb1             # DRY RUN: print where backup superblocks are, changes nothing (the -n matters!)
sudo xfs_repair /dev/sdb1            # XFS; xfs_repair -n is a dry run; -L zeroes the log (data-loss risk, last resort)
sudo debugfs /dev/sdb1               # ext inspector (read-only by default); can copy files out: dump, rdump
```

`e2fsck` makes five passes: inodes, blocks and sizes; directory structure; directory connectivity; link counts; and group summary information. Inodes with no name are **reconnected in `lost+found`** under numeric names. The original names are usually gone, so you recover content by inspection. If manual mode asks many questions, that is a sign of serious trouble: stop and consider a read-only mount, a dry run, or imaging.

Journals and unclean shutdowns. After a crash on ext4 or XFS, the kernel replays the journal at mount, so a full `fsck` is rarely needed. If the journal cannot be replayed, the mount fails ("structure needs cleaning" on XFS, "recovery required" on ext4). On XFS, mount once to replay the log, and only if that fails use `xfs_repair`, with `-L` as the last resort.

Worst cases, in order: (1) `ddrescue` the failing device to a same-size disk and repair the copy; (2) mount it **read-only** and salvage what you can; (3) use `debugfs` (ext) or `xfs_db` to copy files out; (4) call professional recovery. **Backups and replication are the real protection**, and monitoring is the early warning.

Periodic health: `smartctl -H -A /dev/sda` and `nvme smart-log /dev/nvme0` show media errors, wear percentage and temperature. Search the kernel log with `dmesg | grep -iE 'i/o error|ext4-fs error|xfs|nvme'`, check `systemctl status fstrim.timer`, and schedule scrubs for btrfs or ZFS.

### 8. Files, file descriptors and the read path

![Read path, writes and I/O performance](/img/tr/linux-03/11-read-path-io.jpg)

*Figure 1.12.7. The read path, writes and durability, and the key I/O performance ideas.*

"Too many open files" is a **resource-limit or descriptor-leak** problem (chapter 1.8), not a disk-capacity problem. A process reaches files, sockets, pipes and many kernel objects through integer **file descriptors**.

```bash
ls -l /proc/PID/fd | head            # each descriptor and what it points to; "(deleted)" marks the classic leak
lsof -p PID | head
grep -i 'open files' /proc/PID/limits   # soft limit (enforced now) and hard limit (the ceiling it may raise to)
```

`read()` hides everything below the VFS. A profiler that traces only the application shows "this call took 400 ms" and nothing more. It cannot tell you whether the cause is an overloaded NVMe drive, an overloaded NFS server or a cold cache. For that, look at the block layer or the network RPC layer.

### 9. Storage on GPU nodes: scratch, checkpoints and tmpfs

![Storage on GPU nodes](/img/tr/linux-03/18-storage-gpu-nodes.jpg)

*Figure 1.12.10. Local NVMe scratch, shared filesystem, checkpoint bursts, page cache and tmpfs.*

In simple words, a GPU node has three kinds of place to write. There is the local NVMe scratch disk, the RAM-backed tmpfs, and the shared filesystem that all nodes see. Each one fills up and fails in its own way, and the training job feels all three.

Local NVMe scratch holds data you can rebuild or copy back: decoded dataset shards, tokenizer caches and the staging copy of checkpoints. The source of truth stays on shared storage. Treat scratch as a cache, mount it with `noatime`, and watch its usage like a production disk, because a full scratch disk stops training as surely as a full root disk does.

#### Checkpoint write bursts

A checkpoint saves the model weights and the optimizer state. For a 70-billion-parameter model trained with Adam in mixed precision, one checkpoint can reach about 1 TB. Every rank writes its own shard, and all ranks write at about the same moment. The disk sees a burst far above the average. A node that averages 300 MB/s of writes can still hit the drive's limit for a minute or two every 30 minutes.

Catch the burst while it happens:

```bash
iostat -xz 1 nvme0n1          # watch w/s, wkB/s and %util during the checkpoint
```

If `%util` stays near 100 and `w_await` climbs, the training loop waits while the writes drain.

#### Page cache versus O_DIRECT

A normal buffered write copies data into the page cache and returns at once. The kernel flushes that data to the disk later, in a burst. While the data waits, it is counted in `Dirty`. When the dirty limit is reached, the writer blocks until the flush catches up. That is why a checkpoint can look instant and then stall the next step.

```bash
grep -E 'Dirty|Writeback:' /proc/meminfo     # dirty pages waiting for the disk; run it once a second during a checkpoint
```

Direct I/O (`O_DIRECT`) bypasses the cache, so the write goes to the device at once and the timing is predictable. It needs aligned buffers, and most training frameworks do not use it by default. The practical fixes are the byte-based dirty limits from section 9 (`vm.dirty_bytes` and `vm.dirty_background_bytes`), a sensible `fsync` cadence, and a checkpoint writer that streams its shards instead of one large buffer.

#### tmpfs and shared memory sizing

tmpfs is a filesystem that lives in RAM. `/dev/shm` is a tmpfs that DataLoader workers and NCCL use for shared buffers. On a bare Linux host it defaults to half of RAM. In a container it defaults to 64 MB, which is too small for batched tensors (checkpoint question 20 in this part). In Kubernetes, an `emptyDir` with `medium: Memory` is also a tmpfs, and its bytes count against the pod's memory limit. A full tmpfs does not raise a disk error. It shows up as a crash, a Bus error or `ENOSPC` in the middle of a training step.

```bash
df -h /dev/shm                  # size and use of the shared-memory tmpfs
```

### How it fails

1. **Device names changed after reboot, so the wrong disk was mounted.** `sdX` names come from enumeration order. Use UUID, label or `by-id`.
2. **Boot drops to emergency mode after an `fstab` edit.** A typo, a missing device or a wrong UUID. Test with `mount -a` and `findmnt --verify` before you reboot, and add `nofail` for optional devices.
3. **"No space left on device" with free bytes.** Check inodes (`df -i`), a read-only remount, a quota, a wrong or absent mount, reserved blocks and deleted-but-open files.
4. **Filesystem went read-only.** An I/O error or a journal abort (`errors=remount-ro`). Check `dmesg` and SMART, unmount, run `fsck`, and replace the disk. Do not simply `mount -o remount,rw` and carry on.
5. **`fsck` on a mounted filesystem** corrupts it. Run it only unmounted, or on a read-only root in rescue mode.
6. **Data lost on power cut despite the journal.** Buffered data that was never `fsync`ed, a device cache without power-loss protection, or `nobarrier`.
7. **`dd` or `mkfs` on the wrong device.** Verify with `lsblk -o NAME,SIZE,MODEL,SERIAL,MOUNTPOINT`, and prefer `/dev/disk/by-id` paths in scripts.
8. **Misaligned partitions or wrong stripe geometry.** Use 1 MiB alignment, and set `su`/`sw` and stride/stripe-width to match RAID.
9. **Cloned disks with the same UUID.** Duplicate UUIDs confuse `fstab`, and XFS refuses the second mount. Change the UUID.
10. **Performance collapses near 100% full.** Keep headroom, run `fstrim`, defragment (XFS `xfs_fsr`), or add capacity.
11. **`O_DIRECT` fails with `EINVAL`.** The buffer, offset or length is unaligned.
12. **A large dirty cache causes periodic multi-second stalls.** A percentage-based `dirty_ratio` on a huge-RAM host. Use `vm.dirty_bytes` and `vm.dirty_background_bytes`.
13. **Checkpoint time grows with cluster size.** Metadata or stripe contention on the shared filesystem. Stagger the writes, shard them, and write node-local first.
14. **Benchmark numbers are fantasy.** The working set fits in cache, the block size is wrong, direct I/O is off, or there is only a single job. State and control the cache, size, queue depth and `fsync`.
15. **Continuous `discard` causes latency spikes.** Use `fstrim.timer`.
16. **tmpfs fills RAM.** `/dev/shm` or `/tmp` as tmpfs with no size limit, or a Kubernetes memory `emptyDir`. Set `size=` and monitor it.
17. **A full `/var/lib/containerd` or `/var/log`** takes down a node. Use separate filesystems and quotas, log rotation, and image garbage collection.
18. **Filesystem remounted read-only after an error.** Writes fail with `Read-only file system`, even though `df` shows free space. Check the mount options with `findmnt -no TARGET,FSTYPE,OPTIONS /data`, then the kernel log with `sudo dmesg -T | grep -iE 'ext4-fs error|i/o error' | tail -5`. Fix the cause first: check the disk with `smartctl -H` and `nvme smart-log`, unmount it when no process uses it, run a read-only `fsck -n`, and restore from a copy if the damage is real. Do not run `mount -o remount,rw` and carry on, because the same error returns on the next write.
19. **An fstab mistake sends the node to emergency mode.** The boot stops, and the console shows `You are in emergency mode`. Read the boot log and the fstab line from the emergency shell, then fix the line. The full walk-through is Case 4 at the end of this chapter. Prevention: add `nofail` to every optional disk, use UUIDs copied from `blkid`, set `x-systemd.device-timeout=10s` so a missing disk waits only briefly, and run `findmnt --verify` before every reboot.
20. **A scratch disk fills during a checkpoint burst.** A 1 TB checkpoint is written every 30 minutes, and the retention script keeps twelve copies. A 4 TB scratch disk fills within a few hours. Check `df -h /scratch` and `du -xhd1 /scratch | sort -h | tail -5`, then read the retention job. Fix: keep two or three checkpoints, and copy the newest one to shared storage in the background. Prevention: alert at 80 percent, and size the disk for the number of checkpoints you keep, not for one.

#### Disk full or inodes full: read both numbers

![Disk full or inodes full](/img/tr/linux-03/16-disk-or-inodes-full.jpg)

*Figure 1.12.8. A decision flow for No space left on device.*

Two commands answer most "no space" questions. The first shows bytes and the second shows inodes. Read both before you delete anything.

```text
$ df -h /data
Filesystem          Size  Used Avail Use% Mounted on
/dev/nvme1n1p1      1.8T  0.9T  0.9T  50% /data
$ df -ih /data
Filesystem          Inodes IUsed IFree IUse% Mounted on
/dev/nvme1n1p1        115M   115M     0  100% /data
```

Half the bytes are free, but every inode is taken, so any new file fails with `No space left on device`. Deleting a few large files would not help, because the problem is the number of files. Case 2 at the end of this chapter shows the full walk-through.

### Checkpoint questions

<details>
<summary>9. Explain the six fields of `/etc/fstab`, the options `noatime`, `nofail`, and `_netdev`, and the safe validation routine before rebooting.</summary>

The fields are: (1) source (`UUID=...`, `LABEL=...`, `server:/path`); (2) mount point; (3) filesystem type; (4) options; (5) the `dump` flag, `0`; (6) the `fsck` pass order (`1` root, `2` other local ext4 disks, `0` skip). `noatime` stops reads from writing access times. `nofail` stops systemd dropping into emergency mode if an optional disk is missing. `_netdev` makes the mount wait for networking. Test with `sudo findmnt --verify --verbose`, `sudo mount -a`, and `sudo systemctl daemon-reload`.
</details>

<details>
<summary>10. List the distinct causes of `No space left on device` (`ENOSPC`) and the command that proves each.</summary>

(1) Data blocks full: `df -h`. (2) Inodes 100% used: `df -i`. (3) Filesystem remounted read-only after an I/O error: `mount | grep ' ro,'` and `dmesg`. (4) A user, group or project quota exceeded: `repquota -a` or `xfs_quota`. (5) Deleted files still held open: `sudo lsof +L1`. It can also mean you wrote into an unmounted directory on the small root filesystem: check with `findmnt -T /path`.
</details>

<details>
<summary>13. What are the rules for running `fsck` (`e2fsck` / `xfs_repair`), what do the five `e2fsck` passes check, and why is the `-n` flag in `mke2fs -n` critical?</summary>

Never run a repairing `fsck` on a read-write mounted filesystem. The five `e2fsck` passes check: (1) inodes, blocks and sizes; (2) directory structure; (3) directory connectivity; (4) link reference counts, putting orphaned inodes in `lost+found`; (5) block and inode summary bitmaps. `sudo mke2fs -n /dev/sdb1` simulates the creation and prints the backup superblock numbers (such as `-b 32768`). Without `-n`, `mke2fs` overwrites the filesystem and destroys your data.
</details>

<details>
<summary>18. Why is `iostat` `%util = 100%` misleading on NVMe SSDs and RAID arrays, and which columns reveal the truth?</summary>

`%util` shows only the share of time that at least *one* request was in flight. An NVMe SSD handles dozens of requests in parallel, so a single thread issuing one synchronous `4 KiB` read at a time can drive `%util` to `100%` with `aqu-sz` at `1.0` and the drive below `5%` of its rated IOPS and bandwidth. Read `%util` together with `aqu-sz`, `await`, `r/s` and `w/s`, and `rkB/s` and `wkB/s`.
</details>

## 1.13 LVM, RAID and NVMe

### Basics before you start

In simple words, this part covers three ways to shape storage. A volume manager lets you pool disks and resize volumes. RAID spreads data over several disks, so one failed disk does not lose everything. NVMe is the fast flash interface that most GPU nodes use for their local disks.

- **Volume manager.** Software that sits between the disks and the filesystems. On Linux the usual one is LVM. It pools disks into a group and cuts volumes out of that group, and you can grow those volumes later.
- **RAID level.** The rule for how data is spread over several disks. RAID 0 adds speed and no safety. RAID 1 keeps two copies. RAID 5 and RAID 6 keep parity, which lets them rebuild after one or two disks fail. The number after the word RAID is the level.
- **NVMe namespace.** A range of blocks inside an NVMe drive that the drive presents as its own disk. Most drives have one namespace, which appears as `/dev/nvme0n1`.

A tiny example:

```bash
cat /proc/mdstat
```

A healthy RAID 1 pair shows `[UU]`, which means both members are up. A degraded pair shows `[U_]`, which means one member is missing.

A RAID 1 pair with one dead disk keeps running, so the failure can go unnoticed for weeks. A volume can look large in the LVM listing and still be full inside its filesystem. A fast NVMe drive can wear out like any other flash. This part shows how to see each of these before it becomes an outage.

### 1. Logical Volume Manager (LVM)

![LVM](/img/tr/linux-03/12-lvm.jpg)

*Figure 1.13.1. PV, VG and LV, the creation flow, growing a volume, snapshots and thin pools.*

#### Looking at an LVM system

```bash
sudo pvs; sudo vgs; sudo lvs            # concise listings
sudo pvdisplay; sudo vgdisplay; sudo lvdisplay    # detailed
sudo lvs -o +devices,segtype,lv_size    # show which PVs back each LV and the segment type
sudo lsblk -f                           # tree: disk > partition > LVM > filesystem and mountpoint
sudo vgs -o +pv_count,lv_count,vg_free_count
```

In `vgs`, `#PV`, `#LV` and `#SN` count physical volumes, logical volumes and snapshots, and `VSize` and `VFree` give size and free space. In `lvs`, the `Attr` string such as `-wi-ao----` means writable, inherited allocation, active and open. Its first character is the type (`V` thin volume, `t` thin pool, `s` snapshot, `r` RAID), and `Data%` shows how full a thin pool or snapshot is. In `pvdisplay`, a PV has no name of its own, only its block device and a UUID, which is how a volume group is assembled from PVs. `Free PE` shows how many extents are still unallocated, which is the space given to logical volumes, not how full a filesystem is.

Logical volumes appear as `/dev/dm-0`, `/dev/dm-1` and so on, and the kernel can assign these in any order from one boot to the next. So LVM creates two stable sets of symbolic links: `/dev/VG/LV` (for example `/dev/myvg/mylv1`) and `/dev/mapper/VG-LV`. Any hyphen inside a VG or LV name is **doubled** in the second form, so `ubuntu-vg` and `root` become `/dev/mapper/ubuntu--vg-root`. Always use the stable names in `/etc/fstab`, systemd units and bootloader configurations.

#### Building: the standard sequence

```bash
# 1. Prepare partitions (optional; a whole disk can be a PV). Use type "Linux LVM" (8e on MBR, 31 on fdisk's GPT list).
sudo parted -s /dev/sdb mklabel gpt mkpart lvm 1MiB 100% set 1 lvm on
# 2. Create the VG (creates the PV if needed)
sudo vgcreate myvg /dev/sdb1
# 3. Add another device later
sudo vgextend myvg /dev/sdc1
# 4. Create logical volumes (size by bytes with -L or extents with -l; percentages with -l 50%VG or +100%FREE)
sudo lvcreate -L 10G -n mylv1 myvg
sudo lvcreate -l 100%FREE -n mylv2 myvg
# 5. Filesystem and mount like any block device
sudo mkfs.xfs /dev/myvg/mylv1
sudo mkdir -p /data && sudo mount /dev/myvg/mylv1 /data
echo '/dev/mapper/myvg-mylv1 /data xfs defaults,nofail 0 2' | sudo tee -a /etc/fstab
```

You do not need `pvcreate`, because `vgcreate` initialises a PV when none exists. If a new VG does not appear, run `pvscan` or `vgscan`.

#### Resizing: the two-step operation and its order

The logical volume and the filesystem inside it have separate sizes. If you grow only the LV, the filesystem still reports its old size. Add `-r` (`--resizefs`) to do both in one command. It calls `fsadm`, which calls `resize2fs` for ext or `xfs_growfs` for XFS.

```bash
sudo lvextend -r -L +20G /dev/myvg/mylv1      # grow by 20 GiB, online, filesystem included
sudo lvextend -r -l +100%FREE /dev/myvg/mylv1 # use all remaining space
sudo lvresize -r -L 50G /dev/myvg/mylv1       # set an absolute size
```

Growing is safe online for ext4 and XFS. Shrinking is different. ext4 must be unmounted, checked and shrunk *before* the LV is reduced (`umount; e2fsck -f; resize2fs fs 40G; lvreduce -L 40G`, or `lvreduce -r`, which does the steps in order). XFS cannot be shrunk at all, so you back up, recreate and restore. If you reduce the LV first, you destroy the tail of the filesystem. Always back up before you shrink.

### 2. Software RAID with `md`

![Software RAID with md](/img/tr/linux-03/13-raid.jpg)

*Figure 1.13.2. RAID levels, mdadm commands, a degraded array and replacing a failed disk.*

RAID (redundant array of independent disks) combines drives into one virtual device for capacity, speed or fault tolerance. **Hardware RAID** runs on a controller card, often with its own battery- or capacitor-backed cache, and hides the physical disks (you need the controller tools to see them, section 5). **Software RAID** runs in the operating system through Linux `md`, LVM RAID, ZFS or btrfs. Modern CPUs make the parity calculation cheap, the OS sees each drive, and it survives a dead controller. Most GPU servers use **software RAID (`md`)**.

#### RAID levels

Ask of each level: how does the array survive a dead drive, and what does that cost?

| Level | Layout | Capacity | Fault tolerance | Performance character |
|---|---|---|---|---|
| **linear / concat** | Drives filled one after another | Sum | None | No striping; mostly for capacity |
| **RAID 0** | Data **striped** across all drives | Sum | **None**: one drive lost = all data lost | Best sequential and random throughput; scales with drive count |
| **RAID 1** | **Mirror** (usually two copies) | One drive | Survives all but one drive | Reads from any copy (good read scaling); writes at the speed of the slowest copy |
| **RAID 10** | Stripe across mirrored pairs | Half | One drive per pair | Good reads and writes; the usual choice for databases and mixed loads |
| **RAID 5** | Stripe with **one** parity block rotating across drives | N-1 | One drive | Good reads; **small writes are expensive** (read-modify-write) |
| **RAID 6** | Stripe with **two** parity blocks | N-2 | Two drives | Like RAID 5 but slower writes; preferred for large HDD arrays because rebuilds are long |

A **stripe** is data written across drives in **chunks** (stripe unit), often 64 to 512 KiB (`--chunk` in `md`). A **full-stripe write** writes every chunk plus parity at once, which is efficient. A **partial write** to a parity RAID needs **read-modify-write**: read the old data and parity, compute the new parity by XOR, then write both, turning one small write into several I/Os. Match the stripe size to your workload's I/O size and align the filesystem to it (`mkfs.xfs -d su=...,sw=...`; tools usually detect the geometry from `md`).

A battery-backed write-back cache hides the read-modify-write cost on hardware RAID, but if the battery fails the controller falls back to write-through and write performance drops suddenly. The **write hole** is a crash between the data write and the parity write, which leaves the stripe inconsistent. Mitigate it with a write-intent bitmap, a journal device (`--write-journal`), or a copy-on-write RAID such as ZFS or btrfs.

Rebuilds. When you replace a drive, the array reads all the surviving drives and writes the new one. This can take hours or days, and it uses I/O your workload also needs. Drives are growing larger faster than they are getting quicker, so the chance of a second failure or an unrecoverable read error during a rebuild keeps rising. That is why big spinning-disk arrays use RAID 6 or RAID 10 instead of RAID 5, and why rebuild speed limits exist (`dev.raid.speed_limit_min/max`). **RAID is not a backup**: it does not protect against deletion, corruption, ransomware, fire or an application that writes garbage.

#### `mdadm`

```bash
# Create
sudo mdadm --create /dev/md0 --level=0 --raid-devices=4 --chunk=256K /dev/nvme[1-4]n1     # RAID 0 scratch of four NVMe
sudo mdadm --create /dev/md1 --level=1 --raid-devices=2 --metadata=1.2 /dev/sda2 /dev/sdb2 # mirror
sudo mdadm --create /dev/md2 --level=6 --raid-devices=8 --bitmap=internal /dev/sd[b-i]1     # RAID 6 with a write-intent bitmap
# Inspect
cat /proc/mdstat                         # live state; [UU] all up, [U_] degraded; recovery progress
sudo mdadm --detail /dev/md0             # level, state, devices, UUID, chunk size
sudo mdadm --examine /dev/nvme1n1        # the md superblock on a member
# Persist
sudo mdadm --detail --scan | sudo tee -a /etc/mdadm/mdadm.conf     # (RHEL: /etc/mdadm.conf)
sudo update-initramfs -u                  # (Debian/Ubuntu)   |   sudo dracut -f   (RHEL)
# Use
sudo mkfs.xfs /dev/md0 && sudo mkdir -p /scratch && sudo mount -o noatime /dev/md0 /scratch   # fstab by UUID
# Fail/replace
sudo mdadm /dev/md1 --fail /dev/sdb2 --remove /dev/sdb2
sudo mdadm /dev/md1 --add /dev/sdc2       # rebuild starts automatically
# Stop/assemble
sudo mdadm --stop /dev/md0; sudo mdadm --assemble --scan
# Monitoring
sudo mdadm --monitor --scan --mail=root --daemonise    # or the distribution's mdmonitor service
echo check | sudo tee /sys/block/md1/md/sync_action     # scrub: read all, verify mirrors/parity (monthly via cron/timer)
cat /sys/block/md1/md/mismatch_cnt
sudo sysctl dev.raid.speed_limit_min dev.raid.speed_limit_max
```

Habits that make an `md` array easier to live with:

- Refer to the array by its UUID (`--detail`), not by member names, which change.
- Set up email or metrics alerts for degraded arrays. A degraded RAID 1 keeps running perfectly, then loses its last copy unnoticed.
- Scrub periodically, and test the rebuild procedure before you need it.
- Store `/etc/mdadm/mdadm.conf` and rebuild the initramfs after every change, otherwise the array may appear as `md127`.
- Metadata `1.2` is the default (superblock 4 KiB from the start). `1.0` sits at the end, so a mirror member still looks like a plain filesystem to a bootloader, which is why it is used for `/boot/efi` mirrors. `0.90` is legacy.

#### Reading a degraded array

A degraded array still serves data, which is why nobody notices it. It has lost one member, so it has no safety margin until the rebuild ends. Start with the live state:

```text
$ cat /proc/mdstat
md1 : active raid1 nvme1n1p1[1](F) nvme0n1p1[0]
      1046528 blocks super 1.2 [2/1] [U_]
$ sudo mdadm --detail /dev/md1
           State : clean, degraded
  Active Devices : 1
 Failed Devices : 1
...
    Number   Major   Minor   RaidDevice State
       0     259        1        0      active sync   /dev/nvme0n1p1
       -       0        0        1      removed
       1     259        3        -      faulty        /dev/nvme1n1p1
```

`(F)` marks the failed member, and `[U_]` shows that only slot 0 is up. The kernel log says why. `sudo dmesg -T | grep -i nvme1` shows the I/O errors, and `sudo nvme smart-log /dev/nvme1` shows the `media_errors` count.

Before you remove anything, confirm which physical drive has failed. Compare the serial number from `sudo nvme id-ctrl /dev/nvme1` with the label on the drive in the chassis. In a RAID 1 pair that already has one failed member, removing the healthy member is the mistake that loses the data.

Then replace the failed member. Check every device name twice, because the commands below write a partition table:

```bash
sudo mdadm /dev/md1 --remove /dev/nvme1n1p1              # the failed member is already out of service
sudo sgdisk -R /dev/nvme2n1 /dev/nvme0n1                  # copy the partition table from the healthy drive to the new one
sudo sgdisk -G /dev/nvme2n1                               # give the new drive its own GUIDs
sudo mdadm /dev/md1 --add /dev/nvme2n1p1
cat /proc/mdstat
```

```text
md1 : active raid1 nvme2n1p1[2] nvme0n1p1[0]
      1046528 blocks super 1.2 [2/1] [U_]
      [=====>...............]  recovery = 27.4% (287232/1046528) finish=1.8min speed=190112K/sec
```

The rebuild ends when the status shows `[UU]`. It reads the surviving member and writes the new one, so it uses I/O that the workload also needs. The kernel limits are `sysctl dev.raid.speed_limit_min dev.raid.speed_limit_max`. Raising the minimum speeds the rebuild and takes I/O away from the workload at the same time. Keep the rebuild at its default, and watch for the `mdadm --monitor` alerts until the array is `[UU]` again.

### 3. NVMe in depth

![NVMe in depth](/img/tr/linux-03/14-nvme.jpg)

*Figure 1.13.3. NVMe queues, controller and namespace, and the health fields to read.*

NVMe (Non-Volatile Memory Express) is a host-controller interface built for flash. A drive connects straight to **PCIe** (as a U.2 drive, M.2 stick, E1.S or E3.S module, or add-in card) and speaks the NVMe command set directly, instead of going through the SCSI and SATA layers.

#### `nvme-cli`

```bash
sudo apt install nvme-cli           # RHEL: sudo dnf install nvme-cli
sudo nvme list                       # all NVMe namespaces: node, model, serial, firmware, usage, size
sudo nvme list-subsys                # subsystems and paths (multipath view)
sudo nvme id-ctrl /dev/nvme0 | head -40    # controller: model, serial, firmware, max queues, namespace count, features
sudo nvme id-ns /dev/nvme0n1         # namespace: size, LBA formats (lbaf), current format, nuse
sudo nvme smart-log /dev/nvme0       # health (see below)
sudo nvme error-log /dev/nvme0       # recent errors
sudo nvme format /dev/nvme0n1 --lbaf=1    # LOW-LEVEL FORMAT: DESTROYS ALL DATA; changes block size (e.g. to 4 KiB)
sudo nvme sanitize ...               # crypto-erase / block-erase (destructive)
sudo nvme create-ns / attach-ns / delete-ns   # namespace management (destructive)
```

The first group (`list`, `id-ctrl`, `smart-log`) only reads and is safe on a live node. The second group (`format`, `sanitize`, namespace commands) destroys data or alters the drive, so keep it away from production nodes.

Reading `smart-log`.

- `critical_warning`: any value other than 0 needs action (low spare capacity, too hot, reduced reliability, read-only, or volatile memory backup failed).
- `temperature`, plus the warning and critical temperature times, tell you how long the drive spent hot.
- `available_spare` against `available_spare_threshold`.
- **`percentage_used`** estimates life used against the endurance rating. Plan replacement before it reaches 100.
- `data_units_read/written` count units of 512,000 bytes. Compare writes with the drive's endurance (**TBW/DWPD**).
- `media_errors` that keep rising, or a non-zero `num_err_log_entries`, mean the media is failing.
- `unsafe_shutdowns` counts power losses without a clean shutdown, and `power_on_hours` counts hours run.

Collect these on every node through `nvme-cli`, `smartctl -a /dev/nvme0` or Prometheus `node_exporter`'s textfile collector, and alert on `critical_warning`, `media_errors`, `percentage_used`, rising temperature and unsafe shutdowns.

Thermal throttling. NVMe drives slow themselves down when hot. If one drive is 30% slower than identical neighbours, suspect heat, airflow or firmware, and compare `smart-log` temperatures across nodes. **Firmware:** two drives of the same model can run different firmware and behave differently. Inventory it with `nvme list` and `id-ctrl`, and update through the vendor tools during a maintenance window (`nvme fw-download` and `fw-commit`, or `fwupd`).

#### Health checks with smartctl and nvme-cli

Both tools read the same drive health page. `nvme-cli` uses NVMe commands. `smartctl`, from the smartmontools package, reads NVMe drives and also SATA and SAS drives, so it is handy across a mixed fleet.

```bash
sudo smartctl -H /dev/nvme0              # one verdict: PASSED or FAILED
sudo smartctl -a /dev/nvme0              # the full NVMe health page
sudo nvme smart-log /dev/nvme0 -o json   # the same counters as JSON, for a script or an exporter
```

```text
SMART overall-health self-assessment test result: PASSED
Critical Warning:                   0x00
Temperature:                        61 Celsius
Available Spare:                    100%
Available Spare Threshold:          10%
Percentage Used:                    14%
Unsafe Shutdowns:                   3
Media and Data Integrity Errors:    0
Error Information Log Entries:      0
```

PASSED does not mean healthy, so read the counters. A non-zero `Critical Warning` needs action now. `Percentage Used` shows wear against the rated endurance, and a value that climbs faster than the schedule means the drive is written harder than planned. `Media and Data Integrity Errors` that rise from one check to the next mean the flash is failing, so schedule the drive for replacement. `Unsafe Shutdowns` counts power losses, so a rising value points to the power path, not the drive.

### How it fails

1. **The LV was extended, but the filesystem was not grown.** `df` shows the old size. Use `lvextend -r`, or run `xfs_growfs` or `resize2fs`.
2. **Shrinking in the wrong order corrupts the filesystem.** Shrink the filesystem first, then the LV. XFS cannot shrink at all.
3. **`lvremove vg lv` with a space removes more than you intended.** Type `VG/LV` with a slash, and read each prompt.
4. **A thin pool filled to 100%, in data or metadata.** Volumes go read-only or become corrupt. Monitor `Data%` and `Meta%`, enable autoextend, and do not over-provision beyond what you can add.
5. **A snapshot filled up and became invalid.** Size snapshots carefully, monitor them, and remove them promptly.
6. **A cloned VM or disk copy has duplicate PV and VG UUIDs and names.** LVM refuses to activate it, or activates the wrong one. Fix with `vgimportclone`, rename the VG, or filter the devices.
7. **The boot fails because the root VG was not activated.** The initramfs may lack the LVM modules or `rd.lvm.vg`, a filter may exclude the PV, or a disk may be missing. From the emergency shell run `lvm vgchange -ay`, then rebuild the initramfs.
8. **An `md` array assembles as `/dev/md127`, or not at all, after a reboot.** The `mdadm.conf` entry is missing or the initramfs is stale. Run `mdadm --detail --scan` and update the initramfs.
9. **A RAID array stays degraded without anyone noticing.** Alert on `[U_]`, set up `mdadm --monitor`, and run scrubs.
10. **A RAID 0 volume is lost when one NVMe fails.** By design. Keep the source data elsewhere and automate the rebuild.
11. **A RAID 5 or 6 rebuild takes days and fails on a second error.** Prefer RAID 6 or 10 for large spinning disks, replace disks early when SMART warns, and test your restores.
12. **An NVMe drive runs at reduced PCIe width or speed.** Reseat it, check the BIOS lanes and cabling, and compare `LnkSta` to `LnkCap`.
13. **An NVMe drive throttles or errors silently.** Check `nvme smart-log` for `critical_warning`, temperature and `media_errors`, then airflow and firmware.
14. **Multipath shows duplicate devices, or LVM or the filesystem sits on a single path.** Fix the blacklist and the filter, and build on `/dev/mapper/mpathX`.
15. **dm-crypt limits NVMe throughput.** The crypto work queue is CPU-bound. Use hardware features, adjust the queue flags, or encrypt in the application or hardware.
16. **An NVMe-oF connection loss leaves hung processes.** Tune `ctrl_loss_tmo`, monitor the paths, and expect processes in `D` state.
17. **`%util` reads 100% on NVMe, so you conclude the disk is saturated.** Check queue depth and bandwidth first (chapter 1.12).
18. **A benchmark destroys data.** A write test pointed at a raw device that holds data. Use files on a fresh filesystem, or `--readonly`.
19. **The cache hit rate is 0% in every epoch.** File names do not match, the cache directory does not persist across restarts, or evictions outpace insertions.
20. **A checkpoint copy failed silently after the local copy was deleted.** Verify checksums before deleting anything, and keep an older durable checkpoint.
21. **A degraded array runs for weeks unnoticed.** Check `cat /proc/mdstat` for `[U_]`, and `mdadm --detail` for `State : clean, degraded`. Fix: follow the steps in "Reading a degraded array" above. Prevention: run `mdadm --monitor` with mail or metrics, and alert on any `_` in the status string.
22. **NVMe wear or media errors grow.** Check `percentage_used`, `media_errors` and `num_err_log_entries` in `nvme smart-log`, and compare them with the last check. Fix: drain the node, move the workload, and replace the drive in a maintenance window. Prevention: collect the counters every hour and alert on any increase in media errors.
23. **I/O saturation slows training or a database.** The job waits on disk while the CPUs and GPUs look idle. Check `iostat -xz 1`, where `%util` near 100, `aqu-sz` above about 4 and a rising `await` mean the device is saturated. Then find the writer with `iotop -oPa` or `pidstat -d 1`, and read `cat /proc/pressure/io`. Fix: move the heavy writer to its own device, cap it with `io.max` or `IOWriteBandwidthMax=`, stagger the checkpoints, or add parallel I/O if the NVMe drive is underused.
24. **An LV extend fails with "Insufficient free space".** The volume group has no unallocated extents left. Check `sudo vgs -o vg_name,vg_size,vg_free`. Fix: add a physical volume with `vgextend`, or grow the cloud disk and follow the cloud pattern earlier in this part.

### Checkpoint questions

<details>
<summary>3. What is the difference between `lvextend -L +20G` and `lvextend -r -L +20G`, and why is shrinking an LV dangerous?</summary>

`lvextend -L +20G` grows only the block device, so the filesystem keeps its old size and `df` does not change. `-r` (`--resizefs`) also calls `fsadm`, which runs `resize2fs` or `xfs_growfs` to grow the filesystem online. Shrinking is dangerous because reducing the LV before the filesystem slices off live filesystem blocks. XFS cannot be shrunk at all.
</details>

<details>
<summary>4. How do you replace a failing disk in a Volume Group online without downtime, and why must `lvremove` use `VG/LV` with a slash?</summary>

Add the new disk with `sudo vgextend myvg /dev/sdc1`, move every allocated extent off the old disk online with `sudo pvmove /dev/sdb1`, take the old PV out with `sudo vgreduce myvg /dev/sdb1`, then wipe its label with `sudo pvremove /dev/sdb1`. In `lvremove myvg/mylv2` the slash marks the LV. With a space (`lvremove myvg mylv2`), LVM deletes *every* LV in `myvg`.
</details>

<details>
<summary>8. Compare RAID 0, RAID 1, RAID 5, RAID 6, and RAID 10 across capacity, fault tolerance, and small-write I/O penalty.</summary>

RAID 0: `N` drives of capacity, no fault tolerance, `1` I/O per write. RAID 1: one drive of capacity, tolerates `N-1`, `2` I/Os per write (two-way mirror). RAID 5: `N-1` capacity, tolerates `1`, `4` I/Os per small write (read old data, read old parity, write new data, write new parity). RAID 6: `N-2` capacity, tolerates `2`, `6` I/Os per small write. RAID 10: `N/2` capacity, tolerates one drive per mirror pair, `2` I/Os per write.
</details>

<details>
<summary>14. What is the difference between utilization and saturation, and why is `wa` (I/O wait) misleading?</summary>

Utilization (`%util`) is the fraction of time at least one request was on the device. Saturation (`aqu-sz`) is the work queued beyond what the device can service right away. `wa` measures idle CPU time while at least one thread is blocked on disk I/O, and it is misleading because starting an unrelated CPU-bound process makes `wa` drop even though the disk bottleneck has not changed.
</details>

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Use the method from this chapter: state the symptom, look wide, find the resource that is short, get evidence, fix the smallest thing, then check that the symptom is gone.

These four cases cover storage on a GPU or inference node. Read each output, and decide what the next command should be.

#### Case 1: disk shows full but du finds nothing

Situation: the `/var` filesystem on a GPU node is at 97 percent. A training job has been running for three days. `du` reports about 8 GB of files under `/var`, but the filesystem shows 39 GB used of 40 GB.

What you check first:

1. `df -h /var`, to confirm the filesystem and how full it is.
2. `sudo du -xh --max-depth=1 /var | sort -h | tail -5`, to find the largest directories on this filesystem.
3. `sudo lsof +L1`, to list open files that have no name left in the directory tree.
4. `ls -l /proc/20877/fd | grep deleted`, for the PID that `lsof` reports, to see which descriptor holds the file.

What the output tells you:

```text
$ df -h /var
Filesystem      Size  Used Avail Use% Mounted on
/dev/sda3        40G   39G  1.0G  97% /var
$ sudo lsof +L1
COMMAND   PID  USER  FD   TYPE DEVICE     SIZE/OFF NLINK    NODE NAME
python  20877 train   4w   REG    8,3 31204315136     0 1048891 /var/log/train/train.log (deleted)
```

`df` counts 39 GB used, and `du` counts only 8 GB, so about 31 GB belongs to a file that `du` cannot see. The `(deleted)` marker and `NLINK 0` mean the log was removed from its directory, but the training process still holds it open and keeps writing to it. The blocks come back only when the process closes the file.

The fix: the log is the job's own output, so you can empty it through the open descriptor without restarting the job. Run `sudo sh -c ': > /proc/20877/fd/4'`, then check that `df -h /var` falls back to about 9 GB used. If the job can restart safely, restart it instead. Then fix the cause. Add a logrotate rule with `copytruncate` for the training log, or set a size limit in the job's logger, and alert at 85 percent.

#### Case 2: inodes exhausted by millions of small files

Situation: a data preparation job writes one tokenized text file per document into `/data`. It fails with `No space left on device`. The `/data` filesystem is 1.8 TB and only half full.

What you check first:

1. `df -h /data`, for the bytes.
2. `df -ih /data`, for the inodes.
3. `sudo tune2fs -l /dev/nvme1n1p1 | grep -iE 'inode count|free inodes'`, for the fixed inode total on this ext4 filesystem.
4. `find /data/raw/tokens -xdev -type f | wc -l`, for the number of files. On a tree this large it takes a few minutes.

What the output tells you:

```text
$ df -h /data
Filesystem      Size  Used Avail Use% Mounted on
/dev/nvme1n1p1  1.8T  0.9T  0.9T  50% /data
$ df -ih /data
Filesystem        Inodes  IUsed IFree IUse% Mounted on
/dev/nvme1n1p1      115M   115M     0  100% /data
$ sudo tune2fs -l /dev/nvme1n1p1 | grep -iE 'inode count|free inodes'
Inode count:              115343360
Free inodes:              0
$ find /data/raw/tokens -xdev -type f | wc -l
114870213
```

Bytes are half used, but the inode table is full. The directory holds about 115 million files, and each file takes one inode even when it is only a few kilobytes. Deleting bytes does not help. Only fewer files, or a filesystem with more inodes, lets the writer continue.

The fix: stop the writer first, so the count stops rising. Pack the small files into shards, for example one tar or WebDataset file for every 10,000 documents. Verify each shard and its checksum, then delete the originals in batches, for example `find ... -print0 | xargs -0 rm` on one batch at a time, instead of one `rm -rf` on a huge directory. For new jobs, write shards from the start. If the data must stay as many small files, copy it somewhere safe, then recreate the filesystem with more inodes (`mkfs.ext4 -i` with a smaller bytes-per-inode value), or use XFS, which allocates inodes on demand.

#### Case 3: filesystem went read-only, and the node must be recovered

Situation: a checkpoint write fails with `OSError: [Errno 30] Read-only file system` on `/scratch`. The node still answers over SSH, and its GPU pods are still scheduled on it, but the training job cannot save progress.

What you check first:

1. `findmnt -no TARGET,SOURCE,FSTYPE,OPTIONS /scratch`, for the mount state.
2. `sudo dmesg -T | grep -iE 'ext4|nvme|i/o error' | tail -6`, for the kernel's reason.
3. `sudo nvme smart-log /dev/nvme1 | grep -E 'critical_warning|media_errors'`, for the drive's own counters.
4. `kubectl cordon gpu-node-07` and then `kubectl drain gpu-node-07 --ignore-daemonsets --delete-emptydir-data`, to move the pods before you unmount anything.
5. `sudo lsof +f -- /scratch`, after the drain, to confirm that nothing still uses the mount.

What the output tells you:

```text
$ findmnt -no TARGET,SOURCE,FSTYPE,OPTIONS /scratch
/scratch /dev/nvme1n1p1 ext4 ro,relatime,errors=remount-ro
$ sudo dmesg -T | grep -iE 'ext4|nvme|i/o error' | tail -4
[Wed Dec  9 02:17:40 2026] nvme nvme1: I/O 412 QID 3 timeout, aborting
[Wed Dec  9 02:17:41 2026] blk_update_request: I/O error, dev nvme1n1, sector 55203840 op 0x0:(READ)
[Wed Dec  9 02:17:41 2026] EXT4-fs error (device nvme1n1p1): ext4_journal_check_start:83: Detected aborted journal
[Wed Dec  9 02:17:41 2026] EXT4-fs (nvme1n1p1): Remounting filesystem read-only
$ sudo nvme smart-log /dev/nvme1 | grep -E 'critical_warning|media_errors'
critical_warning        : 0x4
media_errors            : 47
```

The drive timed out and returned a read error. The journal aborted, and ext4 remounted the filesystem read-only, which is the `errors=remount-ro` option doing its job. It protects the data from more writes. The drive reports 47 media errors and a set `critical_warning` bit, so this is failing hardware, not a software glitch. A read-write remount would send the next write to the same bad media.

The fix: keep the node out of rotation and recover the data before you touch the disk. Confirm that the drain finished, then `sudo umount /scratch`. If the unmount says the target is busy, find the holder with `lsof` and stop it. Run `sudo e2fsck -fn /dev/nvme1n1p1` to see the damage without changing anything. Copy any data you need onto a healthy disk with `ddrescue`, because checkpoints on this scratch disk are not replicated. Before you resume the job, confirm the newest checkpoint on shared storage. Replace the drive, create a new filesystem, and mount it by UUID with `nofail` in `/etc/fstab`. Run `kubectl uncordon gpu-node-07` only after the SMART counters are clean and a test write passes.

#### Case 4: a bad fstab line sends the node to emergency mode

Situation: a GPU node was rebooted after a kernel update. The console shows `You are in emergency mode`, and SSH does not answer. The day before, someone had added a line for a new scratch disk to `/etc/fstab`, and one character of its UUID was mistyped.

What you check first, from the console's emergency shell:

1. `systemctl --failed`, to see which units failed.
2. `journalctl -b -p err --no-pager | tail -4`, for the reason.
3. `cat /etc/fstab`, to read the new line.
4. `blkid`, to compare the real UUID with the one in fstab.
5. `findmnt --verify --verbose`, to catch syntax and source errors.

What the output tells you:

```text
# systemctl --failed
  UNIT             LOAD   ACTIVE SUB    DESCRIPTION
● scratch.mount    loaded failed failed /scratch
● local-fs.target  loaded failed failed Local File Systems
# journalctl -b -p err --no-pager | tail -4
systemd[1]: Timed out waiting for device /dev/disk/by-uuid/8c1e6f20-3a7b-4d91-b0c2-5f7e9a1d2b74.
systemd[1]: Dependency failed for /scratch.
systemd[1]: Dependency failed for Local File Systems.
# grep scratch /etc/fstab
UUID=8c1e6f20-3a7b-4d91-b0c2-5f7e9a1d2b74 /scratch xfs defaults,noatime 0 2
# blkid /dev/nvme1n1p1
/dev/nvme1n1p1: UUID="8c1e6f20-3a7b-4d91-b0c2-5f7e9a1d2b44" TYPE="xfs"
# findmnt -no OPTIONS /
ro,relatime
```

The mount unit timed out because the UUID in fstab ends in `2b74`, while the disk has `2b44`. The line has no `nofail`, so systemd treats the scratch mount as required. The failed mount drags down `local-fs.target`, and that drops the boot into emergency mode. The root filesystem is read-only in this shell, which is why you must remount it before you edit anything.

The fix: first remount the root filesystem read-write with `mount -o remount,rw /`. Edit `/etc/fstab` so that the line reads `UUID=8c1e6f20-3a7b-4d91-b0c2-5f7e9a1d2b44 /scratch xfs defaults,noatime,nofail,x-systemd.device-timeout=10s 0 0`. XFS uses `0` in the fsck field, because XFS does its own recovery. Then run `findmnt --verify --verbose`, `mount -a`, `systemctl daemon-reload` and `systemctl reset-failed`. Exit the shell, or reboot. Prevention: copy the UUID from `blkid` instead of typing it, run `findmnt --verify` and `mount -a` before every reboot, keep a copy of the old fstab, and make sure you have a remote console to the node before you reboot it.

