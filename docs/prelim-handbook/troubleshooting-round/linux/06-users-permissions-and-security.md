---
id: "tr-linux-06"
title: "Users, permissions and Linux security"
sidebar_label: "6. Users and security"
sidebar_position: 6
description: "Users, groups, permissions, ACLs, sudo, PAM, capabilities, seccomp, SELinux, AppArmor, auditd, GPU-node and container security, and SSH hardening."
---

# Users, permissions and Linux security

It is 2 a.m. A training job fails with "Permission denied" on a file that looks readable. A container cannot write to its data folder. Or a sudo edit has locked the admins out of a GPU node. Each of these is a question about identity and access: who is asking, and what are they allowed to do? This chapter answers that question in two parts. The first part covers users, groups, files, ACLs and sudo. The second part covers the security layers that sit on top of them: capabilities, system-call filters, mandatory access control, PAM, auditing, SSH, and the extra care that GPU nodes and containers need.

## 1.6 Users, groups, permissions, ACLs, sudo and user environments

### Basics before you start

In simple words, this part answers two questions for every file and every running program: who is this, and what may it touch?

Six words come up again and again in this part.

- **User.** An account that a person or a service runs as. Each user has a name and a number.
- **UID and GID.** The user ID and the group ID are the numbers the kernel uses to identify people and groups. The names are only labels that point to those numbers.
- **Group.** A named set of users. Groups let several people share access to the same files.
- **Permission bits.** Every file has nine permission bits: read (`r`), write (`w`) and execute (`x`), once each for the owner, the group and everyone else.
- **Root.** The superuser, with UID 0. Root can do almost anything on the machine.
- **sudo.** A program that runs one command as root, or as another user, after you type your own password. It also writes a log line each time it runs.

Here is a tiny example. `ls -l report.txt` prints `-rw-r----- 1 alice projx ...`. The owner, alice, can read and write the file. Members of the group projx can read it. Everyone else gets nothing.

Why does this exist? Linux is a shared machine. Many people and services use one kernel at the same time. Permissions stop one user from reading or changing another user's files, and they stop a service from doing more than its job needs.

### 1. Users and groups: names for numbers

![Users and groups](/img/tr/linux-06/01-users-groups.jpg)

*Figure 1.6.1. UID, GID, the three account files and the commands that manage them.*

Two cluster nodes can disagree about who alice is: on one, her files show owner alice, on the other they seem to belong to somebody else. That is not a bug in either machine. To the **kernel**, a user is a number, the **user ID (UID)**. Files record the UID of their owner, and a process carries the UID of the user it runs for. The name alice exists only in user space. A **group** works the same way: a number, the **group ID (GID)**, used mainly to share file access among users. The only UID with special meaning to the kernel is 0, the superuser (root). Names are labels. Numbers are identity. When two machines disagree about which number belongs to alice, they disagree about who owns every file she created.

The names live in plain-text files in `/etc`, and programs usually reach them through the C library, so the kernel sees only numbers while names sit in user space.

### 2. Managing users and groups

Use the tools, not hand edits. They update several files together, create the home directory from a template, and handle locking.

```bash
sudo useradd -m -s /bin/bash -c "Alice Example" alice      # create user with a home directory (-m)
sudo useradd -r -s /usr/sbin/nologin -d /var/lib/svc svc   # a system (-r) account for a service
sudo passwd alice                                          # set or change the password
sudo groupadd -g 2001 projx                                # create a group with an explicit GID
sudo usermod -aG projx alice                               # ADD alice to a supplementary group
sudo usermod -L alice ; sudo usermod -U alice              # lock / unlock the password
sudo chage -l alice                                        # show password aging; chage -E 0 expires the account
sudo userdel -r alice                                      # delete the user and the home directory
id alice ; getent passwd alice                             # verify
```

On Debian and Ubuntu, `adduser` and `addgroup` are friendlier front ends. `useradd` is the portable low-level tool.

:::warning The classic `usermod` mistake
`usermod -G projx alice` **replaces** alice's supplementary groups with only projx, silently removing her from `sudo`, `docker` and the rest. You almost always want **`-aG`** (`-a` = append). Group membership is also read only at **login**: after adding someone to a group, their existing sessions do not see it until they log in again, or run `newgrp projx`.
:::

Users can change some of their own account details: `passwd`, `chsh` (shell must be in `/etc/shells`), `chfn`. These write root-owned files because they are **setuid-root** programs (section 5). Length matters more than cleverness in passwords, and on servers prefer key-based SSH with password login off.

#### Locking and restricting accounts

Know the options and their limits:

- `usermod -L` locks the password, but SSH keys may still work.
- Setting the shell to `/usr/sbin/nologin` or `/bin/false` blocks interactive use and remote commands (they run through the shell), but port forwarding may still work, and SFTP is not stopped when an SFTP server is allowed.
- In `sshd_config`, `DenyUsers` blocks named users, and `AllowUsers` or `AllowGroups` permits only listed ones (a single allow-list is the simplest policy). Reload `sshd`. Sessions already open continue.
- **`pam_access`**: add `account required pam_access.so` to the `sshd` PAM chain, then write rules in `/etc/security/access.conf` as `permission : users-or-groups : origins`, for example `+:@admins:ALL` followed by `-:ALL:ALL`. Rules are checked top to bottom, so put the admin allow rule first.
- On a cluster the **scheduler** is the real gate for compute resources: remove the user's associations or set limits in Slurm.

Keep a second administrator session open when you test a lock-down change.

### 3. File permissions: read, write, execute

![File permissions](/img/tr/linux-06/03-permissions.jpg)

*Figure 1.6.2. Reading permission strings, octal modes, umask and the special bits.*

