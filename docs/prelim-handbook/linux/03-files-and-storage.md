---
id: "ph-linux-03"
title: "Files, filesystems and storage"
sidebar_label: "3. Files and storage"
sidebar_position: 3
description: "Paths, inodes and links, disks, partitions, filesystems, mounting, LVM, RAID and NVMe."
---

# Files, filesystems and storage

## Interview quick pass

**Storage path (30–45 sec).** A pathname resolves through dentries to an inode; the inode carries metadata and references data blocks. The VFS provides a common interface over filesystems, which sit above block devices, partitions, device-mapper/LVM or RAID, and physical storage. Mounts attach a filesystem into the namespace. Keep filesystem capacity, inode exhaustion, block-device latency and application-level I/O queues as separate failure domains.

**First checks:** `df -hT` for capacity/filesystem type, `df -i` for inode exhaustion, `du -xhd1` for directory usage, `findmnt`/ `lsblk -f` for mount topology, `iostat -xz 1` for device latency/queueing, and `lsof +L1` for deleted-but-open files.

**Production caution:** before repair, formatting, RAID changes or `fsck`, identify the exact device and confirm it is unmounted or in the correct maintenance state. Never infer that a disk is safe to modify from its Linux device name alone.


## 1.3 Files and the directory hierarchy: paths, links, inodes

### 1. Paths: how you name a file

Your script works in your terminal, then fails when cron runs it from somewhere else. The reason is almost always the path.

Every file or directory on Linux is reached through a **path**: a string of names separated by `/`. There is one tree with a single top, the **root directory**, written `/`. Unlike some other operating systems, there are no drive letters. Additional disks and network filesystems are *attached into the same tree* at chosen directories called mount points. Chapter 1.12 covers mount points in detail.

An **absolute path** starts with `/` and means the same thing everywhere, such as `/home/alice/project/train.py`. A **relative path** does not start with `/`. The system reads it from the **current working directory** (`pwd`) of the process, so `project/train.py` depends on where the process started. Picture two people in different rooms both saying "the file on my desk": each means a different file, and both are correct.

Relative paths are convenient at a prompt. They are also a classic source of script bugs, because the working directory is whatever the caller happened to be in. Cron jobs, systemd services, Slurm jobs and containers each start in a different directory. Automation should therefore use absolute paths, or `cd` explicitly first.

The name `.` means "this directory", and `..` means "the parent directory". The root's parent is itself. The `~` is shell shorthand for your home directory. The shell expands it, and the kernel never sees a tilde. Chapter 1.2 explains that step.

An example makes the dots clear. Suppose you are working in `/usr/lib`. Then `..` refers to `/usr`, and `../bin` refers to `/usr/bin`. The path `.` is still `/usr/lib`, so `./X11` means `/usr/lib/X11`. Most commands use the current directory when a path does not begin with `/`, so `X11` alone works just as well as `./X11`.

Names are **case-sensitive**, so `Data` and `data` are two different names. A name may contain almost any character except `/` and the NUL byte. Names are just bytes, and Linux imposes no encoding and no file-extension meaning. A file called `train.py` is not special because of `.py`, because the extension is only a convention for humans and tools.

Two helpful commands work with paths. `realpath path` prints the absolute path with every symlink resolved. `basename` and `dirname` split a path into its last component and its directory prefix. When a script reports a strange name, run `realpath` on it before you doubt your eyes.

Before you put a script into cron or Slurm, switch every path in it to an absolute one.

### 2. The standard layout: where things live

You log into an unfamiliar GPU node and someone asks where the Slurm configuration lives. You could search the whole disk and hope. You could also learn the layout once and know the answer on every machine you ever touch. That is what the standard behind this section gives you.

The Filesystem Hierarchy Standard, or FHS, describes where each directory of a Linux system belongs. The Linux Foundation maintains it at `https://refspecs.linuxfoundation.org/fhs.shtml`. You now know how to examine files, change directories and read manual pages, so you are ready to explore the system. The FHS tells you where to look before you search.

The table below gives the purpose of each directory. The last column shows what you will find on an AI node.

| Directory | Purpose | What you will find on an AI node |
|---|---|---|
| `/` | root of the whole tree | |
| `/bin`, `/sbin`, `/lib`, `/lib64` | essential commands and libraries; on modern distributions these are **symbolic links** into `/usr` | |
| `/usr` | the bulk of installed software, read-mostly | `/usr/bin` commands, `/usr/lib` libraries, `/usr/share` data and docs, `/usr/local` software you installed yourself, `/usr/src` kernel and driver sources |
| `/etc` | **system-wide configuration** (plain text) | `slurm/slurm.conf`, `ssh/sshd_config`, `fstab`, `hosts`, `docker/`, `kubernetes/`, `systemd/system/` |
| `/var` | **variable** data that changes while the system runs | `/var/log` logs, `/var/lib` application state (`docker`, `kubelet`, `containerd`), `/var/spool` queues (`slurmd`), `/var/cache` caches |
| `/home` | users' personal files | code, notebooks, SSH keys; often on a shared filesystem in a cluster |
| `/root` | the superuser's home | |
| `/tmp` | temporary files, may be cleared at boot or periodically | scratch space; usually small and shared |
| `/run` | runtime data since boot (an in-memory filesystem) | PID files, sockets (`/run/munge`, `/run/containerd`) |
| `/dev` | device files | `nvidia0`, `nvme0n1`, `null`, `zero`, `tty`, `shm/` |
| `/proc` | a **virtual** filesystem: the kernel's view of processes and system state | `/proc/cpuinfo`, `/proc/meminfo`, `/proc/<pid>/`, `/proc/driver/nvidia/` |
| `/sys` | a **virtual** filesystem exposing devices, drivers and kernel settings | `/sys/class/infiniband/`, `/sys/class/net/`, `/sys/fs/cgroup/`, `/sys/bus/pci/` |
| `/boot` | what is needed to start the machine | the kernel image (`vmlinuz-*`), initramfs, bootloader files |
| `/opt` | self-contained third-party software | vendor tools, sometimes CUDA or NVIDIA utilities |
| `/mnt`, `/media` | places to mount filesystems temporarily or removable media | |
| `/srv` | data served by this system (rarely used) | |
| `/lost+found` | recovered file fragments after a filesystem check (on ext filesystems) | |

Read the last column as the link between the map and the machine you run. `/etc` holds plain-text configuration, while `/var` holds data that changes as the system runs. One entry in the middle of the table deserves a plain-words gloss now. A **symbolic link** is a small file whose content is a path to something else, and section 5 takes that idea apart properly. A **virtual** filesystem is the other one to hold on to: the kernel builds it in memory as you read it, instead of storing it on a disk.

Three practical notes help you read the table.

**Merged usr.** On current Debian, Ubuntu, Rocky and RHEL, `/bin` is a symlink to `/usr/bin`, and the same holds for `/sbin` and `/lib`. So `/bin/ls` and `/usr/bin/ls` are the same file. Older documentation that tells them apart is out of date, and this is one of the first things to unlearn.

**`/proc` and `/sys` are not on disk.** The kernel generates them on demand, which is the "everything is a file" idea in its purest form. Reading `/proc/meminfo` runs kernel code and returns text. Writing to many files under `/sys` or `/proc/sys` changes live kernel settings, as `sysctl` does in chapter 1.22. Because they take no disk space, a stray write is the real risk. Be careful in them, since a write can change how the system behaves, and it does so at once.

**`/usr/local` and `/opt` are for local software.** Package updates therefore do not overwrite your work. NVIDIA's CUDA toolkit, for example, installs into a versioned directory such as `/usr/local/cuda-12.4`. It also creates a symlink, `/usr/local/cuda`, that points at the default version. Switching CUDA versions is just repointing that link, as section 5 shows.

Some directories cause more confusion than others, so the paragraphs below look at them in more detail.

`/bin` holds ready-to-run programs, including most basic commands such as `ls` and `cp`. Most are compiled binaries, though some are shell scripts. `/sbin` holds system-administration programs, such as `fdisk`, `iptables` and `reboot`. Regular users often do not have the `sbin` directories in their command path, and many of these tools only work as root. So when a tool exists on the machine but your shell cannot find it, check the path before you reinstall anything.

Libraries are code that executables share, and they come in two kinds. Static libraries are linked into a program at build time. Shared libraries, the `.so` files, are loaded at run time. `/lib` should contain only shared libraries. Other `lib` directories, such as `/usr/lib`, hold both kinds plus auxiliary files. Chapter 1.11 explains shared libraries.

`/tmp` is for small temporary files you do not care about. Any user may create files there, but cannot touch each other's files. Most distributions clear it at boot, and some delete old files periodically. So never keep anything important in `/tmp`. Do not let it fill up either, because its space is often shared with something critical, such as the root filesystem. `/var/tmp` is similar, but it is not wiped at boot.

`/run` holds runtime data since boot: PID files, sockets, status records and logging state. A socket here is not a network port; it is a mailbox two local programs use to talk. On older systems this lived in `/var/run`, which is now normally a symlink to `/run`.

`/usr` is pronounced "user", but it is not for individual users' personal files. It holds the bulk of the installed user-space software, and its subdirectories mirror the root, such as `/usr/bin`, `/usr/sbin` and `/usr/lib`. Three more subdirectories matter, as laid out in *How Linux Works* Section 2.19. First, `/usr/include` holds header files (`.h`) used by the C compiler. Second, `/usr/local` is where administrators install their own software, and it mirrors `/` and `/usr`, with `/usr/local/bin` and `/usr/local/lib`. Third, `/usr/share` holds architecture-independent data, such as `man`, `info`, `dict` and `doc` directories, that works on other kinds of Unix machines with no loss of functionality.

The `/usr/share` directory has a history worth knowing. Long ago, networks of machines shared this directory from one file server. Today that is rare, because disk space is no longer a tight limit on contemporary systems. You will still find `man`, `info` and `doc` subdirectories here, because this layout is an easily understood convention. The root directory also stays small for a historic reason: early systems kept its space requirements low, so most of the system lives under `/usr`.

`/var` is the "variable" directory, where programs record information that changes over time. That includes logs, caches, queues, user-tracking data and spool files. The rule of thumb is simple: if the content changes while the machine runs, it probably lives here.

`/boot` holds only the files for the very first stage of startup: the kernel and the boot loader files. It does not hold information about how services start. `/media` is the usual attachment point for removable media. `/opt` may hold additional third-party software.

The kernel is a binary file, normally `/boot/vmlinuz-<version>`. Historically it was `/vmlinuz`. The boot loader loads it into memory and starts it, and the running system no longer uses that file afterwards. Loadable kernel modules, which the kernel loads and unloads on demand as chapter 1.1 describes, live under `/lib/modules/<kernel version>/`. The GPU driver is one of them. Because of that path, a module built for one kernel version is not found under another.

When you meet a path you do not recognise, check the layout before you search. `man hier` or `man 7 hier` describes it on your system.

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

Use this table to decode that first character.

| Char | Type | Meaning |
|---|---|---|
| `-` | regular file | bytes: text, a program, an image, a checkpoint |
| `d` | directory | a file that lists other names |
| `l` | symbolic link | a small file that contains another path |
| `c` | character device | stream-oriented device (terminals, `/dev/null`, `/dev/nvidia0`) |
| `b` | block device | storage-style device with addressable blocks (disks, partitions) |
| `s` | socket | an endpoint for local inter-process communication |
| `p` | named pipe (FIFO) | a pipe that has a name in the filesystem |

The rest of a long listing has more columns. The nine **permission** characters, such as `rwxr-xr-x`, come next, and chapter 1.6 explains them. Then come the **link count**, the **owner** and the **group**. The **size** follows in bytes, or as major and minor driver numbers for devices. Last come the **modification time** and the **name**, which shows `-> target` for symlinks.

When a name does not tell you enough, use `file`. It identifies a file from its *contents*, not its name. It looks for characteristic starting bytes called magic numbers. That makes it the right first step with an unknown file: `file model.bin`, `file /usr/bin/python3`, and `file run.sh`, which also reports CRLF line endings. A name is a label someone chose. The contents are what the machine must actually deal with.

Make `file` your first step with any unknown file.

#### Reading a long listing column by column

A long listing packs a lot into each line, so it helps to know what each column answers. Think of each line as a short sentence about one file. Here is a home directory from a typical Linux system, with the `total` line at the top.

```
$ ls -l
total 3616
-rw-r--r-- 1 juser users 3804 May 28 10:40 abusive.c
-rw-r--r-- 1 juser users 4165 Aug 13 10:01 battery.zip
-rw-r--r-- 1 juser users 131219 Aug 13 10:33 beav_1.40-13.tar.gz
-rw-r--r-- 1 juser users 6255 May 20 14:34 country.c
drwxr-xr-x 2 juser users 4096 Jul 17 20:00 cs335
-rwxr-xr-x 1 juser users 7108 Jun 16 13:05 dhry
-rw-r--r-- 1 juser users 11309 Aug 13 10:26 dhry.c
-rw-r--r-- 1 juser users 56 Jul 9 15:30 doit
drwxr-xr-x 6 juser users 4096 Feb 20 13:51 dw
drwxr-xr-x 3 juser users 4096 Jul 1 16:05 hough-stuff
```

Column 3 is the owner of the file, here `juser`. Column 4 is the group, here `users`. Column 5 is the file size in bytes, and the modification date and time sit between that size and the file name. Column 2 counts hard links, which section 4 explains. Column 1 holds the file type and the permissions, which chapter 1.6 covers.

Use `ls -F` when you want a quick hint about each name's type. It appends a mark to each name, so directories and executables stand out at a glance. Once you can read these columns, a directory listing tells you most of what you need before you open anything.

### 4. Inodes: what a file really is


Here are two puzzles you will meet in your first month. You rename a file that is huge, and the command returns at once. You delete a file that a program still has open, and the disk can stay full. Both behaviours come from the inode.

A file in Linux is not its name. For every file, the filesystem keeps an object called an **inode**, short for index node. Think of the inode as the file's record card, kept by the filesystem rather than by the name. The inode holds everything about the file except its name and its data:

- The file type and permission bits.
- The owner and group IDs.
- The size, and the timestamps covered in section 6.
- The **link count**: how many names point at this inode.
- Where the data blocks live on the device.

A **directory** is a special file that holds a simple table. Each entry maps a name to an inode number, and that is all a directory is: a list of names with the inode numbers they lead to. When you open `/home/alice/train.py`, the kernel walks the path one component at a time. It looks up `home` in the root directory's table to get an inode. It then looks up `alice` in that table, and then `train.py`. The last lookup leads to the file's own inode and data blocks.

You can look at the inode yourself with these commands. The `ls -li` output shows the inode number in its first column.

```bash
ls -li ~/project            # first column is the inode number
stat train.py               # all of the inode's metadata, in readable form
df -i /home                 # inode usage per filesystem (not just bytes!)
```

Once you have the picture, several behaviours that look arbitrary start to make sense.

Renaming a file within one filesystem is instant, whatever its size. Only the directory table entry changes, and the data blocks never move. Moving a file across filesystems is slower, because the data must be copied and the original then deleted.

Deleting a file removes a name, not data. The `rm` command calls `unlink`, which removes the entry and decrements the inode's link count. The data is freed only when the link count reaches zero and no process still has the file open. A running program can keep using a deleted file, which section 8 covers as failure mode 4.

A filesystem has two independent capacities: bytes of data blocks, and a number of inodes. Creating millions of tiny files can use up the inodes while plenty of bytes stay free. The result is "No space left on device" on a disk that looks half empty. Datasets of small images or text shards make this a real AI-infrastructure concern, and section 8 covers it as failure mode 1.

A file can have several names, and that is what hard links are. A freshly created empty directory starts with a link count of `2`. One count is for its name in its parent directory, and the other is for the `.` entry inside itself. Each subdirectory you create inside it adds `1` to the parent's link count, because the child contains a `..` entry pointing back to the parent's inode. Worked example: a directory with five subdirectories has a link count of 2 + 5 = 7. Notice what `ls -ld` shows for a directory's link count on your own system, and check the arithmetic against this rule.

When a write fails even though the free space looks fine, check the inode usage with `df -i` before you look anywhere else.

### 5. Links: hard and symbolic

![Inodes, hard links, symlinks, file types, ls -l fields and stat](/img/linux-prelims/16-paths-links-inodes.jpg)

*Figure: inodes, path lookup, hard links versus symlinks, file types, ls -l and stat fields, and troubleshooting.*

Two names can point at the same file, or one name can point at another name. Picture the record card from section 4, because the two kinds of link are easy to tell apart in that picture. A hard link is a second label on the same card. A symbolic link is a note in a drawer that says where to find the card. Which one you choose decides what happens when you delete or move things later.

#### Hard links

A **hard link** is simply another directory entry pointing at the same inode. After `ln a.txt b.txt`, both names are equal. The link count is 2. Editing through either name changes the one set of underlying data blocks. Deleting one name leaves the file intact under the other, and there is no "original".

The lines below were not run on live hardware, so run them on a Linux machine and check the output yourself.

```bash
echo hello > a.txt
ln a.txt b.txt              # hard link: same inode
ls -li a.txt b.txt          # identical inode numbers, link count 2
rm a.txt; cat b.txt         # still prints hello
```

Hard links have three limits, and each one follows from the inode model. First, they cannot cross filesystems. Inode numbers are unique only within one filesystem, so linking across mount points fails with Invalid cross-device link (`EXDEV`). Second, by default they cannot point to directories. The exception is the `.` and `..` entries, which the filesystem manages itself to prevent directory-tree loops. Third, they need a Unix-style filesystem that keeps directory entries separate from inodes.

The third limit deserves a picture. You cannot use `ln` to make a hard link on a mounted VFAT (vfat or msdos) filesystem. VFAT was designed for Windows, and it stores file metadata inside the directory entry instead of in a separate inode table. With no inode table, there is no separate record card to give a second label.

Hard links are widely used for space-efficient deduplication, with tools such as `rsnapshot` and `rsync --link-dest`, and inside container and package stores. One copy of the data, many names, and no extra bytes spent.

#### Symbolic (soft) links

A **symbolic link**, or symlink, is a tiny file of type `l`. Its content is a path, and the system resolves that path each time you use the link. Think of it as a signpost rather than a copy: the sign is cheap, and it is only useful while the place it names still exists. It can point anywhere: to another directory, to another filesystem, or even to a path that does not exist.

```bash
ln -s /usr/local/cuda-12.4 /usr/local/cuda     # needs root; "latest version" pointer
ls -l /usr/local/cuda                          # cuda -> /usr/local/cuda-12.4
readlink -f /usr/local/cuda                    # the final target, fully resolved
```

A symlink to a missing target is a **dangling link**. `ls -l` still shows it, but opening it fails with "No such file or directory". A signpost to a demolished building, in other words, and it still stands there looking helpful. Relative targets are read relative to the link's own directory, not your current directory. That is why moving a relative symlink often breaks it. Symlinks are cheap, and Linux uses them everywhere: `/usr/bin/python3 -> python3.12`, the `/lib` merge, `latest` pointers for checkpoints and releases, and CUDA version switching.

A few pitfalls catch everyone once, so learn them here rather than in production. Argument order matters. `ln -s TARGET LINKNAME` puts the target first, as in `ln -s /usr/local/cuda-12.4 /usr/local/cuda`. If you reverse the arguments and `LINKNAME` is an existing directory, `ln` quietly creates a link inside that directory, named after the target. Unless you used a full path, that new link points at itself. So if a symlink to a directory misbehaves, look inside the directory for stray links.

Forgetting `-s` creates a hard link instead. Hard links are subtler, so avoid them until you are comfortable with inodes. Chained links, where one link points at another, are legal but a nuisance to trace. `readlink -f` follows the whole chain and tells you where you actually land.

You cannot tell from its name whether a link points to a file or to a directory. You only find out by following it. So you can easily edit what you believe is a private copy when it is really a link to the original. A dangling link is confusing for a similar reason: `ls` shows it, yet other programs report that the name does not exist.

The reasons to use symlinks anyway are practical. A program often expects a file or directory at a fixed path, and you cannot change the program. You also do not want a second copy. Symlinks let you reorganise or switch versions with one command, and the program never notices.

