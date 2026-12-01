---
id: "ph-linux-06"
title: "Users, permissions and Linux security"
sidebar_label: "6. Users and security"
sidebar_position: 6
description: "Users, groups, permissions, ACLs, sudo, PAM, capabilities, seccomp, SELinux and AppArmor, SSH hardening."
---

# Users, permissions and Linux security

## 1.6 Users, groups, permissions, ACLs, sudo and user environments

### 1. Users and groups: names for numbers

![Users, groups and managing accounts](/img/linux-prelims/53a-users-groups.jpg)

*Figure: UID/GID, passwd/shadow/group files, useradd/usermod and sudoers.*

Two cluster nodes can disagree about who alice is: on one, her files show owner alice, on the other they seem to belong to somebody else. That is not a bug in either machine. To the **kernel**, a user is a number, the **user ID (UID)**. Files record the UID of their owner, and a process carries the UID of the user it runs for. The name alice exists only in user space. A **group** works the same way: a number, the **group ID (GID)**, used mainly to share file access among users. The only UID with special meaning to the kernel is 0, the superuser (root). **Names are labels. Numbers are identity.** When two machines disagree about which number belongs to alice, they disagree about who owns every file she created.

The names live in plain-text files in `/etc`, and programs usually reach them through the C library, so the kernel sees only numbers while names sit in user space.

#### `/etc/passwd`: the user table

One line per user, seven colon-separated fields:

```
alice:x:1042:1042:Alice Example,Room 12:/home/alice:/bin/bash
```

| Field | Meaning |
|---|---|
| `alice` | the login name |
| `x` | historically the password hash; now a marker meaning "the hash is in `/etc/shadow`". `*` means no password login. An **empty** field means *no password is required*, which you should never see |
| `1042` | the UID |
| `1042` | the GID of the user's **primary group** |
| `Alice Example,...` | the "GECOS" comment: real name, sometimes room and phone |
| `/home/alice` | the home directory |
| `/bin/bash` | the login shell (must be listed in `/etc/shells` for `chsh` to accept it) |

UIDs should be unique: if two entries share a UID, the kernel treats both names as one person. Users can also come from a network directory service with no local line at all (`getent` shows them).

**Special users.** root has UID 0 and GID 0. Pseudo-users (`daemon`, `www-data`, `postgres`, `munge`, `slurm`) exist so a service can run without root's power, and they normally cannot log in (shell `/usr/sbin/nologin` or `/bin/false`, or password field `*`). That limits what a compromised service can do. `nobody` (UID 65534 on Debian and Ubuntu, group `nogroup`) is for deliberately unprivileged processes. By convention UIDs below 1000 are system accounts and 1000 and above are people (`UID_MIN` in `/etc/login.defs`).

#### `/etc/shadow`: passwords and aging

Only root and the `shadow` group can read it, which stops ordinary users grabbing hashes to crack offline. Nine fields: name, **password hash**, and aging fields (last change, minimum and maximum age, warning period, inactivity, account expiry).

```
alice:$y$j9T$salt$hash...:20380:0:99999:7:::
```

The hash prefix names the algorithm: `$6$` SHA-512 crypt, `$y$` yescrypt (default on current Debian and Ubuntu), `$5$` SHA-256. A leading `!` or `*` means locked or unset (password login impossible, though SSH keys may still work). Change these files with the tools (`passwd`, `chage`, `usermod`, `useradd`). If you must edit by hand, use `vipw` (and `vipw -s` for shadow), which lock the file and keep a backup.

#### `/etc/group`: the group table

```
projx:x:2001:alice,bob
```

Fields: group name, password marker, GID, comma-separated members. A user belongs to a group either as their **primary group** (named by GID in their passwd entry) or as a listed member (**supplementary** group). `id` shows both, `groups` lists names, and `getent group projx` queries through the C library including network sources. Unix group passwords are hardly ever used.

```bash
id                # uid=1042(alice) gid=1042(alice) groups=1042(alice),2001(projx),27(sudo)
getent group projx
```

Many distributions create a **user-private group** per user, with the same name and number. A file is then group-owned by a group containing only you, so a permissive group-write bit exposes nothing, and that is why the default umask on such systems can be `002`.

### 2. Managing users and groups

Use the tools, not hand edits: they update several files together, create the home directory from a template, and handle locking.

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

On Debian and Ubuntu, `adduser` and `addgroup` are friendlier front ends; `useradd` is the portable low-level tool.

:::warning The classic `usermod` mistake
`usermod -G projx alice` **replaces** alice's supplementary groups with only projx, silently removing her from `sudo`, `docker` and the rest. You almost always want **`-aG`** (`-a` = append). Group membership is also read only at **login**: after adding someone to a group, their existing sessions do not see it until they log in again, or run `newgrp projx`.
:::

Users can change some of their own account details: `passwd`, `chsh` (shell must be in `/etc/shells`), `chfn`. These write root-owned files because they are **setuid-root** programs (section 5). Length matters more than cleverness in passwords, and on servers prefer key-based SSH with password login off.

**Locking and restricting accounts.** Know the options and their limits:

- `usermod -L` locks the password, but SSH keys may still work.
- Setting the shell to `/usr/sbin/nologin` or `/bin/false` blocks interactive use and remote commands (they run through the shell), but port forwarding may still work, and SFTP is not stopped when an SFTP server is allowed.
- In `sshd_config`, `DenyUsers` blocks named users, and `AllowUsers` or `AllowGroups` permits only listed ones (a single allow-list is the simplest policy). Reload `sshd`; sessions already open continue.
- **`pam_access`**: add `account required pam_access.so` to the `sshd` PAM chain, then write rules in `/etc/security/access.conf` as `permission : users-or-groups : origins`, for example `+:@admins:ALL` followed by `-:ALL:ALL`. Rules are checked top to bottom, so put the admin allow rule first.
- On a cluster the **scheduler** is the real gate for compute resources: remove the user's associations or set limits in Slurm.

Keep a second administrator session open when you test a lock-down change.

### 3. File permissions: read, write, execute

![Users, groups and file permissions: rwx, octal, umask, setuid, ACLs and sudo](/img/linux-prelims/29-users-permissions.jpg)

*Figure: users and groups, rwx and octal permissions, umask, special bits, ACLs and sudo with troubleshooting.*

Every file has an owner (UID), a group (GID) and a **mode** of permission bits. `ls -l` shows the mode as ten characters:

```
-rw-r-----  1 alice projx 7041 Oct 23 19:34 endnotes.html
dr-xr-sr-x  2 root  projx 4096 Oct 23 19:34 shared
 ^^^ ^^^ ^^^
 |   |   +-- other: everyone else
 |   +------ group: members of the file's group
 +---------- user (owner)
```

The first character is the file type (chapter 1.3). The other nine form three triples for **user** (`u`), **group** (`g`) and **other** (`o`), each some combination of `r`, `w`, `x` and `-`. The kernel checks in a fixed order and **stops at the first match**: if your effective UID is the owner, the user triple applies; otherwise, if your effective GID or a supplementary group matches, the group triple applies; otherwise the other triple. The checks do not add up. If the owner's triple is `---` and the group's is `rwx`, the owner is still denied. Root (UID 0) gets past nearly all checks through capabilities (chapter 1.21).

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

