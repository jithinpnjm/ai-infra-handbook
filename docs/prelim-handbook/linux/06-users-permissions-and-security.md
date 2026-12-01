---
id: "ph-linux-06"
title: "Users, permissions and Linux security"
sidebar_label: "6. Users and security"
sidebar_position: 6
description: "Users, groups, permissions, ACLs, sudo, PAM, capabilities, seccomp, SELinux and AppArmor, SSH hardening."
---
# Users, permissions and Linux security

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Identity and access (30–45 sec).** Linux permission checks use numeric UID/GID credentials, mode bits and ACLs; root is powerful but capabilities split many privileged operations into narrower rights. A process may have real, effective and supplementary identities that differ from the login user. Diagnose the actual process credentials and every directory component in a path before changing permissions.

**Security layers:** authentication (PAM/SSH), discretionary access control (owner/group/mode/ACL), privilege delegation (`sudo`), mandatory access control (SELinux/AppArmor), capability bounding and syscall filtering (seccomp). These layers complement rather than replace one another.

**Useful checks:** `id`, `namei -l /path`, `getfacl /path`, `ps -o user,uid,gid,cmd -p PID`, `sudo -l`, `getcap -r /path`, `getenforce`, `ausearch -m AVC -ts recent`, `aa-status`.

## 1.6 Users, groups, permissions, ACLs, sudo and user environments

### 1. Users and groups: names for numbers

![Users, groups and managing accounts](/img/linux-prelims/53a-users-groups.jpg)
*Figure: UID/GID, passwd/shadow/group files, useradd/usermod and sudoers.*
Picture two cluster nodes that disagree about who alice is. On the login node, her files show the owner alice. On the second node, the same files seem to belong to somebody else. The puzzle is not a bug in either machine. It is the first idea of this chapter showing through. To the **kernel**, a user is a number: the **user ID (UID)**. Files record the UID of their owner, and a process carries the UID of the user it runs for. The name alice does not exist in the kernel at all. It is a convenience in user space. A **group** works the same way. It is a number, the **group ID (GID)**, and groups exist mainly to share file access among several users. The only UID with a special meaning to the kernel is 0, the superuser, conventionally called root. Everything else, including the pseudo-users described below, is policy in user space.
```
alice:x:1042:1042:Alice Example,Room 12:/home/alice:/bin/bash
```

### 2. Managing users and groups

A new teammate starts on Monday and needs an account before lunch. You could open `/etc/passwd` and type a line by hand, but resist that urge. Use the tools, not hand edits. They update several files together, create the home directory from a template, and handle locking for you. Here is the set of commands that covers most daily work.
On Debian and Ubuntu, `adduser` and `addgroup` are friendlier front ends. `useradd` is the portable low-level tool, and it works the same way on most systems.

### 3. File permissions: read, write, execute

![Users, groups and file permissions: rwx, octal, umask, setuid, ACLs and sudo](/img/linux-prelims/29-users-permissions.jpg)
*Figure: users and groups, rwx and octal permissions, umask, special bits, ACLs and sudo with troubleshooting.*
A teammate messages you in the afternoon: she cannot open a file the whole group needs to edit. You run `ls -l` and see a string of letters and dashes. `ls -l` shows the mode as ten characters. Every file and directory has an owner, which is a UID, a group, which is a GID, and a **mode**, which is a set of permission bits. The diagram below labels each part.

### 5. Process identity, setuid and `sudo`

How does a machine learn who you are? The answer starts the moment you sit down at a terminal, so this section follows one login from the first prompt to the shell. Then it looks at what a running process carries with it, and at the two mechanisms, setuid and `sudo`, that let a process change its identity on purpose.
#### How a process gets its identity, and how it changes

### How it fails

Identity failures usually show up as "permission denied" or as a job that cannot find a user. Each entry below gives the symptom you see first, the usual causes in the order to check them, and the fix. Fix the real cause, not the mode.
#### 1. "Permission denied" although the file looks readable
**Symptom:** the file mode seems to allow access. **Causes (check in order):** a parent directory lacks `x` for you (check the whole path with `namei -l /path/to/file`); you are matched earlier by an owner or group triple that denies access; the effective ACL mask is more restrictive than the visible bits (`getfacl`); the filesystem is mounted read-only or `noexec`; the immutable attribute is set (`lsattr`); an SELinux or AppArmor policy is blocking it (chapter 1.21; check with `ausearch -m avc` and `dmesg`); or the group membership you just added is not in your running session, so you need to log in again. **Fix:** correct the actual cause, not the mode.

**Common failure patterns**

## 1.21 Linux security: capabilities, SELinux, AppArmor, seccomp, PAM, SSH hardening

### 1. The security model in one picture

Suppose an engineer logs in and starts a training job. Before a single byte of model data is read, the kernel has already asked several questions about that request. Who is asking? What may this process do? Which files may it touch, and which system calls may it make?
Security on Linux is layered, and each layer answers one of those questions. A request from a user or a service passes through them in order. Read the diagram from top to bottom, starting with who is asking and ending with what happened. The third layer is where two access-control models meet: DAC, the permissions an owner sets, and MAC, a policy the owner cannot override. Section 6 takes them apart.

### 2. Users, groups and the superuser

At the kernel level, identity is numeric: processes carry UIDs and GIDs, while names are resolved in user space through NSS (`/etc/nsswitch.conf`, local files, SSSD/LDAP, and other providers). UID 0 has special privilege, now constrained by Linux capabilities (section 4). For account-file formats, `getent`, stable cluster UIDs, service accounts and safe account management, see section 1.6 above.
For security triage, check the resolved identity and group membership rather than relying on a local-file lookup:
```bash
id USER
getent passwd USER
groups USER
getent group GROUP
awk -F: '$3 == 0 {print}' /etc/passwd   # unexpected UID-0 accounts
```

### 5. seccomp: filtering system calls

In a container-escape demo, the attacker's next move is a system call the service never needed, such as `mount` or `ptrace`. seccomp is the layer that refuses that call.
A program asks the kernel for something through a system call every time it does real work. seccomp lets you decide, call by call, which of those requests get through. **seccomp** stands for secure computing mode. A process installs a filter, and for each system call the filter decides what happens. The options are to allow the call, return an error, kill the process or thread, send a signal, log it, or notify a supervisor. **seccomp-bpf** writes the filter as a classic BPF program. The program inspects the system call number and its arguments, but not the contents of pointers.

### 11. Unix permissions you must not forget

Permissions break quietly, and that is what makes them dangerous. With `StrictModes yes`, SSH silently ignores keys whose permissions are wrong. Check the ownership and mode of `/etc/ssh`. Keep `~/.ssh` at 700, and keep `authorized_keys` and private keys at 600. Set `/etc/shadow` to 000 or 640 with `root:shadow`, and set `/etc/sudoers.d` to 440.
Next, look for files anyone can change. Find world-writable files with `find / -xdev -type f -perm -0002`, and world-writable directories without a sticky bit with `find / -xdev -type d -perm -0002 -not -perm -1000`. Files with no matching owner are another hazard. After migrations, a file's UID may no longer exist in the password database. Find these with `find / -xdev -nouser -o -nogroup`.

### 13. Failure modes and troubleshooting

Most security failures show up as a vague symptom, such as a denied file or a job that will not start. The table pairs each symptom with its likely cause and the check that confirms it. Use it as a first pass before you start changing configuration.
Notice how often the cause is a layer you have already read about, such as PAM, SELinux or Secure Boot. Run the check in the right-hand column first. Its output usually tells you which section to reread.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