The table compares the two kinds side by side.

| | Hard link | Symbolic link |
|---|---|---|
| Is | another name for the same inode | a separate small file containing a path |
| Across filesystems | no | yes |
| To directories | no (normally) | yes |
| If the original is deleted | still works | becomes dangling |
| Shows in `ls -l` as | an ordinary file with link count above 1 | `l`, with `->` target |
| Typical use | backups, deduplication | version pointers, convenience paths |

Notice the row for a deleted original, because it decides most real incidents. A hard link still works, while a symlink becomes dangling.

### 6. Timestamps

You ask what changed recently, and Linux gives you three different answers depending on which time you read. That is not a trick. Every inode records three times, and `stat` shows all of them.

| Name | Abbrev. | Changes when | Shown by |
|---|---|---|---|
| Modification time | mtime | the **contents** are written | `ls -l`, `ls -lt` |
| Change time | ctime | the **inode** changes: permissions, owner, link count, or content | `ls -lc`, `stat` |
| Access time | atime | the file is **read** (subject to a mount option, below) | `ls -lu`, `stat` |

The modification time moves when the contents are written. The change time moves when the inode changes, through permissions, owner, link count or content. The access time moves when the file is read, subject to a mount option described below.

Two details trip people up. The change time is not the creation time, which is a common mistake. Modern filesystems may record a creation (birth) time, which `stat` shows when available. Linux mounts filesystems with `relatime` by default to limit write overhead, so atime updates only occasionally. Do not rely on it to find unread data.

For testing, `touch -d "2026-01-01 12:00" file` sets the mtime and the atime. You cannot set the ctime that way. These times drive `find -mtime`, the rebuild decisions of `make`, the change detection of `rsync`, and backup tools. So they are not trivia: a wrong idea of `mtime` produces a wrong rebuild.

Decide which of the three times you actually mean before you search for recent changes.

### 7. Names, extensions and finding things

A job fails because it cannot find a config file. You know the file exists somewhere on this node, and you have no idea where. You will search for files far more often than you create them, so it pays to know the tools and to keep names you can trust.

Linux does not care about extensions, but tools and humans do. Stick to lowercase letters, digits, `-`, `_` and `.`. Avoid spaces and leading dashes, and never put a newline in a name. A name that starts with `.` is hidden from plain `ls`, which needs `ls -a` to show it, and from the `*` glob. Common conventions include `.sh` for scripts, `.py` for Python, `.conf`, `.cfg`, `.ini` and `.yaml` for configuration, `.log` for logs, `.tar.gz` for archives, `.so` for shared libraries, `.service` for systemd units, and `.pt` or `.safetensors` for model weights. Executability comes from the permission bit and a `#!` first line, not from the extension. Chapter 1.9 covers that.

On macOS the default filesystem, APFS, is case-insensitive, while Linux is case-sensitive. So `Model.pt` and `model.pt` collide on a Mac, but they are two files on a server. That difference is a frequent source of "works on my laptop" bugs.

#### `find`: search by properties

`find` walks a directory tree and tests each file against the conditions you give it. Think of it as a filter you describe in words: start here, keep regular files, match this name, act on what is left. It is the most important file-search tool you have.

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

Quote your patterns, such as `'*.log'`, so the shell does not expand them first. Chapter 1.2 explains why. Tests combine with an implicit AND, so each added condition narrows the list. Use `-o` for OR, and `\(... \)` for grouping. Always run a `find` without `-delete` first, and read the list it prints.

Learn the basic form until it is automatic: `find DIR -name 'PATTERN' -print`. `DIR` is where to start. `-name` matches the file name against a pattern, and `-print` prints each match. GNU `find` prints by default when no action is given, though older versions require `-print`. The pattern is single-quoted because `find`, not the shell, must interpret the `*` and `?`. Unquoted, the shell would expand the pattern against the current directory first. Reach for `-exec`, `-delete` and the other actions only once the basic form is second nature, because an action applied to the wrong set of files is how data gets lost.

#### `locate`: search by name in an index

`locate name` searches a prebuilt database of all file names. The `updatedb` command builds that database, usually nightly, so the search is instant. The cost is that the index may be **stale**: new files are missing, and deleted files still appear. Use `locate` to answer "where is that config file?". Use `find` when you need the current truth or property tests. Some systems install `plocate` or `mlocate` as the implementation.

Think of the difference as a library catalogue versus walking the shelves. The catalogue answers in a second, but someone has to update it. Walking the shelves always tells the truth, and it takes as long as the shelves are long.

#### Where is that command?

`type -a cmd`, `command -v cmd`, `which cmd` and `whereis cmd` answer the question "which file runs when I type this?" The `whereis` command also shows the source and man page locations. Chapter 1.2 covers the shell side of this.

Before you search the whole disk, check whether a `find` with a simple `-name` test answers your question.

### How it fails

Most filesystem failures look like something other than a filesystem problem. That is what makes them expensive, because an hour goes by while you look in the wrong place. Each failure below gives you the symptom you see, the cause behind it, how to confirm the cause, and the fix.

#### 1. "No space left on device" but `df -h` shows free space

**Symptom:** writes fail with ENOSPC, yet `df -h` shows free space. You may be sure the disk has room, and that is the trap. **Cause:** the filesystem ran out of **inodes**, not bytes. That is typically millions of tiny files. Or a per-user or project quota has been reached, or a container's writable layer is full. **Diagnose:** run `df -h` **and** `df -i` on the path. Then run `find /dir -xdev -type f | wc -l`, and `quota -s` where quotas are used. **Fix:** delete or pack the small files. Or recreate the filesystem with more inodes, using `mkfs.ext4 -N`, or choose a different filesystem such as XFS, which allocates inodes dynamically. You can also move the data. **Prevention:** shard your datasets.

#### 2. A dangling symlink: `latest -> checkpoints/step_900` but the directory was cleaned

**Symptom:** `cat latest/model.pt` prints "No such file or directory", even though `ls -l latest` shows the link. **Diagnose:** start by asking where the link points. Run `readlink latest`, then `ls -l $(readlink -f latest)`. To list every broken symlink in a tree, run `find . -xtype l`. **Fix:** repoint the link. Make your retention scripts update the link before they delete its target. Relative link targets move with their link's location, so test after you move directories.

#### 3. "Invalid cross-device link" when hard-linking or renaming

**Symptom:** `ln` or `mv` fails with EXDEV. Or a tool that renames files to publish them suddenly copies everything and runs slowly. **Cause:** the source and destination sit on different filesystems. That can happen at a mount boundary, on a different volume, or in an overlay. Inode links and atomic rename are impossible across filesystems. **Diagnose:** run `df path1 path2`, or `stat -c %d path` to see the device number. **Fix:** write the temporary file on the same filesystem as the final path. You can also use symlinks instead of hard links, or accept a copy.

#### 4. The disk is full, but `du` cannot find the files: deleted but still open

**Symptom:** `df` shows 95% used, but `du -sh /*` totals much less. **Cause:** a large log or temporary file was deleted while a process still had it open. The data is kept until that process closes the file or exits. The name is gone, but the space is not. **Diagnose:** run `sudo lsof +L1`, which lists open files with a link count below 1. Or run `ls -l /proc/<pid>/fd | grep deleted`. **Fix:** restart the process, or signal it to reopen its log. `logrotate` with `copytruncate` or `postrotate` handles this properly. You can also truncate the file through its descriptor with `: > /proc/<pid>/fd/<n>`.

#### 5. An archive overwrote system files or exploded the working directory

**Symptom:** after `sudo tar -xf x.tar`, strange files appear in the current directory, or `/etc` has changed. **Cause:** the archive was a tarbomb, it held absolute paths, or root restored its archived ownership. **Diagnose:** run `tar -tf x.tar | head -50`, or `tar -tf x.tar | awk -F/ '{print $1}' | sort -u`. **Fix:** always list first. Extract with `-C` into an empty directory as a normal user. Use `--no-same-owner` and `--no-same-permissions` when you do not want the archive to set them.

#### 6. `ls` or a job takes forever in a directory with millions of entries

**Symptom:** listing or globbing a dataset directory hangs, and `rm *` says "Argument list too long". **Cause:** large directories are slow to read and sort. On network filesystems, every entry may cost a metadata round trip. A glob also expands into one huge command. **Diagnose:** `ls -f dir | wc -l` is much faster, because it skips sorting. `strace -c ls dir` shows the system call counts. **Fix:** avoid listing the directory. Use `find -print0 | xargs -0`. Split the data across subdirectories, for example by sharding on a hash prefix such as `aa/bb/file`. Or use shards instead of loose files.

When a disk looks full, check inodes and deleted-but-open files before you delete anything.

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between an absolute path and a relative path, and why do automation scripts prefer absolute paths?</summary>

An absolute path starts at `/` and reaches the same file wherever the caller is. A relative path starts from the process's current working directory (`pwd`). Cron, systemd, Slurm and containers start in different directories, so scripts use absolute paths or an explicit `cd`.
</details>

<details>
<summary>2. Where in the Filesystem Hierarchy Standard (FHS) do you look for service configs, logs, runtime sockets, device nodes, the kernel image, and loadable kernel modules?</summary>

System configuration lives in `/etc`, and logs live in `/var/log`. Runtime sockets and PID files live in `/run`, and device nodes live in `/dev`. The kernel image, `/boot/vmlinuz-*`, sits in `/boot`. Loadable kernel modules (`.ko`) live in `/lib/modules/<kernel-version>/`.
</details>

<details>
<summary>3. What is the difference between `/usr/include`, `/usr/local`, and `/usr/share`?</summary>

`/usr/include` holds the C compiler's header files (`.h`). `/usr/local` holds software that the system administrator installs locally. It mirrors `/` and `/usr` with `/usr/local/bin` and `/usr/local/lib`, and it also holds versioned toolkits such as `/usr/local/cuda`. `/usr/share` holds architecture-independent shared files, such as `man`, `info`, `dict` and `doc`.
</details>

<details>
<summary>4. What does "merged usr" mean on modern Debian, Ubuntu, Rocky, and RHEL systems?</summary>

On modern distributions, `/bin`, `/sbin`, `/lib` and `/lib64` are symbolic links. They point to `/usr/bin`, `/usr/sbin`, `/usr/lib` and `/usr/lib64`. So `/bin/ls` and `/usr/bin/ls` resolve to the same binary.
</details>

<details>
<summary>5. What are `/proc` and `/sys`, do they consume disk space, and why does `/proc/cpuinfo` show size 0 in `ls -l`?</summary>

`/proc` and `/sys` are virtual filesystems, which the kernel generates in RAM on demand. `/proc` exposes processes and kernel state, and `/sys` exposes devices, drivers and kernel objects. They use no disk blocks. `/proc/cpuinfo` shows size 0 in `stat` because the kernel generates its text only when you read it.
</details>

<details>
<summary>6. What do the seven file-type characters (`-`, `d`, `l`, `c`, `b`, `s`, `p`) at the start of an `ls -l` line mean?</summary>

`-` is a regular file, and `d` is a directory. `l` is a symbolic link, and `c` is a character device, such as `/dev/null` or `/dev/nvidia0`. `b` is a block device, such as `/dev/nvme0n1`. `s` is a local domain socket, and `p` is a named pipe (FIFO).
</details>

<details>
<summary>7. How does the `file` command identify a file's type if Linux ignores file extensions?</summary>

`file` reads the file's actual content. It checks magic numbers, which are characteristic bytes at the start of a file, such as ELF headers or `#!` shebangs. It also checks the text encoding and line endings. It does not trust the filename suffix.
</details>

<details>
<summary>8. What is an inode, and what two crucial pieces of information are NOT stored inside the inode itself?</summary>

An inode, short for index node, is the metadata record for a file. It stores the file type, permissions, owner UID, group GID, byte size, timestamps (`atime`, `mtime`, `ctime`), link count, and pointers to data blocks. It does not store the file's **name**, which lives in a directory table. It also does not store the file's **payload bytes**, which live in data blocks.
</details>

<details>
<summary>9. What does a directory actually contain on disk, and how does the kernel resolve `/home/alice/a.txt` or `/home/alice/train.py`?</summary>

A directory is a special file containing a table of `(filename -> inode_number)` mappings. To open `/home/alice/a.txt` or `/home/alice/train.py`, the kernel reads the inode of the root directory `/` and looks up `home`. It then reads the table in `/home` to look up `alice`. Finally, it reads the table in `/home/alice` to find the inode number of `a.txt` or `train.py`.
</details>

<details>
<summary>10. Why does an empty directory have a link count of `2`, and why does adding 5 subdirectories raise its link count to `7`?</summary>

An empty directory has two hard links to its inode. One is its entry in the parent directory, and the other is its own `.` entry, so `1 + 1 = 2`. Each subdirectory contains a `..` entry that points back to the parent's inode. That adds `1` per subdirectory, so five subdirectories give `2 + 5 = 7`.
</details>

<details>
<summary>11. Why is renaming a 100 GB checkpoint file within the same filesystem instant, whereas moving it across mount points takes minutes?</summary>

Within one filesystem, `mv` only updates the directory table entry, so the new name points at the same inode. The 100 GB of data blocks never move, which is why the rename is instant. Across filesystems, inode numbers cannot be shared. So `mv` must copy all 100 GB of data blocks to the destination device, and then unlink the source.
</details>

<details>
<summary>12. What happens when you `rm` a file that a running process still has open, and how do you find and reclaim that space?</summary>

`rm` calls `unlink()`. That removes the directory entry and drops `link_count` to `0`. The kernel does not free the data blocks until `open_fd_count` also reaches `0`. When you need to find these files, use `sudo lsof +L1` or `ls -l /proc/<pid>/fd | grep deleted`. To free the space, restart or signal the process, or truncate `/proc/<pid>/fd/<n>`.
</details>

<details>
<summary>13. Compare hard links and symbolic links across four operational properties.</summary>

A hard link is a second directory entry for the same inode. It cannot cross filesystems (`EXDEV`), it cannot point to directories, and it keeps the data alive if the original name is deleted. A symbolic link is a separate small file of type `l` that stores a path. It can cross filesystems and point to directories. It becomes dangling if its target is deleted.
</details>

<details>
<summary>14. Why can't you create a hard link (`ln`) on a mounted VFAT (vfat / msdos) USB drive?</summary>

Traditional Unix filesystems such as ext4 and XFS keep directory entries separate from an inode table, so several entries can refer to one inode. VFAT was designed for MS-DOS and Windows. It stores the file's metadata inside the directory entry, with no separate inode table, so `ln` cannot make a hard link there.
</details>

<details>
<summary>15. How do you update a `latest` checkpoint symlink atomically so reader processes never see a missing or half-updated link?</summary>

Create a temporary symlink that points to the new target, then rename it over the existing symlink on the same filesystem. Rename is atomic, so you never give your readers a missing link: `ln -sfn checkpoints/step_001000 latest.tmp && mv -T latest.tmp latest`.
</details>

<details>
<summary>16. What do `mtime`, `ctime`, and `atime` record, and which one changes when you run `chmod 600 f1`?</summary>

`mtime` records when the file's content bytes were last written. `ctime` records when the inode metadata last changed, such as permissions, ownership, link count, or content size. `atime` records when the file was last read, and `relatime` throttles how often it updates. Running `chmod 600 f1` changes only `ctime`.
</details>

<details>
<summary>17. Why can a disk fail with No space left on device (`ENOSPC`) when `df -h` shows 40% free space, and how do you verify it?</summary>

Every ext4 filesystem has a fixed number of inodes alongside its data blocks. Millions of small dataset files can use up every inode while the data blocks remain half empty. When you verify it, run `df -i`, and check `quota -s` for user or project quotas.
</details>

<details>
<summary>18. Why must you quote the pattern in `find /var/log -type f -name '*.log'`, and what is the difference between `-exec gzip {} \;` and `-exec gzip {} +`?</summary>

Quoting `'*.log'` stops the shell from expanding the wildcard against the current working directory before `find` starts. `-exec ... \;` starts a separate `gzip` process for every file it finds. `-exec ... +` packs many filenames into each `gzip` call, the way `xargs` does.
</details>

<details>
<summary>19. Why should you always run `tar -tf` before `tar -xf`, and what is a "tarbomb"?</summary>

`tar -tf` lists the archive's table of contents, and it verifies readability, without writing anything to disk. The listing reveals dangerous leading `/` or `..` paths, and it shows whether the archive lacks a single top-level directory. The second case is a "tarbomb", which scatters hundreds of files directly into your current working directory. When you extract an untrusted archive, use a fresh directory and `-C`.
</details>

<details>
<summary>20. Why does Docker's default `/dev/shm` size (`64 MB`) break multi-worker PyTorch `DataLoader` jobs, and how is it fixed?</summary>

`/dev/shm` is an in-memory tmpfs used for POSIX shared-memory IPC between PyTorch `DataLoader` worker processes and NCCL. When batch tensors exceed Docker's `64 MB` default, workers crash with Bus error (`SIGBUS`) or `ENOSPC`. Fix it by passing `--shm-size=16g`, or by mounting a memory-backed `emptyDir` at `/dev/shm` in Kubernetes.
</details>

## 1.12 Disks, partitions and filesystems

### 1. The storage stack in one picture


Suppose a training job reads its dataset slowly, while the same read on another node flies. No error message points anywhere. The place to start is the path between the application and the disk. Every `read()` or `write()` call passes through many layers. Each layer can cache, reorder, merge, delay or fail the request. That is why "the disk is fine" and "the application is slow" can both be true.

Three principles carry through the rest of the chapter.

1. **Filesystem latency is what applications feel.** The application waits for the filesystem, which uses caching and buffering to hide the disk. Statistics collected at the disk alone can mislead you. Background flushing looks like bursts of slow disk I/O, even though no application is waiting. A cache hit never reaches the disk at all.
2. **Every layer changes the I/O.** The disk sees *physical* I/O, while the application issued *logical* I/O. The two differ in size, count and timing (section 9).
3. **The bottleneck is rarely visible from the system call.** A `read()` that takes 400 ms tells you nothing about the cause. It could be an overloaded NVMe drive, a hung NFS server or a cold cache. You must look underneath the VFS.

Before you blame the disk, decide which layer your measurements can actually see.

### 2. Disks and their behaviour

![Disks and their behaviour, and creating filesystems](/img/linux-prelims/41a-disks-mkfs.jpg)

*Figure: HDD, SSD and NVMe behaviour, mkfs, UUIDs and labels.*

Before you plan anything, look at what kind of disk you have, because the disk type decides how your data behaves under load. An archive you append to once a week and a dataset many jobs read at once ask very different things of storage. Each type has its own strengths and weaknesses, so read both columns of the table below.

#### Disk types

| Type | How it works | Strengths | Weaknesses and notes |
|---|---|---|---|
| **Magnetic rotational (HDD)** | Platters spin; a head on a moving arm reads tracks divided into sectors | Cheap per terabyte; fine for large sequential data, archives, backups | Mechanical: seek and rotation take milliseconds, so random I/O is slow (a 7,200 rpm disk does roughly 100 to 200 random IOPS). Sensitive to vibration. **SMR** (shingled) drives add density but degrade sustained and random writes, so they are poor in RAID and write-heavy roles. "Sloth disks" occasionally return I/O after seconds without reporting an error |
| **SSD (SATA/SAS flash)** | NAND flash cells, no moving parts, behind a controller with a **flash translation layer (FTL)** | Low, consistent latency; random I/O almost as fast as sequential; no seek | Writes need erased blocks, so the controller does garbage collection; **write amplification**, limited **program/erase cycles** (SLC about 50k to 100k, MLC 3k to 10k, TLC about 3k, QLC about 1k), wear leveling and overprovisioning to extend life. Performance can degrade when full or fragmented. Uses **TRIM/discard** to know which blocks are free |
| **NVMe SSD** | Flash attached directly to **PCIe**, with the NVMe protocol (many hardware queues) | Tens of microseconds latency, hundreds of thousands to millions of IOPS, many GB/s | Needs parallel I/O to reach its numbers (a single-threaded synchronous reader uses a fraction). Bandwidth bounded by the PCIe link (Gen4 x4 about 7 GB/s, Gen5 x4 about 14 GB/s per direction) |
| **Persistent memory / battery-backed DRAM** | Byte-addressable non-volatile memory (3D XPoint, battery or supercapacitor-backed DRAM) | Close to memory speed | Expensive; niche (controller write caches, specialised stores) |
| **Virtual / network block devices** | Cloud persistent disks (GCP PD, EBS), SAN LUNs, iSCSI, NVMe-over-Fabrics | Elastic, survives host loss | Latency and throughput depend on provisioned size, type and network; per-VM caps |

