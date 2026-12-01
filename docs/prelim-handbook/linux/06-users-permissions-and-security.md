---
id: "ph-linux-06"
title: "Users, permissions and Linux security"
sidebar_label: "6. Users and security"
sidebar_position: 6
description: "Users, groups, permissions, ACLs, sudo, PAM, capabilities, seccomp, SELinux and AppArmor, SSH hardening."
---

# Users, permissions and Linux security

## Interview quick pass

**Identity and access (30–45 sec).** Linux permission checks use numeric UID/GID credentials, mode bits and ACLs; root is powerful but capabilities split many privileged operations into narrower rights. A process may have real, effective and supplementary identities that differ from the login user. Diagnose the actual process credentials and every directory component in a path before changing permissions.

**Security layers:** authentication (PAM/SSH), discretionary access control (owner/group/mode/ACL), privilege delegation (`sudo`), mandatory access control (SELinux/AppArmor), capability bounding and syscall filtering (seccomp). These layers complement rather than replace one another.

**Useful checks:** `id`, `namei -l /path`, `getfacl /path`, `ps -o user,uid,gid,cmd -p PID`, `sudo -l`, `getcap -r /path`, `getenforce`, `ausearch -m AVC -ts recent`, `aa-status`.


## 1.6 Users, groups, permissions, ACLs, sudo and user environments

### 1. Users and groups: names for numbers

![Users, groups and managing accounts](/img/linux-prelims/53a-users-groups.jpg)

*Figure: UID/GID, passwd/shadow/group files, useradd/usermod and sudoers.*

Picture two cluster nodes that disagree about who alice is. On the login node, her files show the owner alice. On the second node, the same files seem to belong to somebody else. The puzzle is not a bug in either machine. It is the first idea of this chapter showing through. To the **kernel**, a user is a number: the **user ID (UID)**. Files record the UID of their owner, and a process carries the UID of the user it runs for. The name alice does not exist in the kernel at all. It is a convenience in user space. A **group** works the same way. It is a number, the **group ID (GID)**, and groups exist mainly to share file access among several users. The only UID with a special meaning to the kernel is 0, the superuser, conventionally called root. Everything else, including the pseudo-users described below, is policy in user space.

This fact returns in the cluster failures later in the chapter. When two machines disagree about which number belongs to alice, they disagree about who owns every file she created. Names are labels. Numbers are identity.

The names live in a small set of plain-text configuration files inside `/etc`, and programs usually reach them through the C library. Brian Ward's *How Linux Works* (Section 7.2, on the structure of `/etc`) states the rule that keeps this directory sane. Settings for one machine, such as the user account table (`/etc/passwd`) and network details (`/etc/network`), belong in `/etc`. General application assets do not. Over the years, service configurations have drifted into subdirectories such as `/etc/systemd` and `/etc/ssh`. Run `ls -F /etc` and you will see a mix of classic top-level files and subdirectories marked with a `/` suffix.

The diagram below shows the split. The kernel sees only numbers, while the names sit in user space and reach the kernel through the C library.

Read the arrows from top to bottom. The names pass through the C library before the kernel sees anything.

#### `/etc/passwd`: the user table

Open `/etc/passwd` on any Linux machine and you will find one short line per user. Each line holds seven fields, separated by colons. Here is a sample line:

```
alice:x:1042:1042:Alice Example,Room 12:/home/alice:/bin/bash
```

The table below explains each field in that line. Use it as a key when you read your own `/etc/passwd`.

| Field | Meaning |
|---|---|
| `alice` | the login name |
| `x` | historically the password hash; now a marker meaning "the hash is in `/etc/shadow`". An asterisk `*` means this account cannot log in with a password. An **empty** field means *no password is required*, which you should never see. |
| `1042` | the UID |
| `1042` | the GID of the user's **primary group** |
| `Alice Example,...` | the "GECOS" comment: real name, sometimes room and phone, separated by commas |
| `/home/alice` | the home directory |
| `/bin/bash` | the login shell (must be listed in `/etc/shells` for `chsh` to accept it) |

The file is plain text with strict syntax, and it has no comments and no blank lines. Many people call a passwd entry plus a home directory an "account", but that is only a habit. Programs recognize a user from the passwd entry alone. Users can also come from a network directory service with no local line at all, as section 9 explains. UIDs should be unique. If two entries share a UID, the kernel treats both names as one person, which is confusing at best.

**Special users.** root has UID 0 and GID 0. Alongside it live several pseudo-users, accounts that exist so a service can run without root's power. Examples include `daemon`, `www-data`, `postgres`, munge and `slurm`. They normally cannot log in, because their shell is `/usr/sbin/nologin` or `/bin/false`, or their password field is `*`. The system still starts their processes under their UIDs, and that limits what a compromised service can do. The traditional nobody user owns nothing. On Debian and Ubuntu it is UID 65534, with group `nogroup`; the number differs on some distributions. Programs use it for deliberately unprivileged processes. None of these users has special meaning to the kernel. If you made nobody the owner of everything, it would stop being unprivileged. By convention, UIDs below 1000 belong to system accounts and 1000 and above belong to people. The exact minimum is set as `UID_MIN` in `/etc/login.defs`, and some older distributions used 500.

#### `/etc/shadow`: passwords and aging

The shadow file holds authentication data, and only root, together with the `shadow` group, can read it. That separation keeps ordinary users from grabbing hashes and cracking them offline. The file has nine fields. They are the name, the **password hash**, and several aging fields that cover the last change, the minimum and maximum age, the warning period, the inactivity period and the account expiry.

```
alice:$y$j9T$salt$hash...:20380:0:99999:7:::
```

A hash is a one-way transformation of the password, mixed with a random salt. The prefix names the algorithm that produced it. `$6$` is SHA-512 crypt, `$y$` is yescrypt, the default on current Debian and Ubuntu, and `$5$` is SHA-256. A leading `!` or `*` in the field means the password is locked or unset. Password login is then impossible, although key-based SSH may still work. Change these files with the tools, not an editor: `passwd`, `chage`, `usermod` and `useradd`. If you must edit the files by hand, for example to recover from corruption, use `vipw` for `/etc/passwd` and `vipw -s` for `/etc/shadow`. Both lock the file and keep a backup, so a concurrent change cannot corrupt it.

#### `/etc/group`: the group table

```
projx:x:2001:alice,bob
```

The fields are the group name, a password marker, the GID and a comma-separated list of members. The marker `x` means the entry is in `/etc/gshadow`, and it is nearly always a locked `!` or `*`. A user belongs to a group in two ways. The group can be their primary group, named in their passwd entry by GID. Or they can appear in the group's member list, which makes it a **supplementary** group. The `id` command shows both, and `groups` lists the names.

```bash
id                # uid=1042(alice) gid=1042(alice) groups=1042(alice),2001(projx),27(sudo)
groups alice      # the same, names only
getent group projx  # query through the C library, including network sources (section 9)
```

Leave group passwords alone. Unix group passwords are hardly ever used, and you should not set one. In most cases, `sudo` is the better tool for granting access. Groups once mattered most when many users shared one machine or network. As workstations are shared less often now, group-based file sharing matters less than it used to. The GID must be unique within the group file, because that number goes into each user's passwd entry. Any user whose passwd line names that GID belongs to the group, even when the member list leaves them out.

Many distributions create a **user-private group** for each new user, with the same name and number as the user. So alice's primary group is simply alice. That sounds odd until you see what it buys. A file is group-owned by a group that contains only you, so a permissive group-write bit does not expose it to anyone else. This is also why the default umask on such systems can be `002`, which section 3 explains.

### 2. Managing users and groups

A new teammate starts on Monday and needs an account before lunch. You could open `/etc/passwd` and type a line by hand, but resist that urge. Use the tools, not hand edits. They update several files together, create the home directory from a template, and handle locking for you. Here is the set of commands that covers most daily work.

```bash
sudo useradd -m -s /bin/bash -c "Alice Example" alice      # create user with a home directory (-m)
sudo useradd -r -s /usr/sbin/nologin -d /var/lib/svc svc   # a system (-r) account for a service
sudo passwd alice                                          # set or change the password
sudo groupadd -g 2001 projx                                # create a group, with an explicit GID
sudo usermod -aG projx alice                               # ADD alice to a supplementary group (see warning)
sudo usermod -L alice ; sudo usermod -U alice              # lock / unlock the password
sudo chage -l alice                                        # show password aging; chage -E 0 expires the account
sudo userdel -r alice                                      # delete the user and the home directory
id alice ; getent passwd alice                             # verify
```

On Debian and Ubuntu, `adduser` and `addgroup` are friendlier front ends. `useradd` is the portable low-level tool, and it works the same way on most systems.

Hand editing is a poor default, even for root. A single typo can lock someone out. Another tool may also change the same file at the same moment, and then the two edits collide. The commands above avoid both problems. If a file is somehow corrupted and you really must edit it directly, use `vipw`. It backs up and locks `/etc/passwd` while you work, excluding other writers as an added precaution. `vipw -s` does the same for `/etc/shadow`. Hopefully you will never need either.

:::warning The classic `usermod` mistake
`usermod -G projx alice` **replaces** alice's supplementary groups with only projx, silently removing her from `sudo`, `docker` and the rest. You almost always want **`-aG`**, where `-a` means append. Group membership is also read only at **login**. After you add someone to a group, their existing sessions do not see the change. They must log in again, or run `newgrp projx`, or use `su - alice` in a test.
:::

Users can make some changes to their own accounts. `passwd` changes your password, `chsh` changes your login shell, and `chfn` changes the comment. The shell you set must be listed in `/etc/shells`. These programs must write root-owned files, and they can do so because they are **setuid-root** executables, a mechanism section 5 explains. On passwords, length matters more than cleverness. A long, memorable phrase of 16 or more characters is stronger than a short string full of symbols. On servers, prefer key-based SSH and turn off password login, as chapters 1.5 and 1.21 explain.

**Locking and restricting accounts.** Blocking someone from a system is an escalation to use sparingly, for example after a serious policy violation or when an employee leaves. Know the options and their limits before you pick one.