Every file has an owner (UID), a group (GID) and a **mode** of permission bits. `ls -l` shows the mode as ten characters:

```
-rw-r-----  1 alice projx 7041 Oct 23 19:34 endnotes.html
dr-xr-sr-x  2 root  projx 4096 Oct 23 19:34 shared
 ^^^ ^^^ ^^^
 |   |   +-- other: everyone else
 |   +------ group: members of the file's group
 +---------- user (owner)
```

The first character is the file type: `-` for a regular file, `d` for a directory, `l` for a symbolic link. The other nine characters form three triples for **user** (`u`), **group** (`g`) and **other** (`o`), each made of some combination of `r`, `w`, `x` and `-`.

The kernel checks in a fixed order and **stops at the first match**. If your effective UID is the owner, the user triple applies. Otherwise, if your effective GID or a supplementary group matches, the group triple applies. Otherwise the other triple applies. The checks do not add up. If the owner's triple is `---` and the group's is `rwx`, the owner is still denied. Root (UID 0) gets past nearly all checks through capabilities, which are covered in part 1.21 below.

#### What the bits mean: files versus directories

| Bit | On a regular file | On a directory |
|---|---|---|
| `r` read | read the contents | **list the names** in the directory (`ls`) |
| `w` write | modify the contents (not delete the file) | **create, delete and rename entries** (requires `x` as well) |
| `x` execute | run it as a program (a script also needs `r`) | **traverse**: access an entry by name (`cd` into it, open `dir/file`) |

These rules explain many puzzling denials. To read `/data/project/file` you need `x` on `/`, `data` and `project`, and `r` on `file`. With `r` on a directory but no `x` you can see names but open nothing. Deleting a file needs `w` on the directory, not on the file, which is why a read-only file can be removed from a writable directory and why the sticky bit exists.

#### Changing permissions: `chmod`, `chown`, `chgrp`

Symbolic mode changes specific bits: who (`u`, `g`, `o`, `a`), an operator (`+`, `-`, `=`), then the permissions.

```bash
chmod u+x script.sh            # make it executable for the owner
chmod g=rw,o= file             # group read-write, others nothing
chmod -R u+rwX,go+rX dir       # capital X: execute only on directories (and files already executable)
```

Absolute (octal) mode sets all bits at once. Read is 4, write is 2 and execute is 1. You add these per triple, so `rw-` is 6 and `r-x` is 5.

| Mode | Meaning | Typical use |
|---|---|---|
| `644` | owner read/write; group, other read | ordinary files |
| `600` | owner read/write; nobody else | private files, SSH private keys |
| `755` | owner all; group, other read and execute | programs, directories |
| `700` | owner all; nobody else | private directories (`~/.ssh`) |
| `664` / `775` | like 644 / 755 with group write | shared project files / directories |
| `777` | everyone everything | almost never correct |

To read the octal mode of a file, use `stat -c '%a %U:%G %n' file`. It prints the mode in octal, then the owner and group, then the name.

Do not fix a permission problem with `chmod -R 777`. It strips protection from every file, makes things executable that should not be, and misses the real cause (wrong owner, wrong group, or a missing directory `x`). Find the actual mismatch with `namei -l /full/path/to/file`, which prints the owner and mode of every path component, and confirm your identity with `id`.

#### The special bits: setuid, setgid, sticky

Three extra bits live in a fourth, leading octal digit (`4000`, `2000`, `1000`) and appear as `s` or `t` in `ls -l`.

| Bit | On an executable file | On a directory |
|---|---|---|
| **setuid** (`u+s`, 4000) | the program runs with the **file owner's** identity (effective UID) instead of the invoker's (`-rwsr-xr-x`) | ignored on Linux |
| **setgid** (`g+s`, 2000) | runs with the file's **group** | **new files and subdirectories inherit the directory's group** |
| **sticky** (`+t`, 1000) | ignored on Linux | **only the owner of a file (or of the directory, or root) may delete or rename entries**, even if others have write permission |

Examples: `/usr/bin/passwd` and `/usr/bin/sudo` are setuid-root, so ordinary users can change `/etc/shadow` through a vetted program. `/tmp` is `1777` (`drwxrwxrwt`): everyone can create files, nobody can delete someone else's. Setuid has no effect on interpreted scripts on Linux.

### 4. Access control lists (ACLs)

![ACLs](/img/tr/linux-06/04-acls.jpg)

*Figure 1.6.3. ACL entries, the mask, default ACLs and the commands to manage them.*

Classic permissions give one owner, one group and "everyone else". Real teams need rules like "alice and bob read-write, carol read-only, nobody else". **POSIX ACLs** add lists of extra users and groups, each with its own permissions. ext4 and XFS support them by default. NFSv4 has its own ACLs, and not every network or parallel filesystem supports them, so check first.

```bash
setfacl -m u:alice:rw,u:bob:rw mydir          # grant specific users (-m modifies)
setfacl -m g:readers:r mydir                  # grant a group
chmod o-rwx mydir                             # classic bits: remove access for everyone else
getfacl mydir                                 # view the ACL
setfacl -d -m g:projx:rwx /data/projx         # DEFAULT ACL (-d): applied to new files created inside
setfacl -R -m u:carol:rX /data/projx          # recurse (capital X = execute only for dirs)
setfacl -b mydir                              # remove all ACL entries
ls -l mydir                                   # a '+' at the end of the permissions means an ACL is set
```

Two ideas matter most. The first is the **mask**. The mask is an entry that caps the effective permission of every named user, named group and the owning group. However generous an entry looks, it never grants more than the mask allows. Running `chmod g=...` on a file with an ACL changes the **mask**, not the owning group's bits. So a file can look group-writable in `ls -l` while the mask limits it to `r--` (`getfacl` prints `#effective:` notes).