You will rarely pick a disk for speed alone, so notice that each faster medium comes with its own catch. Flash must hide erase cycles from you, and NVMe needs parallel I/O before it shows its speed.

**Latency** is the time one request takes to finish. The figures below are orders of magnitude only, so consult vendor documentation and measure. An on-disk cache hit takes below 100 µs. NVMe flash takes 10 to 100 µs, and SATA flash takes 100 µs to 1 ms. A rotational sequential request takes about 1 ms. A rotational random read takes about 8 ms on a 7,200 rpm disk, and more when a queue builds. A worst-case virtual disk under RAID-5 with random I/O can exceed one second.

Watch out for the average. A disk returns a mix of cache hits in microseconds and misses in milliseconds, so an **average latency can be misleading**. The real distribution has two modes. Histograms show the truth.

#### Sectors and block sizes

Start with the smallest unit, because it decides where writes land. Disks present **logical blocks**, also called sectors. Traditionally a sector is 512 bytes. Today it is often 4 KiB, the "Advanced Format" size. Many drives emulate 512-byte logical sectors on top of 4 KiB physical sectors (**512e**). That emulation causes a **read-modify-write** whenever a write is smaller than, or not aligned to, 4 KiB. This is why alignment matters (section 3). To see what a drive reports, run `lsblk -t` (columns `LOG-SEC`, `PHY-SEC`, `MIN-IO`, `OPT-IO`, `ROTA`), `cat /sys/block/sda/queue/{logical_block_size,physical_block_size,rotational}`, `fdisk -l`, `smartctl -a`, or `nvme id-ns`.

#### How storage is attached

The same disk can reach your system by several different paths. How it is attached decides what you can see and what you can control. Each option has its own failure modes.

- **Disk devices (JBOD)**: the operating system sees each disk, which makes them the easiest to observe.
- **RAID**: a controller or software groups disks into one larger or more reliable virtual disk (details and levels in chapter 1.13). A hardware RAID volume appears as one disk and hides the physical disks from the OS, which makes monitoring harder. Its write-back cache is protected by a battery or capacitor. If that protection fails, controllers fall back to write-through mode, and write performance drops suddenly.
- **Storage arrays and SANs**: many disks sit behind controllers with large caches. They attach by FC, SAS or iSCSI, and often use two paths (multipath).
- **NAS** (network-attached storage): NFS, SMB/CIFS, or iSCSI from an appliance. The network becomes part of the I/O path, so analyse it as a separate system.
- **Local NVMe in GPU servers**: the usual place for scratch data, caches and fast checkpoints. It belongs to that one machine, and on the cloud an instance restart can lose it. **Shared or parallel filesystems** (Lustre, GPFS/Storage Scale, Weka, BeeGFS, CephFS) give the same data to all nodes. Their trade-off is network dependency and metadata scaling (Part 6 and the storage chapters).

Decide early whether a dataset should stay local or be shared, because the answer changes how you monitor it.

### 3. Partitioning

![From disks to filesystems: block devices, MBR versus GPT, partitioning, mkfs, UUIDs, fstab and safe change checklist](/img/linux-prelims/17-disks-partitions-fs.jpg)

*Figure: block devices, MBR versus GPT, partitioning tools, mkfs, mounting, UUIDs, fstab and a safe change checklist.*

You slot a brand-new NVMe drive into a node, and it does not appear where you expected. Before the machine can use the drive, someone must draw boundaries on it. Those boundaries live on the disk itself, not in the kernel's imagination.

A **partition** is a contiguous range of blocks on a disk. Its location is recorded in a **partition table**, also called a *disk label*, at a known place on the disk. The kernel shows each partition as its own block device, such as `/dev/sda1` or `/dev/nvme0n1p2`.

Partitions began with old PC boot restrictions. People also use them to reserve space for separate purposes. The operating system, swap and data can each have a partition, so a full data area cannot stop the system.

Today you often use one partition per disk, or none at all. You can put a whole-disk filesystem on a disk, or use the whole disk as an LVM physical volume or a RAID member. What you must have is a clear picture of what holds what.

#### MBR and GPT

The two partition table formats differ in size limits, resilience and boot method, so compare them before you choose.

| | **MBR** ("msdos" label) | **GPT** (GUID Partition Table) |
|---|---|---|
| Location | First 512-byte sector (with the boot code) | A protective MBR, then a header and an entry array at the start, with a **backup copy at the end** of the disk |
| Max disk size | 2 TiB (32-bit sector counts) | Practically unlimited (zettabytes) |
| Partition count | 4 primary; or 3 primary plus 1 **extended** containing **logical** partitions | 128 by default |
| Names/IDs | Numeric type codes only (83 Linux, 82 swap, 8e LVM, ee GPT protective, 0c FAT32) | Partition **names**, unique **GUIDs** (PARTUUID), type GUIDs |
| Boot | BIOS | UEFI (requires an **EFI System Partition**, a FAT filesystem); BIOS can boot GPT too with a small **BIOS boot partition** |
| Resilience | None | CRC checksums, two copies |

For anything new, use **GPT**. Keep MBR knowledge for old systems, USB sticks and some cloud images.

#### Tools

Several tools read and change the table. Some only look, and others change the disk, so check which kind you are running.

| Tool | Notes |
|---|---|
| `lsblk`, `lsblk -f`, `blkid`, `parted -l`, `fdisk -l`, `sfdisk -d` | Look (read-only) |
| `fdisk` | Interactive; recent versions support MBR and GPT; **changes nothing until you write with `w`**, so you can design the table and quit with `q` if wrong |
| `parted` | Scriptable; supports MBR and GPT; **applies each command immediately** (no review step) |
| `gdisk` / `sgdisk` | GPT-focused (fdisk-like interactive and scriptable) |
| `partprobe`, `blockdev --rereadpt`, `partx` | Make the kernel re-read a changed table |
| `wipefs`, `sgdisk --zap-all`, `dd` | Erase signatures and tables (careful) |

Surprisingly, partitioning happens entirely in user space. The tools rewrite the table on the block device, then ask the kernel to re-read it. `fdisk` makes one system call (an `ioctl`, `BLKRRPART`) that re-reads the whole table, and it prints `sdd: sdd1 sdd2` in the kernel log. `parted` informs the kernel partition by partition. If the disk is in use, the re-read can fail with "device or resource busy". In that case use `partprobe` or reboot. To see what changed, use `udevadm monitor --kernel`, `cat /proc/partitions`, and `ls /sys/block/sdd`.

#### A worked example (a spare disk, GPT)

The commands below create one GPT partition on a spare disk. The first command finds the disk and confirms it is unused. The `parted` line creates the table and one partition from 1 MiB to the end of the disk. The `fdisk` steps do the same job interactively, and `p` lets you check before `w` writes anything.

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

Always verify the device name twice (`lsblk -o NAME,SIZE,MODEL,SERIAL`), and unmount anything on it. Back up the old table first (`sfdisk -d /dev/sdb > sdb.table`, `sgdisk --backup=sdb.gpt /dev/sdb`). Deleting a partition makes its data very hard to recover, so slow down for that step. If a device name looks unfamiliar, stop and check it before you run anything destructive.

#### Partition types you will meet

A typical GPU server has several partitions, and each has a job. An **EFI System Partition** (about 512 MiB, FAT32, mounted at `/boot/efi`) comes first. An optional `/boot` partition (ext4) follows. Then comes the **root** filesystem, or an LVM physical volume. Some servers also have **swap**, which is often none or small on GPU nodes. Data devices are usually whole disks.

Cloud images differ. They use a tiny BIOS-boot or EFI partition plus one root partition. They also **grow the root partition and filesystem at first boot** (`cloud-init growpart`). That is why the same image fits any disk size.

Before you repartition anything in production, save the current table and check the device name twice.

### 4. Creating filesystems

Picture the moment after someone ran `mkfs` against the wrong device. The old data's map is gone, and with it the previous contents. That is the step in this chapter you must never rush.

A **filesystem** turns a block device into named files and directories. A partition table only draws boundaries. A filesystem is a **database**. It tracks which blocks belong to which file, who owns the file, its permissions and times. It also keeps this map consistent through crashes. That is why partitioning and filesystem creation are separate tools and separate steps.

#### Filesystem types

Pick the filesystem for the job. The table lists the common types and what each means for AI work.

| Type | Origin and character | Notes for AI infrastructure |
|---|---|---|
| **ext4** | The Linux default for years; descendant of ext2/ext3 (journal added in ext3; extents, delayed allocation, large files in ext4). Mount ext2/3 as ext4, not the reverse | Reliable general purpose; fine for root and moderate data; inode count fixed at creation; online grow, offline shrink |
| **XFS** | From SGI; **allocation groups** allow parallel allocation; scales to large files, large directories, many threads; online grow, **cannot shrink** | Default on RHEL-family; excellent for big files and parallel I/O (datasets, checkpoints, scratch on NVMe); inodes allocated dynamically (no inode exhaustion in the ext4 sense) |
| **btrfs** | Copy-on-write B-tree filesystem with subvolumes, snapshots, compression, checksums, built-in multi-device | Default for some distributions (SUSE, Fedora desktop); use with care for databases and heavy random write |
| **ZFS** (OpenZFS) | Combined volume manager and filesystem; pooled storage, checksums, snapshots, compression, ARC cache | Excellent integrity; out-of-tree on Linux (licence), memory-hungry ARC competes with GPU hosts' RAM |
| **vfat / exfat / ntfs / hfsplus** | Microsoft (`vfat`/`msdos`, `ntfs`) and Apple Macintosh (`hfsplus` / HFS+) formats | USB sticks, EFI System Partition; `vfat` lacks Unix permissions and cannot support `ln` hard links because its directory structure was designed for Windows rather than Unix inodes |
| **iso9660, udf** | Optical media and images | Installer ISOs |
| **squashfs** | Compressed read-only filesystem | Container/snap images, Enroot/Apptainer SIF |
| **overlayfs** | Union of layers (lower read-only, upper writable) | Container root filesystems (chapter 1.19, 1.20, 7) |
| **tmpfs** | In-memory (and swap) filesystem | `/run`, `/dev/shm`, `/tmp` on some systems; size-limited |
| **NFS, CIFS/SMB, Lustre, GPFS, BeeGFS, CephFS, WekaFS** | Network and parallel filesystems | Shared datasets and checkpoints (Part 6) |
| **FUSE filesystems** | User-space filesystems via `/dev/fuse` | SSHFS, s3fs/goofys/mountpoint-s3, rclone mount, gcsfuse (convenient, slower, metadata-bound) |

The kernel's **VFS** layer is what lets all of these coexist. It is a single common interface for every filesystem. It places them under one directory tree and one set of system calls, whatever the implementation. It is also the common point for measuring any filesystem.

#### Making one

Creating a filesystem is a one-time step on a new device. You will see it on every new disk you bring into service. The commands below show the usual choices, and you can start from the defaults and change only what you can justify.

```bash
sudo mkfs.ext4 -L scratch /dev/nvme1n1p1           # or:  mkfs -t ext4 ...
sudo mkfs.xfs  -L scratch /dev/nvme1n1p1
sudo mkfs.xfs -f -d su=256k,sw=4 /dev/md0          # align to a RAID stripe (stripe unit 256 KiB x 4 data disks)
sudo mkfs.ext4 -m 0 -i 65536 /dev/nvme1n1p1        # no root-reserved blocks; one inode per 64 KiB (fewer inodes for big files)
sudo mkfs.ext4 -T small /dev/sdc1                  # many small files: more inodes (see mke2fs.conf types)
```

**`mkfs` is a front end (*How Linux Works* Section 4.2.2).** `mkfs` is only a wrapper for a family of filesystem creation programs named `mkfs.fs`. So when you run `mkfs -t ext4`, `mkfs` runs `mkfs.ext4`. If you inspect `/sbin/mkfs.ext4` with `ls -l /sbin/mkfs*`, you will see it is a symbolic link (or hard link) to `mke2fs`. Each filesystem has its own tools and manual page (`mke2fs(8)`, `mkfs.xfs(8)`). Defaults are sensible, so change them only with a reason.

**Creating a filesystem destroys the previous contents.** The old data's map is gone, so do it once per new device. Record the **superblock backup locations** printed at creation (ext4), or find them later with `mkfs.ext4 -n /dev/...`. The `-n` option only simulates, so never omit `-n`.

These parameters matter:

- **ext4 inode count** is fixed at creation (`-i bytes-per-inode`, `-N count`). An inode is the filesystem's record for one file, and it is a separate resource from the bytes the file occupies. A dataset of hundreds of millions of tiny files can exhaust inodes while bytes remain free (`df -i`). Lower `-i` for small-file workloads. XFS does not have this problem.
- **Reserved blocks**: ext4 reserves 5% for root by default. That stops a runaway user process from filling the disk completely and starving system daemons. On a large data disk, set 0 or 1% (`mkfs.ext4 -m 0`, or `tune2fs -m 1`).
- **XFS geometry** (`su`/`sw`, log size, `-i maxpct`): align these with RAID stripe settings. The defaults are usually right for NVMe.
- **Labels and UUIDs**: set a `-L` label for human reference. The UUID is generated automatically.
- **Lazy initialisation** (`lazy_itable_init`, `lazy_journal_init`) makes `mkfs` on huge ext4 volumes return quickly. The background work finishes after the first mount. For benchmarking, disable it (`-E lazy_itable_init=0`), so the initial background write does not disturb your results.

### 5. Mounting

![Mounting, fstab, bind mounts, LVM, df versus du and inode exhaustion](/img/linux-prelims/18-mount-fstab-lvm.jpg)

*Figure: mount mental model, fstab fields, mount options, bind mounts, LVM layers, df versus du and inodes.*

Picture a node that comes back from a reboot with `/data` missing. The boot log points at a mount, and you need to know how mounts work before you can fix it. **Mounting** attaches a filesystem to a directory, called the **mount point**, in the global tree. Walk into that directory and you reach the filesystem. To mount, you need three things: the **source** (a device, UUID, label, remote path, or a pseudo name for special filesystems), the **type**, and the **mount point**, which must be an existing directory. `/mnt` is a conventional place for temporary mounts. Permanent filesystems get their own directories, such as `/data` or `/scratch`.

Start with `findmnt`. It shows the mount tree and answers the question you will ask most often: which filesystem holds this path?

```bash
mount                                  # everything mounted, with options (long; special filesystems included)
findmnt                                # the same as a tree; best tool
findmnt /data; findmnt -T /data/file   # which filesystem holds this path? (answers "is this local or network?")
findmnt -o TARGET,SOURCE,FSTYPE,OPTIONS,SIZE,USE%
sudo mount /dev/nvme1n1p1 /data        # type is auto-detected
sudo mount -t xfs -o noatime /dev/nvme1n1p1 /data
sudo mount UUID=b600fe63-d2e9-461c-a5cd-d3b373a5e1d2 /data
sudo mount -o ro,uid=1000 -t vfat /dev/sde1 /dos
sudo umount /data                      # by mount point (or device)
sudo umount -l /data                   # lazy: detach now, clean up when no longer busy (last resort)
```

`umount` fails with "target is busy" while any process has a file open, or has a current directory inside the mount. To find out who, run `lsof +f -- /data` or `fuser -vm /data`. Then end those processes or move them. Do not reach for `umount -f` or `-l` as a habit, because a lazy unmount leaves processes using a detached filesystem. A **stuck network filesystem** is the exception. There, a forced or lazy unmount may be the only practical way out (chapter 1.8 covers `D` state).

The kernel buffers writes, so a filesystem can have unwritten changes in memory. `umount` flushes them. `sync` forces a flush of all filesystems. Use it before cutting power to a machine that cannot be shut down cleanly, although a proper shutdown is better.

#### Identifying filesystems: UUID and labels

Device names depend on probe order (chapter 1.10), so identify filesystems by **UUID** or **label**. A UUID is a long identifier that stays with the filesystem wherever the device is attached, and a label is a name you set at creation.

```bash
lsblk -f                                  # NAME FSTYPE LABEL UUID MOUNTPOINT
sudo blkid                                # /dev/sdb1: UUID="..." TYPE="ext4" PARTUUID="..."
sudo blkid -s UUID -o value /dev/sdb1     # just the UUID
sudo tune2fs -U random /dev/sdb1          # change an ext filesystem's UUID (e.g. after cloning a disk)
sudo xfs_admin -U generate /dev/sdb1      # XFS equivalent (unmounted)
```

UUIDs are the preferred key in `/etc/fstab` for plain partitions. FAT filesystems have a short volume serial instead (`4859-EFEA`). Desktop services mount removable media at `/media/<user>/<uuid or label>`. Cloned disks have **identical UUIDs**, and mounting both causes confusion. XFS refuses to mount a second filesystem with the same UUID unless you pass `-o nouuid`.

#### Mount options

Options follow `-o`, separated by commas, and they also go in `/etc/fstab`. These are the ones you will use most. Some trade safety for speed, and others change how the boot behaves.

| Option | Meaning |
|---|---|
| `ro` / `rw` | Read-only / read-write (`-r` is `-o ro`) |
| `noexec` / `exec` | Forbid / allow running programs from this filesystem (hardening for `/tmp`, `/home`, data disks; but breaks scripts that execute from `/tmp`) |
| `nosuid` | Ignore setuid/setgid bits |
| `nodev` | Ignore device files on it |
| `noatime` / `relatime` / `strictatime` | Access-time updates: reads would otherwise cause writes. **`relatime`** (default) updates atime only if older than the modify time or more than a day old; **`noatime`** never updates (best for data disks, avoid for software that needs atime such as some mail readers and tmp cleaners); **`nodiratime`** for directories |
| `discard` / (no discard) | Issue TRIM on every delete (continuous); often worse than periodic **`fstrim`** (the `fstrim.timer` systemd unit trims weekly); on some cloud and NVMe devices continuous discard hurts latency |
| `data=ordered` / `writeback` / `journal` (ext3/4) | Journaling mode: metadata only after data (default), metadata only without ordering, or full data journaling (slower) |
| `errors=continue` / `remount-ro` / `panic` (ext) | What the kernel does on an error: continue, remount read-only, or halt. `remount-ro` is a common safe choice; **a filesystem that has remounted itself read-only is a classic cause of "No space left" and "Read-only file system" errors** |
| `commit=N` | Journal commit interval in seconds (ext4; default 5) |
| `barrier` / `nobarrier` | Honour or skip write barriers (flush commands). Skipping risks corruption on power loss; do not use unless the device has a safe write cache |
| `user` / `users` / `noauto` / `auto` | `fstab` conveniences: allow ordinary users to mount (implies `nosuid,noexec,nodev`), skip at `mount -a` and boot |
| `nofail` | Do not fail the boot if this device is absent (essential for removable or optional data disks; otherwise systemd drops to emergency mode) |
| `x-systemd.device-timeout=`, `x-systemd.automount`, `_netdev` | systemd integration: wait time for the device; mount on first access; mark as network-dependent so it waits for the network |
| `size=`, `nr_inodes=`, `mode=` | tmpfs limits and permissions |
| `uid=`, `gid=`, `umask=` | Ownership for filesystems without Unix permissions (FAT, NTFS, exFAT) |
| `usrquota,grpquota,prjquota` | Enable quotas (section 6) |

The filesystem-specific options are documented in `mount(8)` and in per-filesystem pages (`ext4(5)`, `xfs(5)`, `nfs(5)`, `tmpfs` in `mount(8)`). **Remount** changes options on a mounted filesystem without unmounting it:

```bash
sudo mount -o remount,rw /           # make the root filesystem writable again after a rescue boot
sudo mount -o remount,noatime /data
sudo mount -n -o remount,rw /        # -n: do not write /etc/mtab (needed when / is still read-only)
```

#### `/etc/fstab`: mounts at boot

`/etc/fstab` lists the filesystems to mount at boot. It also holds the shortcuts for commands such as `mount /data`. Each line describes one filesystem and has **six fields**.

```text
# <source>                                   <mount point>  <type>  <options>              <dump> <fsck>
UUID=70ccd6e7-6ae6-44f6-812c-51aab8036d29    /              ext4    errors=remount-ro      0      1
UUID=592dcfd1-58da-4769-9ea8-5f412a896980    none           swap    sw                     0      0
UUID=3f2a...                                 /scratch       xfs     defaults,noatime,nofail 0     2
10.0.0.1:/export/home                        /home          nfs     rw,hard,_netdev,vers=4.2 0    0
/dev/sr0                                     /cdrom         iso9660 ro,user,noauto         0      0
```

1. **Source**: UUID (or `LABEL=`, `PARTUUID=`, or a `/dev/mapper/...` LVM name, or `server:/path`).
2. **Mount point**.
3. **Type** (`swap` for swap).
4. **Options** (`defaults` = `rw,suid,dev,exec,auto,nouser,async`).
5. **dump** flag: for the long-obsolete `dump` backup tool; always `0`.
6. **fsck pass**: `1` for the root filesystem, `2` for other local filesystems on disks (checked after root), `0` to skip (network filesystems, swap, `/proc`, XFS, and anything you do not want checked at boot). Modern systemd checks `ext4` filesystems with `systemd-fsck` according to this field; XFS and btrfs do their own recovery.

A bad `fstab` can stop a machine from booting, so edit it with a safety net. Back it up, edit it, then verify before you reboot:

```bash
sudo cp /etc/fstab /etc/fstab.bak
sudoedit /etc/fstab
sudo findmnt --verify --verbose          # syntax and source checks (recent util-linux)
sudo mount -a                            # mounts everything not noauto: errors appear NOW, not at 3 a.m.
sudo systemctl daemon-reload             # systemd regenerates mount units from fstab
```

Alternatives exist. Some systems keep files in `/etc/fstab.d`. You can also write **systemd mount units** (`data.mount`, `data.automount` with `Where=/data`, `What=UUID=...`). systemd generates units from `fstab` automatically at boot (`systemd-fstab-generator`). Mount ordering and "device not found" boot hangs are chapter 1.14 and 1.15 topics.

#### Capacity: `df`, `du`, inodes, reserved blocks

Capacity has more than one dimension. Bytes and inodes are separate resources, and each can run out. Check both, along with the directory totals.

```bash
df -hT                                   # size/used/avail/use%, type, per mounted filesystem
df -h /data                              # only the filesystem holding /data
df -ih /data                             # INODE usage: separate resource from bytes
du -sh /data/*                           # directory totals (slow on big trees)
du -xhd1 /data | sort -h                 # one level deep, stay on this filesystem
ncdu -x /data                            # interactive disk-usage browser (install ncdu)
sudo lsof +L1                            # deleted files still held open (they still use space)
```

The numbers in `df` surprise people. The columns are `Filesystem`, `1024-blocks`, `Used`, `Available`, `Capacity` and `Mounted on` (*How Linux Works* Section 4.2.10). `Used + Available` is always less than `1024-blocks` (`Size`). That is because **5 percent of the total capacity is hidden in reserved blocks** on ext4 by default. Only root can allocate those blocks when the filesystem starts to fill up. This keeps system daemons such as `syslogd`, `sshd` and `journald` running. They can still write logs in `/var` and `/tmp` even when an ordinary user fills the disk to 100%.

`df` reports 1 KiB (`1024-byte`) blocks by default. Use `df -k`, or the POSIX layout with `-P`, or ask for `-h` or `-H` (powers of 1024 or 1000). `du` works differently. It walks the directory tree and sums the blocks of files it can see. So it **cannot see** files that were deleted but are still held open. It also misses mount points hidden under other mounts, and the space used by filesystem metadata and journals. A filesystem near 100% also gets slower. Finding free space takes more CPU and I/O, and free extents, the contiguous runs that modern filesystems allocate, become small and scattered. That fragmentation is worse on copy-on-write filesystems.

**"The disk is full" can mean at least five things.** Each needs its own check. A single `ENOSPC` ("No space left on device") only proves that one write failed.

| Cause | Check | Typical fix |
|---|---|---|
| Data blocks exhausted | `df -h` | Delete or move data; grow the filesystem |
| **Inodes exhausted** (ext4; millions of small files) | `df -i` | Delete files; recreate the filesystem with more inodes; prefer XFS or bundled shards |
| Filesystem mounted **read-only** (error remount, dying disk) | `mount \| grep ' ro,'`, `dmesg` | Find the I/O error cause; repair; remount |
| **Quota** reached though the device has space | `quota -u`, `xfs_quota`, `repquota` | Raise the quota or clean up |
| Wrong place: the mount is **not mounted** and you wrote into a small directory on the root filesystem | `findmnt -T /path`; `df /path` | Mount it properly; move the stray data (do not mount over a directory that holds data you need) |
| Deleted files still open | `lsof +L1` | Restart the holder, or truncate through `/proc/PID/fd/N` |
| Reserved blocks for root (user sees full, root can still write) | `tune2fs -l \| grep Reserved` | Lower the reservation on data disks |

The classic production case goes like this. A log rotation deleted a huge file while a process still held it open. So `df` showed 100% while `du` found nothing. `lsof +L1` finds the file, and `ls -l /proc/PID/fd` shows the `(deleted)` marker.

#### Reading the `df` output

`df` reports how full each mounted filesystem is. Its output grows on a busy machine, but the lines you care about look like this:

```
$ df
Filesystem 1K-blocks Used Available Use% Mounted on
/dev/sda1 214234312 127989560 75339204 63% /
/dev/sdd2 3043836 4632 2864872 1% /media/user/uuid
```

The columns show the device, the total size in blocks of 1,024 bytes, the blocks used, the blocks free, the percentage in use, and the mount point. If you cannot find the right line, pass a directory to `df`. Running `df .` limits the output to the filesystem that holds the current directory.

The totals look odd at first. `Used` plus `Available` is less than the total. About 5 percent is missing from the sum. That space sits in reserved blocks, and only root can allocate them once the filesystem fills. System servers keep running even when ordinary users have filled the disk.

By default, `df` counts 1 KiB blocks. Use `-k` to say so explicitly, `-m` for 1 MiB blocks, or `-h` to let the tool pick readable units. The POSIX standard defines 512-byte blocks. Set the `POSIXLY_CORRECT` environment variable to get them. The same size options work with `du`.

#### Finding space hogs with `du`

When a disk fills, `du` shows where the space went. With no arguments, it prints the usage of every directory below the current one. That list can be very long. The `-s` option prints only a grand total.

To judge everything in one directory, change into it and run `du -s *`. That pattern skips dot directories, so check those separately.

#### Swap, in brief

Swap is disk or file space that the kernel uses to hold less-used memory pages. The chapter on memory (1.17) covers when and how the kernel uses it. To add swap, run `mkswap /dev/sdb2 && swapon /dev/sdb2`. A swap file also works. Create it with `fallocate -l 8G /swapfile; chmod 600 /swapfile; mkswap /swapfile; swapon /swapfile`. Avoid sparse files, and note that some filesystems (btrfs, and some XFS cases) need special handling. Then add an `fstab` line with type `swap`. Use `swapoff` to remove swap. Check the state with `swapon --show`, `free -h`, or `cat /proc/swaps`.

Never size swap by the outdated "twice the RAM" rule. On GPU nodes, keep swap small or absent and set `vm.swappiness` low (chapters 1.17, 1.22, 1.28). Remember that with **no** swap, memory exhaustion goes straight to the OOM killer.

#### How much swap you need

The old rule said to reserve at least twice your real memory as swap. That rule started on multi-user machines, where many people were logged in but few were active. The kernel could move idle users' memory out of the way for the active one. A single-user machine still benefits from swapping out inactive processes.

Trouble starts when many active processes want memory at once. Disk I/O is far slower than memory, even on an SSD, so the whole system slows down. The fixes are more memory or fewer processes. Some administrators run with no swap at all, so the kernel never trades memory for disk cache. Busy servers that must avoid disk access often do this.

Running with no swap on a general-purpose machine is risky. When memory and swap both run out, the kernel's out-of-memory (OOM) killer ends a process to free memory. Servers with monitoring and load balancing are built to stay away from that point. Chapter 1.17 covers how the kernel uses memory.

### 6. Inside a traditional filesystem

![Inside a filesystem: superblock, inodes, journal, extents, and the read path](/img/linux-prelims/42a-inside-fs-readpath.jpg)

*Figure: filesystem layout, journal, extents, file descriptors and the read path.*

Open any directory on a Linux machine and you see file names. Underneath sits a structure that explains `df -i`, hard links, `fsck`, and many failure modes. It is worth knowing, because it turns up again in every storage incident. A Unix-style filesystem has two parts. The first is a **pool of data blocks**. The second is a **database** that manages those blocks, and it centres on the **inode**.

An **inode** is a record, found by a number in an inode table, that describes one filesystem object. It stores the object's **type** (regular file, directory, symlink, device, socket, FIFO), its **permissions and owner**, its **size**, and its **timestamps** (modify, change, access; ext4 adds creation). It also stores its **link count** and **where its data blocks are**. An inode does *not* contain the file's name. Names live in **directories**. A directory is itself a file, and its data is a list of `(name, inode number)` entries, including `.` (itself) and `..` (its parent).

Here is how the kernel opens `dir_1/file_2`. As you follow the steps, notice that the name never sits in the inode itself. You will need that fact when you read `ls -i`. It starts at the **root inode** (inode 2 on ext filesystems; the superblock says where it is). It reads that directory's data to find `dir_1`, which is inode 12. It confirms that inode 12 is a directory. Then it reads that directory's data to find `file_2`, which is inode 14. Finally it reads inode 14, a file, and learns where the data blocks are. The dentry and inode caches (section 9) make this nearly free for hot paths.

**Link counts.** You will meet this when you run `ls -i`. The link count is the number of directory entries that point at an inode, across the whole filesystem. A **hard link** (`ln file newname`) is a second name for the same inode. Both names are equal, and the data exists once. `rm` is really "unlink". It removes one directory entry and decrements the count. **When the count reaches zero and no process still has the file open, the inode and its blocks are freed.** That is why an open-but-deleted file still uses space. A directory's count is 2 plus the number of its subdirectories. That covers its entry in the parent, its own `.`, and each child's `..`. Hard links cannot cross filesystems, because inode numbers are per filesystem. They also cannot point to directories. **Symbolic links** are small files that contain a path. They may cross filesystems, and they may dangle. Use `ls -i` to see inode numbers, `stat file` for the whole inode, and `find / -xdev -samefile f` to list all names for a file.

**Block allocation.** The filesystem must know which blocks are free. A simple scheme is a **bitmap**, with one bit per block. Modern designs use **extents**. An extent is a start block and a length, so a large contiguous file needs a few pointers instead of millions. Extents are chosen by **delayed allocation**, which picks blocks at flush time so writes can be grouped into contiguous runs. The filesystem is divided into **block groups** (ext4) or **allocation groups** (XFS). Each has its own bitmaps and inode area. That keeps related data close together, and on XFS it lets allocation happen in parallel.

**The superblock** is the top-level record. It holds the filesystem type and geometry: block size, counts of blocks and inodes, where the inode tables are, feature flags and state. It matters so much that ext filesystems keep **backup copies** in other block groups. `dumpe2fs -h /dev/sdb1` and `tune2fs -l` show it on ext filesystems, and `xfs_info /data` shows it on XFS.

**Journaling.** A **journal** (a log) records intended changes before they are applied. After a crash, the filesystem can replay or discard the incomplete transaction in seconds. Without a journal it had to scan everything, which took hours on terabyte-scale filesystems. ext3 and ext4 journal metadata by default. `data=ordered` also forces data blocks out before the metadata that references them. `data=journal` logs data too, which is slower because it writes twice. XFS journals metadata. The journal may live on a separate device to avoid contention. A journal protects **consistency**, not your last few seconds of data. Data in the page cache that was never `fsync`ed can still be lost.

**Copy-on-write** filesystems (btrfs, ZFS) never overwrite live blocks. They write new blocks, then update the references atomically. That gives consistency, cheap snapshots and sequential writes, at the cost of fragmentation as they fill.

**Scrubbing and checksums**: btrfs and ZFS checksum data and can **scrub** it, which means reading everything and verifying it. That finds silent corruption early, while redundancy can still repair it. ext4 and XFS checksum metadata (and ext4 the journal), but not file data. For end-to-end integrity on those, you need application checksums or a device layer such as `dm-integrity`.

#### Special-purpose filesystems

Not every filesystem stores data. Some expose kernel objects through the file interface.

| Type | Mounted at | Purpose |
|---|---|---|
| `proc` | `/proc` | Processes and kernel information (chapter 1.8, 1.10) |
| `sysfs` | `/sys` | Device model and kernel attributes |
| `devtmpfs`, `devpts` | `/dev`, `/dev/pts` | Device nodes; pseudoterminals |
| `tmpfs` | `/run`, `/dev/shm`, sometimes `/tmp` | RAM-backed (and swap-backed) temporary files; limit with `size=`, otherwise it can consume up to half the RAM and crash a node when over-used |
| `cgroup2` | `/sys/fs/cgroup` | Control groups (chapter 1.8, 1.18) |
| `securityfs`, `debugfs`, `tracefs`, `bpf`, `configfs`, `fusectl` | various | Kernel debugging, tracing, BPF objects |
| `squashfs`, `overlay` | container and snap mounts | Compressed read-only layers; union of layers |
| `fuse` | user-chosen | User-space filesystems |

`grep nodev /proc/filesystems` lists the types that do not use a block device.

### 7. Checking and repairing filesystems

![Filesystem check and repair with fsck and xfs_repair, journaling, read-only remount and md RAID degraded recovery](/img/linux-prelims/19-fs-check-raid.jpg)

*Figure: filesystem triage, journaling, fsck and xfs_repair, md RAID levels and degraded array recovery.*

A power cut in the middle of a write leaves a filesystem in a state nobody planned. The kernel trusts a mounted filesystem to be consistent, and it trusts the hardware to store data reliably. Errors come from hardware faults and from **unclean shutdowns**, the term for power loss and crashes. A crash can leave the in-memory cache out of step with the disk. Journaling makes corruption rare, but you still need checks now and then.