- `usermod -L` locks the password, but SSH keys may still work.
- Setting the shell to `/usr/sbin/nologin` or `/bin/false` with `chsh -s` blocks interactive use. The shell must be in `/etc/shells` for that to work. Every command, including `ssh host command`, runs through the shell, so this also blocks remote commands. Some configurations can still bypass it through port forwarding. It also does not stop file transfer when an SFTP server is allowed. A restricted shell called `scponly` allows only `scp` and `sftp`.
- In `sshd_config`, `DenyUsers user1 user2` blocks named users. `AllowUsers ...` or `AllowGroups` permits only the listed ones, which is useful during maintenance when only administrators should get in. Reload `sshd` afterwards. Sessions that are already open continue. `sshd_config(5)` evaluates these directives in the order `DenyUsers`, `AllowUsers`, `DenyGroups`, `AllowGroups`. The simplest policy is a single allow-list, as chapter 1.29 explains.
- **`pam_access`** works through the PAM chain. Add `account required pam_access.so` to the chain for `sshd`, then write rules in `/etc/security/access.conf` in the form `permission : users-or-groups : origins`. For example, `+:@admins:ALL` followed by `-:ALL:ALL` allows only the admins group. Rules are checked from top to bottom, so put the allow rule for administrators first, or you may lock yourself out.
- On a cluster, the **scheduler** is the real gate for compute resources. Remove the user's associations or set limits in Slurm (chapter 6.9).

Always keep a second administrator session open when you test a lock-down change.

### 3. File permissions: read, write, execute

![Users, groups and file permissions: rwx, octal, umask, setuid, ACLs and sudo](/img/linux-prelims/29-users-permissions.jpg)

*Figure: users and groups, rwx and octal permissions, umask, special bits, ACLs and sudo with troubleshooting.*

A teammate messages you in the afternoon: she cannot open a file the whole group needs to edit. You run `ls -l` and see a string of letters and dashes. `ls -l` shows the mode as ten characters. Every file and directory has an owner, which is a UID, a group, which is a GID, and a **mode**, which is a set of permission bits. The diagram below labels each part.

```
-rw-r-----  1 alice projx 7041 Oct 23 19:34 endnotes.html
dr-xr-sr-x  2 root  projx 4096 Oct 23 19:34 shared
 ^^^ ^^^ ^^^
 |   |   +-- other: everyone else
 |   +------ group: members of the file's group
 +---------- user (owner)
```

The first character is the file type, which chapter 1.3 covers. The other nine form three triples, one each for the **user** (`u`), the **group** (`g`) and **other** (`o`). Each triple is some combination of `r` for read, `w` for write, `x` for execute and `-` for not granted. When the kernel checks access, it goes in a fixed order and stops at the first match. If your effective UID is the file's owner, the user triple applies. If not, and your effective GID or one of your supplementary groups matches the file's group, the group triple applies. Otherwise, the other triple applies. The checks do not add up. If the owner's triple is `---` and the group's is `rwx`, the owner is still denied, because the owner matched first. Also, root, which the kernel knows as UID 0, gets past nearly all of these checks through capabilities, as chapter 1.21 explains.

#### What the bits mean: files versus directories

The same three letters mean different things on a file and on a directory. The table shows both meanings.

| Bit | On a regular file | On a directory |
|---|---|---|
| `r` read | read the contents | **list the names** in the directory (`ls`) |
| `w` write | modify the contents (not delete the file) | **create, delete and rename entries** in the directory (requires `x` as well) |
| `x` execute | run it as a program (a script also needs `r`) | **traverse**: access an entry by name (`cd` into it, open `dir/file`) |

These directory rules explain many puzzling denials. To read `/data/project/file`, you need `x` on `/`, on `data` and on `project`, and you also need `r` on `file`. With `r` on a directory but no `x`, you can see the names but not open anything. Deleting a file needs `w` on the directory, not on the file itself. That is why a read-only file can still be removed from a writable directory, and why the sticky bit exists. A common mistake with absolute modes on directories is dropping the `x` bit by accident, which locks everyone out.

#### Changing permissions: `chmod`, `chown`, `chgrp`

Symbolic mode changes specific bits and leaves the rest alone. You choose who: `u`, `g`, `o`, or `a` for all. Then an operator: `+` to add, `-` to remove, `=` to set exactly. Last come the permissions themselves.

```bash
chmod u+x script.sh            # make it executable for the owner
chmod go+r file ; chmod go-r file   # give/remove read for group and other
chmod g=rw,o= file             # group read-write, others nothing
chmod -R u+rwX,go+rX dir       # capital X: add execute only to directories (and files already executable)
```

Absolute mode, which people call octal mode, sets all the bits at once. Each triple becomes a number: read is 4, write is 2 and execute is 1. You add them together, so `rw-` is 6, `r-x` is 5 and `rwx` is 7.

| Mode | Meaning | Typical use |
|---|---|---|
| `644` | owner read/write; group, other read | ordinary files |
| `600` | owner read/write; nobody else | private files, SSH private keys |
| `755` | owner all; group, other read and execute | programs, directories |
| `700` | owner all; nobody else | private directories (`~/.ssh`) |
| `711` | owner all; others execute only | directories others may pass through but not list |
| `664` / `775` | like 644 / 755 with group write | shared project files / directories |
| `777` | everyone everything | almost never correct |

Do not try to fix a permission problem with `chmod -R 777`. It removes protection from every file at once. It usually misses the real cause, which is a wrong owner, a wrong group or a missing directory `x`. It also makes things executable that should not be. To find the actual mismatch, run `namei -l /full/path/to/file`. It prints the owner and mode of every component along the path. Run `id` to confirm your own identity.

**Ownership.** `chown alice file` changes the owner, and only root can do that. `chown alice:projx file` changes both the owner and the group. `chgrp projx file` changes the group, and the owner may move a file to any group they belong to. Add `-R` to recurse. `stat file` shows the owner, group and mode in full.

#### Absolute modes: memorize the ones you use

An absolute change sets all of the permission bits at once. That is quick, but it is blunt, because the whole mode is replaced. Each digit in the mode is a number from 0 to 7 in base 8, and each digit stands for one permission set. You do not need to build these numbers from scratch every time. Learn the handful you use most often, such as `644` for ordinary files and `755` for programs and directories. The `chmod(1)` manual page or its info manual has the full rules.

Be careful with world-writable files. Obviously, you should not make a file writable by everyone, because that lets any user on the system change it. Could someone on the internet change it too? Probably not, unless the system has a network security hole. In that case, file permissions will not protect you anyway.

#### `umask`: default permissions for new files

Every new file starts life with a default set of permissions, and the umask decides what those are. New regular files start from 666, which is read-write for everyone. New files are not executable by default. New directories start from 777. The **umask** is a mask of bits to remove from those starting values. With the common `umask 022`, a new file gets `666 - 022 = 644`, and a new directory gets `755`. With `umask 077`, they get `600` and `700`, which is private. With `umask 002`, which allows group write, files get `664` and directories get `775`. The umask is really a bit mask rather than a subtraction, but for normal masks the result is the same.

```bash
umask                # show the current mask, for example 0022
umask 077            # make new files private in this shell
umask -S             # symbolic form
```

Choosing a value is a matter of who should see your files. `077` is the most restrictive. It suits a multi-user machine where others should not read your files. The cost is that sharing gets harder, which can tempt inexperienced users to make things world-writable. `022` lets others read what you create. That fits a single-user system, and it also suits daemons that run as pseudo-users and must read your files. `002` is for collaborative group directories on systems that use user-private groups. The mask belongs to each process and is inherited by children. Set it in a startup file, as section 6 explains, so it applies to every shell. Some programs, such as mail clients, `ssh-keygen` and key stores, deliberately override it to stay private.

#### The special bits: setuid, setgid, sticky

Sometimes plain ownership is not enough, and three extra mode bits fill the gap. They live in a fourth, leading octal digit: `4000`, `2000` and `1000`. They appear as `s` or `t` in the `ls -l` triples. Their meaning depends on whether the item is a file or a directory.

| Bit | On an executable file | On a directory |
|---|---|---|
| **setuid** (`u+s`, 4000) | the program runs with the **file owner's** identity (as its *effective* UID) instead of the invoker's. The mode shows `s` in the owner's execute slot (`-rwsr-xr-x`). | ignored on Linux |
| **setgid** (`g+s`, 2000) | runs with the file's **group** | **new files and subdirectories inherit the directory's group** instead of the creator's primary group. It shows `s` in the group slot. |
| **sticky** (`+t`, 1000) | ignored on Linux | **only the owner of a file (or of the directory, or root) may delete or rename entries**, even if others have write permission on the directory. It shows `t` in the other's execute slot. |

Two familiar examples show the bits at work. `/usr/bin/passwd` and `/usr/bin/sudo` are setuid-root, so ordinary users can change `/etc/shadow` through a vetted program. `/tmp` is `1777`, which reads as `drwxrwxrwt`, so everyone can create files there, but nobody can delete someone else's. Setuid has no effect on interpreted scripts on Linux. The kernel honors it only for real executables, for security reasons.

#### A recipe: a safe shared project directory

Suppose a team called projx, with GID 2001, needs a directory on a shared filesystem. Every member should read and write the others' files, and outsiders should have no access. Here is how to set that up.

```bash
sudo groupadd -g 2001 projx
sudo usermod -aG projx alice ; sudo usermod -aG projx bob      # members log in again to pick this up
sudo mkdir -p /data/projx
sudo chown root:projx /data/projx
sudo chmod 2770 /data/projx          # setgid so new files inherit group projx; group rwx; others none
# members use umask 002 so files they create are group-writable (set it in their startup file)
```

With `2770` and `umask 002`, anything created in the directory belongs to the group projx and is group-writable, and you do not need any extra steps. If you cannot control each user's umask, default ACL entries, which the next section introduces, enforce the permissions from the directory side.

Before you hand a directory to a team, set the setgid bit and check that members' umasks allow group write.

### 4. Access control lists (ACLs)

![ACLs, process identity, setuid and sudo](/img/linux-prelims/54a-acl-setuid-sudo.jpg)

*Figure: getfacl/setfacl, real/effective/saved UID, setuid bits and sudo.*

A teammate from another team needs to read one project directory, and nothing else. Classic permissions give you one owner, one group and "everyone else", so there is nowhere obvious to put her. Real teams often need a rule like this: alice and bob can read and write, carol can only read, and nobody else gets in. Without ACLs, you would need a special group for every combination. **POSIX ACLs** solve the problem. They add lists of extra users and groups, each with its own permissions, to a file or directory. Common Linux filesystems support them. ext4 and XFS support them by default, and others need the `acl` mount option. NFSv4 has its own form of ACLs. Not every network or parallel filesystem supports them, so check before you depend on them.

The commands below cover the whole life of an ACL, from granting access to removing it.