Absolute (octal) mode sets all bits at once: read is 4, write 2, execute 1, added per triple (`rw-` is 6, `r-x` is 5).

| Mode | Meaning | Typical use |
|---|---|---|
| `644` | owner read/write; group, other read | ordinary files |
| `600` | owner read/write; nobody else | private files, SSH private keys |
| `755` | owner all; group, other read and execute | programs, directories |
| `700` | owner all; nobody else | private directories (`~/.ssh`) |
| `664` / `775` | like 644 / 755 with group write | shared project files / directories |
| `777` | everyone everything | almost never correct |

Do not fix a permission problem with `chmod -R 777`. It strips protection from every file, makes things executable that should not be, and misses the real cause (wrong owner, wrong group, or a missing directory `x`). Find the actual mismatch with `namei -l /full/path/to/file`, which prints the owner and mode of every path component, and confirm your identity with `id`.

**Ownership.** `chown alice file` changes the owner (root only). `chown alice:projx file` changes both. `chgrp projx file` changes the group (an owner may move a file to any group they belong to). `-R` recurses. `stat file` shows everything.

#### `umask`: default permissions for new files

New files start from 666 and new directories from 777. The **umask** is a mask of bits removed from those. With `umask 022`, files get `644` and directories `755`. With `077`, `600` and `700` (private). With `002`, `664` and `775` (group write).

```bash
umask                # show the current mask, for example 0022
umask 077            # make new files private in this shell
```

`077` is the most restrictive and suits multi-user machines. `022` lets others read what you create and also suits daemons running as pseudo-users that must read your files. `002` is for collaborative group directories on systems with user-private groups. The mask is per process and inherited by children, so set it in a startup file. Some programs (`ssh-keygen`, mail clients) deliberately override it.

#### The special bits: setuid, setgid, sticky

Three extra bits live in a fourth, leading octal digit (`4000`, `2000`, `1000`) and appear as `s` or `t` in `ls -l`.

| Bit | On an executable file | On a directory |
|---|---|---|
| **setuid** (`u+s`, 4000) | the program runs with the **file owner's** identity (effective UID) instead of the invoker's (`-rwsr-xr-x`) | ignored on Linux |
| **setgid** (`g+s`, 2000) | runs with the file's **group** | **new files and subdirectories inherit the directory's group** |
| **sticky** (`+t`, 1000) | ignored on Linux | **only the owner of a file (or of the directory, or root) may delete or rename entries**, even if others have write permission |

Examples: `/usr/bin/passwd` and `/usr/bin/sudo` are setuid-root, so ordinary users can change `/etc/shadow` through a vetted program. `/tmp` is `1777` (`drwxrwxrwt`): everyone can create files, nobody can delete someone else's. Setuid has no effect on interpreted scripts on Linux.

#### A recipe: a safe shared project directory

A team projx (GID 2001) needs a directory where all members read and write each other's files and outsiders have no access:

```bash
sudo groupadd -g 2001 projx
sudo usermod -aG projx alice ; sudo usermod -aG projx bob      # members log in again to pick this up
sudo mkdir -p /data/projx
sudo chown root:projx /data/projx
sudo chmod 2770 /data/projx          # setgid so new files inherit group projx; group rwx; others none
# members use umask 002 so files they create are group-writable (set it in their startup file)
```

If you cannot control each user's umask, a default ACL (next section) enforces the permissions from the directory side.

### 4. Access control lists (ACLs)

![ACLs, process identity, setuid and sudo](/img/linux-prelims/54a-acl-setuid-sudo.jpg)

*Figure: getfacl/setfacl, real/effective/saved UID, setuid bits and sudo.*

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

Two ideas matter most. The **mask** is an entry that caps the effective permission of every named user, named group and the owning group, so however generous an entry looks it never grants more than the mask allows. Running `chmod g=...` on a file with an ACL changes the **mask**, not the owning group's bits, so a file can look group-writable in `ls -l` while the mask limits it to `r--` (`getfacl` prints `#effective:` notes). The **default ACL** (`setfacl -d` on a directory) gives every new file and subdirectory an initial ACL, enforcing sharing rules whatever each user's umask is. Run `getfacl` after every `chmod`.

### 5. Process identity, setuid and `sudo`

Every process runs with a UID, a GID and supplementary groups. `login`, `sshd` or the display manager authenticates a user and starts their shell with the user's IDs, and every child inherits them (chapter 1.1). Changing identity later is governed by strict kernel rules:

1. A process may run a **setuid executable** if it can execute the file, and it then starts with the file owner's UID as its effective UID.
2. A process running as root may call the `setuid()` family to become *any* user.
3. A non-root process can use `setuid()` only to switch among IDs it already holds.

`su` and `sudo` combine these rules: they are setuid-root programs that call `setuid()` to become the target user. At the kernel level, switching users has nothing to do with passwords. Authentication is a user-space step that happens *before* the program changes IDs.

#### Why setuid is dangerous

Every setuid-root program is a place where an ordinary user's input crosses into root's authority, so both the number of such programs and the quality of each matter. A copy of `bash` made setuid-root hands every local user the whole system, and a bug in a legitimate setuid program is a privilege-escalation vulnerability. Act on it: audit with `find / -xdev -perm -4000 -type f 2>/dev/null`, and mount user-writable filesystems (home directories, `/tmp`, container volumes) with `nosuid`. Containers should not run with extra capabilities and should drop setuid binaries.

#### Identification, authentication, authorization

**Identification** is "who are you?" (a username, which maps to a UID). **Authentication** is "prove it" (password, SSH key, token, smart card). **Authorization** is "what may you do?" (file permissions, `sudo` rules, scheduler limits). The kernel handles identification by number and authorization for files and processes, and knows nothing about authentication. A program that needs its own username calls `geteuid()` and then asks the C library to map the number to a name with `getpwuid()`, and the library decides where to look. That extra step lets a site move from local files to a network directory without changing any program. **PAM** was created so authentication is not hard-wired to one hashing method and a password prompt (chapter 1.21).

#### `sudo`: administrative power with a trail

`sudo` runs one command as another user (root by default) after you authenticate *as yourself*, and logs the event. A root shell records nothing about who ran what, and `su` shares a single root password. Use `sudo command` for individual commands, and `sudo -i` for a root shell only when you need a sequence.

```bash
sudo systemctl restart slurmd           # one command as root
sudo -u slurm scontrol show config      # run as another user
sudo -l                                 # what am I allowed to run?
sudoedit /etc/ssh/sshd_config           # edit a root file with YOUR editor
echo "x" | sudo tee /root/file          # NOT: sudo echo x > /root/file (the redirection is done by YOUR shell)
```

**Configuration.** `sudo` reads `/etc/sudoers` and files in `/etc/sudoers.d/` (no dots in names, mode `0440`). Always edit with `visudo` (for example `visudo -f /etc/sudoers.d/aiteam`), which locks the file and checks syntax. A syntax error can disable `sudo` entirely, so keep a root shell open. Rule format: `who where = (run-as-user:run-as-group) [NOPASSWD:] commands`.