The second idea is the **default ACL**. `setfacl -d` on a directory gives every new file and subdirectory an initial ACL. That enforces the sharing rules whatever each user's umask is. Run `getfacl` after every `chmod`.

### 5. Process identity, setuid and `sudo`

![Identity and sudo](/img/tr/linux-06/05-identity-sudo.jpg)

*Figure 1.6.4. Real, effective and saved UID, su versus sudo, and the sudoers file.*

Every process runs with a UID, a GID and supplementary groups. `login`, `sshd` or the display manager authenticates a user and starts their shell with the user's IDs. Every child process inherits those IDs: a child created with `fork` starts with a copy of its parent's IDs, and `exec` keeps them. Changing identity later is governed by strict kernel rules:

1. A process may run a **setuid executable** if it can execute the file, and it then starts with the file owner's UID as its effective UID.
2. A process running as root may call the `setuid()` family to become *any* user.
3. A non-root process can use `setuid()` only to switch among IDs it already holds.

`su` and `sudo` combine these rules. They are setuid-root programs that call `setuid()` to become the target user. At the kernel level, switching users has nothing to do with passwords. Authentication is a user-space step that happens *before* the program changes IDs.

#### `sudo`: administrative power with a trail

`sudo` runs one command as another user (root by default) after you authenticate *as yourself*, and logs the event. A root shell records nothing about who ran what, and `su` shares a single root password. Use `sudo command` for individual commands, and `sudo -i` for a root shell only when you need a sequence.

```bash
sudo systemctl restart slurmd           # one command as root
sudo -u slurm scontrol show config      # run as another user
sudo -l                                 # what am I allowed to run?
sudoedit /etc/ssh/sshd_config           # edit a root file with YOUR editor
echo "x" | sudo tee /root/file          # NOT: sudo echo x > /root/file (the redirection is done by YOUR shell)
```

### How it fails

In simple words, these are the identity and file-permission failures seen most often, with the cause and the fix for each.

1. "Permission denied" although the file looks readable. Causes, checked in order: a parent directory lacks `x` for you (`namei -l /path/to/file`). You are matched earlier by an owner or group triple that denies access. The effective ACL mask is more restrictive than the visible bits (`getfacl`). The filesystem is mounted read-only or `noexec`. The immutable attribute is set (`lsattr`). SELinux or AppArmor is blocking it (`ausearch -m avc`, `dmesg`). Or the group you just added is not in your running session. Fix: correct the actual cause, not the mode.
2. New files in a shared directory have the wrong group or permissions. Cause: no setgid bit on the directory, so new files get the creator's primary group, and/or `umask 022` removes group write. Fix: `chmod 2770` plus a group-write umask, or a **default ACL** (`setfacl -d -m g:projx:rwx`). Fix existing files once with `chgrp -R` and `chmod -R g+rwX`.
3. After "fixing" with `chmod -R 777`, everything is wide open. Symptom: SSH refuses your keys, services complain about unsafe permissions, security audits fail. Fix: restore sane modes (`755` or `750` for directories, `644` or `640` for files, `600` for secrets), then fix the real mismatch.
4. Files owned by `root` in your project after running a container. Cause: the container ran as UID 0 and wrote to a bind-mounted directory. Fix: `sudo chown -R "$USER:" dir` once, then run the container with `--user`, `fsGroup` or user namespaces, and avoid running training as root.
5. The same user, different UID on different nodes. Symptom: on some nodes, files show a numeric owner such as 1043 instead of alice, jobs fail to read the home directory, and munge or Slurm complains about unknown users. Cause: accounts created in different orders, a failed sync, or a node missing its directory service. Diagnose with `pdsh -w gpu[01-64] 'id alice' | dshbak -c`. Fix: one source of truth for identity (sync from a master, or LDAP with SSSD), allocate UIDs and GIDs centrally and never reuse them, then repair ownership with `find ... -uid OLD -exec chown NEW`.
6. Locked out by a `sudoers` mistake. Cause: someone edited `/etc/sudoers` directly and left a bad line. Prevention: always use `visudo`, keep a root shell open, and put changes in `/etc/sudoers.d/` files so a bad one can be removed alone. Recovery: BMC console or recovery boot, log in as root, fix or delete the broken file.
7. A `sudo` command behaves differently: environment and redirection surprises. Cause: `sudo` resets the environment and `PATH`, and the `>` redirection is performed by *your* shell before `sudo` starts. Fix: `sudo env VAR=value command`, `sudo -E` where policy allows, full paths, and `echo x | sudo tee /root/f` or `sudo sh -c 'echo x > /root/f'` for writing root files.
8. "user is not in the sudoers file". Cause: the account is not a member of any group or user that the sudoers rules name. Check with `id alice`, `sudo -l -U alice`, and `getent group sudo` (or `wheel`). Fix: add the user to the right group with `usermod -aG`, then have them log in again so the new group is active.
9. Extracted files have odd numeric owners. Cause: `tar`, `rsync -a` or `cp -a` run as root keep the UID and GID stored in the archive, and those numbers may not match local names. Fix: `chown -R alice:projx dir` after extraction, or use `tar --no-same-owner` when you extract as root.
10. A service runs fine as root and fails as its own account. Cause: the service account cannot read a file, a parent directory, or a key, because the file is owned by root with mode `600`. Check with `namei -l` on the file path, using the service's account name. Fix: give the service account the access it needs with a group or ACL, not with root.

### Checkpoint questions (20)

<details>
<summary>5. Why is `usermod -G projx alice` a classic mistake, and when does `usermod -aG projx alice` take effect?</summary>