```bash
setfacl -m u:alice:rw,u:bob:rw mydir          # grant specific users (-m modifies)
setfacl -m u:user1:rw,u:user2:rw,u:user3:rw mydir # grant three writers (SCL Ch. 12 example)
setfacl -m u:reader1:r,u:reader2:r,u:reader3:r mydir # grant three read-only users
setfacl -m g:readers:r mydir                  # grant a group
chmod o-rwx mydir                             # classic bits: remove access for everyone else
getfacl mydir                                 # view the ACL
setfacl -d -m g:projx:rwx /data/projx         # DEFAULT ACL (-d): applied to new files created inside
setfacl -R -m u:carol:rX /data/projx          # recurse (capital X = execute only for dirs)
setfacl -b mydir                              # remove all ACL entries
ls -l mydir                                   # a '+' sign at the end of permissions means an ACL is set
```

Read the first three lines as grants for named users, the fourth as a grant for a group, and the rest as tools for viewing, removing and inheriting the rules. The default ACL on the directory is the one that reaches new files, and the recursive form reaches the files that already exist.

When an ACL is set, `ls -l` adds a `+` at the end of the ten-character permission string. Use `getfacl` to read the full rule list. Two ideas matter most when you work with ACLs. The first is the **mask**. It is an entry that caps the effective permission of every named user, every named group and the owning group. However generous an entry looks, it can never grant more than the mask allows. If you run `chmod g=...` on a file that has an ACL, you change the mask, not the owning group's bits. So a file can look group-writable in `ls -l` while the mask limits it to `r--`. `getfacl` prints `#effective:` notes whenever the mask reduces an entry's rights.

The second idea is the **default ACL**. A default entry set with `setfacl -d` on a directory gives every new file and subdirectory created inside it an initial ACL. That enforces the team's sharing rules, whatever each user's umask happens to be.

Check that your filesystem supports ACLs before you rely on them, and run `getfacl` after every `chmod`.

### 5. Process identity, setuid and `sudo`

How does a machine learn who you are? The answer starts the moment you sit down at a terminal, so this section follows one login from the first prompt to the shell. Then it looks at what a running process carries with it, and at the two mechanisms, setuid and `sudo`, that let a process change its identity on purpose.

#### How a process gets its identity, and how it changes

Every process runs with a UID and a GID, plus any supplementary groups. Where do those come from? `login`, `sshd` or the display manager first authenticates a user. Then it starts that user's shell with the user's IDs. Every process the shell creates inherits the same IDs, as chapter 1.1 showed. Changing identity later means changing these numbers, and the kernel allows that only under strict rules:

1. A process may run a **setuid executable** if it has permission to execute the file. The program then starts with the file owner's UID as its effective UID.
2. A process running as root (UID 0) may call the `setuid()` family of system calls to become *any* user.
3. A process that is not root can use `setuid()` only in very limited ways, mostly to switch among IDs it already holds.

Utilities such as `su` and `sudo` combine these rules. They are setuid-root programs, so they start with root's power. Then they call `setuid()` to become the target user, or to stay root. At the kernel level, switching users has nothing to do with passwords. Authentication, whether by password, key or token, is a user-space step that happens *before* the program changes IDs.

#### Why setuid is dangerous: security implications

Every setuid-root program is a place where an ordinary user's input crosses into root's authority. That makes the risk severe. Both the number of setuid programs and their quality matter. Two things need control: how many such programs exist, and what each one does. A copy of a shell with the setuid-root bit set gives any local user a root shell. A copy of `bash` made setuid root would give any local user the whole system, and nothing more is needed. Even a special-purpose setuid-root program is risky when it contains a bug, because a bug in a legitimate setuid program becomes a privilege-escalation vulnerability. Attackers get into systems mainly by exploiting weaknesses in programs that run as root, and the list of such exploits is very long.

You can still act on the risk in concrete ways. Audit the system from time to time with `find / -xdev -perm -4000 -type f 2>/dev/null`. You can also limit where setuid files can be created. Mount user-writable filesystems, such as home directories, `/tmp` and container volumes, with the `nosuid` option. For the same reason, containers should not run with extra capabilities, and they should drop setuid binaries, as chapters 5.1 and 18.3 explain. With so many routes into a system, preventing intrusion is a multifaceted affair on any multiuser machine. The most essential way to keep unwanted activity off your system is to enforce user authentication, with usernames and good passwords.

#### Identification, authentication, authorization

Keep three words distinct. **Identification** answers "who are you?" and is ultimately a username, which maps to a UID. **Authentication** answers "prove it" with a password, an SSH key, a token or a smart card. **Authorization** answers "what may you do?" through file permissions, `sudo` rules and scheduler limits. The kernel handles identification by number and authorization for files and processes. It knows nothing about authentication, which is entirely user space.

A program that needs its own username calls `geteuid()` to get the number. Then it asks the C library to map that number to a name with `getpwuid()`. The library decides where to look, and the site can configure that, as section 8.5 explains. This extra step is what lets a site move from local files to a network directory without changing any program. The old approach of simply reading `/etc/passwd` had three limits. It used one fixed hashing method, it always prompted for a password, and it had no support for tokens or smart cards. **PAM**, the Pluggable Authentication Modules framework, was created to remove those limits, as chapter 1.21 explains.

#### `sudo`: administrative power with a trail

You will need root from time to time. The disciplined way is **`sudo`**. It runs one command as another user, root by default, after you authenticate *as yourself*, and it logs the event. A root shell has real costs. Nothing records which commands were run or by whom. You lose your normal environment. With `su`, you also share a single root password. Use `sudo command` for individual commands. Use `sudo -i` or `sudo -s` for a root shell only when you really need a sequence of commands, and remember that the logging is coarser then.

```bash
sudo systemctl restart slurmd           # one command as root
sudo -u slurm scontrol show config      # run as another user
sudo -l                                 # what am I allowed to run?
sudo -k                                 # forget cached credentials
sudoedit /etc/ssh/sshd_config           # edit a root file with YOUR editor (see chapter 1.5)
echo "x" | sudo tee /root/file          # NOT: sudo echo x > /root/file (the redirection is done by YOUR shell)
```

**Configuration.** `sudo` reads `/etc/sudoers` and every file in `/etc/sudoers.d/`. File names there must not contain a dot or end in `~`, and the mode should be `0440`. Always edit with `visudo`, for example `visudo -f /etc/sudoers.d/aiteam`. It locks the file and checks the syntax before saving. A syntax error in sudoers can disable `sudo` entirely, so keep a root shell open while you change it. The rule format is:

```
who   where = (run-as-user:run-as-group)   [NOPASSWD:]  commands
```

The example below is a small drop-in file for GPU administrators.

```
# /etc/sudoers.d/gpu-admins
User_Alias  GPUADMINS = alice, bob
Cmnd_Alias  GPUCMDS   = /usr/bin/nvidia-smi, /usr/bin/systemctl restart nvidia-persistenced
GPUADMINS   ALL = (root) NOPASSWD: GPUCMDS      # these users may run only these commands as root, no password
%sre        ALL = (ALL:ALL) ALL                   # members of group "sre": any command as anyone, password required
Defaults    secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
Defaults    logfile="/var/log/sudo.log"
```

Reading the rule: the first `ALL` means "any host", which helps when one file serves many machines. `(root)` names the user you may become. `NOPASSWD:` skips the password prompt. The last field lists the allowed commands, and `ALL` there means everything. A line such as `ADMINS ALL = NOPASSWD: ALL` gives a group unrestricted root without a password. That is convenient, and it is also dangerous. Choose the narrowest command list that works, and require a password or hardware-token confirmation for broad rights. Grant access to a group, such as `%sudo` on Debian and Ubuntu or `%wheel` on the Red Hat family, instead of naming individuals. That way, access follows group membership.

**Logging.** Each `sudo` use goes to syslog under the auth facility. On systemd systems, query it with `journalctl SYSLOG_IDENTIFIER=sudo`. On others, check `/var/log/auth.log` or `/var/log/secure`. Ship these logs to a central place, because they are your audit trail, as chapter 17.3 explains. `sudo` resets the environment with `env_reset` and uses `secure_path`, so a variable or `PATH` you exported will not reach the command unless the policy allows it, through `sudo -E`, or `env_keep`, or `env VAR=value cmd`. That explains why `CUDA_VISIBLE_DEVICES` set in your shell can vanish under `sudo`.

### How it fails

Identity failures usually show up as "permission denied" or as a job that cannot find a user. Each entry below gives the symptom you see first, the usual causes in the order to check them, and the fix. Fix the real cause, not the mode.

#### 1. "Permission denied" although the file looks readable
**Symptom:** the file mode seems to allow access. **Causes (check in order):** a parent directory lacks `x` for you (check the whole path with `namei -l /path/to/file`); you are matched earlier by an owner or group triple that denies access; the effective ACL mask is more restrictive than the visible bits (`getfacl`); the filesystem is mounted read-only or `noexec`; the immutable attribute is set (`lsattr`); an SELinux or AppArmor policy is blocking it (chapter 1.21; check with `ausearch -m avc` and `dmesg`); or the group membership you just added is not in your running session, so you need to log in again. **Fix:** correct the actual cause, not the mode.

#### 2. New files in a shared directory have the wrong group or permissions
**Symptom:** teammates cannot edit each other's files. **Cause:** the directory has no setgid bit, so new files get the creator's primary group, and/or `umask 022` removes group write. **Fix:** set `chmod 2770` and use a group-write umask, or add a **default ACL** with `setfacl -d -m g:projx:rwx`. Fix the existing files once with `chgrp -R` and `chmod -R g+rwX`.

#### 3. After "fixing" with `chmod -R 777`, everything is wide open
**Symptom:** SSH refuses your keys, services complain about unsafe permissions, and the security audit fails. **Cause:** blanket permissions break the strict-mode checks that `sshd` and other programs run, and they expose data. **Fix:** restore sane modes. Use `755` or `750` for directories, `644` or `640` for files, and `600` for secrets. Then fix the real mismatch, whether that is the owner, the group or a missing `x`.

#### 4. Files owned by `root` in your project after running a container
**Symptom:** you cannot modify or delete the outputs. **Cause:** the container ran as UID 0 and wrote to a bind-mounted directory. **Fix:** run `sudo chown -R "$USER:" dir` once. From then on, run the container with `--user`, or use `fsGroup` or user namespaces, and avoid running training as root.

#### 5. The same user, different UID on different nodes
**Symptom:** on some nodes, files show a numeric owner such as 1043 instead of alice. Jobs fail to read the home directory, and munge or Slurm complains about unknown users. **Cause:** accounts were created in different orders on different nodes, a sync failed, or a node is missing its directory service. **Diagnose:** run `id alice` and `getent passwd alice` on every node, for example with `pdsh -w gpu[01-64] 'id alice' | dshbak -c`. **Fix:** make one source of truth for identity. Sync from a master, or use LDAP with SSSD. Allocate UIDs and GIDs centrally, and never reuse them. Then repair the file ownership with `find ... -uid OLD -exec chown NEW`.

