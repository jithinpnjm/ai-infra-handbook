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
- The size and the timestamps (section 6).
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

### 6. Timestamps

Every inode records three times, and `stat` shows all of them.

| Name | Abbrev. | Changes when | Shown by |
|---|---|---|---|
| Modification time | mtime | the **contents** are written | `ls -l`, `ls -lt` |
| Change time | ctime | the **inode** changes: permissions, owner, link count, or content | `ls -lc`, `stat` |
| Access time | atime | the file is **read** (subject to a mount option) | `ls -lu`, `stat` |

Two details trip people up. ctime is not the creation time. Modern filesystems may record a creation (birth) time, which `stat` shows when available. And Linux mounts filesystems with `relatime` by default to limit write overhead, so atime updates only occasionally. Do not rely on it to find unread data.

`touch -d "2026-01-01 12:00" file` sets the mtime and atime, but you cannot set the ctime that way. These times drive `find -mtime`, the rebuild decisions of `make`, the change detection of `rsync`, and backup tools, so a wrong idea of `mtime` produces a wrong rebuild.

### 7. Names, extensions and finding things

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

#### `locate`: search by name in an index

`locate name` searches a prebuilt database of all file names, which `updatedb` rebuilds, usually nightly. It is instant, but the index may be **stale**: new files are missing and deleted files still appear. Use `locate` for "where is that config file?", and `find` when you need the current truth or property tests. Some systems install `plocate` or `mlocate`.

#### Where is that command?

`type -a cmd`, `command -v cmd`, `which cmd` and `whereis cmd` answer "which file runs when I type this?" (chapter 1.2).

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

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between an absolute path and a relative path, and why do automation scripts prefer absolute paths?</summary>

An absolute path starts at `/` and reaches the same file wherever the caller is. A relative path starts from the process's current working directory (`pwd`). Cron, systemd, Slurm and containers start in different directories, so scripts use absolute paths or an explicit `cd`.
</details>

<details>
<summary>2. Where in the Filesystem Hierarchy Standard (FHS) do you look for service configs, logs, runtime sockets, device nodes, the kernel image, and loadable kernel modules?</summary>

Configuration in `/etc`, logs in `/var/log`, runtime sockets and PID files in `/run`, device nodes in `/dev`, the kernel image (`/boot/vmlinuz-*`) in `/boot`, and loadable kernel modules (`.ko`) in `/lib/modules/<kernel-version>/`.
</details>

<details>
<summary>3. What is the difference between `/usr/include`, `/usr/local`, and `/usr/share`?</summary>

`/usr/include` holds the C compiler's header files. `/usr/local` holds software the administrator installs locally, mirroring `/` and `/usr` (`/usr/local/bin`, `/usr/local/lib`), plus versioned toolkits such as `/usr/local/cuda`. `/usr/share` holds architecture-independent shared files such as `man`, `info` and `doc`.
</details>

<details>
<summary>4. What does "merged usr" mean on modern Debian, Ubuntu, Rocky, and RHEL systems?</summary>

`/bin`, `/sbin`, `/lib` and `/lib64` are symbolic links to `/usr/bin`, `/usr/sbin`, `/usr/lib` and `/usr/lib64`, so `/bin/ls` and `/usr/bin/ls` resolve to the same binary.
</details>

<details>
<summary>5. What are `/proc` and `/sys`, do they consume disk space, and why does `/proc/cpuinfo` show size 0 in `ls -l`?</summary>

They are virtual filesystems that the kernel generates in RAM on demand. `/proc` exposes processes and kernel state, and `/sys` exposes devices, drivers and kernel objects. They use no disk blocks. `/proc/cpuinfo` shows size 0 because the kernel generates its text only when you read it.
</details>

<details>
<summary>6. What do the seven file-type characters (`-`, `d`, `l`, `c`, `b`, `s`, `p`) at the start of an `ls -l` line mean?</summary>

`-` regular file, `d` directory, `l` symbolic link, `c` character device (`/dev/null`, `/dev/nvidia0`), `b` block device (`/dev/nvme0n1`), `s` local domain socket, `p` named pipe (FIFO).
</details>

<details>
<summary>7. How does the `file` command identify a file's type if Linux ignores file extensions?</summary>

It reads the file's content and checks magic numbers, which are characteristic starting bytes such as ELF headers or `#!` shebangs. It also checks the text encoding and line endings, and does not trust the filename suffix.
</details>

<details>
<summary>8. What is an inode, and what two crucial pieces of information are NOT stored inside the inode itself?</summary>

An inode is the metadata record for a file: type, permissions, owner UID, group GID, size, timestamps (`atime`, `mtime`, `ctime`), link count, and pointers to data blocks. It does not store the file's **name**, which lives in a directory table, or the file's **payload bytes**, which live in data blocks.
</details>

<details>
<summary>9. What does a directory actually contain on disk, and how does the kernel resolve `/home/alice/train.py`?</summary>

A directory is a special file containing a table of `(filename -> inode_number)` mappings. The kernel reads the root directory's inode and looks up `home`, reads the table in `/home` to look up `alice`, then reads the table in `/home/alice` to find the inode number of `train.py`.
</details>

<details>
<summary>10. Why does an empty directory have a link count of `2`, and why does adding 5 subdirectories raise its link count to `7`?</summary>

An empty directory has two hard links to its inode: its entry in the parent, and its own `.` entry. Each subdirectory contains a `..` entry pointing back to the parent's inode, which adds `1` each, so `2 + 5 = 7`.
</details>

<details>
<summary>11. Why is renaming a 100 GB checkpoint file within the same filesystem instant, whereas moving it across mount points takes minutes?</summary>

Within one filesystem, `mv` only updates the directory entry, so the new name points at the same inode and the data blocks never move. Across filesystems, inode numbers cannot be shared, so `mv` must copy all the data to the destination device and then unlink the source.
</details>

<details>
<summary>12. What happens when you `rm` a file that a running process still has open, and how do you find and reclaim that space?</summary>

`rm` calls `unlink()`, which removes the directory entry and drops the link count to `0`. The kernel does not free the data blocks until the open file descriptor count also reaches `0`. Find these files with `sudo lsof +L1` or `ls -l /proc/<pid>/fd | grep deleted`. Free the space by restarting or signalling the process, or truncating `/proc/<pid>/fd/<n>`.
</details>

<details>
<summary>13. Compare hard links and symbolic links across four operational properties.</summary>

A hard link is a second directory entry for the same inode. It cannot cross filesystems (`EXDEV`), cannot point to directories, and keeps the data alive if the original name is deleted. A symbolic link is a separate small file of type `l` that stores a path. It can cross filesystems and point to directories, and it becomes dangling if its target is deleted.
</details>

<details>
<summary>14. Why can't you create a hard link (`ln`) on a mounted VFAT (vfat / msdos) USB drive?</summary>

ext4 and XFS keep directory entries separate from an inode table, so several entries can refer to one inode. VFAT stores the file's metadata inside the directory entry, with no separate inode table, so `ln` cannot make a hard link.
</details>

<details>
<summary>15. How do you update a `latest` checkpoint symlink atomically so reader processes never see a missing or half-updated link?</summary>

Create a temporary symlink to the new target, then rename it over the existing symlink on the same filesystem. Rename is atomic: `ln -sfn checkpoints/step_001000 latest.tmp && mv -T latest.tmp latest`.
</details>

<details>
<summary>16. What do `mtime`, `ctime`, and `atime` record, and which one changes when you run `chmod 600 f1`?</summary>

`mtime` is when the content was last written. `ctime` is when the inode metadata last changed (permissions, ownership, link count, content size). `atime` is when the file was last read, throttled by `relatime`. `chmod 600 f1` changes only `ctime`.
</details>

<details>
<summary>17. Why can a disk fail with No space left on device (`ENOSPC`) when `df -h` shows 40% free space, and how do you verify it?</summary>

Every ext4 filesystem has a fixed number of inodes alongside its data blocks. Millions of small dataset files can use up every inode while the data blocks stay half empty. Verify with `df -i`, and check `quota -s` for user or project quotas.
</details>

<details>
<summary>18. Why must you quote the pattern in `find /var/log -type f -name '*.log'`, and what is the difference between `-exec gzip {} \;` and `-exec gzip {} +`?</summary>

Quoting `'*.log'` stops the shell from expanding the wildcard against the current directory before `find` starts. `-exec ... \;` starts a separate `gzip` process for every file. `-exec ... +` packs many filenames into each `gzip` call, the way `xargs` does.
</details>

<details>
<summary>19. Why should you always run `tar -tf` before `tar -xf`, and what is a "tarbomb"?</summary>

`tar -tf` lists the archive's contents and verifies readability without writing anything. It reveals dangerous leading `/` or `..` paths, and shows whether the archive lacks a single top-level directory. An archive without one is a "tarbomb", which scatters hundreds of files into your current directory. For an untrusted archive, use a fresh directory and `-C`.
</details>

<details>
<summary>20. Why does Docker's default `/dev/shm` size (`64 MB`) break multi-worker PyTorch `DataLoader` jobs, and how is it fixed?</summary>