`-G` replaces alice's entire supplementary group list with only projx, removing her from `sudo`, `docker` and the others. `-aG` appends safely. Group credentials are set at login, so existing shells do not see the new group until alice logs in again or runs `newgrp projx`.
</details>

<details>
<summary>6. Contrast what `r`, `w`, and `x` mean on a regular file versus on a directory.</summary>

On a file, `r` reads contents, `w` changes them, `x` runs the file. On a directory, `r` lists names, `w` together with `x` creates, deletes and renames entries, and `x` lets you traverse the directory to reach what is inside (`cd`, `stat`, `open`).
</details>

<details>
<summary>8. Explain why permission checks (`user`, `group`, `other`) are non-cumulative.</summary>

The kernel checks only the first class that matches the process. If your euid equals the file's UID, only the owner triple is evaluated, so a file with mode `0070` denies the owner even if the owner belongs to the file's group.
</details>

<details>
<summary>10. What do the setuid (`4000`), setgid (`2000`), and sticky (`1000`) bits do on files and directories?</summary>

setuid on an executable runs the process with the file owner's euid (`/usr/bin/passwd`, `/usr/bin/sudo`). setgid on an executable sets the egid; on a directory (such as `2770`) new files and subdirectories inherit the directory's group. sticky on a directory (`1777` for `/tmp`) limits deleting or renaming to the file owner, the directory owner or root.
</details>

<details>
<summary>11. What is the POSIX ACL mask, and why does running `chmod 640` after `setfacl` break named user ACL entries?</summary>

The mask sets the maximum effective permission for all named users, named groups and the owning group. `chmod` changes the group bits, which POSIX ACLs store in the mask, so `chmod 640` caps an entry such as `u:alice:rw` down to `#effective:r--`.
</details>

<details>
<summary>14. Why does `sudo echo x > /root/file` fail with `Permission denied`, and what is the clean fix?</summary>

Your unprivileged shell opens the `>` redirection before `sudo` starts `echo`. Pipe into `tee`: `echo x | sudo tee /root/file >/dev/null`.
</details>

## 1.21 Linux security: capabilities, SELinux, AppArmor, seccomp, PAM, SSH hardening

### Basics before you start

In simple words, this part covers the layers that stop a broken or hostile program from doing damage, even when that program runs as root.

Six ideas come up again and again in this part.

- **Least privilege.** Give each program only the powers it needs, and no more.
- **Capability.** One piece of root's power, such as the right to bind a port below 1024, or the right to load a kernel module. Root holds all of them at once. A service can hold just one.
- **seccomp.** A filter that looks at each system call a program makes, and allows, blocks or kills it.
- **MAC (mandatory access control).** A system-wide policy that the file owner cannot override. SELinux and AppArmor are two ways to do it.
- **PAM (Pluggable Authentication Modules).** The plug-in system that checks passwords and keys when you log in or run `sudo`.
- **Audit.** A record of security-relevant events, such as a file change, a login or a denied action.

Here is a tiny example. A web server needs to listen on port 80, but it never needs to load a kernel module. Give it the one capability it needs (`CAP_NET_BIND_SERVICE`) and nothing else. If the server is ever broken into, the attacker gets one small power, not the whole machine.

Why does this exist? The old Unix model had only two kinds of user: root, which can do everything, and everyone else. That model is too coarse for a shared GPU cluster. The layers in this part let you cut root's power into small pieces and check each action.

### 3. Authentication: PAM, sudo, passwords

![PAM](/img/tr/linux-06/06-pam.jpg)

*Figure 1.21.1. PAM module types, control flags and a sample stack.*

If `sshd` rejects one user while another gets in with the same password, the answer usually lies in PAM.

### 4. Capabilities: splitting root into pieces

![Capabilities](/img/tr/linux-06/02-capabilities.jpg)

*Figure 1.21.2. Capabilities, the five capability sets, file capabilities and container hardening.*

A server may need to bind a port below 1024 but should never load a kernel module. Traditional Unix offers only root (all-powerful) and everyone else. Linux breaks root's powers into about 40 **capabilities**, each granted, dropped or inherited separately. A process with euid 0 *normally* holds all of them, and a non-root process with a few can do just those operations.

| Capability | Allows |
|---|---|
| `CAP_NET_BIND_SERVICE` | Bind ports below 1024 |
| `CAP_NET_RAW` | Raw sockets (`ping`, packet crafting) |
| `CAP_NET_ADMIN` | Configure interfaces, routes, firewall, traffic control, many RDMA/network settings |
| `CAP_SYS_ADMIN` | A huge catch-all: mount, namespaces, many `ioctl`s, `swapon`, hostname…; "the new root" |
| `CAP_SYS_PTRACE` | Trace/inspect arbitrary processes |
| `CAP_SYS_MODULE` | Load/unload kernel modules |
| `CAP_SYS_RAWIO` | Raw I/O ports and `/dev/mem`-style access |
| `CAP_SYS_NICE` | Set real-time priorities, change nice or affinity of others |
| `CAP_SYS_RESOURCE` | Override resource limits, quotas, reserved space |
| `CAP_IPC_LOCK` | `mlock`, huge pages: needed by RDMA applications to pin memory beyond `ulimit -l` |
| `CAP_DAC_OVERRIDE`, `CAP_DAC_READ_SEARCH` | Bypass file permission checks |
| `CAP_CHOWN`, `CAP_FOWNER`, `CAP_SETUID`, `CAP_SETGID`, `CAP_SETFCAP` | Change ownership; act as owner; switch IDs; set file capabilities |
| `CAP_PERFMON`, `CAP_BPF` | Performance monitoring; BPF |

Each thread has five capability sets:

| Set | Meaning |
|---|---|
| **Permitted** | Upper bound of what the thread may hold in its effective set |
| **Effective** | Capabilities actually checked by the kernel right now |
| **Inheritable** | May be passed across `execve` (together with file inheritable sets) |
| **Bounding** | A limit on what can ever be gained through `execve`; dropping from it is irreversible for the process tree |
| **Ambient** | Kept across `execve` of non-privileged programs (lets unprivileged programs inherit selected capabilities safely) |

### 5. seccomp: filtering system calls

![seccomp](/img/tr/linux-06/07-seccomp.jpg)

*Figure 1.21.3. How a seccomp filter allows or denies system calls, and where profiles are set.*

In a container-escape demo, the attacker's next move is a system call the service never needed, such as `mount` or `ptrace`. **seccomp** lets a process install a filter that decides, call by call, what happens: allow, return an error, kill the process or thread, send a signal, log, or notify a supervisor. **seccomp-bpf** writes the filter as a BPF program that inspects the call number and arguments (not pointer contents). Filters are inherited by children and cannot be removed, and stacked filters take the most restrictive result.

An unprivileged process must first set **`no_new_privs`** (`prctl(PR_SET_NO_NEW_PRIVS)`) before installing a filter. That flag also makes `execve` ignore setuid bits and file capabilities, so a filtered process cannot regain privilege through a setuid binary.

```bash
grep -E 'Seccomp|NoNewPrivs' /proc/self/status        # Seccomp: 0 none, 1 strict, 2 filter
docker run --rm alpine grep Seccomp /proc/self/status # 2 = default profile active
docker run --rm --security-opt seccomp=unconfined alpine grep Seccomp /proc/self/status   # 0
```

Docker and containerd ship a **default profile** that allows most calls and blocks dangerous ones (`mount`, `kexec_load`, `init_module`, `reboot`, `bpf`, `perf_event_open`, `keyctl`, `ptrace` on older kernels). Kubernetes accepts `securityContext.seccompProfile.type: RuntimeDefault` (recommended for all pods) or `Localhost`, and systemd uses `SystemCallFilter=`. Default profiles are why `perf`, `strace` and `bpftrace` fail inside containers. Tight custom profiles for AI workloads are usually impractical because frameworks and drivers use many calls, so `RuntimeDefault` is the sensible baseline and `unconfined` is for trusted debug pods only.

### 6. Mandatory access control: SELinux and AppArmor

![SELinux and AppArmor](/img/tr/linux-06/08-selinux-apparmor.jpg)

*Figure 1.21.4. DAC versus MAC, SELinux labels and modes, AppArmor profiles and reading a denial.*

**Discretionary access control (DAC)** is the owner, group, other model: the owner decides, and root bypasses it. **Mandatory access control (MAC)** adds a system-wide policy the owner cannot override, implemented as a **Linux Security Module (LSM)**. Even root, or a compromised root service, can touch only what the policy allows. Think of a parcel with two labels: the owner writes one, and the shipping company writes the other, which the owner cannot change. DAC and MAC are *both* checked, and MAC can only deny more. `cat /sys/kernel/security/lsm` shows the active LSMs.

#### AppArmor (Ubuntu, Debian, SUSE)

AppArmor confines programs with path-based profiles instead of labels. Profiles are simpler to write than SELinux policy but less granular for complex systems.

```bash
sudo aa-status                              # loaded profiles; enforce vs complain; confined processes
sudo aa-complain /usr/sbin/foo ; sudo aa-enforce /usr/sbin/foo      # per-profile modes
sudo aa-genprof /usr/bin/myapp ; sudo aa-logprof                     # build/update a profile from logged accesses
sudo apparmor_parser -r /etc/apparmor.d/profile ; journalctl -k | grep -i 'apparmor="DENIED"'
```

Docker applies `docker-default` to containers, and Kubernetes can set a profile per container. `--security-opt apparmor=unconfined` turns it off. Use whatever your distribution ships (SELinux on the RHEL family, AppArmor on Ubuntu, Debian, SUSE). In an AI cluster keep MAC **on** and handle GPU, InfiniBand, NFS, Lustre and scratch paths with labels or profiles. Fleets that disable MAC "for performance" are usually disabling it for convenience, since the overhead is small.

#### Reading denials: journalctl, ausearch and aa-status

A denial is the only clear evidence of a MAC block, so learn to read the log line. Start with the tool for your distribution.

On an AppArmor host, the kernel logs each denial as a line that contains `apparmor="DENIED"`. A typical line looks like this, shortened:

```
apparmor="DENIED" operation="open" profile="/usr/sbin/foo" name="/srv/data/x" pid=4123 comm="foo" requested_mask="r" denied_mask="r"
```

The fields tell you what happened. `profile` is the confined program, `name` is the path it touched, `comm` is the command name, and `requested_mask` and `denied_mask` show the access it wanted and was refused. Find these lines with `sudo journalctl -k | grep 'apparmor="DENIED"'`, or with `sudo dmesg | grep DENIED` on a host where the journal is not kept. Then run `sudo aa-status` to confirm that the profile is loaded and in enforce mode. A profile in complain mode logs the denial but does not block it, which is useful when you build a profile with `aa-logprof`.

On an SELinux host, the kernel writes AVC lines to the audit log. A typical line looks like this:

```
type=AVC msg=audit(...): avc:  denied  { read } for pid=4123 comm="nginx" name="x" scontext=system_u:system_r:httpd_t:s0 tcontext=unconfined_u:object_r:user_home_t:s0 tclass=file permissive=0
```