#### 6. Locked out by a `sudoers` mistake
**Symptom:** `sudo` reports a syntax error and refuses everything. **Cause:** someone edited `/etc/sudoers` directly and left a bad line. **Prevention:** always use `visudo`, keep a root shell open while you test, and put changes in `/etc/sudoers.d/` files, so a bad one can be removed on its own. **Recovery:** use the BMC console or a recovery boot to log in as root, then fix or delete the broken file (chapter 1.5, section 8).

#### 7. A `sudo` command behaves differently: environment and redirection surprises
**Symptom:** `sudo ./train.sh` cannot find a variable or program that works for you. Or `sudo echo x > /root/f` reports permission denied. **Cause:** `sudo` resets the environment and `PATH`. Also, the `>` redirection is performed by *your* shell before `sudo` starts. **Fix:** use `sudo env VAR=value command`, or `sudo -E` where the policy allows it, and use full paths. For writing a root file, use `echo x | sudo tee /root/f` or `sudo sh -c 'echo x > /root/f'`.

### Checkpoint questions (20)

<details>
<summary>1. What does the Linux kernel know about user and group names, and where do the human-readable names live?</summary>

The kernel knows only numeric UID and GID integers, and `UID 0` is root. Names, password hashes and group memberships live in user space, in `/etc/passwd`, `/etc/shadow` and `/etc/group`. They can also come from a network directory, which the NSS settings in `/etc/nsswitch.conf` control.
</details>

<details>
<summary>2. Name the seven colon-separated fields of `/etc/passwd` and explain `x`, `*`, and an empty second field.</summary>

The seven fields are the login name, the password marker, the numeric UID, the primary GID, the GECOS comment, the home directory and the login shell. An `x` means the password hash is stored in `/etc/shadow`. An `*` disables password login. An empty field means no password is required, which is a severe security hole.
</details>

<details>
<summary>3. Why should you edit `/etc/passwd` with `vipw` and `/etc/shadow` with `vipw -s` instead of a plain text editor?</summary>

`vipw` and `vipw -s` lock the file, so `useradd` or `passwd` cannot edit it at the same time. They also make a backup copy and run basic consistency checks before they replace the live file.
</details>

<details>
<summary>4. What is the difference between a user's primary group and supplementary groups, and what is a user-private group?</summary>

The primary group is the single GID listed in `/etc/passwd`, and it is assigned to new files by default. Supplementary groups are the extra groups listed in `/etc/group`. A user-private group gives each user a dedicated primary group with the same name and ID, such as `alice:1042`. That setup makes `umask 002` safe by default.
</details>

<details>
<summary>5. Why is `usermod -G projx alice` a classic mistake, and when does `usermod -aG projx alice` take effect?</summary>

`usermod -G projx alice` replaces alice's entire supplementary group list with only projx. That removes her from `sudo`, `docker` and the others. `-aG` appends projx safely instead. Group credentials are set at login, so existing shells do not see the new group until alice logs in again or runs `newgrp projx`.
</details>

<details>
<summary>6. Contrast what `r`, `w`, and `x` mean on a regular file versus on a directory.</summary>

On a regular file, `r` reads the contents, `w` changes them, and `x` runs the file. On a directory, `r` lists the names with `ls`. `w`, together with `x`, creates, deletes and renames entries. `x` lets you traverse the directory to reach the inodes inside it, which is what `cd`, `stat` and `open` need.
</details>

<details>
<summary>7. Why can you delete a read-only (`0444`) file owned by another user if you have `wx` on the parent directory (without the sticky bit)?</summary>

Deleting a file changes the parent directory's table of names and inodes. It does not change the file's contents. So the kernel checks write and execute permission on the directory, not on the file itself.
</details>

<details>
<summary>8. Explain why permission checks (`user`, `group`, `other`) are non-cumulative.</summary>

The kernel checks only the first class that matches your process. If your euid equals the file's UID, it evaluates only the owner triple and stops. So a file with mode `0070` (`---rwx---`) denies the owner, even if the owner belongs to the file's group.
</details>

<details>
<summary>9. Starting from base `0666` for files and `0777` for directories, what modes do `umask 022`, `umask 077`, and `umask 002` produce, and what is `rwxr-x---` in octal?</summary>

`umask 022` produces `0644` (`rw-r--r--`) for files and `0755` (`rwxr-xr-x`) for directories. `umask 077` produces `0600` and `0700`. `umask 002` produces `0664` and `0775`. `rwxr-x---` is `0750` in octal, and `0640` is `rw-r-----`.
</details>

<details>
<summary>10. What do the setuid (`4000`), setgid (`2000`), and sticky (`1000`) bits do on files and directories?</summary>

setuid (`4000`) on an executable runs the process with the file owner's euid, as with `/usr/bin/passwd` and `/usr/bin/sudo`. setgid (`2000`) on an executable sets the egid. On a directory such as `2770`, it makes new files and subdirectories inherit the directory's group. sticky (`1000`) on a directory, as with `1777` for `/tmp`, limits deleting or renaming to the file owner, the directory owner or root.
</details>

<details>
<summary>11. What is the POSIX ACL mask, and why does running `chmod 640` after `setfacl` break named user ACL entries?</summary>

The ACL mask sets the maximum effective permission for all named users, named groups and the owning group. `chmod` changes the group bits, and POSIX ACLs store those bits in the mask. So `chmod 640` caps an entry such as `u:alice:rw` down to `#effective:r--`.
</details>

<details>
<summary>12. Distinguish a process's real UID (ruid), effective UID (euid), and saved UID (`suid`).</summary>

The ruid is the user who launched the process, and it decides who can send the process signals. The euid is the identity checked for file and resource access. The `saved_uid` keeps the privileged UID when a setuid program drops privileges temporarily, so the program can restore them later.
</details>

<details>
<summary>13. Why should user-writable filesystems (`/tmp`, `/home`, scratch mounts) be mounted with `nosuid`, and how do you audit existing setuid binaries?</summary>

A `nosuid` mount stops any setuid binary on that filesystem from raising its privileges. To audit setuid files on local filesystems, run `find / -xdev -perm -4000 -type f 2>/dev/null`.
</details>

<details>
<summary>14. Why does `sudo echo x > /root/file` fail with `Permission denied`, and what is the clean fix?</summary>

Your unprivileged shell opens the `>` redirection before `sudo` starts `echo`, so the file open fails. The clean fix is to pipe into `tee`: `echo x | sudo tee /root/file >/dev/null`.
</details>

<details>
<summary>15. Why is putting `.` (the current directory) in `PATH` a serious security hazard on a shared cluster?</summary>

If `.` is in `PATH` and you `cd` into a shared or untrusted directory, such as `/tmp` or a dataset folder, an attacker can place a malicious executable named `ls` or `sl` there. When you type that command, it runs with your privileges.
</details>

<details>
<summary>16. In *Supercomputers for Linux Sysadmins* Chapter 11, why is `/usr/sbin/master-sync` designed as a pull script on each compute node rather than a push script on the master?</summary>

When each compute node pulls `/etc/passwd`, `/etc/shadow` and `/etc/group` from the master at boot, a node that was powered off during an account update, or replaced with spare hardware, syncs its user database before it joins the cluster.
</details>

<details>
<summary>17. How does the master-node trigger loop in *Supercomputers for Linux Sysadmins* Chapter 11 avoid overloading the network and hanging on dead nodes?</summary>

The loop runs manually, and only after a batch of user changes is complete. It sets a 3-second SSH timeout with `-o connecttimeout=3`, and it spaces node connections by 0.1 seconds. A background subshell, `(sleep 600 && kill -ALRM "$$") &`, works with `trap 'exit' ALRM` to stop the script if it runs past 600 seconds.
</details>

<details>
<summary>18. Why do NIS commands start with `yp`, what are the three NIS+ server daemons, and why is NIS+ limited to small clusters?</summary>

Sun created NIS in 1985 under the name *Yellow Pages*, which is why the commands start with `yp`. A trademark lawsuit forced the rename. The three NIS+ server daemons are `ypserv`, the main lookup server; `yppasswdd`, the password change server; and `ypxfrd`, the map transfer daemon for slave servers. A single NIS+ server struggles above 30 to 40 clients under concurrent RPC load.
</details>

<details>
<summary>19. Why does a standalone LDAP server fail when a 500-node Slurm job starts, and how do production clusters prevent it?</summary>

At job launch, all 500 nodes query the LDAP server at once for the user's UID and groups. That burst overflows the request queue, so the server drops requests and job launch fails. Production clusters avoid this by caching lookups on each node with SSSD, or by running a hierarchy of replica LDAP servers.
</details>

<details>
<summary>20. Why does `getent passwd alice` succeed for an LDAP/SSSD user when `grep alice /etc/passwd` returns nothing?</summary>

`grep alice /etc/passwd` searches only the local text file. `getent passwd alice` calls the C library's `getpwnam` lookup, which checks every source listed in `/etc/nsswitch.conf`, such as `files systemd sss`.
</details>

## 1.21 Linux security: capabilities, SELinux, AppArmor, seccomp, PAM, SSH hardening

### 1. The security model in one picture

Suppose an engineer logs in and starts a training job. Before a single byte of model data is read, the kernel has already asked several questions about that request. Who is asking? What may this process do? Which files may it touch, and which system calls may it make?

Security on Linux is layered, and each layer answers one of those questions. A request from a user or a service passes through them in order. Read the diagram from top to bottom, starting with who is asking and ending with what happened. The third layer is where two access-control models meet: DAC, the permissions an owner sets, and MAC, a policy the owner cannot override. Section 6 takes them apart.

Several principles run through every section of this chapter. The first and most important is **least privilege**, which asks you to give a process only what it needs. Defence in depth means stacking several independent layers, so that one failure is not fatal. Where practical, aim for default deny. Keep separation of duties and auditability in view as well.

Shared clusters add one more principle to the list. Assume that a workload may be compromised, and limit the blast radius. A user's job must not reach another tenant's data or the management network, even when that job goes wrong.

### 2. Users, groups and the superuser

Suppose a service account can read a file it should never touch. Suppose, too, that a job seems to have root-like power on a shared node. Both problems start in the same place, in how the kernel thinks about users.

At the kernel level, users are only numbers. The kernel knows UIDs and GIDs, and user names exist only in user space. The only UID with special meaning to the kernel is **0**. Since Linux 2.2, even that special meaning has been split into capabilities, which section 4 covers.

#### The account databases