`/dev/shm` is an in-memory tmpfs used for POSIX shared-memory IPC between `DataLoader` workers and NCCL. When batch tensors exceed Docker's `64 MB` default, workers crash with Bus error (`SIGBUS`) or `ENOSPC`. Pass `--shm-size=16g`, or mount a memory-backed `emptyDir` at `/dev/shm` in Kubernetes.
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
2. **Every layer changes the I/O.** The disk sees *physical* I/O while the application issued *logical* I/O, and they differ in size, count and timing (section 9).
3. **The bottleneck is rarely visible from the system call.** A `read()` that takes 400 ms could be an overloaded NVMe drive, a hung NFS server or a cold cache. You must look underneath the VFS.

### 2. Disks and their behaviour

The disk type decides how your data behaves under load.

#### Disk types

| Type | How it works | Strengths | Weaknesses and notes |
|---|---|---|---|
| **Magnetic rotational (HDD)** | Platters spin; a head on a moving arm reads tracks divided into sectors | Cheap per terabyte; fine for large sequential data, archives, backups | Seek and rotation take milliseconds, so random I/O is slow (a 7,200 rpm disk does roughly 100 to 200 random IOPS). **SMR** (shingled) drives degrade sustained and random writes, so they are poor in RAID and write-heavy roles |
| **SSD (SATA/SAS flash)** | NAND flash cells, no moving parts, behind a controller with a **flash translation layer (FTL)** | Low, consistent latency; random I/O almost as fast as sequential | Writes need erased blocks, so the controller does garbage collection. **Write amplification**, limited **program/erase cycles**, wear leveling and overprovisioning. Performance can degrade when full. Uses **TRIM/discard** to know which blocks are free |
| **NVMe SSD** | Flash attached directly to **PCIe**, with the NVMe protocol (many hardware queues) | Tens of microseconds latency, hundreds of thousands to millions of IOPS, many GB/s | Needs parallel I/O to reach its numbers (a single-threaded synchronous reader uses a fraction). Bandwidth is bounded by the PCIe link (Gen4 x4 about 7 GB/s, Gen5 x4 about 14 GB/s per direction) |
| **Virtual / network block devices** | Cloud persistent disks (GCP PD, EBS), SAN LUNs, iSCSI, NVMe-over-Fabrics | Elastic, survives host loss | Latency and throughput depend on provisioned size, type and network; per-VM caps |