```
# /etc/sudoers.d/gpu-admins
User_Alias  GPUADMINS = alice, bob
Cmnd_Alias  GPUCMDS   = /usr/bin/nvidia-smi, /usr/bin/systemctl restart nvidia-persistenced
GPUADMINS   ALL = (root) NOPASSWD: GPUCMDS      # these users may run only these commands as root, no password
%sre        ALL = (ALL:ALL) ALL                   # members of group "sre": any command as anyone, password required
Defaults    secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
Defaults    logfile="/var/log/sudo.log"
```

The first `ALL` means "any host", `(root)` names the user you may become, and `NOPASSWD:` skips the password prompt. `ADMINS ALL = NOPASSWD: ALL` gives a group unrestricted root without a password, so choose the narrowest command list that works. Grant access to a group (`%sudo` on Debian and Ubuntu, `%wheel` on the Red Hat family) rather than individuals.

**Logging.** Each `sudo` use goes to syslog under the auth facility (`journalctl SYSLOG_IDENTIFIER=sudo`, or `/var/log/auth.log`, `/var/log/secure`). Ship these off-node, because they are your audit trail. `sudo` resets the environment (`env_reset`) and uses `secure_path`, so a variable or `PATH` you exported does not reach the command unless allowed through `sudo -E`, `env_keep`, or `sudo env VAR=value cmd`. That is why `CUDA_VISIBLE_DEVICES` set in your shell can vanish under `sudo`.

### How it fails

#### 1. "Permission denied" although the file looks readable
**Causes (check in order):** a parent directory lacks `x` for you (`namei -l /path/to/file`); you are matched earlier by an owner or group triple that denies access; the effective ACL mask is more restrictive than the visible bits (`getfacl`); the filesystem is mounted read-only or `noexec`; the immutable attribute is set (`lsattr`); SELinux or AppArmor is blocking it (`ausearch -m avc`, `dmesg`); or the group you just added is not in your running session. **Fix:** correct the actual cause, not the mode.

#### 2. New files in a shared directory have the wrong group or permissions
**Cause:** no setgid bit on the directory, so new files get the creator's primary group, and/or `umask 022` removes group write. **Fix:** `chmod 2770` plus a group-write umask, or a **default ACL** (`setfacl -d -m g:projx:rwx`). Fix existing files once with `chgrp -R` and `chmod -R g+rwX`.

#### 3. After "fixing" with `chmod -R 777`, everything is wide open
**Symptom:** SSH refuses your keys, services complain about unsafe permissions, security audits fail. **Fix:** restore sane modes (`755` or `750` for directories, `644` or `640` for files, `600` for secrets), then fix the real mismatch.

#### 4. Files owned by `root` in your project after running a container
**Cause:** the container ran as UID 0 and wrote to a bind-mounted directory. **Fix:** `sudo chown -R "$USER:" dir` once, then run the container with `--user`, `fsGroup` or user namespaces, and avoid running training as root.

#### 5. The same user, different UID on different nodes
**Symptom:** on some nodes, files show a numeric owner such as 1043 instead of alice, jobs fail to read the home directory, and munge or Slurm complains about unknown users. **Cause:** accounts created in different orders, a failed sync, or a node missing its directory service. **Diagnose:** `pdsh -w gpu[01-64] 'id alice' | dshbak -c`. **Fix:** one source of truth for identity (sync from a master, or LDAP with SSSD), allocate UIDs and GIDs centrally and never reuse them, then repair ownership with `find ... -uid OLD -exec chown NEW`.

#### 6. Locked out by a `sudoers` mistake
**Cause:** someone edited `/etc/sudoers` directly and left a bad line. **Prevention:** always use `visudo`, keep a root shell open, and put changes in `/etc/sudoers.d/` files so a bad one can be removed alone. **Recovery:** BMC console or recovery boot, log in as root, fix or delete the broken file.

#### 7. A `sudo` command behaves differently: environment and redirection surprises
**Cause:** `sudo` resets the environment and `PATH`, and the `>` redirection is performed by *your* shell before `sudo` starts. **Fix:** `sudo env VAR=value command`, `sudo -E` where policy allows, full paths, and `echo x | sudo tee /root/f` or `sudo sh -c 'echo x > /root/f'` for writing root files.

### Checkpoint questions (20)

<details>
<summary>1. What does the Linux kernel know about user and group names, and where do the human-readable names live?</summary>

The kernel knows only numeric UID and GID integers, and `UID 0` is root. Names, password hashes and group memberships live in user space, in `/etc/passwd`, `/etc/shadow` and `/etc/group`, or in a network directory controlled by `/etc/nsswitch.conf`.
</details>

<details>
<summary>2. Name the seven colon-separated fields of `/etc/passwd` and explain `x`, `*`, and an empty second field.</summary>

Login name, password marker, UID, primary GID, GECOS comment, home directory, login shell. `x` means the hash is in `/etc/shadow`. `*` disables password login. An empty field means no password is required, a severe security hole.
</details>

<details>
<summary>3. Why should you edit `/etc/passwd` with `vipw` and `/etc/shadow` with `vipw -s` instead of a plain text editor?</summary>

They lock the file so `useradd` or `passwd` cannot edit it at the same time, make a backup copy, and run basic consistency checks before replacing the live file.
</details>

<details>
<summary>4. What is the difference between a user's primary group and supplementary groups, and what is a user-private group?</summary>

The primary group is the single GID in `/etc/passwd` and is assigned to new files by default. Supplementary groups are the extra groups listing the user in `/etc/group`. A user-private group gives each user a dedicated primary group with the same name and ID (`alice:1042`), which makes `umask 002` safe by default.
</details>

<details>
<summary>5. Why is `usermod -G projx alice` a classic mistake, and when does `usermod -aG projx alice` take effect?</summary>

`-G` replaces alice's entire supplementary group list with only projx, removing her from `sudo`, `docker` and the others. `-aG` appends safely. Group credentials are set at login, so existing shells do not see the new group until alice logs in again or runs `newgrp projx`.
</details>

<details>
<summary>6. Contrast what `r`, `w`, and `x` mean on a regular file versus on a directory.</summary>

On a file, `r` reads contents, `w` changes them, `x` runs the file. On a directory, `r` lists names, `w` together with `x` creates, deletes and renames entries, and `x` lets you traverse the directory to reach what is inside (`cd`, `stat`, `open`).
</details>

<details>
<summary>7. Why can you delete a read-only (`0444`) file owned by another user if you have `wx` on the parent directory (without the sticky bit)?</summary>

Deleting changes the parent directory's table of names, not the file's contents, so the kernel checks write and execute permission on the directory, not on the file.
</details>

<details>
<summary>8. Explain why permission checks (`user`, `group`, `other`) are non-cumulative.</summary>

The kernel checks only the first class that matches the process. If your euid equals the file's UID, only the owner triple is evaluated, so a file with mode `0070` denies the owner even if the owner belongs to the file's group.
</details>