Each account lives in a few small files, and each file has one job. The table shows what each file holds and who is allowed to read it, so you know where to look when an account misbehaves.

| File | Content |
|---|---|
| `/etc/passwd` | `name:x:UID:GID:comment(GECOS):home:shell`, world-readable. The `x` means the hash is in shadow; `*` or `!` in the shadow field means no password login; an empty field means *no password required* (never allowed) |
| `/etc/shadow` | `name:hash:lastchange:min:max:warn:inactive:expire:`, readable only by root; hash format `$6$` (SHA-512), `$y$` (yescrypt) etc. |
| `/etc/group`, `/etc/gshadow` | Group names, GIDs, members; group passwords are essentially unused (use `sudo`) |
| `/etc/shells` | Valid login shells (checked by `chsh` and some PAM modules) |
| `/etc/login.defs` | Defaults for account creation (UID ranges, password aging) used by `useradd` |
| `/etc/subuid`, `/etc/subgid` | Subordinate ID ranges for user namespaces (rootless containers, chapter 1.19) |

Pseudo-users are accounts for services, such as `daemon`, `nobody`, `www-data`, `slurm` and `munge`. They carry no login shell, either `/usr/sbin/nologin` or `/bin/false`. That lets a service run unprivileged without anyone ever logging in as it.

The numbering has meaning too. UID 0 is root. UIDs 1 to 99 or 999 are system accounts, and 1000 and above are humans. Clusters assign stable numeric UIDs through LDAP or SSSD, so file ownership matches on every node (chapter 6.24).

The block below shows the commands for inspecting and managing accounts.

```bash
id; id alice; getent passwd alice; getent group docker      # getent follows nsswitch (files, sss, ldap...)
sudo useradd -m -s /bin/bash -u 2001 -G video,render alice    # humans using GPUs often need video/render groups
sudo usermod -aG docker alice        # warning: docker group ≈ root on the host
sudo passwd -l alice                 # lock password login;   passwd -S alice : status
sudo chage -l alice ; sudo chage -M 90 -m 1 -W 14 alice       # password aging
sudo vipw ; sudo vipw -s             # safe editors with locking; never edit /etc/passwd with a plain editor
last ; lastb ; lastlog ; who ; w     # login history, failed logins (btmp), current sessions
```

Notice the warning on the `usermod` line, because it matters. Adding a user to the `docker` group gives that user root-equivalent power on the host. Treat that one step as a privileged decision.

Never share accounts. Give each person a personal account, and give each service its own unprivileged account. Automate that creation with a tool such as the Ansible `user` module or your identity provider, and remove or lock accounts when people leave.

Two quick checks catch the common mistakes. Look for a second UID 0 account with `awk -F: '$3==0' /etc/passwd`. Look for empty passwords with `sudo awk -F: '$2==""' /etc/shadow`.

### 3. Authentication: PAM, sudo, passwords

![Security model, PAM and SELinux vs AppArmor](/img/linux-prelims/55b-security-pam-mac.jpg)

*Figure: The security layers, PAM authentication, and mandatory access control.*

Before a user reaches a shell, the node has to answer a simple question. Who is this, and how do they prove it? The answer is assembled from several pieces, and PAM is the part most engineers meet first.

#### PAM: Pluggable Authentication Modules

Suppose `sshd` rejects one user while another user gets in with the same password. The answer usually lies in PAM, the shared login desk that decides who gets in.

PAM stands for Pluggable Authentication Modules. Applications such as `login`, `sshd`, `sudo`, `su`, `passwd`, `cron` and `gdm` do not implement authentication themselves. They call **libpam**, and an administrator-written stack of **modules** makes the decision. Each application has its own file under `/etc/pam.d/<service>`, where the service name is the application's name. The file `/etc/pam.d/other` is the fallback, and it should deny. Each line has three parts: a type, a control flag, and a module with its arguments.

The type says which question the line answers.

| Type | Question answered |
|---|---|
| `auth` | Is the user who they claim (password, key, token, MFA)? |
| `account` | Is the account allowed now (expired, locked, time/host restrictions, `nologin`)? |
| `session` | Setup/teardown around a session (limits, home directory creation, logging, systemd session registration, `pam_limits`) |
| `password` | Changing credentials (complexity, hash algorithm, history) |

The control flag decides what happens when a module succeeds or fails. That small decision is how the rules stack. When a `required` module fails, the stack keeps going, which the table describes as keeping timing from leaking, but the final result is still a failure. A `requisite` failure stops the stack at once.

| Flag | Success | Failure |
|---|---|---|
| `required` | Continue; overall result can still succeed | Continue (so timing does not leak), but final result is failure |
| `requisite` | Continue | **Stop immediately, fail** |
| `sufficient` | **Stop immediately, succeed** (if no earlier `required` failed) | Continue |
| `optional` | Result ignored unless it is the only module | Ignored |
| `include` / `substack` | Pull in another file's stack for that type | |
| `[value=action ...]` | Advanced syntax mapping specific return codes to actions (`success=2 default=ignore`, etc.) | |

A classic stack comes from the chsh example, and it is worth tracing line by line. The line `auth sufficient pam_rootok.so` lets root pass straight through. `auth requisite pam_shells.so` requires the shell to be listed in `/etc/shells`. `auth sufficient pam_unix.so` checks the password, and `auth required pam_deny.so` denies by default.

Follow the order. If root passes, the stack is done. If root does not pass and the shell check fails, the stack stops with failure. If the password is correct, the stack succeeds. Otherwise, the deny line gives failure.

Several modules do the everyday work, and the first group checks the password itself. `pam_unix` handles traditional passwords and `/etc/shadow`, and its `nullok` option allows empty passwords, which should never be set. `pam_sss` connects to SSSD, LDAP or Kerberos, and `pam_pwquality` checks password strength.

A second group controls access. `pam_faillock` and `pam_tally2` lock an account after repeated failures. `pam_limits` applies `/etc/security/limits.conf` and `limits.d`, and `pam_access` uses `/etc/security/access.conf` as a host and user allow list. `pam_time` and `pam_nologin` restrict when logins happen. `pam_nologin` reads `/etc/nologin` to block non-root logins during maintenance, and `pam_wheel` restricts `su` to a group.

Multi-factor modules include `pam_google_authenticator`, `pam_oath` and `pam_u2f`. `pam_systemd` registers the session with logind. On HPC nodes, `pam_slurm_adopt` lets only users with a running job on the node log in, and moves their SSH session into the job's cgroup. Others include `pam_namespace`, `pam_env` and `pam_exec`.

The commands below show where the stacks live and how to inspect them. Run them before you change anything.

```bash
ls /etc/pam.d ; cat /etc/pam.d/sshd ; cat /etc/pam.d/common-auth       # Debian/Ubuntu (generated by pam-auth-update)
cat /etc/pam.d/system-auth /etc/pam.d/password-auth                      # RHEL family (managed by authselect)
man -k pam_ ; man pam.conf ; man pam_faillock
grep password.*unix /etc/pam.d/*         # which hash algorithm is used when SETTING passwords (e.g. sha512 / yescrypt)
faillock --user alice ; faillock --user alice --reset
```

**A broken PAM stack can lock everyone out, including root.** Keep a root console session open while you edit, and keep BMC console access ready too. Test in a second session, and keep a copy of the original file. Where you can, prefer the distribution tools, `authselect` and `pam-auth-update`, over hand edits of generated files.

One small detail explains a common puzzle. Password checks use whatever hash the stored value indicates, because libcrypt detects it automatically. The algorithm used when setting a password, however, is configured on the `password` line. `/etc/login.defs` matters mostly for tools that bypass PAM.

#### sudo and su

`sudo` runs a command as another user, by default root. It follows the rules in `/etc/sudoers` and `/etc/sudoers.d/*`. Always edit those files with `visudo`, because it checks the syntax before saving. The file below gives one group a few GPU commands, and nothing more.

```sudoers
# /etc/sudoers.d/gpu-ops   (mode 0440)
Cmnd_Alias GPUOPS = /usr/bin/nvidia-smi, /usr/bin/systemctl restart nvidia-persistenced
%gpuops ALL=(root) GPUOPS               # a group may run only listed commands as root
Defaults:%gpuops log_output, !visiblepw, use_pty
Defaults timestamp_timeout=5, logfile="/var/log/sudo.log"
```

Grant specific commands rather than `ALL` wherever you can. Many programs, including editors, pagers, `find`, `awk`, `tar`, `less` and `vim`, provide shell escapes, so `sudo vim` gives full root. Use `sudoedit` or `NOEXEC` to close that route.

Decide who gets sudo through group membership. The group is `wheel` on RHEL and `sudo` on Debian. Log invocations through `sudo -l`, journald or I/O logging, and keep the `Defaults use_pty` and `requiretty` policies deliberate.

`su -` starts a login shell as root and needs root's password. Prefer `sudo -i` instead, because it keeps individual accountability. Disable direct root SSH login as well.

`NOPASSWD` is common for automation accounts, but it must be limited to specific commands and protected by good SSH key security. `Defaults stay_setuid` keeps the real UID as root for programs that dislike a non-root ruid. Understand the side effects before you use it.

### 4. Capabilities: splitting root into pieces

![Linux capabilities and seccomp](/img/linux-prelims/55a-capabilities-seccomp.jpg)

*Figure: Capabilities split root into pieces, and seccomp filters system calls.*

Suppose a server must bind a port below 1024, but it should never be able to load a kernel module. Traditional Unix offers only two kinds of process: root, which is all-powerful, and everyone else.

Linux breaks root's powers into about 40 **capabilities**. Each capability is a distinct privilege, one key rather than the whole ring, and each can be granted, dropped or inherited separately. A process with euid 0 *normally* holds all of them. A process with a few capabilities and a non-zero UID can still do just those operations.

Some capabilities matter most in infrastructure work. The table lists them.