The checker is **`fsck`**. It is a front end that runs the right tool for each type: `e2fsck` for ext2, ext3 and ext4, `xfs_repair` for XFS, `btrfs check`, and `fsck.vfat`. Follow three rules.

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
sudo xfs_metadump / xfs_db           # XFS inspection tools
sudo debugfs /dev/sdb1               # ext inspector (read-only by default); can copy files out: dump, rdump
```

`e2fsck` makes five passes. Pass 1 checks inodes, blocks and sizes. Pass 2 checks directory structure, and pass 3 checks directory connectivity. Pass 4 checks reference (link) counts, and pass 5 checks the group summary information. Its questions often concern inodes with no name. It **reconnects them in `lost+found`** under numeric names. The original names are usually gone, so you recover content by inspection. If manual mode asks many questions, take that as a sign of serious trouble. Stop, and consider a read-only mount, a dry run, or imaging.

**Journals and unclean shutdowns**: after a crash on ext4 or XFS, the kernel replays the journal at mount, so a full `fsck` is rarely needed. If the journal cannot be replayed, the mount fails. XFS reports "structure needs cleaning" and ext4 reports "recovery required". Then you run the repair tool. On XFS, mount once to replay the log. Only if that fails should you use `xfs_repair`, and use `-L` as the last resort.

**Worst cases**, in order: (1) `ddrescue` the failing device to a same-size disk and repair the copy; (2) patch the filesystem as far as possible, mount it **read-only**, and salvage what you can; (3) use `debugfs` (ext) or `xfs_db` to copy files out; (4) call professional recovery. Because of this, **backups and replication are the real protection**. Monitoring is the early warning. SMART data, kernel I/O errors and filesystem error counters all help.

**Periodic health**: check drive health with `smartctl -H -A /dev/sda` and `nvme smart-log /dev/nvme0`. These show media errors, wear percentage and temperature. Search the kernel log with `dmesg | grep -iE 'i/o error|ext4-fs error|xfs|nvme'`. Read `cat /sys/fs/ext4/*/errors_count`, check `systemctl status fstrim.timer`, and schedule scrubs for btrfs or ZFS.

### 8. Files, file descriptors and the read path

When you see "Too many open files", do not reach for `df` first. A process reaches files, sockets, pipes and many kernel objects through integer **file descriptors**. The VFS offers one interface, and each filesystem implements the semantics underneath. So "Too many open files" is a **resource-limit or descriptor-leak** problem (chapter 1.8), not a disk-capacity problem. Inspect it with these commands:

```bash
ls -l /proc/PID/fd | head            # each descriptor and what it points to; "(deleted)" marks the classic leak
lsof -p PID | head
grep -i 'open files' /proc/PID/limits   # soft limit (enforced now) and hard limit (the ceiling it may raise to)
```

The diagram below shows what happens when an application calls `read()`. The path differs for a local filesystem and a network one.

`read()` hides everything below the VFS. A profiler that traces only the application shows "this call took 400 ms", and nothing more. The call alone cannot tell you whether the cause is an overloaded NVMe drive, an overloaded NFS server or a cold cache. To find out, look at the block layer or the network RPC layer.

### 9. Filesystem performance: the concepts

![Filesystem performance, tuning and tools](/img/linux-prelims/43a-fs-perf-tuning-tools.jpg)

*Figure: filesystem performance concepts, mount options, fsync and measurement tools.*

#### Latency, caching and the page cache

A job runs slowly, yet the storage numbers look fine. The first place to look is how long the application spends waiting on its files. Your application usually waits on **filesystem latency**, the time from a logical request to its completion. That is the main metric, because application threads block on it. Some work does not wait, though. Non-blocking I/O, prefetch and background flush threads can hide latency. Older operating systems exposed **disk** statistics rather than filesystem latency, so tools such as `iostat` can mislead you. Background write-back looks like bursts of disk I/O that no application is waiting for.

You will see this on every busy host, so do not panic when it happens. Linux caches aggressively, because **free memory is wasted memory**. The **page cache** holds file data. Since Linux 2.4, the block-device buffer cache lives inside it. The **dentry cache** remembers name-to-inode lookups, including failed ones, which speeds up library searches. The **inode cache** holds file metadata. The cache grows until memory is needed, then it shrinks. In `free -h`, `available` includes reclaimable cache. On cloud and GPU hosts this can look alarming, but it is normal. Trouble starts only when the cache is evicted while still needed, or when dirty pages pile up.

```bash
free -h; grep -E 'Cached|Buffers|Dirty|Writeback' /proc/meminfo
sudo slabtop -o | head -15                 # kernel slab caches: dentry, inode caches (ext4_inode_cache, xfs_inode)
vmtouch -v /data/dataset.bin               # how much of a file is in the cache (install vmtouch)
fincore /data/dataset.bin                  # same idea, util-linux
sync; echo 3 | sudo tee /proc/sys/vm/drop_caches   # drop clean caches (TESTING ONLY, to get a cold cache; hurts production)
```

A **second-level cache** extends the in-memory cache with a faster-than-disk medium, usually flash. ZFS's L2ARC caches clean, randomly read data on SSD. Linux offers `bcache`, `dm-cache` and `dm-writecache`. These are device-mapper and block-layer caches that put an SSD or NVMe in front of slower disks. They help random-read workloads whose working set is larger than RAM. They need warm-up time, and you should monitor their hit ratios.

#### Access patterns and read-ahead

An I/O series is **sequential** if each request starts where the previous one ended. Otherwise it is **random**. Filesystems try to place data contiguously, so sequential logical I/O stays sequential on disk. **Fragmentation** is what happens when it does not. On rotational disks, random I/O is far slower. On flash it matters much less, though small random writes still suffer read-modify-write.

**Prefetch**, or **read-ahead**, detects sequential reads and fetches data before the application asks for it, so reads hit the cache. When detection works, sequential reads stream. When it fails, it wastes bandwidth and pollutes the cache. The per-device read-ahead is counted in 512-byte sectors. Read it with `blockdev --getra /dev/nvme0n1`, and set it with `--setra 4096`. The sysfs file `/sys/block/DEV/queue/read_ahead_kb` is the other place to look. Applications can give hints with `posix_fadvise(POSIX_FADV_SEQUENTIAL|RANDOM|WILLNEED|DONTNEED)`, and with `madvise` for mappings. `readahead(2)` warms the cache explicitly.

#### Write-back caching and durability

A normal `write()` copies data into the page cache and returns. That data is **not durable yet**. Kernel **flusher threads** write dirty pages later. They do so when dirty data is older than about 30 seconds (`vm.dirty_expire_centisecs`). They also do so when the dirty amount passes a threshold. `vm.dirty_background_ratio` starts background flushing, and `vm.dirty_ratio` makes the **writer itself** block until the amount drops. Flushing also happens when memory is short, or when the application calls `sync`, `fsync`, `fdatasync` or `msync`.

The trade-off is reliability. Power loss loses unflushed data. A partial write can corrupt anything that has no journal or copy-on-write behind it.

**Synchronous writes** complete only when the data, and the metadata needed to find it, is on persistent storage. You can request this for each write with the `O_SYNC` or `O_DSYNC` flags, or by mounting with `sync`. The efficient way is to **commit a group of earlier writes** with `fsync(fd)`. Databases and checkpointers batch their writes, then call `fsync` once. Closing a file does *not* guarantee durability. A long pause when unpacking an archive of many files over NFS is the cost of those implicit commits.

The standard careful pattern for replacing a file atomically has four steps. Write a temporary file in the same directory, `fsync` it, `rename()` it over the target, then `fsync` the directory. Even then, a **device write cache** without power-loss protection can lie. Enterprise drives with capacitors honour flush commands safely.

Tuning knobs live in `sysctl` (chapter 1.10). The values below are illustrative: `vm.dirty_background_ratio=5` and `vm.dirty_ratio=10`. On machines with large RAM, use the `_bytes` forms instead. A percentage of terabytes is far too much dirty data, and it produces long stalls at flush time. Also see `vm.dirty_expire_centisecs` and `vm.dirty_writeback_centisecs`. Large dirty-cache limits make checkpoint writes look instant, and then they stall the next operation when the kernel finally has to flush.

#### Direct, raw, non-blocking and memory-mapped I/O

Some applications skip the cache, or skip waiting. The list below shows the main choices.

- **Raw I/O** reads and writes block device offsets, bypassing the filesystem. Databases once used it. It is hard to administer.
- **Direct I/O** (`O_DIRECT`) uses the filesystem but **bypasses the page cache**. The device transfers data straight to or from the application's buffer. That avoids a double copy and cache pollution, for data read or written exactly once. Streaming dataset shards or flushing a checkpoint are examples. Direct I/O has strict rules. The **buffer address, file offset and length must be aligned** to the device's logical block size, usually 512 B and often 4096 B. Misalignment returns `EINVAL`, the most common `O_DIRECT` bug. In C, allocate with `posix_memalign(&p, 4096, size)`. In Python, use `mmap` or an aligned buffer. Direct I/O also disables caching and sometimes read-ahead, so it is not a free speed-up. `dd iflag=direct oflag=direct` and `fio --direct=1` use it to measure the device rather than the cache.
- **Non-blocking and asynchronous I/O**: `O_NONBLOCK` returns `EAGAIN` instead of waiting. POSIX AIO and Linux `libaio` also exist. **`io_uring`** (Linux 5.1+) submits and completes I/O through shared ring buffers with low overhead. It is what you need to build a high queue depth from a single thread.
- **Memory-mapped files** (`mmap`) map a file into the address space. Access is by load and store. Page faults read the data, which is **implicit I/O** that never shows as `read()` calls. Mapping avoids system-call and copy overhead. But if the problem is device latency, it changes little. Many CPUs updating mappings also pay TLB-shootdown costs. Mapped files still go through the page cache.

#### Metadata, and logical versus physical I/O

**Logical metadata** is what applications read and write, such as `stat`, `create`, `unlink`, `mkdir`, `chmod` and timestamp updates. A **metadata-heavy** workload can saturate a filesystem, or the metadata servers of a parallel filesystem, while data bandwidth sits idle. Examples are millions of tiny files, storms of `open`, `stat` and `close` calls, and `ls` on huge directories. **Physical metadata** is the bookkeeping the filesystem must write itself: superblocks, inode tables, bitmaps, indirect blocks and the journal.

**Logical I/O**, what the application asked for, rarely equals **physical I/O**, what reaches the disk. The table shows why.

| Effect | Cause |
|---|---|
| **Unrelated** | Other tenants, RAID rebuilds, backups, kernel checksum or scrub tasks |
| **Indirect** | Prefetch and write-back buffering (large, infrequent write bursts that no application waits on) |
| **Implicit** | Memory-mapped loads and stores that trigger I/O |
| **Deflated** (less than requested) | Cache hits, write cancellation (same bytes rewritten before flush), compression, coalescing neighbours, in-memory filesystems |
| **Inflated** (more than requested) | Metadata updates, **record/block size rounding** (a 1-byte write may read and rewrite a whole 128 KiB record on large-record filesystems), **journaling** (data or metadata written twice), RAID parity read-modify-write, mirroring |

**Operations are not equal.** "500 operations per second" says nothing without the type of operation. A cached read, a cold read, an async write, a sync write and a `stat` each cost something different. Size, randomness and CPU cost matter too. So always describe a workload by its operation mix, I/O sizes, read/write ratio, synchronous-write fraction, random versus sequential share, and working-set size.

#### Capacity and timestamps

When a filesystem fills, it slows down. Free blocks become scarce and scattered, so allocation costs more. Copy-on-write filesystems fragment badly near full. Keep headroom. Many sites alert at 80 to 85% and plan growth before then. **Access timestamps** turn every read into a metadata write. **`relatime`** (the default) and **`noatime`** reduce that cost.

### 10. Choosing and tuning filesystems

Every feature below was invented to solve a real problem. Filesystems differ in their features, and each feature has a cost. The table lists the main ones and which filesystems offer them.

| Feature | Meaning | Where |
|---|---|---|
| **Block vs extent allocation** | Block-based filesystems keep per-block pointers (many for big files, scattered placement); **extent-based** ones record contiguous runs (fewer pointers, better streaming and random locality) | ext4, XFS, btrfs use extents |
| **Journaling** | Atomic replay of metadata (and optionally data) after a crash | ext3/4, XFS |
| **Copy-on-write** | Never overwrite live data; atomic updates; snapshots; sequential writes; fragmentation when full | btrfs, ZFS |
| **Delayed allocation** | Choose blocks at flush time for contiguous placement | ext4, XFS |
| **Preallocation** (`fallocate`) | Reserve contiguous space up front (fast large writes, no ENOSPC mid-write) | ext4, XFS, others |
| **Allocation groups** | Parallel allocation and metadata per region | XFS (ext4 has block groups) |
| **Snapshots, compression, deduplication, checksums, scrub** | Data-management features with CPU and memory cost | btrfs, ZFS |
| **Online grow / shrink** | ext4: grow online, shrink offline; XFS: grow only | |
| **Quota** | User, group, project limits | ext4, XFS, others |

A short history explains many of these choices. The original Unix filesystem had one inode table and 512-byte blocks, and it fragmented its free list. It fell to a few percent of disk bandwidth. BSD's **Fast File System** added **cylinder groups**, which place inodes and data together. It also added larger blocks and fragments, and most later designs inherit them. ext2 came next, then ext3 with its journal. ext4 added extents, delayed allocation, large files and volumes, journal checksums and a faster fsck. XFS, from SGI, brought allocation groups, extents and scalability. ZFS and btrfs added pooled storage, copy-on-write, checksums and snapshots.

**Practical guidance for GPU and HPC hosts**:

- **Root and system**: ext4 or XFS, as the distribution defaults.
- **Local NVMe scratch** (datasets, caches, container image storage, fast checkpoints): XFS (or ext4) on a single NVMe, or on an `md` RAID 0 of several. Mount with `noatime,nodiratime`. Do not use `discard` continuously. Run `fstrim.timer` instead. Consider `nofail` for optional devices.
- **Container image and layer storage** (`/var/lib/containerd`, `/var/lib/docker`): XFS with `ftype=1` is required for overlayfs on XFS (the default in current `mkfs.xfs`). Give it its own filesystem, so a full image store cannot take down the root. Watch **inodes** there.
- **Many tiny files**: avoid them on any filesystem. Bundle them into shards (tar, WebDataset, TFRecord, Parquet, LMDB) at preparation time. A million-file dataset on a shared filesystem makes metadata the bottleneck.
- **Databases** (Postgres, etc.): ext4 or XFS, following the application vendor's mount-option advice. Avoid copy-on-write filesystems for write-heavy loads unless they are tuned.
- **Shared datasets and checkpoints**: a parallel or network filesystem, with node-local NVMe as the first hop for checkpoints.

Choose the filesystem by its workload, and keep the distribution default unless you have a measured reason to change it. If you are setting up a new node, check this list against your own workload before you format anything.

**Tuning knobs** apply only to measured problems. For ext4, you can read and change `tune2fs -l`, `-m` (reserved percentage), `-O` (features), and `-E` (stride and stripe-width). Sysfs tunables live under `/sys/fs/ext4/<dev>/`, such as `inode_readahead_blks`. `e2fsck -D` re-indexes directories. For XFS, use `xfs_info`, `xfs_growfs`, and `xfs_fsr` (defragment). The mount options `logbsize` and `allocsize` help streaming writes, and `allocsize=1g` can help large sequential writers. ZFS dataset properties include `recordsize` (match it to the I/O size), `compression=lz4`, `atime=off`, `primarycache`, `logbias` and `sync`. At the application level, use `posix_fadvise`, `madvise`, larger I/O sizes, `fsync` grouping, `O_DIRECT` with aligned buffers, and `fallocate`.

Change one knob at a time, so you know which one helped.

### 11. Methodology and tools

If you can measure only one thing, measure how long your application spends in file operations. **Start with latency analysis.** Measure the time of file operations at the layer you can reach. That can be the application's own metrics, system calls (`strace -T`, `perf trace`), or VFS and filesystem-level tracing. Prefer **distributions** (histograms) to averages, since cache hits dominate averages and hide outliers. **Transaction cost** shows the benefit. Suppose an operation takes 200 ms, and 180 ms of that is blocked in file I/O. Then the filesystem is 90% of the time, and removing its latency could give up to a 10x speedup. If only 2 ms is spent there, the filesystem is irrelevant, and you should look elsewhere.

Then work through the rest of the method. Use **performance monitoring** to watch operation rate and latency over time. Use **workload characterisation** to record the operation mix, sizes, read/write ratio, sync ratio, random versus sequential share, files involved, cache hit ratio, and who is doing the I/O and why. **Static performance tuning** covers how many filesystems you have, record size, atime, options, caches, devices, RAID, versions and resource controls. Next, tune the caches. Separate workloads onto their own filesystems or devices, the "separate spindles" idea for logs and data. Finally, run **micro-benchmarking** with the cache state under control.

**Benchmarking pitfall: working-set size.** Suppose you have 128 GB of RAM. A "random read" test on a 10 GB file is 100% cache hits, so it measures memory. The same test with `O_DIRECT` measures the device. On a 1 TB file, it mostly measures the device. A benchmark that does not state its working set and cache state is meaningless. Run it twice, cold and then warm. Flush caches between runs (`echo 3 > /proc/sys/vm/drop_caches` after `sync`). Use direct I/O when you want the device. Chapter 1.25 covers the details.

| Tool | Use |
|---|---|
| `df -hT`, `df -ih`, `du`, `ncdu`, `lsof +L1`, `findmnt`, `lsblk -o NAME,ROTA,SIZE,FSTYPE,MOUNTPOINTS`, `mount` | Capacity, inodes, which filesystem, rotational or not, mount flags |
| `free -h`, `vmstat 1`, `sar -B/-b/-d`, `/proc/meminfo`, `slabtop` | Cache size, paging, dirty pages, kernel caches |
| `iostat -xz 1` | Per-device IOPS, throughput, `await` (queue plus service time), `aqu-sz` (average queue length), `%util` |
| `pidstat -d 1`, `iotop -oPa` | Which process does the I/O |
| `cat /proc/pressure/io` | **PSI**: share of time tasks stall on I/O (`some`, `full`) |
| `strace -c / -T -e trace=file`, `perf trace` | Per-call counts and latency |
| `fatrace`, `opensnoop`, `filetop`, `ext4slower`, `xfsslower`, `ext4dist`, `cachestat`, `biolatency`, `biosnoop`, `biotop`, `bpftrace` | BPF/BCC tools: files opened, top files by I/O, slow operations, latency histograms, page-cache hit ratio (chapter 1.24) |
| `nfsiostat`, `nfsstat`, `/proc/self/mountstats` | NFS operation latency and RPC counts per mount |
| `fio`, `ioping`, `dd oflag=direct`, `bonnie++`, `iozone`, `mdtest`/`IOR` (parallel filesystems) | Benchmarks |
| `smartctl -a`, `nvme smart-log`, `dmesg`, `/sys/fs/*/errors_count` | Health |

Read `iostat -xz 1` as a set of columns.

```text
Device   r/s   w/s   rkB/s   wkB/s  await  aqu-sz  %util
nvme0n1  42.0  980.0 5376.0  62720   8.20    4.10   97.5
```

`%util` is the fraction of time the device had at least one request outstanding. On a single rotational disk, 100% means saturated. **On NVMe and arrays that run many requests in parallel, it is misleading.** One synchronous thread can show 100% while using a few percent of the drive's real capacity. So pair `%util` with `aqu-sz`, bandwidth and IOPS. A device at 100% util, with `aqu-sz` below about 4 and bandwidth far below the specification, means **the application's I/O pattern is the limit**. The cause is synchronous, single-threaded I/O, not the drive. Build queue depth with more threads or with `io_uring`. High `await` with moderate util points to queueing or backend latency, such as a noisy neighbour on a shared disk or a congested network storage path. `await` is wait time plus service time, which is the latency you care about.

Three symptoms point to three different problems.

| Symptom | Likely pattern | Direction |
|---|---|---|
| High IOPS, low MB/s per operation | tiny random I/O | Batch, larger blocks, fewer larger objects, cache |
| High MB/s, unremarkable IOPS | large sequential | Usually fine; check the NIC or bus instead of the disk |
| Latency spikes with normal averages | queueing and tail latency | Noisy neighbour, shared filesystem or backend queueing, write-back flush stalls |

Run `fio` for a quick check. Always point it at a safe test file, never at a device that holds data.

```bash
fio --name=randread --filename=/data/fio.test --size=4G --rw=randread --bs=4k --iodepth=32 --numjobs=4 \
    --direct=1 --ioengine=io_uring --runtime=30 --time_based --group_reporting
fio --name=seqwrite --filename=/data/fio.test --size=10G --rw=write --bs=1M --iodepth=16 --direct=1 \
    --runtime=30 --time_based --end_fsync=1