<details>
<summary>9. Starting from base `0666` for files and `0777` for directories, what modes do `umask 022`, `umask 077`, and `umask 002` produce, and what is `rwxr-x---` in octal?</summary>

`022` gives `0644` for files and `0755` for directories. `077` gives `0600` and `0700`. `002` gives `0664` and `0775`. `rwxr-x---` is `0750`.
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
<summary>12. Distinguish a process's real UID (ruid), effective UID (euid), and saved UID (`suid`).</summary>

The ruid is the user who launched the process and decides who can signal it. The euid is the identity checked for file and resource access. The saved UID keeps the privileged UID when a setuid program drops privileges temporarily, so it can restore them later.
</details>

<details>
<summary>13. Why should user-writable filesystems (`/tmp`, `/home`, scratch mounts) be mounted with `nosuid`, and how do you audit existing setuid binaries?</summary>

A `nosuid` mount stops any setuid binary there from raising privileges. Audit with `find / -xdev -perm -4000 -type f 2>/dev/null`.
</details>

<details>
<summary>14. Why does `sudo echo x > /root/file` fail with `Permission denied`, and what is the clean fix?</summary>

Your unprivileged shell opens the `>` redirection before `sudo` starts `echo`. Pipe into `tee`: `echo x | sudo tee /root/file >/dev/null`.
</details>

<details>
<summary>15. Why is putting `.` (the current directory) in `PATH` a serious security hazard on a shared cluster?</summary>

If `.` is in `PATH` and you `cd` into a shared or untrusted directory (`/tmp`, a dataset folder), an attacker can plant a malicious executable named `ls` or `sl` there, and it runs with your privileges when you type the command.
</details>

<details>
<summary>16. In *Supercomputers for Linux Sysadmins* Chapter 11, why is `/usr/sbin/master-sync` designed as a pull script on each compute node rather than a push script on the master?</summary>

When each compute node pulls `/etc/passwd`, `/etc/shadow` and `/etc/group` from the master at boot, a node that was powered off during an account update, or replaced with spare hardware, syncs its user database before joining the cluster.
</details>

<details>
<summary>17. How does the master-node trigger loop in *Supercomputers for Linux Sysadmins* Chapter 11 avoid overloading the network and hanging on dead nodes?</summary>

It runs manually after a batch of user changes is complete, sets a 3-second SSH timeout (`-o connecttimeout=3`), spaces node connections by 0.1 seconds, and uses a background watchdog `(sleep 600 && kill -ALRM "$$") &` with `trap 'exit' ALRM` to stop the script if it runs past 600 seconds.
</details>

<details>
<summary>18. Why do NIS commands start with `yp`, what are the three NIS+ server daemons, and why is NIS+ limited to small clusters?</summary>

Sun created NIS in 1985 as *Yellow Pages* (a trademark dispute forced the rename). The three server daemons are `ypserv` (lookup), `yppasswdd` (password changes) and `ypxfrd` (map transfer to slave servers). A single server struggles above 30 to 40 clients under concurrent RPC load.
</details>

<details>
<summary>19. Why does a standalone LDAP server fail when a 500-node Slurm job starts, and how do production clusters prevent it?</summary>

At launch, all 500 nodes query the server at once for the user's UID and groups. The burst overflows the request queue, requests are dropped and the launch fails. Production clusters cache lookups on each node with SSSD, or run a hierarchy of replica LDAP servers.
</details>

<details>
<summary>20. Why does `getent passwd alice` succeed for an LDAP/SSSD user when `grep alice /etc/passwd` returns nothing?</summary>

`grep` searches only the local text file. `getent passwd alice` calls the C library lookup (`getpwnam`), which checks every source in `/etc/nsswitch.conf`, such as `files systemd sss`.
</details>

## 1.21 Linux security: capabilities, SELinux, AppArmor, seccomp, PAM, SSH hardening

### 1. The security model in one picture

Before a single byte of model data is read, the kernel has already asked: who is asking, what may this process do, which files may it touch, which system calls may it make? Security on Linux is layered, and each layer answers one of those questions. The third layer is where two access-control models meet: **DAC** (permissions an owner sets) and **MAC** (a policy the owner cannot override, section 6).

The principles that run through the chapter: **least privilege** (give a process only what it needs), **defence in depth** (several independent layers so one failure is not fatal), default deny, separation of duties and auditability. Shared clusters add one more: assume a workload may be compromised and limit the blast radius, so a user's job cannot reach another tenant's data or the management network.

### 2. Users, groups and the superuser

At the kernel level users are only numbers, and the only UID with special meaning is **0**. Even that meaning has been split into capabilities since Linux 2.2 (section 4).

| File | Content |
|---|---|
| `/etc/passwd` | `name:x:UID:GID:comment:home:shell`, world-readable. `x` means the hash is in shadow; `*` or `!` in shadow means no password login; an empty field means *no password required* (never allowed) |
| `/etc/shadow` | `name:hash:lastchange:min:max:warn:inactive:expire:`, readable only by root; hash formats `$6$` (SHA-512), `$y$` (yescrypt) |
| `/etc/group`, `/etc/gshadow` | Group names, GIDs, members; group passwords are essentially unused |
| `/etc/shells` | Valid login shells |
| `/etc/login.defs` | Defaults for account creation (UID ranges, password aging) |
| `/etc/subuid`, `/etc/subgid` | Subordinate ID ranges for user namespaces (rootless containers, chapter 1.19) |

Pseudo-users (`daemon`, `nobody`, `www-data`, `slurm`, `munge`) carry no login shell. UID 0 is root, 1 to 999 are system accounts, 1000+ are humans. Clusters assign stable UIDs through LDAP or SSSD so ownership matches on every node.

```bash
id; id alice; getent passwd alice; getent group docker      # getent follows nsswitch (files, sss, ldap...)
sudo useradd -m -s /bin/bash -u 2001 -G video,render alice    # GPU users often need video/render groups
sudo usermod -aG docker alice        # warning: docker group ≈ root on the host
sudo passwd -l alice                 # lock password login;   passwd -S alice : status
sudo chage -l alice ; sudo chage -M 90 -m 1 -W 14 alice       # password aging
sudo vipw ; sudo vipw -s             # safe editors with locking
last ; lastb ; lastlog ; who ; w     # login history, failed logins (btmp), current sessions
```

Adding a user to the `docker` group gives root-equivalent power on the host, so treat it as a privileged decision. Never share accounts: each person gets a personal account and each service its own unprivileged account, automated through Ansible or your identity provider, and removed or locked when people leave. Two quick checks: a second UID 0 account (`awk -F: '$3==0' /etc/passwd`) and empty passwords (`sudo awk -F: '$2==""' /etc/shadow`).

### 3. Authentication: PAM, sudo, passwords

![Security model, PAM and SELinux vs AppArmor](/img/linux-prelims/55b-security-pam-mac.jpg)

*Figure: The security layers, PAM authentication, and mandatory access control.*

#### PAM: Pluggable Authentication Modules