| Capability | Allows |
|---|---|
| `CAP_NET_BIND_SERVICE` | Bind ports below 1024 |
| `CAP_NET_RAW` | Raw sockets (`ping`, packet crafting) |
| `CAP_NET_ADMIN` | Configure interfaces, routes, firewall, traffic control, many RDMA/network settings |
| `CAP_SYS_ADMIN` | A huge catch-all: mount, namespaces, many `ioctl`s, BPF (older), `swapon`, hostname…; "the new root" |
| `CAP_SYS_PTRACE` | Trace/inspect arbitrary processes, `process_vm_readv` |
| `CAP_SYS_MODULE` | Load/unload kernel modules |
| `CAP_SYS_RAWIO` | Raw I/O ports and `/dev/mem`-style access |
| `CAP_SYS_NICE` | Set real-time priorities, change nice of others, set CPU affinity of others |
| `CAP_SYS_RESOURCE` | Override resource limits, quotas, reserved space |
| `CAP_IPC_LOCK` | `mlock`, huge pages: needed by RDMA applications to pin memory beyond `ulimit -l` |
| `CAP_DAC_OVERRIDE`, `CAP_DAC_READ_SEARCH` | Bypass file permission checks |
| `CAP_CHOWN`, `CAP_FOWNER`, `CAP_SETUID`, `CAP_SETGID`, `CAP_SETFCAP` | Change ownership; act as owner; switch IDs; set file capabilities |
| `CAP_KILL`, `CAP_AUDIT_WRITE`, `CAP_MKNOD`, `CAP_PERFMON`, `CAP_BPF`, `CAP_CHECKPOINT_RESTORE` | Signals to any process; audit records; create device nodes; performance monitoring; BPF; checkpoint/restore |

Notice that `CAP_SYS_ADMIN` covers so much that the table calls it "the new root".

Each thread has five capability sets. They work together, and each one has its own role.

| Set | Meaning |
|---|---|
| **Permitted** | Upper bound of what the thread may hold in its effective set |
| **Effective** | Capabilities actually checked by the kernel right now |
| **Inheritable** | May be passed across `execve` (together with file inheritable sets) |
| **Bounding** | A limit on what can ever be gained through `execve`; dropping from it is irreversible for the process tree |
| **Ambient** | Capabilities kept across `execve` of non-privileged programs (lets unprivileged programs inherit selected capabilities safely) |

The effective set is what the kernel checks at any given moment. The bounding set caps what can ever be gained through `execve`. Once you drop a capability from that set, you cannot undo it for that process tree.

**File capabilities** can be attached to executables through the extended attribute `security.capability`, replacing setuid-root. Set one with `sudo setcap cap_net_bind_service=+ep /usr/local/bin/myserver`, and list them across the system with `getcap -r / 2>/dev/null`. They interact with `no_new_privs`. Filesystem mount options matter too, because `nosuid` makes the kernel ignore them.

The commands below read the sets of a running process, decode a mask, and drop capabilities from a shell. The systemd lines at the bottom are unit settings, not commands, and they lock a service down the same way.

```bash
grep Cap /proc/self/status                     # CapInh CapPrm CapEff CapBnd CapAmb as hex masks
capsh --decode=000001ffffffffff                # decode a mask (apt install libcap2-bin)
getpcaps $$ ; getpcaps 1
capsh --print
sudo setpriv --bounding-set=-sys_admin,-sys_module,-sys_rawio --no-new-privs -- bash    # drop and lock
systemd-analyze security sshd.service          # exposure score of a unit, incl. capabilities
# systemd unit hardening:
#   CapabilityBoundingSet=CAP_NET_BIND_SERVICE   AmbientCapabilities=CAP_NET_BIND_SERVICE
#   NoNewPrivileges=yes   ProtectSystem=strict   ProtectHome=yes   PrivateTmp=yes   PrivateDevices=yes
#   SystemCallFilter=@system-service   RestrictAddressFamilies=AF_INET AF_INET6   MemoryDenyWriteExecute=yes
```

Containers start with a reduced bounding set. Docker's default drops `SYS_ADMIN`, `NET_ADMIN`, `SYS_MODULE`, `SYS_PTRACE`, `SYS_TIME` and more. Kubernetes `securityContext.capabilities.drop: ["ALL"]` drops everything first, and then `add` grants only what is needed.

`--privileged` (Docker) or `privileged: true` (Kubernetes) is a different story. It gives all capabilities, all devices, and disables seccomp and LSM confinement. That makes the container effectively root on the host, so it must never be a casual fix.

GPU work needs less than you might think. Access needs device nodes and device-cgroup permission, **not** privilege. RDMA applications need `IPC_LOCK`, and possibly `SYS_RESOURCE`. Profilers need `SYS_ADMIN` or `PERFMON`. NVIDIA tools that change GPU clocks or persistence mode need the host. Note that `CAP_SYS_ADMIN` inside a user namespace is scoped to that namespace, unlike on the host (chapter 1.19).

Before you grant a capability, ask which single operation the process needs. Then grant that one, and drop everything else.

### 5. seccomp: filtering system calls

In a container-escape demo, the attacker's next move is a system call the service never needed, such as `mount` or `ptrace`. seccomp is the layer that refuses that call.

A program asks the kernel for something through a system call every time it does real work. seccomp lets you decide, call by call, which of those requests get through. **seccomp** stands for secure computing mode. A process installs a filter, and for each system call the filter decides what happens. The options are to allow the call, return an error, kill the process or thread, send a signal, log it, or notify a supervisor. **seccomp-bpf** writes the filter as a classic BPF program. The program inspects the system call number and its arguments, but not the contents of pointers.

Filters are inherited by children, and they cannot be removed. When several filters stack, the most restrictive result wins.

An unprivileged process must first set **`no_new_privs`** (`prctl(PR_SET_NO_NEW_PRIVS)`) before it can install a filter. That flag also makes `execve` ignore setuid bits and file capabilities. So a filtered process cannot regain privilege through a setuid binary.

Use these commands to check the mode of a process, and the default profile of a container.

```bash
grep -E 'Seccomp|NoNewPrivs' /proc/self/status        # Seccomp: 0 none, 1 strict, 2 filter
docker run --rm alpine grep Seccomp /proc/self/status # 2 = default profile active
docker run --rm --security-opt seccomp=unconfined alpine grep Seccomp /proc/self/status   # 0
```

The `Seccomp` field in the output tells you which mode is in force. Docker and containerd ship a **default profile**. It allows most system calls and blocks dangerous ones, such as `mount`, `kexec_load`, `init_module`, `reboot`, `ptrace` on older kernels, `bpf`, `perf_event_open` and `keyctl`.

Kubernetes accepts `securityContext.seccompProfile.type: RuntimeDefault`, which is recommended for all pods, or `Localhost`. Systemd uses `SystemCallFilter=`. Tools such as `strace -c`, `oci-seccomp-bpf-hook` or `inspektor-gadget` help you generate allow-lists.

Gregg's observability caveat applies here. Default profiles are why `perf`, `strace` and `bpftrace` fail inside containers. Writing tight custom profiles for AI workloads is often impractical, because frameworks and drivers use many calls. `RuntimeDefault` is the sensible baseline, and `unconfined` is reserved for trusted debug pods.

### 6. Mandatory access control: SELinux and AppArmor

Here is a question to keep in mind. A service runs as root and touches a file that its owner never meant it to see. What stops it? The answer depends on which access control layers are active.

**Discretionary access control (DAC)** is the owner, group and other permission model you already know. The owner decides who gets access, and root bypasses the check. **Mandatory access control (MAC)** adds a system-wide policy that the owner cannot override. MAC is implemented as a **Linux Security Module (LSM)**. Even root, or a compromised service running as root, can touch only what that policy allows.

A useful picture is a parcel with two labels. The owner writes one label and decides who may open it. The shipping company writes the other, and the owner cannot change that one.

DAC and MAC are *both* checked. MAC can only deny more. Run `cat /sys/kernel/security/lsm` to see which LSMs are active on your node.

#### SELinux (RHEL, Rocky, Fedora, Amazon Linux; also used by Android)

Suppose a service worked before a reboot and now cannot read its own data directory. SELinux is one of the first places to look.

SELinux labels every process and object with a **security context** in the form `user:role:type:level`. Think of the context as a sticker that the policy reads before it allows anything. In the standard targeted policy, the type matters most. A type-enforcement rule says, for example, that domain `httpd_t` may read files of type `httpd_sys_content_t`. Everything not explicitly allowed is denied, and each denial is logged as an AVC message.

These commands cover the daily SELinux work: checking the mode, reading denials, and fixing labels.

```bash
getenforce ; sestatus                      # Enforcing / Permissive / Disabled; policy name
sudo setenforce 0|1                        # runtime toggle (permissive/enforcing); not persistent. Persistent: /etc/selinux/config
ls -Z /var/www ; ps -eZ | head ; id -Z     # file, process and user contexts
sudo ausearch -m avc,user_avc -ts recent   # recent denials (auditd) ; also: journalctl -t setroubleshoot
sudo sealert -a /var/log/audit/audit.log   # setroubleshoot: human-readable explanations and suggested fixes
sudo audit2why < denials.txt ; sudo audit2allow -M mymod < denials.txt   # generate a local policy module (review carefully)
sudo semodule -i mymod.pp ; semodule -l
getsebool -a | grep container ; sudo setsebool -P container_use_devices on     # booleans: policy switches
sudo semanage fcontext -a -t container_file_t '/scratch/models(/.*)?' ; sudo restorecon -Rv /scratch/models
sudo semanage port -a -t ssh_port_t -p tcp 2222        # allow sshd on a nonstandard port
chcon -t ... file                          # temporary relabel; restorecon resets to policy
```

The three modes behave differently. Enforcing denies and logs. Permissive only logs, which is useful when you develop policy for one domain with `semanage permissive -a type_t`. Disabled removes the labels, and turning SELinux back on requires a full relabel at the next boot, triggered by `touch /.autorelabel`.

When something is denied, follow a fixed order. (1) Reproduce the problem. (2) Read the AVC with `ausearch` or `sealert`. (3) Check whether a boolean, a file label (`semanage fcontext` with `restorecon`), or a port label fixes it. (4) Only then consider a custom module with `audit2allow`, reviewed for over-breadth. Do not run `setenforce 0` or disable SELinux as the fix.

Typical causes are these. Files that are moved, rather than copied, keep their old label. Data in a non-standard directory needs a label. Containers need `container_file_t` on bind mounts, and the `:z` and `:Z` flags in Docker or Podman relabel them.

GPU and RDMA device nodes need a type that the container domain may access, through `container_use_devices`, `container-selinux` and NVIDIA Container Toolkit policies. The exact mechanism varies by distribution and toolkit version, so verify it against current documentation.

#### AppArmor (Ubuntu, Debian, SUSE)

AppArmor confines programs with path-based profiles instead of labels. Think of a profile as a list of what one program may touch, written in terms of paths. Each profile lists the files, capabilities, network and mount rules that a program may use.

Profiles are simpler to write and reason about than SELinux policy. They are less granular for complex systems, though. Use the commands below to see which profiles are loaded and to switch one between modes.