The source type (`scontext`) is `httpd_t`, the target label (`tcontext`) is `user_home_t`, and the object class is `file`. That pattern means a web server process tried to read a file that carries a home-directory label. The fix is usually a label change on the file, not a policy change. Read the AVC with `sudo ausearch -m avc -ts recent` or `sudo grep 'avc:  denied' /var/log/audit/audit.log`, and let `sudo sealert -a /var/log/audit/audit.log` explain it in words.

To see whether a service is confined at all, check its process label on SELinux (`ps -eZ | grep nginx`) or its profile on AppArmor (`sudo aa-status` lists confined processes by profile).

### 7. SSH hardening

![SSH hardening](/img/tr/linux-06/09-ssh-hardening.jpg)

*Figure 1.21.5. Key login, sshd_config settings and the safe way to apply them.*

SSH is the front door to every node, and the path an attacker uses to move sideways once inside. Use **public-key** or certificate authentication and disable passwords. Forbid root login (or restrict to `prohibit-password` for break-glass). Use Ed25519 keys, protect private keys with passphrases and `ssh-agent`, or use FIDO2 `ed25519-sk` hardware keys.

SSH certificates scale far better than copying `authorized_keys` to thousands of nodes. A certificate authority signs user and host keys with principals and an expiry. Set `TrustedUserCAKeys` and `AuthorizedPrincipalsFile`, keep validity short (hours), and use host certificates to remove trust-on-first-use prompts. Tools include `ssh-keygen -s`, HashiCorp Vault SSH CA, step-ca and Teleport. Put cluster nodes behind a bastion reached with `ProxyJump`, restrict inbound SSH with a network ACL, and log everything.

```
# /etc/ssh/sshd_config.d/10-hardening.conf   (validate: sudo sshd -t ; then reload, keep an existing session open)
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no          # (ChallengeResponseAuthentication on older versions)
PubkeyAuthentication yes
AuthenticationMethods publickey          # or publickey,keyboard-interactive for MFA
AllowGroups ssh-users hpc-users
MaxAuthTries 3
LoginGraceTime 30
ClientAliveInterval 300
ClientAliveCountMax 2
X11Forwarding no
AllowAgentForwarding no                  # prefer ProxyJump; agent forwarding exposes your agent to the remote root
AllowTcpForwarding no                    # enable per-group via Match blocks only where needed
PermitUserEnvironment no
UsePAM yes
LogLevel VERBOSE                         # logs key fingerprints
Match Group hpc-users
    AllowTcpForwarding yes
```

```bash
ssh-keygen -t ed25519 -a 100 -C "alice@lab" -f ~/.ssh/id_ed25519
ssh-copy-id -i ~/.ssh/id_ed25519.pub alice@node01     # permissions: ~/.ssh 700, authorized_keys 600
ssh -J bastion node01
sudo sshd -T | sort | less                            # the effective configuration
ssh -vvv node01                                       # client-side debugging
fail2ban-client status sshd                           # ban repeated failures (or pam_faillock)
```

MPI launchers (`mpirun` over ssh, `pdsh`, `torchrun` helpers) often need non-interactive node-to-node SSH, while Slurm's `srun` does not (it uses `slurmd` and MUNGE). Restrict node-to-node SSH to the private management network, use per-user keys or host certificates limited to compute nodes, add `pam_slurm_adopt` so only users with a running job can log in, and consider offering `srun --pty` instead of SSH to compute nodes. Keep SSH host keys unique per node, because golden images must regenerate them.

### 10. GPU nodes and containers: who can touch the hardware

A GPU node is shared, powerful and full of device files. Most of the security questions on it are the same permission questions you have already seen, applied to device nodes and container runtimes.

#### Device files: who can open `/dev/nvidia*`

The NVIDIA driver creates character device files. Expect `/dev/nvidia0` (one per GPU), `/dev/nvidiactl` (control), `/dev/nvidia-uvm` (unified memory), `/dev/nvidia-uvm-tools`, `/dev/nvidia-modeset`, and `/dev/nvidia-caps/` on newer drivers. Each one has an owner, a group and a mode, and those decide who can open it, exactly like a regular file. Distributions differ. Some give the nodes to group `video`, and some use a udev rule that sets wider modes. Check, do not assume:

```bash
ls -l /dev/nvidia* /dev/nvidia-caps/ 2>/dev/null     # owner, group and mode of each device node
getent group video render                             # who is in the device groups
id alice                                              # alice's groups in her current session
```

Hosts that expose DRM render nodes (`/dev/dri/renderD*`) usually give them to group `render`. A user who runs CUDA outside root needs membership in the group that owns the nodes. Add the user with `sudo usermod -aG video,render alice`, and the user must log in again before the group is active.

### 12. Common mistakes

- Disabling SELinux or AppArmor, or using `--privileged`, as a fix.
- Editing PAM or SSH configuration without a second session open.
- Treating `docker` group membership as harmless.
- Granting `sudo ALL` or `NOPASSWD: ALL` broadly, or allowing editors through sudo.
- Long-lived unprotected SSH private keys, or forwarding your agent to untrusted hosts.
- Identical SSH host keys on cloned nodes.
- Applying a CIS profile wholesale to GPU nodes without testing GPU, RDMA, MPI and container paths.
- World-writable shared directories and no `nosuid`.
- Not shipping logs off the node.
- Forgetting that a firewall does not filter native InfiniBand, and that SR-IOV and RDMA devices bypass many network controls.

### How it fails

In simple words, these are the security failures seen most often on Linux and GPU nodes, with the cause and the fix for each.