If `sshd` rejects one user while another gets in with the same password, the answer usually lies in PAM. Applications such as `login`, `sshd`, `sudo`, `su`, `passwd` and `cron` do not implement authentication themselves. They call **libpam**, and an administrator-written stack of **modules** decides. Each application has a file `/etc/pam.d/<service>` (`/etc/pam.d/other` is the fallback and should deny). Each line has a type, a control flag, and a module with arguments.

| Type | Question answered |
|---|---|
| `auth` | Is the user who they claim (password, key, token, MFA)? |
| `account` | Is the account allowed now (expired, locked, time/host restrictions, `nologin`)? |
| `session` | Setup/teardown around a session (limits, home directory creation, logging, systemd session registration) |
| `password` | Changing credentials (complexity, hash algorithm, history) |

| Flag | Success | Failure |
|---|---|---|
| `required` | Continue; overall result can still succeed | Continue (so timing does not leak), but final result is failure |
| `requisite` | Continue | **Stop immediately, fail** |
| `sufficient` | **Stop immediately, succeed** (if no earlier `required` failed) | Continue |
| `optional` | Result ignored unless it is the only module | Ignored |
| `include` / `substack` | Pull in another file's stack for that type | |

A classic stack (the `chsh` example): `auth sufficient pam_rootok.so` lets root straight through, `auth requisite pam_shells.so` requires the shell to be in `/etc/shells`, `auth sufficient pam_unix.so` checks the password, and `auth required pam_deny.so` denies by default. If root passes, the stack is done. If the shell check fails, it stops with failure. If the password is correct, it succeeds. Otherwise the deny line fails.

Everyday modules: `pam_unix` (traditional passwords and `/etc/shadow`; its `nullok` option allows empty passwords, so never use it), `pam_sss` (SSSD, LDAP, Kerberos), `pam_pwquality` (password strength), `pam_faillock` (lock after repeated failures), `pam_limits` (`/etc/security/limits.conf`), `pam_access` (host and user allow list), `pam_nologin` (blocks non-root logins when `/etc/nologin` exists), `pam_wheel` (restricts `su`), MFA modules (`pam_google_authenticator`, `pam_oath`, `pam_u2f`), and `pam_systemd` (registers the session with logind). On HPC nodes, **`pam_slurm_adopt`** lets only users with a running job on the node log in and moves their SSH session into the job's cgroup.

```bash
ls /etc/pam.d ; cat /etc/pam.d/sshd ; cat /etc/pam.d/common-auth       # Debian/Ubuntu (generated by pam-auth-update)
cat /etc/pam.d/system-auth /etc/pam.d/password-auth                      # RHEL family (managed by authselect)
grep password.*unix /etc/pam.d/*         # which hash algorithm is used when SETTING passwords
faillock --user alice ; faillock --user alice --reset
```

**A broken PAM stack can lock everyone out, including root.** Keep a root console session open while you edit, keep BMC console access ready, test in a second session, and keep a copy of the original. Prefer `authselect` and `pam-auth-update` over hand edits of generated files. Password checks use whatever hash the stored value indicates (libcrypt detects it), while the algorithm used when *setting* a password is configured on the `password` line.

#### sudo and su

Edit `/etc/sudoers` and `/etc/sudoers.d/*` only with `visudo`. This file gives one group a few GPU commands and nothing more:

```sudoers
# /etc/sudoers.d/gpu-ops   (mode 0440)
Cmnd_Alias GPUOPS = /usr/bin/nvidia-smi, /usr/bin/systemctl restart nvidia-persistenced
%gpuops ALL=(root) GPUOPS               # a group may run only listed commands as root
Defaults:%gpuops log_output, !visiblepw, use_pty
Defaults timestamp_timeout=5, logfile="/var/log/sudo.log"
```

Grant specific commands rather than `ALL`. Many programs (editors, pagers, `find`, `awk`, `tar`, `less`, `vim`) have shell escapes, so `sudo vim` is full root. Use `sudoedit` or `NOEXEC` to close that route. Decide who gets sudo through group membership (`wheel` on RHEL, `sudo` on Debian). `su -` needs root's password, so prefer `sudo -i` for individual accountability, and disable direct root SSH login. `NOPASSWD` is common for automation accounts but must be limited to specific commands and backed by good SSH key security.

### 4. Capabilities: splitting root into pieces

![Linux capabilities and seccomp](/img/linux-prelims/55a-capabilities-seccomp.jpg)

*Figure: Capabilities split root into pieces, and seccomp filters system calls.*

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

**File capabilities** attach to executables through the extended attribute `security.capability`, replacing setuid-root: `sudo setcap cap_net_bind_service=+ep /usr/local/bin/myserver`, and `getcap -r / 2>/dev/null` lists them. `nosuid` mounts make the kernel ignore them.

```bash
grep Cap /proc/self/status                     # CapInh CapPrm CapEff CapBnd CapAmb as hex masks
capsh --decode=000001ffffffffff                # decode a mask
getpcaps $$ ; capsh --print
sudo setpriv --bounding-set=-sys_admin,-sys_module,-sys_rawio --no-new-privs -- bash    # drop and lock
systemd-analyze security sshd.service          # exposure score of a unit, incl. capabilities
# systemd unit hardening:
#   CapabilityBoundingSet=CAP_NET_BIND_SERVICE   AmbientCapabilities=CAP_NET_BIND_SERVICE
#   NoNewPrivileges=yes   ProtectSystem=strict   ProtectHome=yes   PrivateTmp=yes   PrivateDevices=yes
#   SystemCallFilter=@system-service   RestrictAddressFamilies=AF_INET AF_INET6   MemoryDenyWriteExecute=yes
```