```bash
sudo aa-status                              # loaded profiles; enforce vs complain; confined processes
ls /etc/apparmor.d ; cat /etc/apparmor.d/usr.sbin.tcpdump
sudo aa-complain /usr/sbin/foo ; sudo aa-enforce /usr/sbin/foo      # per-profile modes (apparmor-utils)
sudo aa-genprof /usr/bin/myapp ; sudo aa-logprof                     # build/update a profile from logged accesses
sudo apparmor_parser -r /etc/apparmor.d/profile ; journalctl -k | grep -i 'apparmor="DENIED"'
```

Docker applies `docker-default` to containers. Kubernetes can set a profile per container, through annotations on older versions or `securityContext.appArmorProfile` on newer ones. Verify the version you run. `--security-opt apparmor=unconfined` turns the profile off. Recent Ubuntu releases also use AppArmor to restrict unprivileged user namespaces (chapter 1.19).

Use whatever your distribution ships and supports. That means SELinux on the RHEL family, and AppArmor on Ubuntu, Debian or SUSE. Running both is not the norm.

In an AI cluster, keep MAC **on**. Handle GPU, InfiniBand, NFS, Lustre and scratch paths with labels or profiles. Fleets that disable MAC "for performance" are usually disabling it for convenience, since the overhead is small. Keep MAC on, and fix the labels or profiles instead.

### 7. SSH hardening

![SSH hardening and security failure modes](/img/linux-prelims/55c-ssh-hardening-failures.jpg)

*Figure: SSH hardening settings and how security failures show up.*

SSH is the front door to every node, and it is also the path an attacker uses to move sideways once inside. Harden it with care.

Use **public-key** or certificate authentication, and disable passwords. Forbid root login, or restrict it to `prohibit-password` for break-glass access. Use modern algorithms such as Ed25519. Protect private keys with passphrases and an agent such as `ssh-agent`, or use hardware keys such as FIDO2 `ed25519-sk`.

**SSH certificates** scale far better than copying `authorized_keys` to thousands of nodes. A certificate authority (CA) signs user and host keys, with principals and an expiry. Set `TrustedUserCAKeys` and `AuthorizedPrincipalsFile`, and keep validity short, measured in hours. Use HostCertificate to remove trust-on-first-use prompts. Tools include `ssh-keygen -s`, HashiCorp Vault SSH CA, step-ca and Teleport.

Put cluster nodes behind a bastion or jump host, reached with `ProxyJump`. Restrict inbound SSH with a network ACL or firewall, and log everything.

The drop-in file below sets the hardening options. Validate it with `sudo sshd -t`, reload the service, and keep an existing session open while you test.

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

The `AllowAgentForwarding` line deserves attention. Agent forwarding exposes your agent to the remote root, so prefer `ProxyJump`. The `Match Group hpc-users` block turns on TCP forwarding for that group alone.

The next block covers key creation, copying keys, jump hosts, and checks.

```bash
ssh-keygen -t ed25519 -a 100 -C "alice@lab" -f ~/.ssh/id_ed25519
ssh-copy-id -i ~/.ssh/id_ed25519.pub alice@node01     # install the public key (permissions: ~/.ssh 700, authorized_keys 600)
ssh -J bastion node01 ; ssh -o ProxyJump=bastion node01
sudo sshd -T | sort | less                            # the effective configuration
ssh -vvv node01                                       # client-side debugging
ssh-audit node01                                      # third-party audit of algorithms
journalctl -u ssh -u sshd -f ; sudo grep 'Failed password' /var/log/auth.log
fail2ban-client status sshd                           # ban repeated failures (or pam_faillock)
```

Use `sudo sshd -T` to see the effective configuration. Cluster work adds its own requirements. MPI launchers, such as `mpirun` with the rsh or ssh launcher, `pdsh`, and Horovod or `torchrun` multi-node helpers, often need non-interactive node-to-node SSH. Slurm's `srun` does not, because it uses `slurmd` and MUNGE instead.

Restrict node-to-node SSH to the private management network. Use per-user keys or host-based certificates limited to compute nodes. Add `pam_slurm_adopt`, so that only users with a running job can log in. Consider disabling SSH to compute nodes for users entirely, and offer `srun --pty` instead. Keep SSH host keys unique per node, because golden images must regenerate them (chapter 1.28).

### 11. Unix permissions you must not forget

Permissions break quietly, and that is what makes them dangerous. With `StrictModes yes`, SSH silently ignores keys whose permissions are wrong. Check the ownership and mode of `/etc/ssh`. Keep `~/.ssh` at 700, and keep `authorized_keys` and private keys at 600. Set `/etc/shadow` to 000 or 640 with `root:shadow`, and set `/etc/sudoers.d` to 440.

Next, look for files anyone can change. Find world-writable files with `find / -xdev -type f -perm -0002`, and world-writable directories without a sticky bit with `find / -xdev -type d -perm -0002 -not -perm -1000`. Files with no matching owner are another hazard. After migrations, a file's UID may no longer exist in the password database. Find these with `find / -xdev -nouser -o -nogroup`.

For day-to-day sharing, set `umask` to 027 or 077 for service accounts. ACLs (`getfacl`, `setfacl`) give you finer sharing than group bits. Shared project directories use the setgid bit, set with `chmod 2770`.

Finally, list every listening service with `lsof` or `ss -tlnp`. Each open port needs a reason.

### 13. Failure modes and troubleshooting

Most security failures show up as a vague symptom, such as a denied file or a job that will not start. The table pairs each symptom with its likely cause and the check that confirms it. Use it as a first pass before you start changing configuration.

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Locked out after PAM edit | Broken stack ordering / missing module | Use console/rescue; restore backup; test with a second session in future |
| SSH key rejected | Permissions of `~/.ssh` or home, wrong user, `AllowGroups`, SELinux context of `.ssh`, key type disabled | `journalctl -u sshd`, `sshd -T`, `ssh -vvv`, `restorecon -R ~/.ssh` |
| `Permission denied` for root on a file | SELinux/AppArmor, immutable attribute (`lsattr`), read-only mount, capabilities dropped | `ausearch -m avc`, `aa-status`, `lsattr`, `mount` |
| Service works with `setenforce 0` only | Missing label/boolean/policy | Do not leave permissive; find denial and fix label or boolean |
| Container cannot open `/dev/nvidia*` | Device cgroup, SELinux type, missing toolkit/CDI | `ls -lZ /dev/nvidia*`, `getsebool container_use_devices`, runtime config |
| MPI "Operation not permitted" on shared memory | `ptrace_scope` or missing `SYS_PTRACE` in container | Check Yama setting, transport options |
| `nvidia` module fails to load, Lockdown message | Secure Boot with unsigned module | Sign module / enroll MOK |
| `sudo: effective uid is not 0` | `sudo` binary lost setuid bit or filesystem mounted `nosuid` | `ls -l $(which sudo)`, mount options |
| Users cannot log in after identity change | SSSD/LDAP outage, NSS cache, PAM `account` failure | `getent passwd user`, `sssctl`, `systemctl status sssd` |
| Everything slow at login | DNS reverse lookups (`UseDNS`), LDAP timeouts, PAM modules | `sshd` debug logs, SSSD logs |
| Audit log fills disk | Over-broad rules (execve on a busy node) | Tune rules; `max_log_file_action`; central shipping |
| Cluster-wide API errors after enabling a webhook | Webhook down with `failurePolicy: Fail`, matched itself | Exclude system namespaces; HA webhook; emergency delete configuration |

Notice how often the cause is a layer you have already read about, such as PAM, SELinux or Secure Boot. Run the check in the right-hand column first. Its output usually tells you which section to reread.

### 15. Common mistakes

Each of these looks like a quick fix at the time it is made.

- Disabling SELinux or AppArmor, or using `--privileged`, as a fix.
- Editing PAM or SSH configuration without a second session open.
- Treating `docker` group membership as harmless.
- Granting `sudo ALL` or `NOPASSWD: ALL` broadly, or allowing editors through sudo.
- Keeping long-lived, unprotected SSH private keys, or forwarding your agent to untrusted hosts.
- Leaving identical SSH host keys on cloned nodes.
- Applying a CIS profile wholesale to GPU nodes without testing the GPU, RDMA, MPI and container paths.
- Leaving world-writable shared directories and no `nosuid`.
- Not shipping logs off the node.
- Forgetting that a firewall does not filter native InfiniBand, and that SR-IOV and RDMA devices bypass many network controls.

Before you change a security setting to make something work, check whether you are about to repeat an item on this list.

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

The kernel only knows numeric UIDs and GIDs. In its view, `UID 0` is root, and that power has been split into capabilities. User and group names live in user space, in `/etc/passwd`, `/etc/group`, and NSS, SSSD or LDAP. In `/etc/passwd`, an `x` means the password hash is stored in `/etc/shadow`. In `/etc/shadow`, a `*` or `!` disables password login, while SSH keys and sudo still work. An empty field means no password is required, which is a critical vulnerability.
</details>

<details>
<summary>2. Distinguish a process's real UID (`ruid`), effective UID (`euid`), saved set-user-ID (`suid`), and filesystem UID (`fsuid`).</summary>

The kernel checks `euid`, and `fsuid` too, for file access and privileged operations. The `ruid` records the user who launched the process, and it decides who can send signals to it. The `suid` records the initial `euid` from a setuid exec. That lets the process drop privilege to `ruid` for a while, and switch back later.
</details>

<details>
<summary>3. Why are setuid-root binaries a major attack surface, how do you audit them across a node, and how do mount options and file capabilities reduce that risk?</summary>

A setuid-root binary, marked `-perm -4000`, runs with `euid = 0` no matter who launches it. So any vulnerability or shell escape inside it gives full root compromise. Audit them with `sudo find / -xdev -perm -4000 -type f -ls`. Mount user-writable filesystems, such as `/tmp`, `/home` and `/scratch`, with `nosuid,nodev`. Replace setuid-root bits with narrow file capabilities, such as `setcap cap_net_raw+ep /bin/ping`.
</details>

<details>
<summary>4. Name the four PAM function types and explain the four primary control flags (`required`, `requisite`, `sufficient`, `optional`).</summary>

The four types are `auth` (verify identity), `account` (check account validity and access restrictions), `session` (set up and tear down, using modules such as `pam_limits`, `pam_systemd` and `pam_slurm_adopt`), and `password` (update passwords). For control flags, `required` records a failure but keeps running the rest of the stack. `requisite` aborts the stack at once on failure. `sufficient` returns success immediately, as long as no earlier `required` module failed. `optional` is ignored unless no other module returned a verdict.
</details>

<details>
<summary>5. What does `pam_slurm_adopt` do on an HPC/AI compute node, and why must you always keep an open root console session when editing `/etc/pam.d/*` or `/etc/ssh/sshd_config`?</summary>