```

Read IOPS, bandwidth and the **latency percentiles** (p99, p99.9), not just the average. If you read only the average, you will miss the slow requests your users feel.

### How it fails

Storage failures repeat. If you see one of these symptoms on your node, start at the matching item. The list names the ones you will meet most, with the cause and the first fix for each.

1. **Device names changed after reboot, so the wrong disk was mounted.** `sdX` names come from enumeration order. Use UUID, label or `by-id` instead.
2. **Boot drops to emergency mode after an `fstab` edit.** The cause is usually a typo, a missing device or a wrong UUID. Test with `mount -a` and `findmnt --verify` before you reboot, and add `nofail` for optional devices.
3. **"No space left on device" with free bytes.** Check inodes (`df -i`), a read-only remount, a quota, a wrong or absent mount, reserved blocks and deleted-but-open files.
4. **Filesystem went read-only.** The cause is an I/O error or a journal abort (`errors=remount-ro`). Check `dmesg` and SMART, unmount, run `fsck`, and replace the disk. Do not simply run `mount -o remount,rw` and carry on.
5. **`fsck` on a mounted filesystem** corrupts it. Run it only on an unmounted filesystem, or on a read-only root in rescue mode.
6. **Data lost on power cut despite the journal.** The likely causes are buffered data that was never `fsync`ed, a device cache without power-loss protection, or `nobarrier`.
7. **`dd` or `mkfs` on the wrong device.** Verify with `lsblk -o NAME,SIZE,MODEL,SERIAL,MOUNTPOINT`, and prefer `/dev/disk/by-id` paths in scripts.
8. **Misaligned partitions or wrong stripe geometry.** Use 1 MiB alignment, and set `su`/`sw` and stride/stripe-width to match RAID.
9. **Cloned disks with the same UUID.** Duplicate UUIDs confuse `fstab`, and XFS refuses the second mount. Change the UUID.
10. **Performance collapses near 100% full.** Free space fragments and allocation gets costly. Keep headroom, run `fstrim`, defragment (XFS `xfs_fsr`), or add capacity.
11. **`O_DIRECT` fails with `EINVAL`.** The buffer, offset or length is unaligned.
12. **A large dirty cache causes periodic multi-second stalls.** A percentage-based `dirty_ratio` on a huge-RAM host is the usual cause. Use `vm.dirty_bytes` and `vm.dirty_background_bytes` instead.
13. **Checkpoint time grows with cluster size.** Metadata or stripe contention on the shared filesystem is the cause. Stagger the writes, shard them, and write node-local first.
14. **Benchmark numbers are fantasy.** The working set fits in cache, the block size is wrong, direct I/O is off, or there is only a single job. State and control the cache, size, queue depth and `fsync`.
15. **Continuous `discard` causes latency spikes.** Use `fstrim.timer`.
16. **tmpfs fills RAM.** `/dev/shm` or `/tmp` runs as tmpfs with no size limit, or Kubernetes uses a memory `emptyDir`. Set `size=` and monitor it.
17. **A full `/var/lib/containerd` or `/var/log`** takes down a node. Use separate filesystems and quotas, log rotation, and image garbage collection.

When a storage symptom appears, match it to one of these causes before you change anything.

### Checkpoint questions (20)

<details>
<summary>1. Trace a `read()` call from an application to the storage device and back, naming every cache along the path.</summary>

The request passes through these layers, in order. The C library's `stdio` buffer comes first, then the `read` system call. Next is the VFS, with its dentry cache and inode cache, then the filesystem driver (`ext4`, `XFS`, or the NFS or Lustre client). The **page cache** comes after that, and an optional second-level SSD cache such as `bcache` or L2ARC can sit beside it. The block layer merges requests and runs the I/O scheduler. Device mapper (`LVM`, `md`, `dm-crypt`) comes next, then the host adapter driver (`nvme`, `sd`). At the bottom is the physical device, with its own on-drive DRAM or SLC cache and its media.
</details>

<details>
<summary>2. What is the difference between logical I/O and physical I/O? Give two reasons physical I/O is smaller (deflated) and two reasons it is larger (inflated).</summary>

Logical I/O is what the application requests through system calls. Physical I/O is what actually reaches the block device. Page-cache hits make physical I/O smaller, or **deflated**. So do write cancellation and coalescing, and compression. Filesystem metadata and journaling writes make it larger, or **inflated**. Record and block-size rounding, which forces read-modify-write, does too. RAID parity and mirroring add to it as well.
</details>

<details>
<summary>3. Why do rotational HDDs perform poorly on random I/O while SSDs and NVMe drives excel, and what are write amplification and TRIM?</summary>

A rotational HDD must move a head and wait for the platter to turn. A random read takes about 8 ms, which gives 100 to 200 IOPS. NAND flash has no moving parts, and NVMe answers in 10 to 100 µs. Flash can only overwrite a page after erasing a much larger erase block. So the Flash Translation Layer (FTL) copies valid pages during garbage collection. That copying is **write amplification**. `TRIM`, issued through `fstrim`, tells the FTL which blocks are unmapped, so it can skip copying dead data.
</details>

<details>
<summary>4. Compare MBR (`msdos`) and GPT partition tables across disk size limit, partition count, resilience, and boot support.</summary>

MBR lives in the first 512-byte sector. It handles disks up to `2 TiB`, because it uses 32-bit sector numbers. It allows `4` primary partitions, or `3` primary plus `1` extended. It has no checksums and no backup table, and it boots through legacy BIOS. GPT supports disks in the multi-zettabyte range, with `128` partitions by default. It gives every partition a unique `PARTUUID` and a name. It keeps a CRC-protected header at the start of the disk and a backup table at the end. It boots through UEFI, or through BIOS with a `BIOS boot` partition.
</details>

<details>
<summary>5. How do `fdisk` and `parted` differ in when they write changes to disk, and how do you force the kernel to re-read a modified partition table?</summary>

`fdisk` edits an in-memory copy of the table and writes nothing until you enter `w`. Entering `q` aborts safely. `parted` applies every command to disk immediately. To make the kernel re-read the table, run `sudo partprobe /dev/sdX`, `sudo blockdev --rereadpt /dev/sdX`, or `partx`.
</details>

<details>
<summary>6. Why must partitions be aligned on `1 MiB` boundaries (`sector 2048`) on SSDs and `512e` disks, and how do you check `/sys/block/sdf/sdf2/start`?</summary>

Modern SSDs and `512e` drives use `4 KiB` physical pages, which is `8` times `512` bytes. Some use `8 KiB` pages instead. If a partition starts at a sector not divisible by `8`, a single 4 KiB read or write spans two physical pages. `1953126` in *How Linux Works* Ch. 4 is one example, since `1953126 / 8 = 244140.75`. Aligning at `1 MiB` (`sector 2048`) divides evenly into all power-of-two page and stripe sizes. To verify, read the `start` file in `/sys/block`, which reports the offset in 512-byte units. You can also run `parted /dev/sdX align-check optimal 1`.
</details>

<details>
<summary>7. Compare `ext4` and `XFS` on inode allocation, online/offline resizing, and large-file parallel I/O.</summary>

`ext4` allocates a fixed number of inodes at `mkfs` time, set with `-i` or `-N`. It can grow online and shrink offline, and it is a strong general-purpose filesystem. `XFS` allocates inodes on demand. It uses several **allocation groups** for highly parallel I/O on huge files and directories. It can grow online with `xfs_growfs`, but it **cannot** be shrunk.
</details>

<details>
<summary>8. What does `mkfs -t ext4` actually execute, and why does `Used + Available` in `df` not equal `Size`?</summary>

`mkfs -t ext4` is a front end that calls `mkfs.ext4`, which is a link to `mke2fs`. By default, `ext4` reserves `5%` of blocks for `root`, so system daemons can still log when a user fills the disk. You can change that with `tune2fs -m 1`, or with `-m 0` on data disks. `df` hides those reserved blocks from non-root `Available`. That is why `Used + Available` is smaller than `Size`.
</details>

<details>
<summary>9. Explain the six fields of `/etc/fstab`, the options `noatime`, `nofail`, and `_netdev`, and the safe validation routine before rebooting.</summary>

The six fields are: (1) source, such as `UUID=...`, `LABEL=...`, or `server:/path`; (2) mount point; (3) filesystem type; (4) mount options; (5) the `dump` flag, which is `0`; and (6) the `fsck` pass order, where `1` is root, `2` is other local ext4 disks, and `0` skips the check. `noatime` stops reads from writing access times. `nofail` stops systemd from dropping into emergency mode if an optional disk is missing. `_netdev` makes the mount wait for networking. Test your edits with `sudo findmnt --verify --verbose`, `sudo mount -a`, and `sudo systemctl daemon-reload`.
</details>

<details>
<summary>10. List the five distinct causes of `No space left on device` (`ENOSPC`) and the command that proves each.</summary>

Five causes produce `No space left on device` (`ENOSPC`), and each has a command that proves it. (1) Data blocks are full: run `df -h`. (2) Inodes are 100% used: run `df -i`. (3) The filesystem was remounted read-only after an I/O error: run `mount | grep ' ro,'` and `dmesg`. (4) A user, group or project quota is exceeded: run `repquota -a` or `xfs_quota`. (5) Deleted files are still held open: run `sudo lsof +L1`. The fifth cause can also mean you wrote into an unmounted directory on the small root filesystem. Check that with `findmnt -T /path`.
</details>

<details>
<summary>11. How do inodes, directories, and link counts work inside a traditional Unix filesystem (*How Linux Works* Section 4.5)?</summary>

An inode stores the file's metadata: type, permissions, UID and GID, size, timestamps, link count, and block or extent pointers. It does **not** store the filename. A directory is a file that maps `(filename -> inode_number)` pairs, and the walk starts from the root, `inode 2` on `ext4`. The link count tracks how many directory entries point at the inode. The data blocks and the inode are freed only when the link count is zero **and** no process holds the file open.
</details>

<details>
<summary>12. What does filesystem journaling (`data=ordered`) protect, what does it NOT protect, and how does Copy-on-Write (`btrfs`, `ZFS`) differ?</summary>

Journaling writes metadata transactions to a circular journal before it changes the in-place structures. After a crash, recovery takes seconds instead of hours of `fsck`. It does **not** protect dirty application data sitting in the page cache that was never `fsync()`ed. Copy-on-Write filesystems, such as `btrfs` and `ZFS`, never overwrite live blocks. They write new blocks and then swing the parent pointers atomically. That gives cheap snapshots and data checksums. The cost is fragmentation when the filesystem is nearly full.
</details>

<details>
<summary>13. What are the rules for running `fsck` (`e2fsck` / `xfs_repair`), what do the five `e2fsck` passes check, and why is the `-n` flag in `mke2fs -n` critical?</summary>

Never run a repairing `fsck` on a read-write mounted filesystem. The five `e2fsck` passes check, in order: (1) inodes, blocks and sizes; (2) directory structure; (3) directory connectivity; (4) link reference counts, putting orphaned inodes in `lost+found`; and (5) block and inode summary bitmaps. `sudo mke2fs -n /dev/sdb1` simulates the creation and prints the backup superblock numbers, such as `-b 32768`. Without `-n`, `mke2fs` overwrites the filesystem and destroys your data.
</details>

<details>
<summary>14. Summarize the 6-step workflow for enabling Linux disk quotas (*Supercomputers for Linux Sysadmins* Chapter 12) and how NFS quotas work.</summary>

Follow six steps. (1) Add `usrquota` or `grpquota` to `/etc/fstab`. (2) Remount read-only with `mount -o remount,ro /dev/sda6`. (3) Build the accounting database with `quotacheck -vugc /dev/sda6`. (4) Unmount and mount again with the new options. (5) Enable enforcement with `quotaon -va`. (6) Set soft and hard block and inode limits, plus grace periods, with `edquota` or `setquota` (`-u`, `-t`, `-T`, `-p`). Inspect the result with `repquota -a`. On an NFS server, run `rpc.rquotad` so clients can query quotas.
</details>

<details>
<summary>15. How does write-back caching work in the Linux page cache, and why should large-RAM GPU servers use `vm.dirty_bytes` instead of `vm.dirty_ratio`?</summary>

A normal `write()` copies bytes into dirty pages in the page cache and returns at once. Flusher threads write those pages out later. That happens when the data is older than `vm.dirty_expire_centisecs` (about `30 s`), when `vm.dirty_background_ratio` is crossed, or when `fsync()` is called. Writers block once `vm.dirty_ratio` is reached. On a `1`–`2 TB` RAM GPU server, `10%` of RAM is `100`–`200 GB` of dirty data. Flushing that much causes multi-second I/O stalls. Setting `vm.dirty_background_bytes` and `vm.dirty_bytes` to a few hundred MiB or a few GiB keeps those stalls short.
</details>

<details>
<summary>16. What is the safe 4-step pattern for atomically replacing a critical configuration or checkpoint metadata file on disk?</summary>

Write the new contents to a temporary file in the **same directory**, which means the same filesystem and inode table. Call `fsync()` on that file so its data reaches stable media. Call `rename()` (or `mv`) to swap the directory entry over the target name atomically. Finally, call `fsync()` on the parent directory.
</details>

<details>
<summary>17. What does `O_DIRECT` do, what three alignment rules does it enforce, and how does GPUDirect Storage (`GDS`) go one step further?</summary>

`O_DIRECT` bypasses the kernel page cache. Data moves directly between the storage device and the application's user-space buffer. The buffer address, the file offset and the transfer length must each be multiples of the device's logical block size, which is `512` or `4,096` bytes. Otherwise the call returns `EINVAL`. GPUDirect Storage (`GDS`, through `cuFile`) also removes the host-memory bounce buffer. It moves data by DMA directly between NVMe, or an RDMA NIC, and GPU `HBM` over PCIe.
</details>

<details>
<summary>18. Why is `iostat` `%util = 100%` misleading on NVMe SSDs and RAID arrays, and which columns reveal the truth?</summary>

`%util` shows only the share of time that at least *one* request was in flight. An NVMe SSD handles dozens of requests in parallel across its hardware queues. So a single thread that issues one synchronous `4 KiB` read at a time can drive `%util` to `100%`. In that case `aqu-sz` is `1.0`, and the drive sits below `5%` of its rated IOPS and bandwidth. Read `%util` together with `aqu-sz` (queue depth), `await` (total latency), `r/s` and `w/s`, and `rkB/s` and `wkB/s`.
</details>

<details>
<summary>19. Why is a random-read benchmark on a `10 GB` file meaningless on a server with `128 GB` of RAM, and how do you run an honest `fio` test?</summary>

A `10 GB` file fits entirely inside `128 GB` of RAM. After warm-up, the benchmark measures DRAM copy speed, not storage. To measure the device honestly, do one of three things. Pass `--direct=1` to use `O_DIRECT`. Make the working set much larger than RAM. Or drop caches before a cold-cache test with `sync; echo 3 > /proc/sys/vm/drop_caches`.
</details>

<details>
<summary>20. Why does a 64-node training job's checkpoint time jump from `45 seconds` to `8 minutes` on a shared parallel filesystem while local `iostat` is idle, and how do you fix it?</summary>

All 64 nodes issue `open`, `create`, `write`, `fsync` and `close` calls at the same time against the shared filesystem. That creates a **metadata storm**, which saturates the shared Metadata Server (`MDS`). The MDS load scales with node and file count, not with byte bandwidth. Fix it in one of three ways. Write checkpoints to fast node-local NVMe scratch (`/scratch`) first, then stage them asynchronously to shared or object storage. Use sharded or distributed checkpoint formats with fewer files. Or stagger the checkpoint intervals.
</details>

## 1.13 LVM, RAID and NVMe

### 1. Logical Volume Manager (LVM)

![LVM and md software RAID](/img/linux-prelims/44a-lvm-raid.jpg)

*Figure: PV/VG/LV, snapshots, online extend, md RAID levels and degraded arrays.*


#### The problem LVM solves

Here is the situation that motivates everything in this section. One volume is nearly full, and the filesystem on it is tied to one fixed place on one fixed disk. With plain partitioning, every change is expensive. To upgrade the disk you install it, partition it, create filesystems, copy the data, edit the configuration and reboot. To add capacity you pick a new mount point and split the data by hand. Each step touches the disk layout the whole machine depends on.

LVM, the Logical Volume Manager, adds a layer between the physical block devices and the filesystems. The physical devices are called **physical volumes**, and the pooled storage is called a **volume group**. From that pool you carve **logical volumes**, and each one behaves like an ordinary block device that can hold a filesystem or swap. You can grow, shrink (carefully), move, snapshot and remove logical volumes while the system runs. Usually you do not need to unmount anything.

The terms below appear in almost every LVM command, so it is worth learning them before you type anything.

| Term | Meaning |
|---|---|
| **PV** (physical volume) | A block device (partition, whole disk, RAID device, LUKS device, loop device) initialised for LVM. Carries a **header with metadata** describing its volume group, so the structure is self-describing |
| **VG** (volume group) | One or more PVs forming a storage pool. Identified by name and UUID |
| **PE** (physical extent) | The allocation unit of a VG (default 4 MiB). PVs are divided into PEs |
| **LV** (logical volume) | A block device allocated from the VG's extents; contains a filesystem or swap |
| **LE** (logical extent) | The LV's corresponding unit mapping onto PEs |
| **Segments / types** | How an LV's extents map to PEs: **linear** (the default), **striped** (RAID-0-like across PVs), **mirror/raid1/raid5/raid6/raid10** (LVM RAID), **thin** (thin-provisioned from a pool), **snapshot**, **cache** |

LVM2, the current implementation, is a set of **user-space tools**. A physical volume is just a plain block device, and user space can read it freely, so discovering the structure needs no kernel support. The kernel's part is the **device mapper**, a generic layer that maps ranges of a virtual block device onto other devices (section 2).

#### Looking at an LVM system

Start on a system that is already running, so there is something real to look at. These commands show the layout. Begin with the concise listings, and drill down only when something looks wrong.

```bash
sudo pvs; sudo vgs; sudo lvs            # concise listings
sudo pvdisplay; sudo vgdisplay; sudo lvdisplay    # detailed
sudo lvs -o +devices,segtype,lv_size    # show which PVs back each LV and the segment type
sudo lsblk -f                           # tree: disk > partition > LVM > filesystem and mountpoint
sudo vgs -o +pv_count,lv_count,vg_free_count
```

In `vgs`, the `#PV`, `#LV` and `#SN` columns count physical volumes, logical volumes and snapshots. `VSize` and `VFree` give the size and the free space. The `Attr` column is a short code. For example, `wz--n-` means writable, resizable, with normal allocation.

In `lvs`, the `Attr` column packs several facts into a string such as `-wi-ao----`. That means writable, inherited allocation, active and open. The first character gives the type: `V` is a thin volume, `t` a thin pool, `s` a snapshot and `r` a RAID volume. The last characters show health and state. The other columns are `LV`, `VG`, `LSize`, `Pool`, `Origin`, `Data%` and `Meta%`. `Data%` shows how full a thin pool or snapshot is.

Once LVM finishes its setup on your system (*How Linux Works* Section 4.4.1), logical volumes appear as block devices named `/dev/dm-0`, `/dev/dm-1`, and so on. The kernel can assign these `/dev/dm-N` numbers in any order from one boot to the next. For that reason, `udev` and LVM create two sets of symbolic links that use the volume group and logical volume names. The first set is `/dev/VG/LV`, for example `/dev/myvg/mylv1`. The second is `/dev/mapper/VG-LV`, for example `/dev/mapper/myvg-mylv1`. Any hyphen inside a VG or LV name is **doubled** in the second form. So `ubuntu-vg` and `root` become `/dev/mapper/ubuntu--vg-root`. Always use the stable `/dev/VG/LV` or `/dev/mapper/VG-LV` names in `/etc/fstab`, systemd units and bootloader configurations.

The LVM tools run in user space, but the kernel does the routing. Each read or write aimed at a logical volume, such as `/dev/dm-0`, must reach the matching sector on a real disk, such as `/dev/sdb1`. The kernel driver for this job is the **device mapper**, sometimes shortened to `devmapper`. It is a generic block-translation layer. It sits between the filesystem layer and the disk drivers.

#### How LVM finds its volumes

LVM cannot act until it knows what it owns. So before it does anything, it must scan the block devices for physical volumes. Its user-space tools take roughly these steps:

1. Find all the PVs on the system.
2. Group the PVs into volume groups by UUID, which each PV records.
3. Check that every PV a group needs is present.
4. Find the logical volumes in each group.
5. Work out how data maps from the PVs to the logical volumes.

Every PV starts with a header. The header names its volume group and the logical volumes inside it. Grouping works because each PV carries a UUID, a unique identifier string. If every required PV is present, LVM passes the layout to the kernel. You can look at the header yourself, although the output is rough:

```bash
# dd if=/dev/sdb1 count=1000 | strings | less
```

Any LVM command that works with PVs, such as `pvscan`, `lvs` or `vgcreate`, performs this scan. LVM then asks the kernel's device mapper to build the virtual devices. It does that through `ioctl` calls on `/dev/mapper/control`. Udev creates the friendly `/dev/mapper` names as the new devices appear.

#### Physical volumes in detail

A physical volume is more than a labeled slice of a disk. Its header also records the volume group and the logical volumes. The `pvs` command gives a short view:

```
# pvs
PV VG Fmt Attr PSize PFree
/dev/sda1 ubuntu-vg lvm2 a-- <10.00g 36.00m
```

The `pvdisplay` command shows more of the same PV:

```
# pvdisplay
--- Physical volume ---
PV Name /dev/sda1
VG Name ubuntu-vg
PV Size <10.00 GiB / not usable 2.00 MiB
Allocatable yes
PE Size 4.00 MiB
Total PE 2559
Free PE 9
Allocated PE 2550
PV UUID v2Qb1A-XC2e-2G4l-NdgJ-lnan-rjm5-47eMe5
```

Pause here, because this is where the three layers become real. A physical volume has no name of its own, only its block device. Logical volume names live at the group level and above. The PV does carry a UUID, because a volume group is built from PVs by that UUID. The "not usable" part is a sliver too small to hold a full extent.

The `a` in the `Attr` column means allocatable, so LVM may place new logical volumes on this PV. Nine free extents, about 36 MB, leave little room for new volumes. Here the PE counts match the group's usage, since this is the only PV.

#### Volume groups and logical volumes in detail

`vgdisplay` expands on the short `vgs` listing:

```
# vgdisplay
--- Volume group ---
VG Name ubuntu-vg
System ID
Format lvm2
Metadata Areas 1
Metadata Sequence No 3
VG Access read/write
VG Status resizable
MAX LV 0
Cur LV 2
Open LV 2
Max PV 0
Cur PV 1
Act PV 1
VG Size <10.00 GiB
PE Size 4.00 MiB
Total PE 2559
Alloc PE / Size 2550 / 9.96 GiB
Free PE / Size 9 / 36.00 MiB
VG UUID 0zs0TV-wnT5-laOy-vJ0h-rUae-YPdv-pPwaAs
```

`Open LV` counts the logical volumes in use. `Cur PV` counts the physical volumes in the group. The `VG UUID` identifies one group when two groups share a name. Most LVM tools, including `vgrename`, accept the UUID in place of the name.

A physical extent is a chunk of a physical volume, like a block on a larger scale. The PE size here is 4 MiB. Most extents being in use is not a warning. It shows the space given to logical volumes, not how full the filesystem is.

The `lvs` command lists logical volumes:

```
# lvs
LV VG Attr LSize Pool Origin Data% Meta% Move Log Cpy%Sync Convert
root ubuntu-vg -wi-ao---- <9.01g
swap_1 ubuntu-vg -wi-ao---- 976.00m
```

The `Attr` value `-wi-ao----` means writable, inherited allocation, active and open. `lvdisplay` adds the device path, the major and minor numbers, and the read-ahead setting. The `LV Path` is `/dev/ubuntu-vg/root`, which is a symbolic link to a `/dev/dm-N` device. A symbolic link, remember, is a small pointer the filesystem resolves to another path. The kernel uses the `dm-N` device itself, not the link.

#### Building: the standard sequence

Building a volume takes five steps: prepare the partition, create the group, add the logical volumes, make a filesystem and mount it. The commands follow the order you would use on a new disk. Type them one at a time, and check each result before moving on.