Latency orders of magnitude (measure, don't trust these): an on-disk cache hit takes below 100 µs, NVMe flash 10 to 100 µs, SATA flash 100 µs to 1 ms, a rotational sequential request about 1 ms, and a rotational random read about 8 ms on a 7,200 rpm disk, more when a queue builds. A worst-case virtual disk under RAID-5 with random I/O can exceed one second. A disk returns a mix of cache hits in microseconds and misses in milliseconds, so an **average latency can be misleading**. The real distribution has two modes, and histograms show the truth.

#### Sectors and block sizes

Disks present **logical blocks**, also called sectors. Traditionally a sector is 512 bytes, but today it is often 4 KiB ("Advanced Format"). Many drives emulate 512-byte logical sectors on top of 4 KiB physical sectors (**512e**), which causes a **read-modify-write** whenever a write is smaller than, or not aligned to, 4 KiB. That is why alignment matters (section 3). To see what a drive reports, run `lsblk -t` (columns `LOG-SEC`, `PHY-SEC`, `MIN-IO`, `OPT-IO`, `ROTA`), `fdisk -l`, `smartctl -a`, or `nvme id-ns`.

#### How storage is attached

- **Disk devices (JBOD)**: the OS sees each disk, which makes them the easiest to observe.
- **RAID**: a controller or software groups disks into one larger or more reliable virtual disk (chapter 1.13). A hardware RAID volume appears as one disk and hides the physical disks from the OS, which makes monitoring harder. Its write-back cache is protected by a battery or capacitor. If that protection fails, controllers fall back to write-through mode and write performance drops suddenly.
- **Storage arrays and SANs**: many disks behind controllers with large caches, attached by FC, SAS or iSCSI, often with two paths (multipath).
- **NAS**: NFS, SMB/CIFS, or iSCSI from an appliance. The network becomes part of the I/O path.
- **Local NVMe in GPU servers**: the usual place for scratch data, caches and fast checkpoints. It belongs to that one machine, and on the cloud an instance restart can lose it. **Shared or parallel filesystems** (Lustre, GPFS/Storage Scale, Weka, BeeGFS, CephFS) give the same data to all nodes, at the cost of network dependency and metadata scaling (Part 6).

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

#### Tools

| Tool | Notes |
|---|---|
| `lsblk`, `lsblk -f`, `blkid`, `parted -l`, `fdisk -l`, `sfdisk -d` | Look (read-only) |
| `fdisk` | Interactive; supports MBR and GPT; **changes nothing until you write with `w`**, so you can quit with `q` if wrong |
| `parted` | Scriptable; supports MBR and GPT; **applies each command immediately** (no review step) |
| `gdisk` / `sgdisk` | GPT-focused (fdisk-like interactive and scriptable) |
| `partprobe`, `blockdev --rereadpt`, `partx` | Make the kernel re-read a changed table |
| `wipefs`, `sgdisk --zap-all`, `dd` | Erase signatures and tables (careful) |

Partitioning happens entirely in user space. The tools rewrite the table on the block device, then ask the kernel to re-read it (`fdisk` uses an `ioctl`, `BLKRRPART`). If the disk is in use, the re-read can fail with "device or resource busy". Use `partprobe` or reboot. To see what changed, use `udevadm monitor --kernel` and `cat /proc/partitions`.

#### A worked example (a spare disk, GPT)

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL         # find the right disk; ensure it is unused
sudo parted /dev/sdb --script mklabel gpt \
     mkpart data ext4 1MiB 100% \
     print                                                # one partition from 1 MiB (aligned) to the end
# or interactively with fdisk
sudo fdisk /dev/sdb
#   g        create a new GPT
#   n        new partition (accept defaults: number 1, first sector 2048, last sector end)
#   t        change type (e.g. 19 = Linux filesystem; 20 = Linux RAID; 31 = LVM, with fdisk's type list 'L')
#   p        print and CHECK before writing
#   w        write and exit   (q to abort without changes)
sudo partprobe /dev/sdb && lsblk /dev/sdb
```

Always verify the device name twice (`lsblk -o NAME,SIZE,MODEL,SERIAL`), and unmount anything on it. Back up the old table first (`sfdisk -d /dev/sdb > sdb.table`, `sgdisk --backup=sdb.gpt /dev/sdb`). Deleting a partition makes its data very hard to recover.

#### Partition types you will meet

A typical GPU server has an **EFI System Partition** (about 512 MiB, FAT32, mounted at `/boot/efi`), an optional `/boot` partition (ext4), then the **root** filesystem or an LVM physical volume. **Swap** is often none or small on GPU nodes. Data devices are usually whole disks. Cloud images use a tiny BIOS-boot or EFI partition plus one root partition, and they **grow the root partition and filesystem at first boot** (`cloud-init growpart`), so the same image fits any disk size.

### 4. Creating filesystems

![Creating filesystems](/img/tr/linux-03/07-creating-filesystems.jpg)

*Figure 1.12.3. Filesystem types, mkfs commands and options, UUIDs and labels.*

A **filesystem** turns a block device into named files and directories. A partition table only draws boundaries. A filesystem is a **database** that tracks which blocks belong to which file, who owns it, its permissions and times, and keeps this map consistent through crashes. That is why partitioning and filesystem creation are separate steps. **Creating a filesystem destroys the previous contents**, so this is the step you must never rush.

#### Filesystem types

| Type | Origin and character | Notes for AI infrastructure |
|---|---|---|
| **ext4** | The Linux default for years; journal, extents, delayed allocation, large files | Reliable general purpose; fine for root and moderate data; inode count fixed at creation; online grow, offline shrink |
| **XFS** | From SGI; **allocation groups** allow parallel allocation; online grow, **cannot shrink** | Default on RHEL-family; excellent for big files and parallel I/O (datasets, checkpoints, scratch on NVMe); inodes allocated dynamically (no ext4-style inode exhaustion) |
| **btrfs** | Copy-on-write B-tree filesystem with subvolumes, snapshots, compression, checksums | Default for some distributions (SUSE); use with care for databases and heavy random write |
| **ZFS** (OpenZFS) | Combined volume manager and filesystem; checksums, snapshots, compression, ARC cache | Excellent integrity; out-of-tree on Linux, and the memory-hungry ARC competes with GPU hosts' RAM |
| **vfat / exfat / ntfs** | Microsoft formats | USB sticks, EFI System Partition; `vfat` lacks Unix permissions and hard links |
| **squashfs** | Compressed read-only filesystem | Container/snap images, Enroot/Apptainer SIF |
| **overlayfs** | Union of layers (lower read-only, upper writable) | Container root filesystems (chapters 1.19, 1.20) |
| **tmpfs** | In-memory (and swap) filesystem | `/run`, `/dev/shm`, `/tmp` on some systems; size-limited |
| **NFS, SMB, Lustre, GPFS, BeeGFS, CephFS, WekaFS** | Network and parallel filesystems | Shared datasets and checkpoints (Part 6) |
| **FUSE filesystems** | User-space filesystems via `/dev/fuse` | SSHFS, s3fs, mountpoint-s3, rclone mount, gcsfuse (convenient, slower, metadata-bound) |

The kernel's **VFS** layer is the single common interface that lets all of these coexist under one directory tree and one set of system calls. It is also the common point for measuring any filesystem.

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

#### Swap, in brief

Swap is disk or file space that holds less-used memory pages (chapter 1.17). To add swap: `mkswap /dev/sdb2 && swapon /dev/sdb2`. A swap file works too: `fallocate -l 8G /swapfile; chmod 600 /swapfile; mkswap /swapfile; swapon /swapfile`. Avoid sparse files, and note that btrfs and some XFS cases need special handling. Add an `fstab` line with type `swap`, use `swapoff` to remove it, and check with `swapon --show`, `free -h` or `cat /proc/swaps`.

Never size swap by the outdated "twice the RAM" rule, which dates from multi-user machines. On GPU nodes, keep swap small or absent and set `vm.swappiness` low (chapter 1.17). Many active processes wanting memory at once make the whole system slow, because disk I/O is far slower than memory, even on SSD. With **no** swap, memory exhaustion goes straight to the OOM killer. That is risky on a general-purpose machine, but servers with monitoring and load balancing are built to stay away from that point.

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

#### Special-purpose filesystems

Some filesystems store no data and expose kernel objects through the file interface.

| Type | Mounted at | Purpose |
|---|---|---|
| `proc` | `/proc` | Processes and kernel information |
| `sysfs` | `/sys` | Device model and kernel attributes |
| `devtmpfs`, `devpts` | `/dev`, `/dev/pts` | Device nodes; pseudoterminals |
| `tmpfs` | `/run`, `/dev/shm`, sometimes `/tmp` | RAM-backed temporary files; limit with `size=`, otherwise it can consume up to half the RAM and crash a node when over-used |
| `cgroup2` | `/sys/fs/cgroup` | Control groups (chapter 1.18) |
| `debugfs`, `tracefs`, `bpf`, `configfs` | various | Kernel debugging, tracing, BPF objects |
| `squashfs`, `overlay`, `fuse` | container and user mounts | Compressed read-only layers; union of layers; user-space filesystems |

`grep nodev /proc/filesystems` lists the types that do not use a block device.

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

### 9. Filesystem performance: the concepts

#### Latency, caching and the page cache

Your application usually waits on **filesystem latency**, the time from a logical request to its completion, because application threads block on it. Non-blocking I/O, prefetch and background flush threads can hide latency. Tools such as `iostat` expose **disk** statistics rather than filesystem latency, and background write-back looks like bursts of disk I/O that no application is waiting for.

Linux caches aggressively, because **free memory is wasted memory**. The **page cache** holds file data (the block-device buffer cache lives inside it). The **dentry cache** remembers name-to-inode lookups, including failed ones. The **inode cache** holds file metadata. The cache grows until memory is needed, then shrinks. In `free -h`, `available` includes reclaimable cache. Trouble starts only when the cache is evicted while still needed, or when dirty pages pile up.

```bash
free -h; grep -E 'Cached|Buffers|Dirty|Writeback' /proc/meminfo
sudo slabtop -o | head -15                 # kernel slab caches: dentry, inode caches (ext4_inode_cache, xfs_inode)
vmtouch -v /data/dataset.bin               # how much of a file is in the cache (install vmtouch)
fincore /data/dataset.bin                  # same idea, util-linux
sync; echo 3 | sudo tee /proc/sys/vm/drop_caches   # drop clean caches (TESTING ONLY, to get a cold cache; hurts production)
```

A **second-level cache** extends the in-memory cache with flash. ZFS has L2ARC, and Linux has `bcache`, `dm-cache` and `dm-writecache`, which put an SSD or NVMe in front of slower disks. They help random-read workloads whose working set is larger than RAM, need warm-up time, and should have their hit ratios monitored.

#### Access patterns and read-ahead

An I/O series is **sequential** if each request starts where the previous one ended, otherwise **random**. Filesystems try to place data contiguously, and **fragmentation** is what happens when they cannot. Random I/O is far slower on rotational disks and matters much less on flash, though small random writes still suffer read-modify-write.

Read-ahead detects sequential reads and fetches data before the application asks. When detection works, sequential reads stream. When it fails, it wastes bandwidth and pollutes the cache. Read the per-device value with `blockdev --getra /dev/nvme0n1` (512-byte sectors), set it with `--setra 4096`, or use `/sys/block/DEV/queue/read_ahead_kb`. Applications can give hints with `posix_fadvise(POSIX_FADV_SEQUENTIAL|RANDOM|WILLNEED|DONTNEED)`.

#### Write-back caching and durability

A normal `write()` copies data into the page cache and returns. That data is **not durable yet**. Kernel **flusher threads** write dirty pages later: when data is older than about 30 seconds (`vm.dirty_expire_centisecs`), or when the dirty amount passes a threshold. `vm.dirty_background_ratio` starts background flushing, and `vm.dirty_ratio` makes the **writer itself** block until the amount drops. Flushing also happens when memory is short, or on `sync`, `fsync`, `fdatasync` or `msync`. Power loss loses unflushed data, and a partial write can corrupt anything that has no journal or copy-on-write behind it.

Synchronous writes complete only when the data, and the metadata needed to find it, is on persistent storage. Request this with `O_SYNC` or `O_DSYNC`, or by mounting with `sync`. The efficient way is to **commit a group of earlier writes** with `fsync(fd)`, which is why databases and checkpointers batch their writes. Closing a file does *not* guarantee durability.

The careful pattern for replacing a file atomically: write a temporary file in the same directory, `fsync` it, `rename()` it over the target, then `fsync` the directory. Even then, a **device write cache** without power-loss protection can lie. Enterprise drives with capacitors honour flush commands safely.

Tuning knobs live in `sysctl`. Illustrative values: `vm.dirty_background_ratio=5` and `vm.dirty_ratio=10`. On machines with large RAM, use the `_bytes` forms instead, because a percentage of terabytes is far too much dirty data and produces long stalls at flush time. Large dirty-cache limits make checkpoint writes look instant, then stall the next operation when the kernel finally has to flush.

#### Direct, raw, non-blocking and memory-mapped I/O

- **Raw I/O** reads and writes block device offsets, bypassing the filesystem. It is hard to administer.
- **Direct I/O** (`O_DIRECT`) uses the filesystem but **bypasses the page cache**, avoiding a double copy and cache pollution for data read or written exactly once, such as streaming dataset shards or flushing a checkpoint. The **buffer address, file offset and length must be aligned** to the device's logical block size, usually 512 B and often 4096 B. Misalignment returns `EINVAL`, the most common `O_DIRECT` bug. In C, allocate with `posix_memalign(&p, 4096, size)`. It also disables caching and sometimes read-ahead, so it is not a free speed-up. `dd iflag=direct oflag=direct` and `fio --direct=1` use it to measure the device rather than the cache.
- **Non-blocking and asynchronous I/O**: `O_NONBLOCK` returns `EAGAIN` instead of waiting. **`io_uring`** (Linux 5.1+) submits and completes I/O through shared ring buffers with low overhead, and is what you need to build a high queue depth from a single thread.
- **Memory-mapped files** (`mmap`) are accessed by load and store. Page faults read the data, which is **implicit I/O** that never shows as `read()` calls. Mapping avoids system-call and copy overhead, but if the problem is device latency it changes little, and mapped files still go through the page cache.

#### Metadata, and logical versus physical I/O

Logical metadata is what applications read and write: `stat`, `create`, `unlink`, `mkdir`, `chmod`, timestamp updates. A **metadata-heavy** workload (millions of tiny files, storms of `open`/`stat`/`close`, `ls` on huge directories) can saturate a filesystem, or the metadata servers of a parallel filesystem, while data bandwidth sits idle. **Physical metadata** is the bookkeeping the filesystem writes itself: superblocks, inode tables, bitmaps and the journal.

Logical I/O (what the application asked for) rarely equals **physical I/O** (what reaches the disk).

| Effect | Cause |
|---|---|
| **Unrelated** | Other tenants, RAID rebuilds, backups, kernel checksum or scrub tasks |
| **Indirect** | Prefetch and write-back buffering |
| **Implicit** | Memory-mapped loads and stores that trigger I/O |
| **Deflated** (less than requested) | Cache hits, write cancellation, compression, coalescing neighbours, in-memory filesystems |
| **Inflated** (more than requested) | Metadata updates, **record/block size rounding** (a 1-byte write may read and rewrite a whole 128 KiB record), **journaling** (data or metadata written twice), RAID parity read-modify-write, mirroring |

Operations are not equal. "500 operations per second" says nothing without the type of operation: a cached read, a cold read, an async write, a sync write and a `stat` each cost something different. Describe a workload by its operation mix, I/O sizes, read/write ratio, synchronous-write fraction, random versus sequential share, and working-set size.

#### Capacity and timestamps

When a filesystem fills, free blocks become scarce and scattered, so allocation costs more, and copy-on-write filesystems fragment badly. Keep headroom: many sites alert at 80 to 85%. **Access timestamps** turn every read into a metadata write, and **`relatime`** (default) and **`noatime`** reduce that cost.

### 10. Choosing and tuning filesystems

![Choosing and tuning filesystems](/img/tr/linux-03/17-choosing-tuning.jpg)

*Figure 1.12.9. Filesystem choice by workload and the tuning knobs, one at a time.*

| Feature | Meaning | Where |
|---|---|---|
| **Block vs extent allocation** | Block-based filesystems keep per-block pointers; **extent-based** ones record contiguous runs (fewer pointers, better streaming) | ext4, XFS, btrfs use extents |
| **Journaling** | Atomic replay of metadata (and optionally data) after a crash | ext3/4, XFS |
| **Copy-on-write** | Never overwrite live data; snapshots; fragmentation when full | btrfs, ZFS |
| **Delayed allocation** | Choose blocks at flush time for contiguous placement | ext4, XFS |
| **Preallocation** (`fallocate`) | Reserve contiguous space up front (fast large writes, no ENOSPC mid-write) | ext4, XFS |
| **Allocation groups** | Parallel allocation and metadata per region | XFS (ext4 has block groups) |
| **Snapshots, compression, checksums, scrub** | Data-management features with CPU and memory cost | btrfs, ZFS |
| **Online grow / shrink** | ext4: grow online, shrink offline; XFS: grow only | |
| **Quota** | User, group, project limits | ext4, XFS |

Practical guidance for GPU and HPC hosts:

- **Root and system**: ext4 or XFS, as the distribution defaults.
- **Local NVMe scratch** (datasets, caches, container image storage, fast checkpoints): XFS (or ext4) on a single NVMe, or on an `md` RAID 0 of several. Mount with `noatime,nodiratime`. Do not use `discard` continuously: run `fstrim.timer`. Consider `nofail` for optional devices.
- **Container image and layer storage** (`/var/lib/containerd`, `/var/lib/docker`): XFS needs `ftype=1` for overlayfs (the default in current `mkfs.xfs`). Give it its own filesystem so a full image store cannot take down the root, and watch **inodes** there.
- **Many tiny files**: avoid them on any filesystem. Bundle them into shards (tar, WebDataset, TFRecord, Parquet, LMDB) at preparation time. A million-file dataset on a shared filesystem makes metadata the bottleneck.
- **Databases**: ext4 or XFS, following the vendor's mount-option advice. Avoid copy-on-write filesystems for write-heavy loads unless tuned.
- **Shared datasets and checkpoints**: a parallel or network filesystem, with node-local NVMe as the first hop for checkpoints.

Keep the distribution default unless you have a measured reason to change it. Tuning knobs apply only to measured problems, one at a time: for ext4, `tune2fs -l`, `-m`, `-O`, `-E` (stride and stripe-width), and `/sys/fs/ext4/<dev>/`; for XFS, `xfs_info`, `xfs_growfs`, `xfs_fsr` (defragment), and mount options such as `logbsize` and `allocsize=1g` for large sequential writers; for ZFS, `recordsize` (match it to the I/O size), `compression=lz4`, `atime=off`. At the application level, use `posix_fadvise`, larger I/O sizes, `fsync` grouping, `O_DIRECT` with aligned buffers, and `fallocate`.

### 11. Methodology and tools

Start with latency analysis. Measure the time of file operations at the layer you can reach: the application's own metrics, system calls (`strace -T`, `perf trace`), or VFS and filesystem-level tracing. Prefer **distributions** to averages, since cache hits dominate averages and hide outliers. If an operation takes 200 ms and 180 ms of that is blocked in file I/O, the filesystem is 90% of the time and removing its latency could give up to a 10x speedup. If only 2 ms is spent there, look elsewhere.

Then: use **performance monitoring** to watch operation rate and latency over time; **workload characterisation** to record the operation mix, sizes, read/write ratio, sync ratio, random versus sequential share, cache hit ratio, and who is doing the I/O and why; **static performance tuning** to review the filesystems, record size, atime, options, caches, devices, RAID, versions and resource controls; then tune the caches, separate workloads onto their own filesystems or devices, and finally run **micro-benchmarking** with the cache state under control.

Benchmarking pitfall: working-set size. With 128 GB of RAM, a "random read" test on a 10 GB file is 100% cache hits, so it measures memory. The same test with `O_DIRECT` measures the device. A benchmark that does not state its working set and cache state is meaningless. Run it twice, cold and then warm, flush caches between runs (`echo 3 > /proc/sys/vm/drop_caches` after `sync`), and use direct I/O when you want the device (chapter 1.25).

| Tool | Use |
|---|---|
| `df -hT`, `df -ih`, `du`, `ncdu`, `lsof +L1`, `findmnt`, `lsblk -o NAME,ROTA,SIZE,FSTYPE,MOUNTPOINTS` | Capacity, inodes, which filesystem, rotational or not, mount flags |
| `free -h`, `vmstat 1`, `sar -B/-b/-d`, `/proc/meminfo`, `slabtop` | Cache size, paging, dirty pages, kernel caches |
| `iostat -xz 1` | Per-device IOPS, throughput, `await`, `aqu-sz`, `%util` |
| `pidstat -d 1`, `iotop -oPa` | Which process does the I/O |
| `cat /proc/pressure/io` | **PSI**: share of time tasks stall on I/O (`some`, `full`) |
| `strace -c / -T -e trace=file`, `perf trace` | Per-call counts and latency |
| `opensnoop`, `filetop`, `ext4slower`, `xfsslower`, `cachestat`, `biolatency`, `biosnoop`, `biotop` | BPF/BCC tools: files opened, top files by I/O, slow operations, latency histograms, page-cache hit ratio (chapter 1.24) |
| `nfsiostat`, `nfsstat`, `/proc/self/mountstats` | NFS operation latency and RPC counts per mount |
| `fio`, `ioping`, `dd oflag=direct`, `mdtest`/`IOR` (parallel filesystems) | Benchmarks |
| `smartctl -a`, `nvme smart-log`, `dmesg` | Health |

Read `iostat -xz 1` as a set of columns.

```text
Device   r/s   w/s   rkB/s   wkB/s  await  aqu-sz  %util
nvme0n1  42.0  980.0 5376.0  62720   8.20    4.10   97.5
```

`%util` is the fraction of time the device had at least one request outstanding. On a single rotational disk, 100% means saturated. **On NVMe and arrays that run many requests in parallel, it is misleading**: one synchronous thread can show 100% while using a few percent of the drive's real capacity. Pair it with `aqu-sz`, bandwidth and IOPS. A device at 100% util with `aqu-sz` below about 4 and bandwidth far below spec means **the application's I/O pattern is the limit** (synchronous, single-threaded I/O). Build queue depth with more threads or `io_uring`. High `await` with moderate util points to queueing or backend latency, such as a noisy neighbour or a congested network storage path.

| Symptom | Likely pattern | Direction |
|---|---|---|
| High IOPS, low MB/s per operation | tiny random I/O | Batch, larger blocks, fewer larger objects, cache |
| High MB/s, unremarkable IOPS | large sequential | Usually fine; check the NIC or bus instead of the disk |
| Latency spikes with normal averages | queueing and tail latency | Noisy neighbour, shared filesystem or backend queueing, write-back flush stalls |

Run `fio` for a quick check, always pointed at a safe test file, never at a device that holds data.

```bash
fio --name=randread --filename=/data/fio.test --size=4G --rw=randread --bs=4k --iodepth=32 --numjobs=4 \
    --direct=1 --ioengine=io_uring --runtime=30 --time_based --group_reporting
fio --name=seqwrite --filename=/data/fio.test --size=10G --rw=write --bs=1M --iodepth=16 --direct=1 \
    --runtime=30 --time_based --end_fsync=1
```

Read IOPS, bandwidth and the **latency percentiles** (p99, p99.9), not just the average.

### 12. Storage on GPU nodes: scratch, checkpoints and tmpfs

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

### Checkpoint questions (20)

<details>
<summary>1. Trace a `read()` call from an application to the storage device and back, naming every cache along the path.</summary>

The C library's `stdio` buffer, then the `read` system call, then the VFS with its dentry and inode caches, then the filesystem driver (`ext4`, `XFS`, or the NFS or Lustre client). The **page cache** comes next, with an optional second-level SSD cache such as `bcache` or L2ARC beside it. The block layer merges requests and runs the I/O scheduler, then device mapper (`LVM`, `md`, `dm-crypt`), then the host adapter driver (`nvme`, `sd`). At the bottom is the physical device with its own on-drive DRAM or SLC cache.
</details>

<details>
<summary>2. What is the difference between logical I/O and physical I/O? Give two reasons physical I/O is smaller (deflated) and two reasons it is larger (inflated).</summary>

Logical I/O is what the application requests through system calls. Physical I/O is what reaches the block device. Page-cache hits and write cancellation or coalescing make it **deflated**. Filesystem metadata and journaling writes, and record or block-size rounding that forces read-modify-write, make it **inflated**. RAID parity and mirroring add to it too.
</details>

<details>
<summary>3. Why do rotational HDDs perform poorly on random I/O while SSDs and NVMe drives excel, and what are write amplification and TRIM?</summary>

An HDD must move a head and wait for the platter to turn: about 8 ms per random read, or 100 to 200 IOPS. NAND flash has no moving parts, and NVMe answers in 10 to 100 µs. Flash can only overwrite a page after erasing a much larger erase block, so the Flash Translation Layer copies valid pages during garbage collection. That copying is **write amplification**. `TRIM`, issued through `fstrim`, tells the FTL which blocks are unmapped, so it can skip copying dead data.
</details>

<details>
<summary>4. Compare MBR (`msdos`) and GPT partition tables across disk size limit, partition count, resilience, and boot support.</summary>

MBR lives in the first 512-byte sector, handles disks up to `2 TiB`, allows `4` primary partitions (or `3` plus `1` extended), has no checksums or backup table, and boots through legacy BIOS. GPT supports multi-zettabyte disks with `128` partitions by default, gives every partition a unique `PARTUUID` and a name, keeps a CRC-protected header at the start and a backup table at the end, and boots through UEFI (or BIOS with a `BIOS boot` partition).
</details>

<details>
<summary>5. How do `fdisk` and `parted` differ in when they write changes to disk, and how do you force the kernel to re-read a modified partition table?</summary>

`fdisk` edits an in-memory copy of the table and writes nothing until you enter `w` (`q` aborts safely). `parted` applies every command to disk immediately. To make the kernel re-read the table, run `sudo partprobe /dev/sdX`, `sudo blockdev --rereadpt /dev/sdX`, or `partx`.
</details>

<details>
<summary>6. Why must partitions be aligned on `1 MiB` boundaries (`sector 2048`) on SSDs and `512e` disks, and how do you check?</summary>

Modern SSDs and `512e` drives use `4 KiB` physical pages (`8` times `512` bytes), and some use `8 KiB`. If a partition starts at a sector not divisible by `8`, a single 4 KiB read or write spans two physical pages. Aligning at `1 MiB` (`sector 2048`) divides evenly into all power-of-two page and stripe sizes. Verify with the `start` file in `/sys/block/sdX/sdX1/` (in 512-byte units), or `parted /dev/sdX align-check optimal 1`.
</details>

<details>
<summary>7. Compare `ext4` and `XFS` on inode allocation, online/offline resizing, and large-file parallel I/O.</summary>

`ext4` allocates a fixed number of inodes at `mkfs` time (`-i` or `-N`), grows online and shrinks offline, and is a strong general-purpose filesystem. `XFS` allocates inodes on demand and uses several **allocation groups** for highly parallel I/O on huge files and directories. It grows online with `xfs_growfs` but **cannot** be shrunk.
</details>

<details>
<summary>8. What does `mkfs -t ext4` actually execute, and why does `Used + Available` in `df` not equal `Size`?</summary>

`mkfs -t ext4` is a front end that calls `mkfs.ext4`, a link to `mke2fs`. By default `ext4` reserves `5%` of blocks for `root`, so system daemons can still log when a user fills the disk (change it with `tune2fs -m 1`, or `-m 0` on data disks). `df` hides those reserved blocks from non-root `Available`.
</details>

<details>
<summary>9. Explain the six fields of `/etc/fstab`, the options `noatime`, `nofail`, and `_netdev`, and the safe validation routine before rebooting.</summary>

The fields are: (1) source (`UUID=...`, `LABEL=...`, `server:/path`); (2) mount point; (3) filesystem type; (4) options; (5) the `dump` flag, `0`; (6) the `fsck` pass order (`1` root, `2` other local ext4 disks, `0` skip). `noatime` stops reads from writing access times. `nofail` stops systemd dropping into emergency mode if an optional disk is missing. `_netdev` makes the mount wait for networking. Test with `sudo findmnt --verify --verbose`, `sudo mount -a`, and `sudo systemctl daemon-reload`.
</details>

<details>
<summary>10. List the distinct causes of `No space left on device` (`ENOSPC`) and the command that proves each.</summary>

(1) Data blocks full: `df -h`. (2) Inodes 100% used: `df -i`. (3) Filesystem remounted read-only after an I/O error: `mount | grep ' ro,'` and `dmesg`. (4) A user, group or project quota exceeded: `repquota -a` or `xfs_quota`. (5) Deleted files still held open: `sudo lsof +L1`. It can also mean you wrote into an unmounted directory on the small root filesystem: check with `findmnt -T /path`.
</details>

<details>
<summary>11. How do inodes, directories, and link counts work inside a traditional Unix filesystem?</summary>

An inode stores the file's metadata: type, permissions, UID and GID, size, timestamps, link count, and block or extent pointers. It does **not** store the filename. A directory is a file that maps `(filename -> inode_number)` pairs, and the walk starts from the root (`inode 2` on `ext4`). The link count tracks how many directory entries point at the inode. The inode and data blocks are freed only when the link count is zero **and** no process holds the file open.
</details>

<details>
<summary>12. What does filesystem journaling (`data=ordered`) protect, what does it NOT protect, and how does Copy-on-Write (`btrfs`, `ZFS`) differ?</summary>

Journaling writes metadata transactions to a circular journal before it changes the in-place structures, so recovery after a crash takes seconds instead of hours of `fsck`. It does **not** protect dirty application data in the page cache that was never `fsync()`ed. Copy-on-Write filesystems never overwrite live blocks: they write new blocks and then swing the parent pointers atomically. That gives cheap snapshots and data checksums, at the cost of fragmentation when nearly full.
</details>

<details>
<summary>13. What are the rules for running `fsck` (`e2fsck` / `xfs_repair`), what do the five `e2fsck` passes check, and why is the `-n` flag in `mke2fs -n` critical?</summary>

Never run a repairing `fsck` on a read-write mounted filesystem. The five `e2fsck` passes check: (1) inodes, blocks and sizes; (2) directory structure; (3) directory connectivity; (4) link reference counts, putting orphaned inodes in `lost+found`; (5) block and inode summary bitmaps. `sudo mke2fs -n /dev/sdb1` simulates the creation and prints the backup superblock numbers (such as `-b 32768`). Without `-n`, `mke2fs` overwrites the filesystem and destroys your data.
</details>

<details>
<summary>14. Summarize the 6-step workflow for enabling Linux disk quotas and how NFS quotas work.</summary>

(1) Add `usrquota` or `grpquota` to `/etc/fstab`. (2) Remount read-only with `mount -o remount,ro /dev/sda6`. (3) Build the accounting database with `quotacheck -vugc /dev/sda6`. (4) Unmount and mount again with the new options. (5) Enable enforcement with `quotaon -va`. (6) Set soft and hard block and inode limits, plus grace periods, with `edquota` or `setquota`. Inspect with `repquota -a`. On an NFS server, run `rpc.rquotad` so clients can query quotas.
</details>

<details>
<summary>15. How does write-back caching work in the Linux page cache, and why should large-RAM GPU servers use `vm.dirty_bytes` instead of `vm.dirty_ratio`?</summary>

A normal `write()` copies bytes into dirty pages in the page cache and returns at once. Flusher threads write them out later: when the data is older than `vm.dirty_expire_centisecs` (about `30 s`), when `vm.dirty_background_ratio` is crossed, or on `fsync()`. Writers block once `vm.dirty_ratio` is reached. On a `1`–`2 TB` RAM server, `10%` of RAM is `100`–`200 GB` of dirty data, and flushing that much causes multi-second I/O stalls. Setting `vm.dirty_background_bytes` and `vm.dirty_bytes` to a few hundred MiB or a few GiB keeps the stalls short.
</details>

<details>
<summary>16. What is the safe 4-step pattern for atomically replacing a critical configuration or checkpoint metadata file on disk?</summary>

Write the new contents to a temporary file in the **same directory** (same filesystem), call `fsync()` on that file so its data reaches stable media, call `rename()` to swap the directory entry over the target name atomically, then call `fsync()` on the parent directory.
</details>

<details>
<summary>17. What does `O_DIRECT` do, what three alignment rules does it enforce, and how does GPUDirect Storage (`GDS`) go one step further?</summary>

`O_DIRECT` bypasses the kernel page cache, moving data directly between the device and the application's user-space buffer. The buffer address, the file offset and the transfer length must each be multiples of the device's logical block size (`512` or `4,096` bytes), or the call returns `EINVAL`. GPUDirect Storage (`GDS`, through `cuFile`) also removes the host-memory bounce buffer, moving data by DMA directly between NVMe or an RDMA NIC and GPU `HBM` over PCIe.
</details>

<details>
<summary>18. Why is `iostat` `%util = 100%` misleading on NVMe SSDs and RAID arrays, and which columns reveal the truth?</summary>

`%util` shows only the share of time that at least *one* request was in flight. An NVMe SSD handles dozens of requests in parallel, so a single thread issuing one synchronous `4 KiB` read at a time can drive `%util` to `100%` with `aqu-sz` at `1.0` and the drive below `5%` of its rated IOPS and bandwidth. Read `%util` together with `aqu-sz`, `await`, `r/s` and `w/s`, and `rkB/s` and `wkB/s`.
</details>

<details>
<summary>19. Why is a random-read benchmark on a `10 GB` file meaningless on a server with `128 GB` of RAM, and how do you run an honest `fio` test?</summary>

A `10 GB` file fits entirely in RAM, so after warm-up the benchmark measures DRAM copy speed, not storage. To measure the device honestly, pass `--direct=1` to use `O_DIRECT`, make the working set much larger than RAM, or drop caches before a cold-cache test with `sync; echo 3 > /proc/sys/vm/drop_caches`.
</details>

<details>
<summary>20. Why does a 64-node training job's checkpoint time jump from `45 seconds` to `8 minutes` on a shared parallel filesystem while local `iostat` is idle, and how do you fix it?</summary>

All 64 nodes issue `open`, `create`, `write`, `fsync` and `close` calls at once, creating a **metadata storm** that saturates the shared Metadata Server (`MDS`). MDS load scales with node and file count, not byte bandwidth. Write checkpoints to fast node-local NVMe scratch first and stage them asynchronously to shared or object storage, use sharded checkpoint formats with fewer files, or stagger the checkpoint intervals.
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

#### The problem LVM solves

With plain partitioning, one volume is tied to one fixed place on one fixed disk, and every change is expensive: to upgrade the disk you partition it, create filesystems, copy the data, edit the configuration and reboot. To add capacity you pick a new mount point and split the data by hand.

LVM, the Logical Volume Manager, adds a layer between the physical block devices and the filesystems. The physical devices are **physical volumes**, the pooled storage is a **volume group**, and from that pool you carve **logical volumes**, each of which behaves like an ordinary block device that can hold a filesystem or swap. You can grow, shrink (carefully), move, snapshot and remove logical volumes while the system runs, usually without unmounting anything.

| Term | Meaning |
|---|---|
| **PV** (physical volume) | A block device (partition, whole disk, RAID device, LUKS device) initialised for LVM. Carries a **header with metadata** describing its volume group, so the structure is self-describing |
| **VG** (volume group) | One or more PVs forming a storage pool. Identified by name and UUID |
| **PE** (physical extent) | The allocation unit of a VG (default 4 MiB) |
| **LV** (logical volume) | A block device allocated from the VG's extents; contains a filesystem or swap |
| **Segment types** | How an LV's extents map to PEs: **linear** (default), **striped**, **raid1/raid5/raid6/raid10** (LVM RAID), **thin** (thin-provisioned from a pool), **snapshot**, **cache** |

LVM2 is a set of **user-space tools**. The kernel's part is the **device mapper**, a generic block-translation layer that maps ranges of a virtual block device onto other devices. It sits between the filesystem layer and the disk drivers, and each read or write to a logical volume such as `/dev/dm-0` is routed to the matching sector on a real disk such as `/dev/sdb1`.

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

#### How LVM finds its volumes

Any LVM command that works with PVs (`pvscan`, `lvs`, `vgcreate`) scans the block devices for physical volumes. It finds all the PVs, groups them into volume groups by the UUID each PV records, checks that every PV a group needs is present, finds the logical volumes in each group, and works out how data maps from PVs to LVs. LVM then asks the kernel's device mapper to build the virtual devices through `ioctl` calls on `/dev/mapper/control`, and udev creates the `/dev/mapper` names as the new devices appear.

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

#### Cloud pattern: the disk grew, grow everything above it

Work up the stack one layer at a time: the disk, then the partition, then the PV, then the LV and the filesystem.

```bash
# 1. The cloud disk (GCP PD, EBS) was resized in the console/API. Make the kernel see the new size:
echo 1 | sudo tee /sys/class/block/sdb/device/rescan          # SCSI/virtio; NVMe: sudo nvme ns-rescan /dev/nvme1
# 2. Grow the partition (if partitioned)
sudo growpart /dev/sdb 1                                       # from cloud-guest-utils
# 3. Let LVM see the larger PV
sudo pvresize /dev/sdb1
# 4. Grow the LV and filesystem
sudo lvextend -r -l +100%FREE /dev/myvg/mylv1
```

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

#### Which RAID for what (GPU nodes)

| Purpose | Typical choice | Reason |
|---|---|---|
| Operating system | RAID 1 across two small drives (or the cloud's single root volume) | Survive one drive failure |
| Local scratch, dataset cache, container image store, fast checkpoint staging | **RAID 0** across NVMe (or no RAID, separate mounts) | Maximum throughput; the data is reproducible or copied elsewhere, so treat the volume as a **cache**, with the source of truth on shared storage |
| Valuable local data on a storage server | RAID 6 / 10, or distributed erasure coding (Lustre/Ceph/GPFS) | Fault tolerance without a single controller as a point of failure |
| Cloud | None (the provider replicates the disk); RAID 0 of several local SSDs for speed | Local SSD is ephemeral; persistent disks are already redundant |

### 3. NVMe in depth

![NVMe in depth](/img/tr/linux-03/14-nvme.jpg)

*Figure 1.13.3. NVMe queues, controller and namespace, and the health fields to read.*

NVMe (Non-Volatile Memory Express) is a host-controller interface built for flash. A drive connects straight to **PCIe** (as a U.2 drive, M.2 stick, E1.S or E3.S module, or add-in card) and speaks the NVMe command set directly, instead of going through the SCSI and SATA layers.

#### Architecture

Each controller shows up as `/dev/nvme0`, a character device, with one controller per drive or fabric connection. The controller manages one or more **namespaces** such as `/dev/nvme0n1`, which are block devices, with partitions named `nvme0n1p1`. A namespace is a slice of storage with its own LBA format (512 B or 4 KiB blocks). Most drives expose one, but **namespace management** can create several.

Data moves through **queues in host memory**: one **admin** queue pair, plus many **I/O submission and completion queue pairs** (up to 64 thousand queues, each up to 64 thousand entries deep). Linux creates **one queue pair per CPU** through blk-mq, so the CPU that issues an I/O also receives its completion interrupt (MSI-X), with no shared lock to wait on. That is why NVMe scales to millions of IOPS with latency in the tens of microseconds. The older SATA queue is 32 deep, and SAS is 256. For the lowest latency you can poll instead of taking interrupts (`io_poll`, or `io_uring` with `IORING_SETUP_IOPOLL`).

Bandwidth is limited by the **PCIe link**: Gen3 x4 about 3.5 GB/s, Gen4 x4 about 7 GB/s, Gen5 x4 about 14 GB/s, each per direction. A drive running at x2, or at a lower generation, will be slow. Check with `lspci -vv`, or `/sys/class/nvme/nvme0/device/current_link_speed` and `max_link_width`.

For the I/O scheduler, `none` is the right choice for fast NVMe, because the drive and the multiqueue block layer do the work. `mq-deadline`, `kyber` and `bfq` can add latency without any gain.

Other features: **TRIM** (deallocate), **namespaces**, **power states**, **APST** (autonomous power-state transitions, which can add latency on some drives; `nvme_core.default_ps_max_latency_us=0` disables the deep states), end-to-end protection, Zoned Namespaces, and **SR-IOV** virtual functions for cloud and virtualisation.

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

### 4. Disk performance: the method

![Finding slow storage](/img/tr/linux-03/15-finding-slow-storage.jpg)

*Figure 1.13.4. Saturation, latency, errors: iostat columns, per-process I/O, fio and tools by layer.*

Chapter 1.12 section 9 covers the filesystem layer. This section covers the block device and everything below it.

#### Concepts you need

A request has *wait time*, spent queued in the OS or on the device, and *service time*, spent by the device working. Together they make *request time*, which is what you feel and what `iostat` reports as `await`. Modern devices queue work internally and handle many requests at once, so a "service time" derived from utilisation is only a rough single-queue estimate.

IOPS are not all equal: 5,000 sequential IOPS on a rotational disk can be far faster than 1,000 random ones, and flash IOPS depend on I/O size and direction. Never compare IOPS without the I/O size, random/sequential mix, read/write ratio, queue depth and whether the test was buffered. Non-data commands such as cache flushes and TRIM/UNMAP also occupy the device and affect latency.

Utilisation is the fraction of an interval the device was busy. **Saturation** is work queued beyond what the device can service, measured as the average wait-queue length. A device can be 100% busy with no queue (busy but not saturated), or saturate while average utilisation is below 100% when the average hides bursts. Virtual disks make this harder: a RAID controller, SAN or cloud volume shows the OS only the virtual device's utilisation, a "100% busy" volume built from many disks may still accept more work, a write-back cache hides how busy the device is, and a hardware RAID rebuild is invisible to the OS.

I/O wait (`wa` in `top` or `vmstat`) is idle CPU time while threads wait on disk I/O. It is easy to misread: add a CPU-hungry process and `wa` falls even though the disk problem remains. Use it as a hint, not a measurement. Disk latency does not hurt when the I/O is **asynchronous** (write-back, read-ahead, a background thread), only when the application waits for each I/O before continuing.

#### Methods, in a sensible order

1. **USE method** (utilisation, saturation, errors) for **each device** and each **controller or transport**. Check **errors first**, in SMART data, kernel logs and controller logs, because a redundant array keeps working degraded. Controller and bus limits are often overlooked (MB/s, operations per second, PCIe link width and speed, SAS or NVMe lane counts). If total throughput or IOPS always levels off at the same value under different workloads, suspect a controller or transport limit.
2. **Performance monitoring** over time: per-disk utilisation and response time, IOPS and throughput for capacity planning, and imbalance across disks. Utilisation above about 60% may already cause queueing delays, and sustained 100% is very likely a problem (with the NVMe caveat from 1.12).
3. **Workload characterisation**: I/O rate, throughput, size, read/write ratio, random versus sequential, which applications and files, balance across disks, arrival-time distribution, how synchronous the application is, errors and non-data commands. Record maxima and distributions, not only averages: a workload averaging 350 IOPS may have 2 to 5 second bursts reaching 4,800 IOPS and 560 MB/s, and the bursts are what cause trouble.
4. **Latency analysis** at several layers: application, filesystem, block layer, driver, device. If an outlier has the same latency at every layer, the device or driver is the cause. If latency is large at the filesystem but small below it, look at filesystem locking, queueing or related metadata I/O. Use histograms, and trace individual I/Os to explain an outlier.
5. **Static performance tuning**: how many disks and of what type (SMR or TLC?), firmware, controllers and slots (is the HBA in an x8 slot?), RAID layout and stripe width, multipath, driver and firmware bugs, cache sizes, battery status and I/O resource controls. A very wide parity stripe is a common configuration cause of poor array performance.
6. **Cache tuning**, **resource controls**, **micro-benchmarking**, **scaling**, and **event tracing** as a last resort (it has overhead, and writing the trace to the disk you are tracing creates a feedback loop).

Scaling. Start from the target throughput and IOPS, then compute the number of devices at a target utilisation of about 50%, not at their maximum. Factor in RAID write penalties, then check controllers, transports and CPU cycles per I/O.

### 5. Tools for the block layer

| Tool | Shows | Notes |
|---|---|---|
| **`iostat -xz 1`** | Per-device `r/s w/s rkB/s wkB/s rrqm/s wrqm/s` (merged requests), `r_await w_await await`, `areq-sz`, `aqu-sz`, `%util` | Cheap, the first command to run; `-p ALL` per partition; figures are interval averages |
| **`sar -d -p 1`** | Same counters, with history if `sysstat` is collecting | "What was the disk doing at 03:10?" |
| **PSI**: `cat /proc/pressure/io` | `some`/`full` share of time tasks were stalled on I/O | `full` close to `some` means I/O pressure stalls *all* runnable tasks |
| **`pidstat -d 1`**, **`iotop -oPa`** | Which process does the I/O | `iotop` shows threads |
| **`biolatency`** (BCC/bpftrace) | Histogram of block I/O latency; `-D` per disk | Shows multimodal distributions and outliers; far better than averages |
| **`biosnoop`**, **`biotop`**, **`biostacks`** | One line per I/O; top by process; latency with the stack that initiated the I/O | Event tracing; overhead at high rates |
| **`blktrace` / `blkparse` / `btt`** | Full block-layer event tracing | Heavy; for deep dives |
| **`bpftrace`** | Custom one-liners, e.g. `bpftrace -e 'tracepoint:block:block_rq_issue { @[args->rwbs] = hist(args->bytes); }'` | I/O size distributions per type |
| **`smartctl -a /dev/sdX`**, **`nvme smart-log`** | Drive health: reallocated/pending sectors, CRC errors, wear, media errors, temperature | The first-error early warning; `-d megaraid,N` queries disks behind RAID controllers |
| **`storcli`/`perccli`/`MegaCli`/`arcconf`** | Hardware RAID controller state: virtual drives, patrol reads, consistency checks, battery, rebuild rate | Vendor-specific; a "patrol read" is a background read of all blocks that can affect performance |
| **`/sys/block/DEV/queue/*`**, **`lsblk -t`** | Queue depth, scheduler, rotational, sizes, read-ahead | |
| **Visualisations** | Latency heat maps | Time on x, latency on y, colour = count: reveals bimodality and drifting outliers that a line graph averages away |

Reading `iostat -x`. `rrqm/s` and `wrqm/s` are merged requests per second (adjacent I/Os the block layer combined). `r/s` and `w/s` count completed requests, `rkB/s` and `wkB/s` give throughput, and `areq-sz` is the average request size (small values with high IOPS mean small random I/O). `aqu-sz` is the average queue length, your saturation signal. `r_await` and `w_await` are milliseconds in queue plus service. `%util` is the busy fraction. The old `svctm` field is gone because it was unreliable.

Rules of thumb: for a single HDD, `%util` near 100%, a growing `aqu-sz` and an `await` of tens of milliseconds mean it is saturated. For flash, watch `await` and the `biolatency` percentiles. For arrays, look at the individual members too, since the virtual device can hide a single bad drive.

#### Tuning knobs

- **I/O priority.** `ionice -c 3 -p PID` puts a process in the idle class, suited to backups that must not disturb production. `-c 2 -n 0..7` is best-effort. `-c 1` is real-time and can starve other processes. These work only with schedulers that implement priorities.
- **cgroup I/O control.** cgroup v2 has `io.max` and `io.weight` (systemd: `IOWeight=`, `IOReadBandwidthMax=`, `IOWriteIOPSMax=`), with fixed IOPS or bandwidth caps per device or proportional weights, for example `echo "259:0 rbps=200M wbps=100M" > io.max`. This is how multi-tenant nodes stop one job from taking all of the local disk. A disk bottleneck can turn out to be a limit someone imposed.
- **Queue parameters** in `/sys/block/DEV/queue/`: `scheduler`, `nr_requests`, `read_ahead_kb`, `max_sectors_kb`, `rq_affinity`, `nomerges`. The defaults are generally right for NVMe. Test before and after with the same benchmark.
- **Device settings.** `hdparm` controls the write cache (`-W`) and power management (`-B`, `-S`); several options are marked DANGEROUS, so do not experiment on data disks. Controllers have their own settings: rebuild rate, patrol-read rate, cache flush interval, write-back versus write-through.

Save whatever you choose with udev rules or `tuned` profiles, not with `echo` typed into a shell (chapter 1.10).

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

### Checkpoint questions (20)

<details>
<summary>1. Define PV, VG, PE, and LV, and explain how LVM's user-space tools and the kernel's device mapper divide the work.</summary>

A Physical Volume (`PV`) is a disk or partition with an LVM metadata header. A Volume Group (`VG`) pools one or more PVs and cuts them into Physical Extents (`PE`s, default `4 MiB`). A Logical Volume (`LV`) is a virtual block device carved out of the VG's extents. LVM's user-space tools scan the PVs, read the metadata and work out the extent mappings, then program the kernel's **device mapper** (`/dev/mapper/control`) to route sector requests from `/dev/dm-N` to the physical disks.
</details>

<details>
<summary>2. Why does LVM create `/dev/VG/LV` and `/dev/mapper/VG-LV` symlinks instead of having you mount `/dev/dm-0`, and why are internal dashes doubled?</summary>

The kernel numbers `/dev/dm-N` in activation order, so the numbers can change across reboots. `udev` creates stable symlinks from the VG and LV names. In `/dev/mapper/VG-LV`, hyphens inside the VG or LV name are doubled (`ubuntu--vg-root`), so the single hyphen can only mean the boundary between VG and LV.
</details>

<details>
<summary>3. What is the difference between `lvextend -L +20G` and `lvextend -r -L +20G`, and why is shrinking an LV dangerous?</summary>

`lvextend -L +20G` grows only the block device, so the filesystem keeps its old size and `df` does not change. `-r` (`--resizefs`) also calls `fsadm`, which runs `resize2fs` or `xfs_growfs` to grow the filesystem online. Shrinking is dangerous because reducing the LV before the filesystem slices off live filesystem blocks. XFS cannot be shrunk at all.
</details>

<details>
<summary>4. How do you replace a failing disk in a Volume Group online without downtime, and why must `lvremove` use `VG/LV` with a slash?</summary>

Add the new disk with `sudo vgextend myvg /dev/sdc1`, move every allocated extent off the old disk online with `sudo pvmove /dev/sdb1`, take the old PV out with `sudo vgreduce myvg /dev/sdb1`, then wipe its label with `sudo pvremove /dev/sdb1`. In `lvremove myvg/mylv2` the slash marks the LV. With a space (`lvremove myvg mylv2`), LVM deletes *every* LV in `myvg`.
</details>

<details>
<summary>5. How do classic copy-on-write LVM snapshots and LVM thin pools work, and what happens if either reaches 100% full?</summary>

A classic snapshot copies the original blocks into a fixed-size snapshot area each time the origin LV is written. If that area reaches 100%, the snapshot is permanently invalidated and dropped. A thin pool hands out blocks on demand to over-provisioned thin volumes, and its snapshots are cheap. If the pool's `Data%` or `Meta%` reaches 100% without auto-extension, writes hang or the volumes become corrupt.
</details>

<details>
<summary>6. Read the `dmsetup table` line `myvg-mylv1: 0 20971520 linear 8:33 2048` and name five other device-mapper target types.</summary>

It maps logical sectors `0` through `20,971,519` (`10 GiB`) of `/dev/mapper/myvg-mylv1` in a straight line onto block device `8:33`, starting at sector `2048`. Other targets: `striped`, `raid`, `thin`/`thin-pool`, `crypt` (`dm-crypt`/LUKS), `multipath`, `cache`/`writecache`, `verity` and `error`.
</details>

<details>
<summary>7. How do `dm-crypt` / LUKS and `dm-multipath` fit into the storage stack, and what is the golden rule for multipath + LVM?</summary>

`cryptsetup open` creates an encrypted `/dev/mapper/<name>` device through `dm-crypt`. `multipathd` combines several physical paths that share one storage `WWID` (such as `sdb` and `sdc`) into a single `/dev/mapper/mpathX`. Create filesystems and LVM PVs on `/dev/mapper/mpathX`, never on the component paths, and filter the component paths out in `lvm.conf`.
</details>

<details>
<summary>8. Compare RAID 0, RAID 1, RAID 5, RAID 6, and RAID 10 across capacity, fault tolerance, and small-write I/O penalty.</summary>

RAID 0: `N` drives of capacity, no fault tolerance, `1` I/O per write. RAID 1: one drive of capacity, tolerates `N-1`, `2` I/Os per write (two-way mirror). RAID 5: `N-1` capacity, tolerates `1`, `4` I/Os per small write (read old data, read old parity, write new data, write new parity). RAID 6: `N-2` capacity, tolerates `2`, `6` I/Os per small write. RAID 10: `N/2` capacity, tolerates one drive per mirror pair, `2` I/Os per write.
</details>

<details>
<summary>9. What is the RAID "write hole", why are RAID 5 rebuilds risky on large disks, and why is RAID not a backup?</summary>

The write hole happens when power is lost between the data write and the parity write, leaving the stripe inconsistent. Mitigate it with `--bitmap=internal`, a journal device, or a copy-on-write RAID. On multi-terabyte drives, a degraded RAID 5 rebuild reads every sector of every surviving drive, which can take hours or days and risks a second failure or an unrecoverable read error (`URE`). RAID only protects against drive hardware failure: it copies `rm -rf`, filesystem corruption and ransomware to every disk at once.
</details>

<details>
<summary>10. Write the `mdadm` commands to create a 4-NVMe RAID 0 scratch array, persist it across reboots, and trigger a monthly scrub.</summary>

Create: `sudo mdadm --create /dev/md0 --level=0 --raid-devices=4 --chunk=256K /dev/nvme[1-4]n1`. Persist: append `sudo mdadm --detail --scan` to `/etc/mdadm/mdadm.conf` with `tee -a`, then `sudo update-initramfs -u` (or `sudo dracut -f`), which stops it coming back as `/dev/md127`. Scrub a redundant array such as `md1` with `echo check | sudo tee /sys/block/md1/md/sync_action`, then read `/sys/block/md1/md/mismatch_cnt`.
</details>

<details>
<summary>11. How do NVMe controllers, namespaces, and per-CPU queues work, and why is the `none` I/O scheduler used for NVMe?</summary>

A controller (`/dev/nvme0`) manages one or more namespaces (`/dev/nvme0n1`) over PCIe through up to `64,000` queue pairs, each `64,000` commands deep. Linux's `blk-mq` gives each CPU core its own submission and completion queue pair with dedicated MSI-X interrupts and no shared lock. The drive hardware already arbitrates those deep parallel queues, so `none` skips software reordering and its overhead.
</details>

<details>
<summary>12. Which fields in `sudo nvme smart-log /dev/nvme0` must be monitored across a GPU fleet?</summary>

`critical_warning` (must stay `0`), `media_errors` and `num_err_log_entries` (must stay `0` or at least not keep rising), `percentage_used` (wear against rated TBW or DWPD), `available_spare` against `available_spare_threshold`, `temperature` and the time at warning and critical temperatures (thermal throttling), and `unsafe_shutdowns`.
</details>

<details>
<summary>13. How does NVMe over Fabrics (`NVMe-oF`) work over RDMA or TCP?</summary>

A target exports storage subsystems, each identified by an `NQN` (*NVMe Qualified Name*). The Linux host loads `nvme-rdma` or `nvme-tcp`, discovers subsystems with `sudo nvme discover -t rdma -a 10.0.0.5 -s 4420`, and attaches the remote namespaces as local `/dev/nvmeXnY` block devices with `sudo nvme connect -t rdma -n <NQN> -a 10.0.0.5 -s 4420`. Redundant fabric paths are handled by native NVMe multipath, visible with `nvme list-subsys`.
</details>

<details>
<summary>14. What is the difference between utilization and saturation, and why is `wa` (I/O wait) misleading?</summary>

Utilization (`%util`) is the fraction of time at least one request was on the device. Saturation (`aqu-sz`) is the work queued beyond what the device can service right away. `wa` measures idle CPU time while at least one thread is blocked on disk I/O, and it is misleading because starting an unrelated CPU-bound process makes `wa` drop even though the disk bottleneck has not changed.
</details>

<details>
<summary>15. Why should disk capacity be scaled to a target utilization of `~50%` rather than `100%`, and why check controller/bus limits in the USE method?</summary>

Above about `60%` average utilization, bursty arrivals create queueing delays, and `await` spikes non-linearly as utilization approaches `100%`. Checking the controller's IOPS and throughput ceilings and the PCIe lane widths catches the case where each drive is fine but the HBA or PCIe switch is saturated (an x4 Gen4 link gives about `7 GB/s`, an x4 Gen5 link about `14 GB/s`).
</details>

<details>
<summary>16. Contrast `fio` at `--iodepth=1` versus `--iodepth=64 --numjobs=4`, and explain why `ioping` is safe on live production disks.</summary>

`--iodepth=1` measures the latency of one unloaded request and the IOPS a single synchronous reader gets (about `~80,000`). `--iodepth=64 --numjobs=4` fills the parallel hardware queues and measures peak throughput (about `~1,000,000` IOPS). `ioping -c 10` sends one `4 KiB` probe per second, about `~0.4%` utilization, so it measures live latency without disturbing production jobs.
</details>

<details>
<summary>17. How do `biolatency`, `biosnoop`, `biostacks`, and `blktrace` complement `iostat -xz`?</summary>

`iostat -xz` gives per-second averages, which hide bimodal distributions where cache hits and misses look very different. `biolatency` draws a latency histogram per device, `biosnoop` logs every block I/O with its PID, sector and latency, `biostacks` records the call stack that issued the slow I/Os, and `blktrace` traces queueing, merging and completion inside the block layer.
</details>

<details>
<summary>18. How do you throttle a noisy container's or cgroup's disk bandwidth and IOPS under `cgroup v2`?</summary>

Write per-device major:minor limits to `io.max`, for example `echo "259:0 rbps=200M wbps=100M riops=10000 wiops=5000" > /sys/fs/cgroup/job/io.max`. Or set `IOReadBandwidthMax=`, `IOWriteBandwidthMax=` and `IOWeight=` on the systemd unit or scope.
</details>

<details>
<summary>19. Trace the 8 layers of the AI storage-to-GPU data path and explain how to find why a training job gets `150 MB/s` on a `3.5 GB/s` NVMe.</summary>

The layers: (1) storage media, (2) controller queue, (3) network fabric, (4) client filesystem, (5) page cache, (6) CPU memory and NUMA, (7) PCIe bus, (8) GPU `HBM`. Test from the bottom up: `fio --direct=1` on the raw NVMe, then on a file, then through the data loader. If `fio` reaches `3.5 GB/s` but the job gets `150 MB/s`, the bottleneck is above the disk: small random file reads, too few `DataLoader` workers, a wrong NUMA binding, or CPU-bound JPEG or tokenization decoding.
</details>

<details>
<summary>20. When should you stage datasets and checkpoints onto node-local NVMe RAID 0, and what are the cache-correctness and durability rules?</summary>

Stage datasets locally when shared storage bandwidth or metadata is the bottleneck and the dataset fits on local flash across several epochs. Expect about `~0%` hit rate in epoch 1 and `> 95%` in epochs `2..N`. Stage checkpoints locally to cut the synchronous stall from minutes to seconds, then copy them asynchronously to shared or object storage. Verify checksums before you delete the local copy, and keep at least one older durable checkpoint in case the node dies before the upload finishes.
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