Containers start with a reduced bounding set (Docker's default drops `SYS_ADMIN`, `NET_ADMIN`, `SYS_MODULE`, `SYS_PTRACE`, `SYS_TIME` and more). Kubernetes `securityContext.capabilities.drop: ["ALL"]` drops everything, then `add` grants only what is needed. `--privileged` (Docker) or `privileged: true` (Kubernetes) gives all capabilities and all devices and disables seccomp and LSM confinement, making the container effectively root on the host, so it must never be a casual fix.

GPU work needs less than you might think. Access needs device nodes and device-cgroup permission, **not** privilege. RDMA applications need `IPC_LOCK` (and possibly `SYS_RESOURCE`), profilers need `SYS_ADMIN` or `PERFMON`, and tools that change GPU clocks or persistence mode need the host. `CAP_SYS_ADMIN` inside a user namespace is scoped to that namespace. Before granting a capability, ask which single operation the process needs, grant that one, and drop the rest.

### 5. seccomp: filtering system calls

In a container-escape demo, the attacker's next move is a system call the service never needed, such as `mount` or `ptrace`. **seccomp** lets a process install a filter that decides, call by call, what happens: allow, return an error, kill the process or thread, send a signal, log, or notify a supervisor. **seccomp-bpf** writes the filter as a BPF program that inspects the call number and arguments (not pointer contents). Filters are inherited by children and cannot be removed, and stacked filters take the most restrictive result.

An unprivileged process must first set **`no_new_privs`** (`prctl(PR_SET_NO_NEW_PRIVS)`) before installing a filter. That flag also makes `execve` ignore setuid bits and file capabilities, so a filtered process cannot regain privilege through a setuid binary.

```bash
grep -E 'Seccomp|NoNewPrivs' /proc/self/status        # Seccomp: 0 none, 1 strict, 2 filter
docker run --rm alpine grep Seccomp /proc/self/status # 2 = default profile active
docker run --rm --security-opt seccomp=unconfined alpine grep Seccomp /proc/self/status   # 0
```

Docker and containerd ship a **default profile** that allows most calls and blocks dangerous ones (`mount`, `kexec_load`, `init_module`, `reboot`, `bpf`, `perf_event_open`, `keyctl`, `ptrace` on older kernels). Kubernetes accepts `securityContext.seccompProfile.type: RuntimeDefault` (recommended for all pods) or `Localhost`, and systemd uses `SystemCallFilter=`. Default profiles are why `perf`, `strace` and `bpftrace` fail inside containers. Tight custom profiles for AI workloads are usually impractical because frameworks and drivers use many calls, so `RuntimeDefault` is the sensible baseline and `unconfined` is for trusted debug pods only.

### 6. Mandatory access control: SELinux and AppArmor

**Discretionary access control (DAC)** is the owner, group, other model: the owner decides, and root bypasses it. **Mandatory access control (MAC)** adds a system-wide policy the owner cannot override, implemented as a **Linux Security Module (LSM)**. Even root, or a compromised root service, can touch only what the policy allows. Think of a parcel with two labels: the owner writes one, and the shipping company writes the other, which the owner cannot change. DAC and MAC are *both* checked, and MAC can only deny more. `cat /sys/kernel/security/lsm` shows the active LSMs.

#### SELinux (RHEL, Rocky, Fedora, Amazon Linux)

SELinux labels every process and object with a **security context** `user:role:type:level`. In the targeted policy the **type** matters most: a type-enforcement rule says, for example, that domain `httpd_t` may read files of type `httpd_sys_content_t`. Everything not explicitly allowed is denied and logged as an AVC message.

```bash
getenforce ; sestatus                      # Enforcing / Permissive / Disabled; policy name
sudo setenforce 0|1                        # runtime toggle; not persistent (/etc/selinux/config)
ls -Z /var/www ; ps -eZ | head ; id -Z     # file, process and user contexts
sudo ausearch -m avc,user_avc -ts recent   # recent denials
sudo sealert -a /var/log/audit/audit.log   # human-readable explanations and suggested fixes
sudo audit2why < denials.txt ; sudo audit2allow -M mymod < denials.txt   # generate a local policy module (review carefully)
getsebool -a | grep container ; sudo setsebool -P container_use_devices on     # booleans: policy switches
sudo semanage fcontext -a -t container_file_t '/scratch/models(/.*)?' ; sudo restorecon -Rv /scratch/models
sudo semanage port -a -t ssh_port_t -p tcp 2222        # allow sshd on a nonstandard port
chcon -t ... file                          # temporary relabel; restorecon resets to policy
```

Enforcing denies and logs, permissive only logs (`semanage permissive -a type_t` for one domain), and disabled removes labels, so turning SELinux back on needs a full relabel at next boot (`touch /.autorelabel`).

When something is denied, follow a fixed order: (1) reproduce, (2) read the AVC with `ausearch` or `sealert`, (3) check whether a boolean, a file label (`semanage fcontext` plus `restorecon`) or a port label fixes it, (4) only then consider a custom module with `audit2allow`, reviewed for over-breadth. **Do not run `setenforce 0` or disable SELinux as the fix.** Typical causes: files that were moved rather than copied keep their old label, data in non-standard directories needs a label, and containers need `container_file_t` on bind mounts (the `:z` and `:Z` flags in Docker or Podman relabel them). GPU and RDMA device nodes need a type the container domain may access (`container_use_devices`, `container-selinux`, NVIDIA Container Toolkit policies), and the mechanism varies by version, so verify it.

#### AppArmor (Ubuntu, Debian, SUSE)

AppArmor confines programs with path-based profiles instead of labels. Profiles are simpler to write than SELinux policy but less granular for complex systems.

```bash
sudo aa-status                              # loaded profiles; enforce vs complain; confined processes
sudo aa-complain /usr/sbin/foo ; sudo aa-enforce /usr/sbin/foo      # per-profile modes
sudo aa-genprof /usr/bin/myapp ; sudo aa-logprof                     # build/update a profile from logged accesses
sudo apparmor_parser -r /etc/apparmor.d/profile ; journalctl -k | grep -i 'apparmor="DENIED"'
```

Docker applies `docker-default` to containers, and Kubernetes can set a profile per container. `--security-opt apparmor=unconfined` turns it off. Use whatever your distribution ships (SELinux on the RHEL family, AppArmor on Ubuntu, Debian, SUSE). In an AI cluster keep MAC **on** and handle GPU, InfiniBand, NFS, Lustre and scratch paths with labels or profiles. Fleets that disable MAC "for performance" are usually disabling it for convenience, since the overhead is small.

### 7. SSH hardening

![SSH hardening and security failure modes](/img/linux-prelims/55c-ssh-hardening-failures.jpg)

*Figure: SSH hardening settings and how security failures show up.*

SSH is the front door to every node, and the path an attacker uses to move sideways once inside. Use **public-key** or certificate authentication and disable passwords. Forbid root login (or restrict to `prohibit-password` for break-glass). Use Ed25519 keys, protect private keys with passphrases and `ssh-agent`, or use FIDO2 `ed25519-sk` hardware keys.

**SSH certificates** scale far better than copying `authorized_keys` to thousands of nodes. A certificate authority signs user and host keys with principals and an expiry. Set `TrustedUserCAKeys` and `AuthorizedPrincipalsFile`, keep validity short (hours), and use host certificates to remove trust-on-first-use prompts. Tools: `ssh-keygen -s`, HashiCorp Vault SSH CA, step-ca, Teleport. Put cluster nodes behind a bastion reached with `ProxyJump`, restrict inbound SSH with a network ACL, and log everything.

```bash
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

### 11. Unix permissions you must not forget

Permissions break quietly: with `StrictModes yes`, SSH silently ignores keys whose permissions are wrong. Keep `~/.ssh` at 700 and `authorized_keys` and private keys at 600, `/etc/shadow` at 000 or 640 (`root:shadow`), and `/etc/sudoers.d` at 440. Find world-writable files with `find / -xdev -type f -perm -0002`, world-writable directories without sticky with `find / -xdev -type d -perm -0002 -not -perm -1000`, and orphans after migrations with `find / -xdev -nouser -o -nogroup`. Use `umask` 027 or 077 for service accounts, ACLs for finer sharing, and the setgid bit (`chmod 2770`) for shared project directories. List every listening service with `ss -tlnp`: each open port needs a reason.

### 13. Failure modes and troubleshooting

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Locked out after PAM edit | Broken stack ordering / missing module | Use console/rescue; restore backup; test with a second session in future |
| SSH key rejected | Permissions of `~/.ssh` or home, wrong user, `AllowGroups`, SELinux context of `.ssh`, key type disabled | `journalctl -u sshd`, `sshd -T`, `ssh -vvv`, `restorecon -R ~/.ssh` |
| `Permission denied` for root on a file | SELinux/AppArmor, immutable attribute, read-only mount, capabilities dropped | `ausearch -m avc`, `aa-status`, `lsattr`, `mount` |
| Service works with `setenforce 0` only | Missing label/boolean/policy | Do not leave permissive; find the denial and fix label or boolean |
| Container cannot open `/dev/nvidia*` | Device cgroup, SELinux type, missing toolkit/CDI | `ls -lZ /dev/nvidia*`, `getsebool container_use_devices`, runtime config |
| MPI "Operation not permitted" on shared memory | `ptrace_scope` or missing `SYS_PTRACE` in container | Check Yama setting, transport options |
| `nvidia` module fails to load, Lockdown message | Secure Boot with unsigned module | Sign module / enroll MOK |
| `sudo: effective uid is not 0` | `sudo` lost its setuid bit or filesystem mounted `nosuid` | `ls -l $(which sudo)`, mount options |
| Users cannot log in after identity change | SSSD/LDAP outage, NSS cache, PAM `account` failure | `getent passwd user`, `sssctl`, `systemctl status sssd` |
| Everything slow at login | DNS reverse lookups (`UseDNS`), LDAP timeouts, PAM modules | `sshd` debug logs, SSSD logs |
| Audit log fills disk | Over-broad rules (execve on a busy node) | Tune rules; `max_log_file_action`; central shipping |
| Cluster-wide API errors after enabling a webhook | Webhook down with `failurePolicy: Fail`, matched itself | Exclude system namespaces; HA webhook; emergency delete configuration |

### 15. Common mistakes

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

### 16. Interview angles

- "Explain capabilities versus root; which would a GPU job need?" (little: device access, perhaps `IPC_LOCK`.)
- "A container can't see the GPU on an SELinux host; how do you debug without disabling SELinux?"
- "How do you stop one tenant's job from reading another's data on a shared node?" (users/permissions, namespaces, cgroups devices, LSM, MIG, scratch cleanup, network.)
- "Design SSH access for 5,000 nodes." (CA, bastion, certificates, `pam_slurm_adopt`, logging.)
- "What is the difference between DAC and MAC?"
- "Explain PAM control flags with an example."
- "How would you secure the NVIDIA driver with Secure Boot at fleet scale?"
- "What admission controls would you add to a GPU Kubernetes platform?"

### Checkpoint questions (20)

<details>
<summary>1. What does the Linux kernel know about user accounts, and what do `x`, `*`, `!`, and an empty password field mean in `/etc/passwd` and `/etc/shadow`?</summary>

The kernel only knows numeric UIDs and GIDs, with `UID 0` as root (that power split into capabilities). Names live in user space (`/etc/passwd`, `/etc/group`, NSS, SSSD or LDAP). In `/etc/passwd`, `x` means the hash is in `/etc/shadow`. In `/etc/shadow`, `*` or `!` disables password login (SSH keys and sudo still work). An empty field means no password is required, a critical vulnerability.
</details>

<details>
<summary>2. Distinguish a process's real UID (`ruid`), effective UID (`euid`), saved set-user-ID (`suid`), and filesystem UID (`fsuid`).</summary>

The kernel checks `euid` (and `fsuid`) for file access and privileged operations. The `ruid` records who launched the process and decides who can signal it. The `suid` records the initial `euid` from a setuid exec, so the process can drop privilege to `ruid` for a while and switch back later.
</details>

<details>
<summary>3. Why are setuid-root binaries a major attack surface, how do you audit them across a node, and how do mount options and file capabilities reduce that risk?</summary>

A setuid-root binary (`-perm -4000`) runs with `euid = 0` no matter who launches it, so any vulnerability or shell escape in it is a full root compromise. Audit with `sudo find / -xdev -perm -4000 -type f -ls`. Mount user-writable filesystems (`/tmp`, `/home`, `/scratch`) with `nosuid,nodev`, and replace setuid-root with narrow file capabilities (`setcap cap_net_raw+ep /bin/ping`).
</details>

<details>
<summary>4. Name the four PAM function types and explain the four primary control flags (`required`, `requisite`, `sufficient`, `optional`).</summary>

Types: `auth` (verify identity), `account` (account validity and access restrictions), `session` (setup and teardown: `pam_limits`, `pam_systemd`, `pam_slurm_adopt`), `password` (update credentials). Flags: `required` records a failure but runs the rest of the stack, `requisite` aborts at once on failure, `sufficient` returns success immediately if no earlier `required` module failed, `optional` is ignored unless no other module returned a verdict.
</details>

<details>
<summary>5. What does `pam_slurm_adopt` do on an HPC/AI compute node, and why must you always keep an open root console session when editing `/etc/pam.d/*` or `/etc/ssh/sshd_config`?</summary>

It denies SSH login to a compute node unless the user has an active Slurm job there, and places the SSH session in the job's `cgroup`, so the job's CPU, memory and GPU limits apply and the session is cleaned up when the job ends. A syntax error in PAM or `sshd_config` could lock you out, so keep an open root session while editing.
</details>

<details>
<summary>6. Why is granting `sudo vim` or `sudo less` equivalent to granting `sudo ALL`, and what is the safe alternative?</summary>

Editors and pagers (`vim`, `less`, `more`, `view`) have shell escapes like `:!bash` that start an unrestricted root shell. Use `sudoedit` (`sudo -e`), which runs the editor as the unprivileged user on a temporary copy, or enforce `NOEXEC` in `/etc/sudoers`.
</details>

<details>
<summary>7. What are the five per-thread Linux capability sets, and how do you inspect a running process's capabilities?</summary>

**Permitted** (ceiling the thread can activate), **Effective** (active and checked by the kernel), **Inheritable** (passed across `execve` when file inheritable bits match), **Bounding** (irreversible upper bound across `execve`), **Ambient** (inherited across `execve` by programs that are neither setuid nor carry file capabilities). Inspect with `/proc/PID/status` (`CapInh`, `CapPrm`, `CapEff`, `CapBnd`, `CapAmb`), decode with `capsh --decode=HEX`, or run `getpcaps PID`.
</details>

<details>
<summary>8. Why is `CAP_SYS_ADMIN` called "the new root", and which capabilities do GPU and RDMA containers actually need?</summary>

`CAP_SYS_ADMIN` authorises hundreds of sensitive kernel operations (`mount`, `pivot_root`, `swapon`, namespace creation, many driver `ioctl`s), nearly equivalent to full root. Standard GPU containers need **no extra capabilities**, only the `/dev/nvidia*` nodes and device-cgroup access. InfiniBand or RoCE RDMA (`ibv_reg_mr`) and large pinned memory need `CAP_IPC_LOCK` plus `ulimit -l unlimited`.
</details>

<details>
<summary>9. How does `seccomp-bpf` work, why does it require `no_new_privs`, and why do `perf` and `strace` fail inside default containers?</summary>

It attaches a BPF filter that inspects each system call number and its register arguments and returns allow, `EPERM` or `ENOSYS`, `SIGSYS`, or kill (`Seccomp: 2` in `/proc/PID/status`). Unprivileged processes must set `no_new_privs` first so a filtered process cannot `execve()` a setuid binary and trick it into failing a privileged call. Default Docker and containerd profiles block `perf_event_open`, `bpf`, `ptrace`, `mount` and `kexec_load`.
</details>

<details>
<summary>10. What is the difference between Discretionary Access Control (`DAC`) and Mandatory Access Control (`MAC`)?</summary>

**DAC** (owner, group, other permissions and POSIX ACLs) lets the file's owner decide, and `root` (`CAP_DAC_OVERRIDE`) bypasses it. **MAC**, implemented through LSMs (**SELinux**, **AppArmor**), enforces a system-wide policy after the DAC checks pass, so even a compromised `root` process stays confined to its domain or profile.
</details>

<details>
<summary>11. What are the four fields of an SELinux security context (`user:role:type:level`), and what are the three SELinux modes?</summary>

In `system_u:object_r:container_file_t:s0:c1,c2`: the SELinux **user**, the **role**, the **type** or domain (drives Type Enforcement rules), and the **MLS/MCS** level (`s0:c1,c2`, isolates containers from each other). Modes: **Enforcing** blocks and logs, **Permissive** logs without blocking, **Disabled** turns SELinux off.
</details>

<details>
<summary>12. State the proper 4-step workflow for resolving an SELinux denial without leaving `setenforce 0` enabled.</summary>

(1) Reproduce, then read the AVC with `sudo ausearch -m avc,user_avc -ts recent` or `sealert`. (2) Check whether an existing **boolean** enables the feature (`getsebool -a | grep container`, `setsebool -P container_use_devices on`). (3) Check for a wrong file or port **label** (`ls -Z`; fix with `semanage fcontext -a -t container_file_t '/scratch/models(/.*)?'` plus `restorecon -Rv`, or `semanage port`). (4) Only if needed, generate and audit a minimal module with `audit2allow -M`.
</details>

<details>
<summary>13. How does AppArmor differ from SELinux, and which commands inspect and switch AppArmor profile modes?</summary>

AppArmor confines binaries with **file-path profiles** in `/etc/apparmor.d/` and does not use labels in inode extended attributes as SELinux does. `sudo aa-status` inspects profiles, `aa-complain` switches a profile to learning mode, `aa-logprof` updates rules from logs, `aa-enforce` enforces.
</details>

<details>
<summary>14. List six essential `/etc/ssh/sshd_config` hardening settings and explain why `ProxyJump` is safer than `AllowAgentForwarding yes`.</summary>

(1) `PermitRootLogin no`. (2) `PasswordAuthentication no` and `KbdInteractiveAuthentication no`. (3) `PubkeyAuthentication yes` and `AuthenticationMethods publickey`. (4) `AllowGroups ssh-users hpc-users`. (5) `MaxAuthTries 3` and `LoginGraceTime 30`. (6) `AllowAgentForwarding no` and `X11Forwarding no`. Agent forwarding (`ssh -A`) exposes a Unix socket on the remote host that any root user there can use to sign challenges with your keys. `ProxyJump` tunnels the encrypted session through the bastion without exposing your agent socket.
</details>

<details>
<summary>15. How do SSH certificates (`TrustedUserCAKeys` and `HostCertificate`) solve the scale problems of `~/.ssh/authorized_keys` and `known_hosts`?</summary>

An SSH CA signs short-lived user certificates (for example 8–12 hours) with principals and source-IP constraints, and signs host certificates. Nodes trust the CA public key through `TrustedUserCAKeys`, and clients trust the host CA through `@cert-authority`. That removes `authorized_keys` drift, revocation sprawl and TOFU prompts.
</details>

<details>
<summary>16. How do you watch sensitive files and kernel module loads with `auditd`, and why must `execve` audit rules be scoped carefully on GPU nodes?</summary>

Add rules in `/etc/audit/rules.d/*.rules`: `-w /etc/passwd -p wa -k identity`, `-w /etc/sudoers -p wa -k scope`, `-a always,exit -F arch=b64 -S init_module,finit_module,delete_module -k modules`, then query with `ausearch -k identity` or `aureport`. Unfiltered `-S execve` rules on a busy compile or training node produce huge log volume that can saturate disk I/O and fill `/var/log/audit`.
</details>

<details>
<summary>17. Explain the four values of `kernel.yama.ptrace_scope` (`0`, `1`, `2`, `3`) and why setting `ptrace_scope >= 2` breaks MPI and debugging on HPC/AI nodes.</summary>

`0` lets any process `ptrace` any other under the same UID. `1` (default) restricts unprivileged `ptrace` to direct descendants. `2` restricts it to processes with `CAP_SYS_PTRACE`. `3` disables it system-wide, even for root. At 2 or higher, `gdb -p PID`, `py-spy` and OpenMPI or UCX Cross-Memory Attach (`process_vm_readv`/`writev`) between sibling MPI ranks break.
</details>

<details>
<summary>18. Why must enterprise CIS rules on core dumps, host firewalls, `rp_filter`, and `/tmp` `noexec` be tailored on GPU clusters?</summary>

Debugging NCCL and CUDA segfaults needs core dumps (to a root-only, quota-capped `/var/crash` or `systemd-coredump`). Host IP firewalls add CPU overhead, can drop RoCEv2 (`UDP 4791`), and do not filter native InfiniBand RDMA, which bypasses the kernel network stack and needs IB `PKeys`. Strict `rp_filter=1` drops asymmetric traffic on multi-NIC fabrics, so use `rp_filter=2`. `noexec` on `/tmp` or `/dev/shm` breaks Triton, CUDA and PyTorch JIT compilation unless you redirect `TMPDIR`.
</details>

<details>
<summary>19. Why does `nvidia.ko` fail to load with `Lockdown: unsigned module loading is restricted` when UEFI Secure Boot is enabled, and how is it fixed at fleet scale?</summary>

Under Secure Boot the kernel runs in lockdown mode and rejects modules not signed by a key in the trusted keyrings (`db` or the Machine Owner Key). At fleet scale the image build or DKMS pipeline signs `nvidia*.ko` with `sign-file sha256 priv.key pub.der nvidia.ko`, using an organisation key enrolled in each node's UEFI `db` or `MOK` (`mokutil --import`).
</details>

<details>
<summary>20. Trace the Kubernetes API admission control chain and contrast Pod Security Admission (`privileged`, `baseline`, `restricted`) with OPA Gatekeeper / Kyverno.</summary>

After authentication and RBAC, a request passes **Mutating Admission** (can modify the object with a JSONPatch), then **Schema Validation**, then **Validating Admission**, where one rejection denies the request before it reaches `etcd`. **Pod Security Admission (PSA)** is the built-in controller enforcing `privileged`, `baseline` and `restricted` through namespace labels in `enforce`, `audit` or `warn` mode. **OPA Gatekeeper** (`ConstraintTemplate` in Rego) and **Kyverno** enforce custom organisation policies, as does CEL `ValidatingAdmissionPolicy`.
</details>