```bash
# 1. Prepare partitions (optional; a whole disk can be a PV). Use type "Linux LVM" (8e on MBR, 31 on fdisk's GPT list) so tools recognise it.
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

Notice that you do not need `pvcreate`, because `vgcreate` initialises a PV when none exists. If a new VG does not appear, run `pvscan` or `vgscan` to read the devices again.

#### Resizing: the two-step operation and its order

Growing a volume takes two steps, and the order matters. The logical volume and the filesystem inside it have separate sizes. If you grow only the LV, the filesystem still reports its old size. Add `-r`, short for `--resizefs`, to do both in one command. That calls `fsadm`, which in turn calls `resize2fs` for ext filesystems or `xfs_growfs` for XFS.

```bash
sudo lvextend -r -L +20G /dev/myvg/mylv1      # grow by 20 GiB, online, filesystem included
sudo lvextend -r -l +100%FREE /dev/myvg/mylv1 # use all remaining space
sudo lvresize -r -L 50G /dev/myvg/mylv1       # set an absolute size
```

If you prefer two separate commands, run `lvextend -L +20G ...` and then `xfs_growfs /data` or `resize2fs /dev/myvg/mylv1`. Growing is safe online for ext4 and XFS. Shrinking is a different story. ext4 must be unmounted, checked and shrunk *before* the LV is reduced. You can run `umount; e2fsck -f; resize2fs fs 40G; lvreduce -L 40G` by hand, or use `lvreduce -r`, which does the steps in the right order. XFS cannot be shrunk at all, so you must back up, recreate and restore. If you reduce the LV first, you destroy the tail of the filesystem. Always back up before you shrink.

#### Cloud pattern: the disk grew, grow everything above it

A cloud disk can be resized in the console, but the machine does not notice until you tell it. Work up the stack one layer at a time: the disk, then the partition, then the PV, then the LV and the filesystem.

```bash
# 1. The cloud disk (GCP PD, EBS) was resized in the console/API. Make the kernel see the new size:
echo 1 | sudo tee /sys/class/block/sdb/device/rescan          # SCSI/virtio; NVMe devices notice by themselves or: sudo nvme ns-rescan /dev/nvme1
# 2. Grow the partition (if partitioned)
sudo growpart /dev/sdb 1                                       # from cloud-guest-utils
# 3. Let LVM see the larger PV
sudo pvresize /dev/sdb1
# 4. Grow the LV and filesystem
sudo lvextend -r -l +100%FREE /dev/myvg/mylv1
```

### 3. Software RAID with `md`

Picture the moment a drive dies in the middle of a training run. What happens next depends on one decision made months earlier: which RAID level the volume uses. **RAID**, short for redundant array of independent disks, combines drives into one virtual device. The goal is capacity, speed or fault tolerance.

**Hardware RAID** runs on a controller card, which often has its own cache backed by a battery or capacitor. **Software RAID** runs in the operating system, through Linux `md`, LVM RAID or ZFS and btrfs. Modern CPUs make the parity calculation cheap. Software RAID also gives the operating system full sight of each drive, and it survives a dead controller. Most GPU servers use **software RAID (`md`)**.

Some storage servers still use hardware RAID, which hides the physical disks. When they do, you need the controller tools to see the drives (section 6).

#### RAID levels

The names sound cryptic until you ask one question of each: how does the array survive a dead drive, and what does that survival cost? RAID 0 stripes data across all drives and keeps no copy anywhere, so one dead drive takes the whole array with it. RAID 1 keeps a mirror, usually two copies, so it survives the loss of every drive except one. RAID 10 stripes across mirrored pairs, so one drive can fail per pair. RAID 5 and RAID 6 add parity, extra numbers from which the array can reconstruct a missing drive.

| Level | Layout | Capacity | Fault tolerance | Performance character |
|---|---|---|---|---|
| **linear / concat** | Drives filled one after another | Sum | None (any loss damages the array) | No striping; mostly for capacity |
| **RAID 0** | Data **striped** across all drives | Sum | **None**: one drive lost = all data lost | Best sequential and random throughput; scales with drive count |
| **RAID 1** | **Mirror** (usually two copies) | One drive | Survives all but one drive | Reads from any copy (good read scaling); writes at the speed of the slowest copy |
| **RAID 10** | Stripe across mirrored pairs | Half | One drive per pair (more with luck) | Good reads and writes; the usual choice for databases and mixed loads |
| **RAID 5** | Stripe with **one** parity block rotating across drives | N-1 | One drive | Good reads; **small writes are expensive** (read-modify-write) |
| **RAID 6** | Stripe with **two** parity blocks | N-2 | Two drives | Like RAID 5 but slower writes; preferred for large HDD arrays because rebuilds are long |

The table gives the trade-offs at a glance. Read it as a choice between capacity, safety and speed.

A few terms need explaining first. A **stripe** is data written across drives in **chunks**, also called the stripe unit. Chunks are often 64 to 512 KiB, and with `md` you set the size with `--chunk`. A **full-stripe write** writes every chunk plus parity at once, which is efficient. A **partial write** to a parity RAID is expensive. It needs **read-modify-write**: read the old data and parity, compute the new parity by XOR, then write both. That turns one small write into several I/Os. To get good performance, match the array's stripe size to the I/O size of your workload, and align the filesystem to the stripe. The command `mkfs.xfs -d su=...,sw=...` does this, and the tools usually detect the geometry from `md`.

A write-back cache with battery or capacitor backup hides the read-modify-write cost on hardware RAID. The catch is that if the battery fails, the controller falls back to write-through, and write performance drops suddenly. The **write hole** is a crash between the data write and the parity write, which leaves the stripe inconsistent. You can mitigate it with a write-intent bitmap, a journal device (`--write-journal`), or a copy-on-write RAID such as ZFS or btrfs.

**Rebuilds.** When you replace a drive, the array **rebuilds**, which means it resyncs or "resilvers". It reads all the surviving drives and writes the new one. A rebuild can take hours or days. It uses I/O that your workload also needs, so foreground performance suffers. Drives are growing larger faster than they are getting quicker. So the chance of a second failure, or an unrecoverable read error, during a rebuild keeps rising. That is why big spinning-disk arrays use RAID 6 or RAID 10 instead of RAID 5. It is also why rebuild speed limits exist (`dev.raid.speed_limit_min/max`). If you start a rebuild on a busy node, you will feel it as slow I/O for your jobs. Last, **RAID is not a backup**. It does not protect you from deletion, corruption, ransomware, fire or an application that writes garbage.

#### `mdadm`

The commands below cover the whole life of an array: creating it, inspecting it, persisting it across reboots, failing and replacing a member, and monitoring it.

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

Some habits make an `md` array much easier to live with. Refer to the array by its UUID, shown by `--detail`, and not by member names, because member names change. Set up email or metrics alerts for degraded arrays. A degraded RAID 1 keeps running perfectly, and then it can lose its last copy without anyone noticing. Scrub the array periodically. Test the rebuild procedure before you need it. Store `/etc/mdadm/mdadm.conf` and rebuild the initramfs after every change, so the array assembles at boot. Otherwise it may appear as `md127`. Metadata versions matter too. Version `1.2` is the default, with its superblock at 4 KiB from the start. Version `1.0` sits at the end, so a mirror member still looks like a plain filesystem to a bootloader, which is why it is used for `/boot/efi` mirrors. Version `0.90` is legacy.

#### Which RAID for what (GPU nodes)

| Purpose | Typical choice | Reason |
|---|---|---|
| Operating system | RAID 1 across two small drives (or the cloud's single root volume) | Survive one drive failure; DGX-class systems ship with a mirrored OS pair *(verify on your model)* |
| Local scratch, dataset cache, container image store, fast checkpoint staging | **RAID 0** across NVMe (or no RAID, separate mounts) | Maximum throughput, data is reproducible or copied elsewhere; losing one drive loses the array, so treat the volume as a **cache**, with the source of truth on shared storage |
| Valuable local data on a storage server | RAID 6 / 10, or distributed erasure coding (Lustre/Ceph/GPFS) | Fault tolerance without a single controller as a point of failure |
| Cloud | None (the provider replicates the disk); RAID 0 of several local SSDs for speed | Local SSD is ephemeral; persistent disks are already redundant |

Use the table to match a RAID level to the job the volume does. For scratch space, RAID 0 is fine when the data can be rebuilt. For anything you cannot lose, choose a redundant level and keep a separate backup.

### 4. NVMe in depth

![NVMe in depth and block-layer tools](/img/linux-prelims/45a-nvme-block-tools.jpg)

*Figure: NVMe queues and namespaces, nvme-cli, I/O schedulers and block-layer tools.*

The datasets, caches and checkpoints from the chapter opener sit on the drives this section is about. **NVMe**, Non-Volatile Memory Express, is a host-controller interface built for flash. A drive connects straight to **PCIe**, the high-speed bus that links cards and drives to the CPU. It can come as a U.2 drive, an M.2 stick, an E1.S or E3.S module, or an add-in card. It speaks the NVMe command set directly, instead of going through the SCSI and SATA layers that older drives needed.

#### Architecture

Start with how the names map to hardware, because you will see these names in every command. Each controller shows up as `/dev/nvme0`, a character device, with one controller per drive or per fabric connection. The controller manages one or more **namespaces**, such as `/dev/nvme0n1` and `nvme0n2`. These are block devices, and their partitions are named like `nvme0n1p1`. A namespace is a slice of storage with its own LBA format, either 512 B or 4 KiB blocks. Most drives expose one namespace, but **namespace management** can create several.

The data moves through **queues in host memory**. There is one **admin** queue pair, plus many **I/O submission and completion queue pairs**. The limits are up to 64 thousand queues, each up to 64 thousand entries deep. Linux creates **one queue pair per CPU** through blk-mq. So the CPU that issues an I/O also receives its completion interrupt (MSI-X). Nothing is shared, so there is no lock to wait on. This design is why NVMe scales to millions of IOPS with latency in the tens of microseconds. For comparison, the older SATA queue is 32 deep, and SAS is 256.

Completion usually comes by interrupt. For the lowest latency, you can poll instead, using `io_poll` or `io_uring` with `IORING_SETUP_IOPOLL`.

Bandwidth is limited by the **PCIe link**. A Gen3 x4 link gives about 3.5 GB/s. Gen4 x4 gives about 7 GB/s, and Gen5 x4 gives about 14 GB/s, each per direction. A drive running at x2, or at a lower generation, will be slow. Check the link state with `lspci -vv`, or read `/sys/class/nvme/nvme0/device/current_link_speed` and `max_link_width`.

For the I/O scheduler, `none` is the right choice for fast NVMe, because the drive and the multiqueue block layer do the work. `mq-deadline`, `kyber` and `bfq` can add latency without any gain.

NVMe has several features you will run into. **TRIM** (also called deallocate, through Dataset Management) tells the drive which blocks are free. **Namespaces** and **power states** come next. **APST** (autonomous power-state transitions) moves the drive into low-power states on its own. Aggressive low-power states can add latency, and some drives behave badly with them. The kernel parameter `nvme_core.default_ps_max_latency_us=0` disables the deep states. Other features are **end-to-end protection**, **Zoned Namespaces** (ZNS), **Key Per I/O**, **SR-IOV** virtual functions for cloud and virtualisation, and **namespace sharing** across hosts in fabrics.

#### `nvme-cli`

The `nvme-cli` tool is your window into every drive on the node. The commands below cover listing, identification, health, and the destructive operations.

```bash
sudo apt install nvme-cli           # RHEL: sudo dnf install nvme-cli
sudo nvme list                       # all NVMe namespaces: node, model, serial, firmware, usage, size
sudo nvme list-subsys                # subsystems and paths (multipath view)
sudo nvme id-ctrl /dev/nvme0 | head -40    # controller: model, serial, firmware, max queues, namespace count, features
sudo nvme id-ns /dev/nvme0n1         # namespace: size, LBA formats (lbaf), current format, nuse
sudo nvme smart-log /dev/nvme0       # health (see below)
sudo nvme error-log /dev/nvme0       # recent errors
sudo nvme fw-log /dev/nvme0          # firmware slots
sudo nvme format /dev/nvme0n1 --lbaf=1    # LOW-LEVEL FORMAT: DESTROYS ALL DATA; changes block size (e.g. to 4 KiB)
sudo nvme sanitize ...               # crypto-erase / block-erase (destructive)
sudo nvme create-ns / attach-ns / delete-ns   # namespace management (drive must support it; destructive)
sudo nvme get-feature /dev/nvme0 -f 0x0c    # e.g. autonomous power state transition
sudo nvme telemetry-log ...
```

Read the commands above as two groups. The first group only reads information, such as `list`, `id-ctrl` and `smart-log`, so it is safe on a live node. The second group changes the drive. `format`, `sanitize` and the namespace commands destroy data or alter the drive, so keep them away from a production node.

**Reading `smart-log`.** Field names vary a little between versions. The most important field is `critical_warning`. Any value other than 0 needs action, since it can mean the spare capacity is low, the drive is too hot, reliability is reduced, the drive has gone read-only, or the volatile memory backup has failed. The `temperature` field, along with the warning and critical temperature time, tells you how long the drive spent hot. Compare `available_spare` with `available_spare_threshold`. Then watch **`percentage_used`**. It estimates how much of the drive's life you have used, against its endurance rating, so plan the replacement before it reaches 100. The `data_units_read/written` fields count units of 512,000 bytes. Multiply them to get totals, and compare the writes with the drive's endurance, given as **TBW/DWPD**. If you see a `media_errors` count that keeps rising, or a non-zero `num_err_log_entries`, the media is failing. `unsafe_shutdowns` counts power losses without a clean shutdown, and `power_on_hours` counts the hours the drive has run. You should collect these values from every node you run. Fleet monitoring does the collecting for you. You can use `nvme-cli`, `smartctl -a /dev/nvme0`, Prometheus `node_exporter`'s textfile collector, or DCGM-adjacent tooling. Alert on `critical_warning`, `media_errors`, `percentage_used`, rising temperature and unsafe shutdowns.

**Thermal throttling.** NVMe drives slow themselves down when they get hot. If one drive is 30% slower than identical neighbours, the cause is often heat or airflow, or different firmware. Compare the `smart-log` temperatures and the "time above warning" across nodes.

**Firmware.** Two drives of the same model can run different firmware, and then they behave differently with no clear reason. Inventory the firmware with `nvme list` and `id-ctrl`. Update it through the vendor tools during a maintenance window, using `nvme fw-download` and `fw-commit`, or the distribution's `fwupd`.

### 5. Disk performance: the method

![Disk performance method: iostat columns, iotop, fio, NVMe health and latency tracing](/img/linux-prelims/21-disk-performance.jpg)

*Figure: USE method for disks, iostat fields, fio, nvme-cli and SMART health, latency histograms and troubleshooting.*

Chapter 1.12 section 9 covers the filesystem layer. This section covers the block device and everything below it. The time scales and concepts are in 1.12 section 2.

#### Concepts you need

When a disk looks slow, you need to know where the time goes. Start with the parts of I/O time. A request has *wait time*, the time it spends queued in the OS or on the device. It also has *service time*, the time the device spends working. Together they make *request time*, which is what you feel, and what `iostat` reports as `await`. Modern devices queue work internally and handle many requests at once. So a "service time" derived from utilisation (`util / IOPS`) is only a rough single-queue estimate.

IOPS are not all equal. 5,000 sequential IOPS on a rotational disk can be far faster than 1,000 random ones. Flash IOPS depend on the I/O size and the direction. You should never compare IOPS numbers without knowing the I/O size, the mix of random and sequential, the read/write ratio, the queue depth and whether the test was buffered.

Non-data commands, such as a cache flush or a TRIM/UNMAP, occupy the device and affect latency. Keep them in mind when a device looks slow for no clear reason.

Two words get mixed up here. **Utilisation** is the fraction of an interval the device was busy. **Saturation** is the work queued beyond what the device can service, measured as the average wait-queue length. A device can sit at 100% busy with no queue, and then it is busy but not saturated. A device can also saturate while its utilisation is below 100%, when the average over an interval hides bursts. Virtual disks make this harder. A RAID controller, a SAN or a cloud volume shows the OS only the virtual device's utilisation, not what the physical disks are doing. A "100% busy" volume built from many disks may still accept more work. A write-back cache hides how busy the device is. A hardware RAID rebuild is invisible to the OS.

**I/O wait** (`wa` in `top` or `vmstat`) is the idle CPU time spent while threads wait on disk I/O. It is easy to misread. Add a CPU-hungry process and `wa` falls, even though the disk problem is still there. A more reliable metric is the time that application threads spend blocked on disk I/O. Use `wa` as a hint, meaning "the disks are busy and the CPUs are idle". Do not treat it as a measurement.

Disk latency does not hurt an application when the I/O is **asynchronous**, such as write-back, read-ahead, or a background thread. It hurts when the application waits for each I/O before it continues.

#### Methods, in a sensible order

Work through these methods in order. Each one builds on the last.

1. **USE method** (utilisation, saturation, errors) for **each device** and each **controller or transport**. Check **errors first**, in SMART data, the kernel logs and the controller logs. A redundant array keeps working while it is degraded, so errors can go unnoticed for a long time. Controller and bus limits are often overlooked. These include throughput in MB/s, operations per second, PCIe link width and speed, and SAS or NVMe lane counts. If total throughput or IOPS always levels off at the same value under different workloads, suspect a controller or transport limit.
2. **Performance monitoring** over time. Track per-disk utilisation and response time, and IOPS and throughput for capacity planning. Look for imbalance across the disks. Utilisation above about 60% may already cause queueing delays. Sustained 100% is very likely a problem, but remember the NVMe caveat from 1.12.
3. **Workload characterisation**. Record the I/O rate, throughput, I/O size, read/write ratio, random versus sequential pattern, which applications and files are involved, how the load balances across disks, the arrival-time distribution, how synchronous the application is, the errors, and the non-data commands. Record maxima and distributions, not only averages. For example, a light random-read workload might average 350 IOPS with 8 KiB reads. It might also show short sequential write bursts of 2 to 5 seconds, reaching 4,800 IOPS and 560 MB/s. The average hides the bursts, and the bursts are what cause trouble.
4. **Latency analysis**. Measure at several layers: the application, the filesystem, the block layer, the driver and the device. If an outlier has the same latency at every layer, the device or the driver is the cause. If the latency is large at the filesystem but small below it, look at filesystem locking, queueing or related metadata I/O. Use histograms rather than averages, and trace individual I/Os when you need to explain an outlier. If you only read averages, you will miss the outlier that hurts your job.
5. **Static performance tuning**. Check how many disks there are, what types they are (SMR or TLC?), their firmware versions, the controllers and the slots they sit in (is the HBA in an x8 slot?), the RAID layout and stripe width, multipath, driver and firmware bugs, cache sizes, battery status and I/O resource controls. A common real-world cause of poor array performance is a configuration choice, such as a very wide parity stripe. It is not a fault.
6. **Cache tuning**, **resource controls**, **micro-benchmarking** (to find the device's limits), **scaling** (below), and **event tracing**. Use event tracing as a last resort. It has overhead, and writing the trace to the disk you are tracing creates a feedback loop.

**Scaling.** To size a system, start from the target throughput and IOPS. Then compute the number of devices at a target utilisation of about 50%, not at their maximum. Driving disks to 100% queues requests and wrecks latency. Factor in the RAID write penalties. Then check the controllers, the transports and the CPU cycles per I/O. The old advice was "add more spindles". The new advice is "add more flash".

### 6. Tools for the block layer

When a disk misbehaves, you need the right tool for the question. A training run has slowed, and you suspect storage. The table below lists the main tools, with what each one shows. Start with the cheap ones, and move to the heavier tracers only when they are needed.

| Tool | Shows | Notes |
|---|---|---|
| **`iostat -xz 1`** | Per-device `r/s w/s rkB/s wkB/s rrqm/s wrqm/s` (merged requests), `r_await w_await await`, `areq-sz`, `aqu-sz`, `%util` | Cheap (kernel keeps the counters by default), the first command to run; `-p ALL` per partition; `-s` short form; the figures are interval averages; `%util` caveat above |
| **`sar -d -p 1`** | Same counters, and history if `sysstat` is collecting | "What was the disk doing at 03:10?" |
| **`/proc/diskstats`, `/sys/block/DEV/stat`** | Raw counters | What `iostat` reads |
| **PSI**: `cat /proc/pressure/io` | `some`/`full` share of time tasks were stalled on I/O (10/60/300 s averages) | Good health signal: `full` close to `some` means I/O pressure stalls *all* runnable tasks |
| **`pidstat -d 1`**, **`iotop -oPa`** | Which process does the I/O (kB read/written, `iodelay`) | `iotop` shows threads |
| **`perf trace`, `perf record -e block:*`** | Block tracepoints | `perf script` to read |
| **`biolatency`** (BCC/bpftrace) | Histogram of block I/O latency; `-D` per disk, `-F` by flags | Shows multimodal distributions (cache hits vs misses) and outliers; far better than averages |
| **`biosnoop`** | One line per I/O: time, process, PID, disk, R/W, sector, bytes, latency | Event tracing; overhead at high rates |
| **`biotop`** | `top` of block I/O by process | |
| **`biostacks`** | Latency with the stack that initiated the I/O | Why was this I/O issued? |
| **`blktrace` / `blkparse` / `btt`** | Full block-layer event tracing: queue, merge, issue, complete | Heavy; for deep dives and replay |
| **`bpftrace`** | Custom one-liners, e.g. `bpftrace -e 'tracepoint:block:block_rq_issue { @[args->rwbs] = hist(args->bytes); }'` | I/O size distributions per type |
| **`smartctl -a /dev/sdX`**, **`nvme smart-log`** | Drive health: reallocated/pending sectors, CRC errors, wear, media errors, temperature, hours | The first-error early warning; `-d megaraid,N` and similar query disks behind RAID controllers |
| **`storcli`/`perccli`/`MegaCli`/`arcconf`** | Hardware RAID controller state: virtual drives, patrol reads, consistency checks, battery/capacitor, event logs, rebuild rate | Vendor-specific; check what the controller did at 03:00 (a "patrol read" is a background read of all blocks that can affect performance) |
| **SCSI logging**: `echo 03333333333 > /proc/sys/dev/scsi/logging_level` (or `scsi_logging_level -s --all 3`) | Kernel logs SCSI commands and results | Floods the log; for debugging timeouts and errors |
| **`/sys/block/DEV/queue/*`**, **`lsblk -t`** | Queue depth, scheduler, rotational, sizes, read-ahead | |
| **Visualisations** | Latency heat maps, offset heat maps, line graphs | A latency heat map (time on x, latency on y, colour = count) reveals bimodality and drifting outliers that a line graph averages away |

**Reading `iostat -x`.** The `rrqm/s` and `wrqm/s` fields count merged requests per second. Those are adjacent I/Os that the block layer combined, which cuts the cost per I/O. The `r/s` and `w/s` fields count completed requests, and `rkB/s` and `wkB/s` give throughput. The `areq-sz` field is the average request size. Small values with high IOPS point to small random I/O. `aqu-sz` is the average queue length, which is your saturation signal. `r_await` and `w_await` give the milliseconds spent in the queue plus service time. Finally, `%util` gives the busy fraction. Newer versions have dropped the old `svctm` field, because it was unreliable.

If you are unsure where to begin, look at `r_await` and `w_await` first, and compare them with what you expect. Use a few rules of thumb, and apply them to your own numbers. For a single HDD, `%util` near 100%, a growing `aqu-sz` and an `await` of tens of milliseconds mean the disk is saturated. For flash, watch `await` and the percentiles from `biolatency`. For arrays, look at the individual members too, since the virtual device can hide a single bad drive.

#### Tuning knobs

- **I/O priority.** `ionice -c 3 -p PID` puts a process in the idle class, which suits backups that must not disturb production. `-c 2 -n 0..7` is best-effort. `-c 1` is real-time, and it can starve other processes. These settings work only with schedulers that implement priorities.
- **cgroup I/O control.** cgroup v2 offers `io.max` and `io.weight`. systemd exposes them as `IOWeight=`, `IOReadBandwidthMax=` and `IOWriteIOPSMax=`. They limit a group of processes with fixed IOPS or bandwidth caps per device, or with proportional weights. This is how multi-tenant nodes stop one job from taking all of the local disk, for example with `echo "259:0 rbps=200M wbps=100M" > io.max`. A disk bottleneck can turn out to be a limit that someone imposed, not the device itself.
- **Queue parameters** in `/sys/block/DEV/queue/`. These include `scheduler` (`none`, `mq-deadline`, `kyber`, `bfq`), `nr_requests`, `read_ahead_kb`, `max_sectors_kb`, `rq_affinity`, `nomerges` and `add_random`. The defaults are generally right for NVMe. Test before and after with the same benchmark.
- **Device settings.** `hdparm` controls the write cache (`-W`) and power management (`-B` and `-S`). Several of its options are marked DANGEROUS in its manual, so do not experiment on data disks. Controllers have their own settings, such as rebuild rate, patrol-read rate, cache flush interval, and write-back versus write-through policy.

Save whatever you choose with udev rules or `tuned` profiles, not with `echo` typed into a shell. Chapter 1.10 covers udev.

### How it fails

Most storage incidents follow a pattern you can learn. Each item below names the symptom, the cause and the fix.

1. **The LV was extended, but the filesystem was not grown.** You run `df` and the size has not changed. Use `lvextend -r`, or run `xfs_growfs` or `resize2fs` yourself.
2. **Shrinking in the wrong order corrupts the filesystem.** Shrink the filesystem first, then the LV. XFS cannot shrink at all.
3. **`lvremove vg lv` with a space removes more than you intended.** Type `VG/LV` with a slash, and read each prompt.
4. **A thin pool filled to 100%, in data or metadata.** The volumes go read-only or become corrupt. Monitor `Data%` and `Meta%`, enable autoextend, and do not over-provision beyond what you can add.
5. **A snapshot filled up and became invalid.** Size snapshots carefully, monitor them, and remove them promptly.
6. **A cloned VM or disk copy has duplicate PV and VG UUIDs and names.** LVM refuses to activate it, or activates the wrong one. Fix it with `vgimportclone`, rename the VG, or filter the devices.
7. **The boot fails because the root VG was not activated.** The initramfs may lack the LVM modules or the `rd.lvm.vg` setting, a filter may exclude the PV, or a disk may be missing. From the emergency shell, run `lvm vgchange -ay`, then rebuild the initramfs.
8. **An `md` array assembles as `/dev/md127`, or not at all, after a reboot.** The `mdadm.conf` entry is missing, or the initramfs is stale. Run `mdadm --detail --scan` and update the initramfs.
9. **A RAID array stays degraded without anyone noticing.** No monitoring is in place, so a second failure then loses the data. Alert on `[U_]`, set up `mdadm --monitor`, and run scrubs.
10. **A RAID 0 volume is lost when one NVMe fails.** This is by design. Keep the source data elsewhere, and automate the rebuild.
11. **A RAID 5 or RAID 6 rebuild takes days and fails on a second error.** Prefer RAID 6 or RAID 10 for large spinning disks. Replace disks early when SMART warns, and test your restores.
12. **An NVMe drive runs at reduced PCIe width or speed.** Reseat the drive, check the BIOS lanes and the cabling, and compare `LnkSta` to `LnkCap`.
13. **An NVMe drive throttles or errors silently.** Check `nvme smart-log` for `critical_warning`, temperature and `media_errors`. Then check the airflow and the firmware.
14. **Multipath shows duplicate devices, or LVM or the filesystem sits on a single path.** Fix the blacklist and the filter, and build on `/dev/mapper/mpathX`.
15. **dm-crypt limits NVMe throughput.** The crypto work queue is CPU-bound. Use the hardware features, adjust the queue flags, or encrypt in the application or the hardware.
16. **An NVMe-oF connection loss leaves hung processes behind.** Tune `ctrl_loss_tmo`, monitor the paths, and expect processes in `D` state.
17. **`%util` reads 100% on NVMe, so you conclude the disk is saturated.** Check the queue depth and the bandwidth before you decide (chapter 1.12).
18. **A benchmark destroys data.** A write test points at a raw device that holds data. Use files on a fresh filesystem, or the `--readonly` option.
19. **The cache hit rate is 0% in every epoch.** The file names do not match, the cache directory does not persist across restarts, or evictions outpace insertions.
20. **A checkpoint copy failed silently after the local copy was deleted.** Verify checksums before you delete anything, and keep an older durable checkpoint.

Pick the item that matches your symptom, and check its first step before you change anything else.

### Checkpoint questions (20)

<details>
<summary>1. Define PV, VG, PE, and LV, and explain how LVM's user-space tools and the kernel's device mapper (`devmapper`) divide the work.</summary>

A Physical Volume (`PV`) is a disk or partition with an LVM metadata header. A Volume Group (`VG`) pools one or more PVs and cuts them into Physical Extents (`PE`s, default `4 MiB`). A Logical Volume (`LV`) is a virtual block device carved out of the VG's extents. LVM's user-space tools scan the PVs, read the metadata and work out the extent mappings. Then they program the kernel's **device mapper** (`/dev/mapper/control`) to route sector requests from `/dev/dm-N` to the physical disks.
</details>

<details>
<summary>2. Why does LVM create `/dev/VG/LV` and `/dev/mapper/VG-LV` symlinks instead of having you mount `/dev/dm-0`, and why are internal dashes doubled?</summary>

The kernel numbers `/dev/dm-0`, `/dev/dm-1` and so on in activation order, so the numbers can change across reboots. `udev` creates stable symlinks from the VG and LV names. In `/dev/mapper/VG-LV`, any hyphen inside the VG or LV name is doubled, as in `ubuntu--vg-root`. That way, the single hyphen can only mean the boundary between the VG and the LV.
</details>

<details>
<summary>3. What is the difference between `lvextend -L +20G` and `lvextend -r -L +20G`, and why is shrinking an LV dangerous?</summary>

`lvextend -L +20G` grows only the block device, so the filesystem keeps its old size and `df` does not change. Adding `-r` (`--resizefs`) also calls `fsadm`, which runs `resize2fs` or `xfs_growfs` to grow the filesystem online. Shrinking is dangerous because if you reduce the LV before the filesystem, you slice off live filesystem blocks. XFS cannot be shrunk at all.
</details>

<details>
<summary>4. How do you replace a failing disk in a Volume Group online without downtime, and why must `lvremove` use `VG/LV` with a slash?</summary>

Add the new disk to the VG with `sudo vgextend myvg /dev/sdc1`. Move every allocated extent off the old disk, online, with `sudo pvmove /dev/sdb1`. Take the old PV out of the VG with `sudo vgreduce myvg /dev/sdb1`, then wipe its PV label with `sudo pvremove /dev/sdb1`. In `lvremove myvg/mylv2`, the slash marks the LV. If you type a space, as in `lvremove myvg mylv2`, LVM deletes *every* LV in `myvg`.
</details>

<details>
<summary>5. How do classic copy-on-write LVM snapshots and LVM thin pools (`--thinpool`) work, and what happens if either reaches 100% full?</summary>

A classic copy-on-write snapshot copies the original blocks into a fixed-size snapshot area each time the origin LV is written. If that area reaches 100%, the snapshot is permanently invalidated and dropped. A thin pool hands out blocks on demand to over-provisioned thin volumes, and its snapshots are cheap. If the pool's `Data%` or `Meta%` reaches 100% without auto-extension, writes hang or the volumes become corrupt.
</details>

<details>
<summary>6. Read the `dmsetup table` line `myvg-mylv1: 0 20971520 linear 8:33 2048` and name five other device-mapper target types.</summary>

The line maps logical sectors `0` through `20,971,519` of `/dev/mapper/myvg-mylv1` in a straight line onto the block device `8:33`, starting at sector `2048`. Those sectors add up to `10 GiB` in 512-byte units. Other device-mapper targets include `striped`, `raid`, `thin`/`thin-pool`, `crypt` (`dm-crypt`/LUKS), `multipath`, `cache`/`writecache`, `verity` and `error`.
</details>

<details>
<summary>7. How do `dm-crypt` / LUKS and `dm-multipath` (`multipathd`) fit into the storage stack, and what is the golden rule for multipath + LVM?</summary>

`cryptsetup open` creates an encrypted `/dev/mapper/<name>` device through `dm-crypt`. `multipathd` takes several physical paths, such as `sdb` and `sdc`, that share one storage `WWID`, and combines them into a single `/dev/mapper/mpathX` device. The golden rule is to create filesystems and LVM PVs on `/dev/mapper/mpathX`, and never on the component paths `sdb` or `sdc`. Filter the component paths out in `lvm.conf`.
</details>

<details>
<summary>8. Compare RAID 0, RAID 1, RAID 5, RAID 6, and RAID 10 across capacity, fault tolerance, and small-write I/O penalty.</summary>

RAID 0 gives you `N` drives of capacity, `0` drives of fault tolerance, and `1` I/O per write. RAID 1 gives one drive of capacity, `N-1` drives of tolerance, and `2` I/Os per write for a two-way mirror. RAID 5 gives `N-1` capacity, tolerates `1` drive, and needs `4` I/Os per small write: read the old data, read the old parity, write the new data, write the new parity. RAID 6 gives `N-2` capacity, tolerates `2` drives, and needs `6` I/Os per small write. RAID 10 gives `N/2` capacity, tolerates one drive per mirror pair, and needs `2` I/Os per write.
</details>

<details>
<summary>9. What is the RAID "write hole", why are RAID 5 rebuilds risky on large disks, and why is RAID not a backup?</summary>

The write hole happens when power is lost between the data write and the parity write, which leaves the stripe inconsistent. You can mitigate it with `--bitmap=internal`, a journal device, or a copy-on-write RAID. On multi-terabyte drives, a degraded RAID 5 rebuild reads every sector of every surviving drive. That can take hours or days, and it risks a second drive failure or an unrecoverable read error (`URE`). RAID only protects you from drive hardware failure. It copies `rm -rf`, filesystem corruption and ransomware to every disk at once.
</details>

<details>
<summary>10. Write the `mdadm` commands to create a 4-NVMe RAID 0 scratch array, persist it across reboots, and trigger a monthly parity/mirror scrub.</summary>

To create the array, run `sudo mdadm --create /dev/md0 --level=0 --raid-devices=4 --chunk=256K /dev/nvme[1-4]n1`. To persist it, append the output of `sudo mdadm --detail --scan` to `/etc/mdadm/mdadm.conf` with `tee -a`, then run `sudo update-initramfs -u` (or `sudo dracut -f`). That stops the array from coming back as `/dev/md127`. To scrub a redundant array, such as `md1`, run `echo check | sudo tee /sys/block/md1/md/sync_action`, then read `/sys/block/md1/md/mismatch_cnt` to see the result.
</details>

<details>
<summary>11. How do NVMe controllers, namespaces, and per-CPU queues work, and why is the `none` I/O scheduler used for NVMe?</summary>

An NVMe controller, such as `/dev/nvme0`, manages one or more namespaces, such as `/dev/nvme0n1`. It talks over PCIe through up to `64,000` queue pairs, each `64,000` commands deep. Linux's `blk-mq` layer gives each CPU core its own submission and completion queue pair, with dedicated MSI-X interrupts and no shared lock. The drive hardware already arbitrates those deep parallel queues, so the `none` scheduler skips the software reordering and its overhead.
</details>

<details>
<summary>12. Which fields in `sudo nvme smart-log /dev/nvme0` must be monitored across a GPU fleet?</summary>

Watch `critical_warning`, which must stay at `0`. `media_errors` and `num_err_log_entries` must stay at `0`, or at least must not keep rising. `percentage_used` shows the wear against the rated TBW or DWPD. Compare `available_spare` with `available_spare_threshold`. Track `temperature` and the time spent at warning and critical temperatures, since that reveals thermal throttling. Finally, watch `unsafe_shutdowns`.
</details>

<details>
<summary>13. How does NVMe over Fabrics (`NVMe-oF`) work over RDMA or TCP?</summary>

An NVMe-oF target exports storage subsystems, each identified by an `NQN` (*NVMe Qualified Name*). The Linux host loads `nvme-rdma` or `nvme-tcp`, then discovers the subsystems with `sudo nvme discover -t rdma -a 10.0.0.5 -s 4420`. It attaches the remote namespaces as local `/dev/nvmeXnY` block devices with `sudo nvme connect -t rdma -n <NQN> -a 10.0.0.5 -s 4420`. Redundant fabric paths are handled by native NVMe multipath. If you want to see the paths, run `nvme list-subsys`, which shows you what the host is connected to.
</details>

<details>
<summary>14. In Gregg's disk performance methodology (`SP` Chapter 9), what is the difference between utilization and saturation, and why is `wa` (I/O wait) misleading?</summary>

Utilization (`%util`) is the fraction of time that at least one request was on the device. Saturation (`aqu-sz`) is the work queued beyond what the device can service right away. `wa` (CPU I/O wait) measures idle CPU time while at least one thread is blocked on disk I/O. It is misleading because starting an unrelated CPU-bound process makes `wa` drop, even though the disk bottleneck has not changed.
</details>

<details>
<summary>15. Why should disk capacity be scaled to a target utilization of `~50%` rather than `100%`, and why check controller/bus limits in the USE method?</summary>

Above about `60%` average disk utilization, bursty arrivals create queueing delays. The `await` figure spikes non-linearly as utilization approaches `100%`. In the USE method, checking the controller's IOPS and throughput ceilings, and the PCIe lane widths, catches a case where each drive is fine but the HBA or PCIe switch is saturated. For reference, an x4 Gen4 link gives about `7 GB/s`, and an x4 Gen5 link about `14 GB/s`.
</details>

<details>
<summary>16. Contrast `fio` at `--iodepth=1` versus `--iodepth=64 --numjobs=4`, and explain why `ioping` is safe on live production disks.</summary>

`fio --iodepth=1` measures the latency of one unloaded request, and the IOPS a single synchronous reader gets, about `~80,000`. `--iodepth=64 --numjobs=4` fills the parallel hardware queues, so it measures peak throughput, about `~1,000,000` IOPS. `ioping -c 10` sends just one `4 KiB` probe per second, which costs about `~0.4%` utilization. That measures live latency without disturbing production jobs.
</details>

<details>
<summary>17. How do `biolatency`, `biosnoop`, `biostacks`, and `blktrace` complement `iostat -xz`?</summary>

`iostat -xz` gives per-second averages, such as `r_await`, `w_await` and `aqu-sz`. Averages hide bimodal distributions, where cache hits and misses look very different. `biolatency` draws a histogram of block I/O latency for each device. `biosnoop` logs every block I/O with its process PID, sector and latency. `biostacks` records the kernel and user call stack that issued the slow I/Os. `blktrace` traces queueing, merging and completion inside the block layer.
</details>

<details>
<summary>18. How do you throttle a noisy container's or cgroup's disk bandwidth and IOPS under `cgroup v2`?</summary>

Write per-device major:minor limits to `io.max`. For example, `echo "259:0 rbps=200M wbps=100M riops=10000 wiops=5000" > /sys/fs/cgroup/job/io.max` sets read and write bandwidth and IOPS caps. Alternatively, set `IOReadBandwidthMax=`, `IOWriteBandwidthMax=` and `IOWeight=` on the systemd unit or scope.
</details>

<details>
<summary>19. Trace the 8 layers of the AI storage-to-GPU data path and explain how to find why a training job gets `150 MB/s` on a `3.5 GB/s` NVMe.</summary>

The eight layers are: (1) storage media, (2) controller queue, (3) network fabric, (4) client filesystem, (5) page cache, (6) CPU memory and NUMA, (7) PCIe bus, and (8) GPU `HBM`. Test from the bottom up. Run `fio --direct=1` on the raw NVMe, then on a file, then through the data loader. If `fio` reaches `3.5 GB/s` but the job gets `150 MB/s`, the bottleneck is above the disk. The usual suspects are small random file reads, too few `DataLoader` workers, a wrong NUMA node binding, or CPU-bound JPEG or tokenization decoding.
</details>

<details>
<summary>20. When should you stage datasets and checkpoints onto node-local NVMe RAID 0, and what are the cache-correctness and durability rules?</summary>

Stage datasets on local NVMe when shared storage bandwidth or metadata is the bottleneck, and the dataset fits on local flash across several epochs. You should see about `~0%` hit rate in Epoch 1, and above `> 95%` in Epochs `2..N`. Stage checkpoints locally to cut the synchronous stall from minutes to seconds, then copy them asynchronously to shared or object storage. Always verify checksums before you delete the local copy, because you cannot get it back afterwards. Keep at least one older durable checkpoint, in case the node dies before the upload finishes.
</details>