`pam_slurm_adopt` denies SSH login to a compute node unless the user has an active Slurm job running there. It also places the user's SSH session into the running job's `cgroup`. The job's CPU, memory and GPU limits then apply to that session, and the session is cleaned up when the job ends. Keep an open root session whenever you edit those files. A syntax error in PAM or `sshd_config` could otherwise lock you out of the server.
</details>

<details>
<summary>6. Why is granting `sudo vim` or `sudo less` equivalent to granting `sudo ALL`, and what is the safe alternative?</summary>

Interactive editors and pagers, such as `vim`, `less`, `more` and `view`, have built-in shell escapes like `:!bash`. Those let the user start an unrestricted root shell. Use `sudoedit` (`sudo -e`) instead. It runs the editor as the unprivileged user, on a temporary copy. Alternatively, enforce `NOEXEC` in `/etc/sudoers`.
</details>

<details>
<summary>7. What are the five per-thread Linux capability sets, and how do you inspect a running process's capabilities?</summary>

The five sets are **Permitted**, the ceiling of capabilities the thread can activate. **Effective** holds the capabilities currently active and checked by the kernel. **Inheritable** is passed across `execve` when the file's inheritable bits match. **Bounding** is an irreversible upper bound on what can ever be acquired across `execve`. **Ambient** is inherited across `execve` calls for programs that are neither setuid nor carry file capabilities. To inspect a process, read `/proc/PID/status` (`CapInh`, `CapPrm`, `CapEff`, `CapBnd`, `CapAmb`), decode a value with `capsh --decode=HEX`, or run `getpcaps PID`.
</details>

<details>
<summary>8. Why is `CAP_SYS_ADMIN` called \"the new root\", and which capabilities do GPU and RDMA containers actually need?</summary>

`CAP_SYS_ADMIN` authorizes hundreds of sensitive kernel operations, such as `mount`, `pivot_root`, `swapon`, namespace creation and many driver `ioctl`s. That makes it nearly equivalent to full root. Standard GPU containers need **no extra capabilities**. They only need the `/dev/nvidia*` character nodes and device-cgroup access. Containers that use InfiniBand or RoCE RDMA (`ibv_reg_mr`) or large pinned memory need `CAP_IPC_LOCK`, along with `ulimit -l unlimited`.
</details>

<details>
<summary>9. How does `seccomp-bpf` work, why does it require `no_new_privs`, and why do `perf` and `strace` fail inside default containers?</summary>

`seccomp-bpf` attaches a BPF filter to a process. The filter inspects every system call number and its register arguments. It can return allow, `EPERM` or `ENOSYS`, send `SIGSYS`, or kill the task. A filtered task shows `Seccomp: 2` in `/proc/PID/status`. Unprivileged processes must set `no_new_privs` first, so a filtered process cannot `execve()` a setuid binary and trick it into failing a privileged syscall. Default Docker and containerd seccomp profiles block `perf_event_open`, `bpf`, `ptrace`, `mount` and `kexec_load`.
</details>

<details>
<summary>10. What is the difference between Discretionary Access Control (`DAC`) and Mandatory Access Control (`MAC`)?</summary>

Under **DAC**, the standard Unix owner, group and other permissions, plus POSIX ACLs, decide access. The file's owner decides who may access it, and `root` (`CAP_DAC_OVERRIDE`) bypasses the permissions. Under **MAC**, implemented through Linux Security Modules, **SELinux** or **AppArmor** enforce a system-wide policy after the DAC checks pass. Even a compromised `root` process stays confined to the actions allowed for its security domain or profile.
</details>

<details>
<summary>11. What are the four fields of an SELinux security context (`user:role:type:level`), and what are the three SELinux modes?</summary>

In `system_u:object_r:container_file_t:s0:c1,c2`, the four fields are the SELinux **user** (`system_u`), the **role** (`object_r`), the **type** or domain (`container_file_t`), which drives Type Enforcement rules, and the **MLS/MCS** sensitivity level (`s0:c1,c2`), which isolates containers from each other. The three modes are **Enforcing**, which blocks and logs denials. **Permissive** logs AVC denials without blocking them. **Disabled** turns SELinux off.
</details>

<details>
<summary>12. State the proper 4-step workflow for resolving an SELinux denial without leaving `setenforce 0` enabled.</summary>

(1) Reproduce the failure, then read the AVC denial with `sudo ausearch -m avc,user_avc -ts recent` or `sudo sealert -a /var/log/audit/audit.log`. (2) Check whether an existing SELinux **boolean** already enables the feature, using `getsebool -a | grep container` and `sudo setsebool -P container_use_devices on`. (3) Check whether a file path or port has the wrong **label**. Inspect labels with `ls -Z`. Fix a file label persistently with `sudo semanage fcontext -a -t container_file_t '/scratch/models(/.*)?' && sudo restorecon -Rv /scratch/models`, or fix a port label with `semanage port`. (4) Only if needed, generate and audit a minimal policy module with `audit2allow -M`.
</details>

<details>
<summary>13. How does AppArmor differ from SELinux, and which commands inspect and switch AppArmor profile modes?</summary>

AppArmor confines binaries with **file-path profiles** in `/etc/apparmor.d/`. It does not use labels stored in inode extended attributes (`xattr`), as SELinux does. To inspect loaded profiles, run `sudo aa-status`. To switch a profile into learning or logging mode, run `sudo aa-complain /path/to/bin`. To update rules from logs, run `sudo aa-logprof`. To enforce a profile, run `sudo aa-enforce /path/to/bin`.
</details>

<details>
<summary>14. List six essential `/etc/ssh/sshd_config` hardening settings and explain why `ProxyJump` is safer than `AllowAgentForwarding yes`.</summary>

The six settings are: (1) `PermitRootLogin no`. (2) `PasswordAuthentication no` and `KbdInteractiveAuthentication no`. (3) `PubkeyAuthentication yes` and `AuthenticationMethods publickey`. (4) `AllowGroups ssh-users hpc-users`. (5) `MaxAuthTries 3` and `LoginGraceTime 30`. (6) `AllowAgentForwarding no` and `X11Forwarding no`. Agent forwarding (`ssh -A`) exposes a Unix socket on the remote host. Any root user on that host can use it to sign challenges with your laptop's keys. `ProxyJump` (`ssh -J bastion node01`) tunnels the encrypted session through the bastion, without exposing your agent socket there.
</details>

<details>
<summary>15. How do SSH certificates (`TrustedUserCAKeys` and `HostCertificate`) solve the scale problems of `~/.ssh/authorized_keys` and `known_hosts`?</summary>

Instead of distributing and revoking static public keys across thousands of nodes, you use an SSH Certificate Authority. It signs short-lived user certificates, for example valid for 8–12 hours, with embedded principals and source-IP constraints. It also signs host certificates. Nodes trust the CA public key through `TrustedUserCAKeys`, and clients trust the host CA through `@cert-authority`. That removes both `authorized_keys` drift and the TOFU (`trust on first use`) prompts.
</details>

<details>
<summary>16. How do you watch sensitive files and kernel module loads with `auditd`, and why must `execve` audit rules be scoped carefully on GPU nodes?</summary>

Add watch rules in `/etc/audit/rules.d/*.rules`, such as `-w /etc/passwd -p wa -k identity`, `-w /etc/sudoers -p wa -k scope`, and `-a always,exit -F arch=b64 -S init_module,finit_module,delete_module -k modules`. Then query with `ausearch -k identity` or `aureport`. Unfiltered `-S execve` rules on a busy compilation or training node generate massive log volume. That volume can saturate disk I/O and fill `/var/log/audit`.
</details>

<details>
<summary>17. Explain the four values of `kernel.yama.ptrace_scope` (`0`, `1`, `2`, `3`) and why setting `ptrace_scope >= 2` breaks MPI and debugging on HPC/AI nodes.</summary>

`0` allows any process to `ptrace` any other process running under the same UID. `1`, the default, restricts unprivileged `ptrace` to direct descendants, meaning a parent tracing its own child. `2` restricts `ptrace` to processes with `CAP_SYS_PTRACE`. `3` disables `ptrace` system-wide, even for root. Setting `ptrace_scope` to 2 or higher breaks `gdb -p PID`, `py-spy`, and OpenMPI or UCX Cross-Memory Attach (`process_vm_readv` and `process_vm_writev`) between sibling MPI ranks on the same node.
</details>

<details>
<summary>18. Why must enterprise CIS rules on core dumps, host firewalls, `rp_filter`, and `/tmp` `noexec` be tailored on GPU clusters?</summary>

Debugging NCCL and CUDA segfaults needs core dumps. Enable them to a root-only, quota-capped `/var/crash` location, or use `systemd-coredump`. Host IP firewalls add CPU overhead. They can drop RoCEv2 (`UDP 4791`). They also do not filter native InfiniBand RDMA, which bypasses the kernel network stack and must be isolated with IB `PKeys`. Strict `rp_filter=1` drops asymmetric traffic on multi-NIC GPU fabrics, so use loose mode, `rp_filter=2`. Finally, `noexec` on `/tmp` or `/dev/shm` breaks Triton, CUDA and PyTorch JIT kernel compilation, unless you redirect `TMPDIR`.
</details>

<details>
<summary>19. Why does `nvidia.ko` fail to load with `Lockdown: unsigned module loading is restricted` when UEFI Secure Boot is enabled, and how is it fixed at fleet scale?</summary>

Under UEFI Secure Boot, the kernel runs in integrity lockdown mode. It rejects any kernel module not signed by a key in the system's trusted keyrings, such as `db` or the Machine Owner Key `MOK`. At fleet scale, the image build or DKMS pipeline signs `nvidia*.ko` with `sign-file sha256 priv.key pub.der nvidia.ko`. It uses an organization key enrolled in each node's UEFI `db` or `MOK`, through `mokutil --import`.
</details>

<details>
<summary>20. Trace the Kubernetes API admission control chain and contrast Pod Security Admission (`privileged`, `baseline`, `restricted`) with OPA Gatekeeper / Kyverno.</summary>

After authentication and RBAC authorization, every API request passes through **Mutating Admission**, which can modify the object with a JSONPatch. Then comes **Schema Validation**, followed by **Validating Admission**. A single rejection there denies the request before it reaches `etcd`. **Pod Security Admission (PSA)** is the built-in controller. It enforces the `privileged`, `baseline` and `restricted` standards through namespace labels, in `enforce`, `audit` or `warn` mode. **OPA Gatekeeper**, with `ConstraintTemplate` written in Rego, and **Kyverno** enforce custom organization policies, as does CEL `ValidatingAdmissionPolicy`.
</details>