1. A process runs fine as root and is denied as a normal user. Cause: the process relies on a capability, such as `CAP_DAC_OVERRIDE`, that root has and your account does not. Check with `grep Cap /proc/PID/status` and `getpcaps PID`. Fix: give the account access through ownership, a group or an ACL. Do not run the job as root to hide the gap.
2. A binary loses its file capability after an upgrade. Cause: a package update replaced the file, and the new inode has no `security.capability` attribute. Check with `getcap` on the path, and see that it prints nothing. Fix: re-apply the capability through configuration management, or move the grant into the systemd unit with `AmbientCapabilities=`, which survives the upgrade.
3. A file copied from another directory is denied under SELinux. Cause: the file was moved rather than copied, so it kept the label of its old directory. Check with `ls -Z`, and read the AVC denial. Fix: `sudo restorecon -Rv` on the path, or `semanage fcontext` plus `restorecon` when the directory needs a permanent label.
4. An AppArmor profile blocks a service after its data moved. Cause: the profile names the old path, so the new path is not in its allow rules. Check with `journalctl -k | grep 'apparmor="DENIED"'` and `sudo aa-status`. Fix: update the profile, put it in complain mode while you test, and use `aa-logprof` to add the rule. Then return it to enforce mode.
5. A program dies with "Bad system call" and exit code 159. Cause: seccomp killed it (`SIGSYS` is signal 31, so the shell reports 128 plus 31). Check the blocked call with `sudo ausearch -m SECCOMP -ts recent`. Fix: allow that one call in a custom profile, or fix the code to avoid it. Do not switch the whole workload to `unconfined`.
6. A GPU container starts as root with `privileged: true`, and an auditor flags it. Cause: someone added `privileged` to make a device visible. Fix: remove it, use the toolkit device path with `--gpus` or the GPU resource, and drop all capabilities that the workload does not need.
7. SSH rejects a correct key. Cause: `~/.ssh` or the home directory is writable by others, so `StrictModes` refuses the key, or the SELinux label on `~/.ssh` is wrong. Check with `ls -ld ~ ~/.ssh`, `sudo journalctl -u sshd` and `ssh -vvv`. Fix: set `700` on `~/.ssh` and `600` on `authorized_keys`, then `restorecon -R ~/.ssh` on a SELinux host.
8. A container cannot open a GPU device file. Cause: the device is not passed to the container, or the device cgroup blocks it, or an SELinux type denies it. Check with `ls -l /dev/nvidia*` on the host, and check the runtime configuration for the device. Fix: use the NVIDIA Container Toolkit path, and do not add the whole `/dev` tree as a volume.
9. The audit log fills the disk on a busy node. Cause: an `execve` rule on a node that starts thousands of processes an hour. Fix: narrow the rule to the paths and users that matter, set `max_log_file_action` in `auditd.conf`, and ship the logs off the node.

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Use the method: say the symptom, look wide, pick the layer, get evidence, fix the smallest thing, then check it is gone.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: "Permission denied" although the mode looks right

Situation: alice runs `cat /data/projx/results/summary.csv` and gets "Permission denied". The file shows `-rw-r--r--` and is owned by alice. She is sure the file is readable.

What you check first:

1. `id` and `ls -l /data/projx/results/summary.csv`, to confirm the identity and the file mode.
2. `namei -l /data/projx/results/summary.csv`, to print the owner and mode of every component of the path.
3. `getfacl /data/projx/results` and `lsattr /data/projx/results`, to check for an ACL mask or the immutable flag.
4. `ls -Zd /data/projx /data/projx/results` and `sudo ausearch -m avc -ts recent`, on an SELinux host, to look for a label denial.

What the output tells you: if `namei -l` shows the directory `/data/projx` as `drwx------` owned by root, then alice has no `x` on it. She cannot reach the file, however the file's own mode looks, because the kernel checks `x` on every parent first. If `ls -Z` and the AVC show a denial with a `tcontext` such as `user_home_t` or a label that does not belong to the data, the cause is the SELinux label. The file's mode is not the problem in either case.

The fix: for a missing `x`, restore it on the directory with `sudo chmod o+x /data/projx` or, better, give alice access through a group with `sudo chgrp projx /data/projx` and `sudo chmod g+x /data/projx`. For a label, run `sudo restorecon -Rv /data/projx` and, if the path is permanent, add the label with `semanage fcontext`. Do not use `chmod 777` on the file.

#### Case 2: sudo locked out by a bad sudoers edit

Situation: an engineer edited `/etc/sudoers.d/gpu-admins` with a text editor and left a typo on line 3. Now every `sudo` command on the node fails, and nobody can restart the GPU service.

What you check first:

1. Run `sudo -v` from the existing session, to see the error message. The message names the file and the line, for example `parse error in /etc/sudoers.d/gpu-admins near line 3`.
2. Check whether you still have a root shell open, from before the edit. A root shell that was already running does not need `sudo`.
3. If you have only a console through the BMC, log in as root, or reboot into recovery mode with a root shell.
4. Run `ls -l /etc/sudoers.d/` to see the mode and the names of the drop-in files. A file name with a dot is ignored, which is a different problem.

What the output tells you: a parse error names the broken file and the line. `visudo -c` checks the whole sudoers setup and prints `parsed OK` for each good file. If the output shows a parse error, the fault is in that file, and `sudo` will not run any command until it is fixed. If there is no root shell and no recovery path, the node needs a console boot with root access.

The fix: from a root shell, run `visudo -cf /etc/sudoers.d/gpu-admins` to see the error, then correct the line in `visudo -f /etc/sudoers.d/gpu-admins`. If the fix is not clear, move the file out of the way with `mv /etc/sudoers.d/gpu-admins /root/gpu-admins.broken` and run `visudo -c` again. Keep the root shell open until `sudo -l` works for an admin account. For a node with no root shell, use the GRUB menu to add `rw init=/bin/bash` for one boot, then run the same commands. Afterwards, add a rule to the change process: edits go through `visudo`, and a root shell stays open during any change.

#### Case 3: a container cannot write to a mounted volume

Situation: a training container runs as UID 1000 and writes checkpoints to `/data/projx/ckpt`, which is bind-mounted from the host. It fails with "Permission denied" at the first save. The host directory belongs to alice (UID 1042) with mode `755`.

What you check first:

1. `docker exec -it trainer id` (or `kubectl exec <pod> -- id`), to see the UID and groups inside the container.
2. `ls -ln /data/projx/ckpt` on the host, to see the numeric owner and group, because names inside the container may not match.
3. `docker inspect trainer --format '{{.HostConfig.Binds}}'` or the pod's `volumes` section, to confirm which host path is mounted where.
4. `docker exec -it trainer touch /data/test` as a quick write test, after the fix.

What the output tells you: the container shows `uid=1000`, and the host directory is owned by UID 1042 with no write bit for other users. The UID inside the container and the owner on the host do not match, and mode `755` gives others no write access. The numbers are what the kernel compares, so the names do not matter. If the container ran as root instead, the files it created would be owned by root on the host, which is the reverse problem.

The fix: make the host directory writable by the UID the container uses, for example `sudo chown -R 1000:1000 /data/projx/ckpt`, or grant write through a group the container also has. In Kubernetes, set `fsGroup` in the pod's `securityContext` so the volume gets the right group, and keep `runAsUser` numeric. Do not run the container as root to make the error go away. Only if the image really needs root should the directory be the owner, and that is a decision to make on purpose.

#### Case 4: a service cannot bind a port below 1024

Situation: a small inference server runs as the user `svc` and fails at start with `bind() to 0.0.0.0:80 failed (13: Permission denied)`. It works when you start it as root, and you want it to run as `svc`.

What you check first:

1. `sudo ss -tlnp` to see which ports are already in use, and whether port 80 is free.
2. `getcap /usr/local/bin/inference-server`, to see whether the binary has any file capability.
3. `grep Cap /proc/<pid>/status` on a running copy, to see the effective capability mask, or `capsh --decode=<hex>` on the value of `CapEff`.
4. `systemctl cat inference.service` and `journalctl -u inference.service -n 50`, to see the unit file and the start log.

What the output tells you: the error code 13 is `EACCES`, which means the kernel refused the bind. A non-root process needs `CAP_NET_BIND_SERVICE` to bind a port below 1024. If `getcap` prints nothing, the binary has no capability. If the unit file has no `AmbientCapabilities=` line, the service started with no capability at all. A capability that a binary had before an upgrade is missing after it, since the upgrade replaced the file.

The fix: for a quick fix on one binary, `sudo setcap cap_net_bind_service=+ep /usr/local/bin/inference-server`, then start the service again. For a durable fix, add `AmbientCapabilities=CAP_NET_BIND_SERVICE` and `CapabilityBoundingSet=CAP_NET_BIND_SERVICE` to the unit, with `User=svc`, and run `sudo systemctl daemon-reload` and restart. Check the result with `ss -tlnp` and `grep Cap /proc/<pid>/status`. Another option is to listen on a port above 1024 and redirect port 80 with the firewall, which keeps the service with no capability at all.

### Checkpoint questions (20)

<details>
<summary>6. Why is granting `sudo vim` or `sudo less` equivalent to granting `sudo ALL`, and what is the safe alternative?</summary>

Editors and pagers (`vim`, `less`, `more`, `view`) have shell escapes like `:!bash` that start an unrestricted root shell. Use `sudoedit` (`sudo -e`), which runs the editor as the unprivileged user on a temporary copy, or enforce `NOEXEC` in `/etc/sudoers`.
</details>

<details>
<summary>8. Why is `CAP_SYS_ADMIN` called "the new root", and which capabilities do GPU and RDMA containers actually need?</summary>

`CAP_SYS_ADMIN` authorises hundreds of sensitive kernel operations (`mount`, `pivot_root`, `swapon`, namespace creation, many driver `ioctl`s), nearly equivalent to full root. Standard GPU containers need **no extra capabilities**, only the `/dev/nvidia*` nodes and device-cgroup access. InfiniBand or RoCE RDMA (`ibv_reg_mr`) and large pinned memory need `CAP_IPC_LOCK` plus `ulimit -l unlimited`.
</details>

<details>
<summary>12. State the proper 4-step workflow for resolving an SELinux denial without leaving `setenforce 0` enabled.</summary>

(1) Reproduce, then read the AVC with `sudo ausearch -m avc,user_avc -ts recent` or `sealert`. (2) Check whether an existing **boolean** enables the feature (`getsebool -a | grep container`, `setsebool -P container_use_devices on`). (3) Check for a wrong file or port **label** (`ls -Z`; fix with `semanage fcontext -a -t container_file_t '/scratch/models(/.*)?'` plus `restorecon -Rv`, or `semanage port`). (4) Only if needed, generate and audit a minimal module with `audit2allow -M`.
</details>

<details>
<summary>14. List six essential `/etc/ssh/sshd_config` hardening settings and explain why `ProxyJump` is safer than `AllowAgentForwarding yes`.</summary>

(1) `PermitRootLogin no`. (2) `PasswordAuthentication no` and `KbdInteractiveAuthentication no`. (3) `PubkeyAuthentication yes` and `AuthenticationMethods publickey`. (4) `AllowGroups ssh-users hpc-users`. (5) `MaxAuthTries 3` and `LoginGraceTime 30`. (6) `AllowAgentForwarding no` and `X11Forwarding no`. Agent forwarding (`ssh -A`) exposes a Unix socket on the remote host that any root user there can use to sign challenges with your keys. `ProxyJump` tunnels the encrypted session through the bastion without exposing your agent socket.
</details>
