---
id: "tr-linux-11"
title: "Packages and repositories"
sidebar_label: "11. Packages and repositories"
sidebar_position: 11
description: "How deb and rpm packages work, how repositories and signatures protect you, how to hold and pin versions on GPU nodes, building from source, shared libraries at run time, and the first checks for a broken package."
---

# Packages and repositories

On Friday the GPU node worked, and the training job finished. Over the weekend an automatic upgrade ran. On Monday the node rebooted, and `nvidia-smi` cannot find a driver. Nobody logged in and typed a command, yet the node changed. The cause sits in the package layer, which is the part of Linux that installs, upgrades and removes software. This chapter explains how that layer works, where its software comes from, how to check it, and how to keep a GPU node steady. It ends with the first checks to run when a package problem breaks a node.

## 1.7 Packages, repositories and software installation

### Basics before you start

In simple words, a package is a bundle of software that a package manager can install, upgrade and remove for you.

Six words come up again and again in this chapter. Each one is defined here the first time it matters.

- **Package.** A package is one file that holds a set of software files, plus a list of facts about them. Think of a moving box with the contents and a label that names what is inside and what else the box needs.
- **Package manager.** The tool that installs, upgrades and removes packages. On Ubuntu the everyday tool is `apt`. On Rocky Linux it is `dnf`.
- **Repository.** A repository is a server or a folder that stores packages, plus an index that lists them. It is the shop that your package manager buys from.
- **Dependency.** A dependency is another package that a package needs in order to work. A driver may need a library, and that library may need something else.
- **Signature.** A signature is a mark that proves a package came from the real owner and was not changed on the way. GPG is the tool that makes and checks these marks. The key you trust is the public half of a GPG key pair.
- **Version.** Every package has a version number. A newer version is not always a safer one, and on a GPU node the exact version often matters.

Here is one tiny example. It asks apt which version is installed, which version is on offer, and which repository offers it.

```bash
apt policy tree     # installed version, candidate version, and the repository behind it
```

Ubuntu and Debian use the `.deb` package format. Rocky, Alma, RHEL and Fedora use the `.rpm` format. The two formats do the same job, and the commands look a little different. Most of this chapter shows both.

### 1. What a package is

Picture a node that needs a new encryption module the day before a demo. You could copy the files over by hand. But then nobody would know what they are, what they depend on, or how to remove them safely. A **package** solves that problem.

A package is one file, usually a compressed archive, that holds a tree of files belonging to one piece of software. It also carries **metadata**, which is data about the software. A web server, a single encryption module and a documentation set are each a package. The files are what gets copied to disk. The metadata is what lets a tool reason about them.

The most useful metadata fields are listed in the table below. Each one exists to answer a question you will ask later.

| Metadata | What it enables |
|---|---|
| Name, version, architecture, description | Searching, comparing versions, refusing to install an x86-64 package on arm64 |
| **Dependencies** | The tool can compute and install everything else that is needed |
| **File checksums** | Later verification that nothing has been altered |
| **Marked configuration files** | Upgrades do not overwrite your edits |
| Maintainer scripts (pre/post install and remove) | Creating a system user, enabling a service, rebuilding a cache |
| Signature | Proof that the package came from the repository owner |

Package systems differ in their fields and in what they can do. The next table lists the common families. Find the one your nodes use before you read anything else.

| Family | Package file | Used by | Low-level tool | High-level manager |
|---|---|---|---|---|
| **deb** | `.deb` | Debian, Ubuntu, Mint | `dpkg` | `apt`, `apt-get`, `aptitude` |
| **rpm** | `.rpm` | Red Hat Enterprise Linux and clones (Rocky, Alma, CentOS Stream), Fedora, SUSE | `rpm` | `dnf` (older: `yum`), `zypper` on SUSE |
| Source-oriented ports | build recipes | Arch (pacman, with a ports-like build system), Gentoo (ebuild), Slackware | | |

For AI infrastructure, you will meet deb on Ubuntu, which is the default for most GPU cloud images and for NVIDIA's DGX OS. You will meet rpm on RHEL-family systems, which are common in HPC and enterprise environments. Know both.

#### Two layers, and why they exist

Every package system splits into two layers, and keeping them apart in your head clears up most of the confusion. The split has a simple shape: one tool decides what to fetch, and another puts files on disk. Once you can name the two jobs, most package-manager error messages stop looking mysterious.

The **low-level tool**, `dpkg` or `rpm`, works on one package file. It unpacks files, runs maintainer scripts and records the result in a local database. It does not fetch anything. With a few exceptions, it does not solve dependencies either, so if a dependency is missing, it complains.

The **high-level manager**, `apt` or `dnf`, talks to repositories. It works out the full set of packages that must be installed, removed or upgraded. Then it downloads them and calls the low-level tool to do the unpacking.

Think of the pair as a shop and its storeroom. The manager is the shopper who works out the list and brings the goods. The tool is the unpacker who puts them on the shelf and updates the inventory.

#### Configuration files and upgrades

Packages mark certain files as **configuration**. When you upgrade, the manager must neither discard your edits nor ignore the packager's improvements. The two families handle this differently.

On **rpm**, suppose you changed a config file and the new package also changed it. Your file is kept, and the new default is written next to it with the suffix `.rpmnew`. If the packager decided the old file must be replaced, your version is saved as `.rpmsave` instead.

On **deb**, `dpkg` asks you interactively whether to keep your version or take the package's, and it can show you the difference. In scripts and automation, you set an option so the choice is made without a prompt. For example, `-o Dpkg::Options::="--force-confold"` keeps your files.

When you **remove** a package, its configuration files normally stay behind, so a later reinstall finds your settings. To remove them as well, use `apt purge` on deb. On rpm, the files are usually already gone, but `.rpmsave` files may linger.

After any large upgrade, search for these leftovers and compare them with the new defaults:

```bash
sudo find /etc -name '*.rpmnew' -o -name '*.rpmsave' -o -name '*.dpkg-dist' -o -name '*.dpkg-old'
```

#### Dependencies, and how the two families express them

A dependency is one package declaring that it needs another, possibly at a given version, to work. One package needs another, that package needs more, and the chain runs downward. The managers read these statements and compute the full closure. The closure is the complete set of packages that the install needs. That closure is what turns "install this driver" into a list of forty packages.

The deb format has a richer vocabulary than rpm, and the words matter in practice. A deb package can mark a dependency as **required** (`Depends`), **strongly recommended** (`Recommends`, which `apt` installs by default), **merely suggested** (`Suggests`, typically documentation or examples), or **in conflict** (`Conflicts`, `Breaks`). A smart interactive manager can choose the optional packages that fit what you want. On the rpm side, installing one package has sometimes pulled in a dozen more that are not strictly needed, because rpm has fewer gradations. Modern `dnf` offers `--setopt=install_weak_deps=False` to skip weak dependencies. That is useful for small compute node images.

A dependency can also name a **capability** instead of a package. For example, it can ask for any package that provides an `smtp-server`, or a library providing `libcuda.so.1`. This is why you can ask the manager which package provides a file you are missing. Section 5 covers that.

### 2. Repositories: where packages come from

![Package flow](/img/tr/linux-11/01-package-flow.jpg)

*Figure 1.7.1. The two tool layers and the seven steps from repository to installed package.*

Repositories are the other half of the story, and they are where mixed clusters go wrong. Picture an Ubuntu login node and a set of Rocky compute nodes, each pulling packages from a different place. Before long the same library exists in two incompatible versions on the same network. To understand that day, start with where packages actually come from.

Every package on your node came from somewhere. A **repository** is an indexed directory of packages. You can reach it over HTTP(S), read it from local disk, or read it from an optical medium. The index lets the manager find a package and its dependencies without downloading anything first. When you install an operating system, the installation medium or a network mirror sets up a repository for you. After installation, the main network repositories are added. These normally include separate channels for the base release, bug-fix updates and security updates.

Beyond the distribution's own repositories, you will configure three more kinds. Third-party repositories come first. The standard Red Hat repositories, for example, omit many packages, so people enable **EPEL**, which stands for Extra Packages for Enterprise Linux, a trusted community repository for the RHEL family. NVIDIA, Docker, Kubernetes and others publish their own repositories for their own software.

Vendor mini-repositories are the second kind. They are small repositories that a project publishes just for its own software, and the InfiniBand OFED distribution is one example.

Local mirrors and internal repositories make up the third kind. Machines without Internet access need them, which is typical for HPC clusters on a private network. Teams that want reproducibility use them too. You copy the packages you need to a server on your network and point nodes at it. That also lets you freeze a known-good set of versions and roll the whole fleet forward on your schedule.

#### Signatures and trust

Trust is something you grant, and signatures are how you grant it. A repository signs its metadata, and for rpm usually each package as well. The manager checks each signature against a key you have **explicitly trusted**. This check is what stops someone who can intercept your download from substituting a malicious package. Two consequences follow.

Adding a repository is a trust decision, not a convenience. Its packages run as root during installation, through maintainer scripts, and then run on your node. Only add repositories from the real owner, over HTTPS, and verify the key fingerprint against the vendor's documentation. A **fingerprint** is a short, unique code that identifies a key, so you can compare the key you received with the one the vendor published.

Switches that disable the check are for emergencies and for your own internal test repositories. They include `dnf --nogpgcheck`, `gpgcheck=0` in a repo file, and apt's `--allow-unauthenticated` or `[trusted=yes]`. Do not leave them in configuration.

#### update, upgrade and full-upgrade

Beginners mix up three apt commands. They do different jobs, and the difference matters on a GPU node.

```bash
sudo apt update              # refresh the lists only; installs nothing
apt list --upgradable        # show what an upgrade would change
sudo apt upgrade             # upgrade installed packages; never removes a package
sudo apt full-upgrade        # upgrade, and may install or remove packages to resolve changes
```

`apt update` changes only your view of what exists. `apt upgrade` changes installed packages, but it holds back any package whose upgrade would need a new install or a removal. `apt full-upgrade` does that extra work, and it may remove something to make the upgrade fit. The older name `dist-upgrade` means the same as `full-upgrade`. Run the simulation first, and read the removal list, before you run `full-upgrade` on a node that matters.

#### Red Hat-family configuration

On the Red Hat family, repository definitions are files ending in `.repo` in `/etc/yum.repos.d/`. Each section names a baseurl or a mirrorlist or metalink, and sets `enabled=1`, `gpgcheck=1` and a `gpgkey=` URL. You import a key once with `sudo rpm --import <key-url-or-file>`. Alternatively, the key is fetched the first time you install from a repository that provides `gpgkey=`, and you are asked to accept it.

To control repositories for one command, without editing files, use `--enablerepo=NAME`, `--disablerepo=NAME` or `--disablerepo='*' --enablerepo=NAME` on the command line.

Newer RHEL-family releases split content into **BaseOS** and **AppStream** repositories. They also add *modules*, which are streams of software versions, such as several Python or Node.js versions side by side. Modules and streams are an extra layer. You only need to know they exist, and you should check your distribution's current documentation for details.

#### Verbs you need on both sides

Most day-to-day tasks have a matching command in each family. The table below lines them up.

| Task | Debian family | Red Hat family |
|---|---|---|
| Refresh repository metadata | `sudo apt update` | `sudo dnf makecache` (done automatically on most commands) |
| Install | `sudo apt install pkg1 pkg2` | `sudo dnf install pkg1 pkg2` |
| Install a local package file with dependencies | `sudo apt install ./pkg.deb` | `sudo dnf install ./pkg.rpm` |
| Remove | `sudo apt remove pkg` | `sudo dnf remove pkg` |
| Remove and delete config files | `sudo apt purge pkg` | (config files marked as such are saved as `.rpmsave`) |
| Remove packages nobody needs any more | `sudo apt autoremove` | `sudo dnf autoremove` |
| Upgrade installed packages | `sudo apt upgrade` (never removes packages); `sudo apt full-upgrade` (may install/remove to resolve) | `sudo dnf upgrade` |
| Check what has updates | `apt list --upgradable` | `dnf check-update` |
| Reinstall | `sudo apt install --reinstall pkg` | `sudo dnf reinstall pkg` |
| Download without installing | `apt download pkg` or `apt-get install --download-only pkg` | `dnf download pkg` or `--downloadonly` (with `--downloaddir=DIR`) |
| Search by name or description | `apt search word` | `dnf search word` |
| Show details and dependencies | `apt show pkg` ; `apt depends pkg` | `dnf info pkg` ; `dnf repoquery --requires pkg` |
| Which repository / version would be used | `apt policy pkg` | `dnf list --showduplicates pkg` |
| Package groups | `tasksel`, meta-packages | `sudo dnf group install "Development Tools"` |
| Transaction history and undo | `/var/log/apt/history.log` | `dnf history`, `dnf history undo N` |

Read the table as a translation guide. Learn the one family you use daily, then check the other when you move between machines.

A few details still surprise people. `yum` is the older name. On current RHEL-family releases, `yum` is a compatibility alias for `dnf`, so the option tables in older books and on forums still work. `apt` is the friendly front end, with progress bars and sensible defaults for people at a terminal. For scripts, Dockerfiles and automation, use `apt-get` and `apt-cache` instead, because their output and behaviour are stable. The `apt` tool itself warns that its interface is not stable for scripting.

In automation, add `-y` to assume yes, and set `DEBIAN_FRONTEND=noninteractive` so debconf does not stop to ask questions. Debconf is the Debian system that asks configuration questions during an install. The `--skip-broken` switch on dnf and yum installs what it can and skips what has dependency problems. Use it only when you are certain you understand what is being skipped.

Before you change a repository, confirm which one a package would come from. Run `apt policy` or `dnf list --showduplicates` first, and only then install.

### 3. The low-level tools

Most installs go through the high-level manager, and that is enough. Sometimes a package problem lands on your desk, though, and you drop below the manager to use `dpkg` or `rpm` directly. You do this for three jobs: installing a single package file, interrogating the database, and verifying what is on disk.

#### Translation table

![dpkg and rpm](/img/tr/linux-11/02-dpkg-rpm.jpg)

*Figure 1.7.2. The same questions answered on Debian-family and Red Hat-family systems.*

The table above lined up the day-to-day tasks. This table lines up the low-level questions instead. If you know one family, it gives you the matching command in the other. Use these commands to answer questions before you change anything.

| Question | rpm | dpkg |
|---|---|---|
| Is it installed, which version? | `rpm -q pkg` | `dpkg -s pkg` or `dpkg -l pkg` |
| List installed packages | `rpm -qa` | `dpkg -l` |
| Files in an installed package | `rpm -ql pkg` | `dpkg -L pkg` |
| Which package owns this file? | `rpm -qf path` | `dpkg -S path` |
| Contents of a package file | `rpm -qpl f.rpm` | `dpkg -c f.deb` |
| Verify installed files | `rpm -V pkg` | `dpkg --verify pkg` / `debsums` |
| Which package could provide a file I do not have? | `dnf provides '*/name.h'` | `apt-file search name.h` (after `sudo apt install apt-file && sudo apt-file update`) |

### 4. Holding, pinning and reproducibility

![Hold and pin](/img/tr/linux-11/03-hold-pin.jpg)

*Figure 1.7.3. How a kernel update breaks a GPU node, and the holds that prevent it.*

Picture a training cluster where every node runs the same driver, and one node quietly moves to a newer driver. Its jobs may behave differently from the rest of the fleet, and you will spend an afternoon chasing the difference. On a GPU node, the goal of package management is not "always newest". The goal is "exactly the versions we validated". You need tools that keep versions fixed until you choose to change them.

#### Holds

The simplest tool is a **hold**. A hold tells routine upgrades to leave a package alone. Use it for the packages that a GPU node depends on most, such as the driver and the kernel.

```bash
sudo apt-mark hold nvidia-driver-XXX linux-image-generic   # keep these at their current version
apt-mark showhold                                          # list everything currently held
sudo apt-mark unhold nvidia-driver-XXX                     # release the hold, on purpose
```

Replace `XXX` with the driver version your node uses. The `apt-mark` command takes exact package names, so list the names you have first with `dpkg -l | grep -i nvidia`, and then hold each one by name. Hold the matching headers and the kernel meta-package too, such as `linux-headers-generic` and `linux-image-generic`, so that a kernel update does not pull in a kernel your driver was not built for. Confirm the exact names on your release, because they differ between releases.

On RHEL-family systems, install the `dnf versionlock` plugin with `sudo dnf install python3-dnf-plugin-versionlock`, then add a package to the lock with `sudo dnf versionlock add pkg`. Package names for the plugin differ by release, so check yours.

You can also install an exact version. Use `sudo apt install pkg=1.2.3-1` on Debian-family systems, or `sudo dnf install pkg-1.2.3-1.el9` on Red Hat-family systems. Before you pick a version, run `apt policy pkg` or `dnf list --showduplicates pkg` to see what your repositories offer.

#### Unattended upgrades

Unattended upgrades are valuable for security patches on servers. They run as `unattended-upgrades` on Ubuntu and as `dnf-automatic` on RHEL-family systems. On a GPU node, though, they can replace the kernel without rebuilding the driver. Restrict them to security updates for packages outside the driver and kernel set. Alternatively, disable them on compute nodes and patch through a controlled process.

On Ubuntu, the settings live in `/etc/apt/apt.conf.d/50unattended-upgrades`, which holds the allowed origins and a package blacklist, and in `/etc/apt/apt.conf.d/20auto-upgrades`, which turns the feature on. A blacklist entry for the NVIDIA packages keeps the driver out of unattended runs. The exact syntax and the blacklist matching rules differ between releases, so check the file on your release and test it on a canary node.

### 6. Installing from source

![Building from source](/img/tr/linux-11/04-build-source.jpg)

*Figure 1.7.4. The toolchain, the standard build sequence and the common errors.*

You should not replace your distribution's packages with source builds wholesale. Distributions fix security problems quickly, keep dependencies consistent, and let you upgrade with one command. There are good reasons to build from source yourself, though. You may need control over the options, such as building an MPI library with exactly the network backends your cluster has, or a Slurm with specific plugins. An **MPI library** lets many processes on many nodes talk to each other during a parallel job. You may need control over the version, because the distribution's copy is too old or too new, which is common for add-ons such as language libraries. You may need control over the install location, including keeping several versions of the same software side by side. And you may simply want to understand how the software works and what it depends on.

#### Troubleshooting builds

Picture a build that stops with a wall of errors. First, learn to read `make` output. `make: *** [target] Error 1` is a real failure. A line with `Error 1 (ignored)` is a failure the author expected and tolerates, so you can ignore it.

GNU `make` calls itself recursively, and each level is labelled `make[N]`. When something fails deep inside the build, you see a cascade. The compiler error comes first, then `make[3]: *** [file.o] Error 1`, then `make[2]`, `make[1]` and finally `make`. **The first error is the one that matters.** The rest of the cascade is only the unwinding. Scroll up to the first compiler message and the directory it names. The line `Leaving directory ...` tells you where you are.

Common failures and what they mean are in the table below.

| Message | Meaning and fix |
|---|---|
| `conflicting types for 'item'` / `previous declaration` | The source declares something twice. Remove or guard the offending line (comment, `#ifdef`). Often a sign you are building on a system the package does not support. |
| `'time_t' undeclared` (or any unknown type or function) | A header is missing from the source. Look up the function's manual page (`man 2 time` / `man 3 time`). Its `SYNOPSIS` shows the header to `#include`. |
| `pkg.h: No such file or directory` | Development package missing, or the header is in a nonstandard place. Add `-I` to `CPPFLAGS`, and probably a matching `-L` to `LDFLAGS`. Find the package with `apt-file search pkg.h` or `dnf provides '*/pkg.h'`. If nothing looks missing, you may be building for an OS the source does not support. Read the `README`. |
| `undefined reference to 'initscr'` (linker) | A library was not linked, or one of your own object files was left off the link line. Search for the function name to find which library (here, curses), and add `-lcurses` (and `-L` if it is in a nonstandard place). |
| `make: prog: Command not found` | Build tool missing (`cc`, `gcc`, `ld`). Install the toolchain. If you are sure it is installed, a badly written `Makefile` may assume `.` is in your `$PATH`. Use `./prog` in the `Makefile`, or temporarily put `.` on your path. |
| `Makefile:7: *** missing separator. Stop.` | A recipe line starts with spaces instead of a **tab**. |

When a build fails, read the first error, not the last one. Fix that line, then rebuild from the top.

### 8. Shared libraries at run time

![Shared libraries](/img/tr/linux-11/05-shared-libs.jpg)

*Figure 1.7.5. How the dynamic linker finds libraries, the tools and the dangers.*

Picture an on-call engineer who starts a tool and sees `error while loading shared libraries`. Most of the time the cause is found at run time, not at build time. A dynamically linked executable knows only the names of the libraries it needs. When you start the program, a small dynamic linker and loader runs first. It is `ld.so`, shown as `ld-linux-x86-64.so.2` on x86-64. The loader finds those libraries and maps them into the process.

You can list what a program needs with `ldd`:

```bash
ldd /bin/bash
#   linux-vdso.so.1 (0x00007ffd...)
#   libtinfo.so.6 => /lib/x86_64-linux-gnu/libtinfo.so.6 (0x00007f...)
#   libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x00007f...)
#   /lib64/ld-linux-x86-64.so.2 (0x00007f...)
```

The name on the left of the arrow is what the executable asked for. The path on the right is where the loader found it. A line that reads `libfoo.so.1 => not found` is your problem. Do not run `ldd` on untrusted binaries, because some implementations execute the program. Use `readelf -d prog | grep NEEDED` instead.

#### The search order

The loader searches in a fixed order, which the `ld.so` manual page describes in detail. There are four steps.

1. The executable's embedded RPATH or RUNPATH, if the program was linked with one.
2. The `LD_LIBRARY_PATH` environment variable, if it is set. For the classic RPATH, the order is RPATH first and then `LD_LIBRARY_PATH`. For `RUNPATH`, `LD_LIBRARY_PATH` comes first. Check the `ld.so` manual page on your system.
3. The cache at `/etc/ld.so.cache`. That cache is a fast index of libraries found in the directories listed in `/etc/ld.so.conf`, which usually includes files from `/etc/ld.so.conf.d/`.
4. The default directories `/lib` and `/usr/lib`, and their architecture variants, which are always implicit.

The cache is rebuilt by `sudo ldconfig`. Add `-v` for details. Whenever you add a library to a directory in the cache's path, or change `ld.so.conf`, run `ldconfig`. Otherwise the loader will not know about the new library. To see what the cache knows, run `ldconfig -p | grep libcuda`.

#### The danger of LD_LIBRARY_PATH

`LD_LIBRARY_PATH` is a colon-separated list of directories that the loader searches before the normal places. It causes more shared-library trouble than anything else. It is tempting because it is a cheap way to make a program run when you do not have the source and cannot use `patchelf`. But you pay for that convenience in three ways.

The first cost is performance. The loader may scan each listed directory for every library of every program started with the variable set.

The second cost is wrong libraries. If you export the variable in your shell startup files, every program you run, including system tools, searches those directories first. Any of them can pick up an incompatible library. The result is baffling crashes and "symbol lookup error" messages far from the real cause.

The third cost is invisible state. Two users with different values see different behaviour from the same binary.

So never set `LD_LIBRARY_PATH` in global shell startup files, and never compile software with it set. If you must use it for one program, use a wrapper script that sets it only for that command.

```bash
#!/bin/sh
LD_LIBRARY_PATH=/opt/crummy/lib
export LD_LIBRARY_PATH
exec /opt/crummy/bin/crummy.bin "$@"
```

The `exec` replaces the shell with the program. `"$@"` passes your arguments through and preserves spaces. Quote it. The unquoted form in older scripts breaks on arguments that contain spaces. Cluster environment modules, covered in section 10, do something similar. They do it on purpose and per job, which is the acceptable form of the same idea.

A second problem shows up with developers. A library's API can change slightly between minor versions and break software that was installed against the old one. The preventive fixes are to install each library version consistently under its own prefix and link with an rpath. Another option is to link obscure libraries statically.

#### Quick diagnosis

When a program will not start, run through these checks. Each one answers a different question.

```bash
ldd ./prog | grep 'not found'          # which names are unresolved
ldconfig -p | grep libname             # does the cache know it?
find / -name 'libname.so*' 2>/dev/null # where is it, if anywhere?
readelf -d ./prog | grep -E 'NEEDED|RPATH|RUNPATH'
LD_DEBUG=libs ./prog 2>&1 | head -50   # trace the loader's search (debugging only)
strace -e trace=openat ./prog 2>&1 | grep -E 'ENOENT|\.so'   # system calls, covered in the ELF and strace chapter
```

The chapter on how a program runs returns to ELF, the loader and `strace` in depth. Before you change any search path, find out which of these checks shows the missing library, because that tells you which fix applies.

### 11. AI-infrastructure patterns

Everything in this chapter now meets the machine you actually run. On a GPU node the parts are not independent: each layer constrains the layers next to it.

#### The GPU stack is a chain of version constraints

The kernel, the driver, the CUDA toolkit, the user-space libraries (cuDNN, NCCL), the container runtime and the framework must all match. A package manager is the tool that expresses these constraints and holds them steady. The table shows how each layer is usually sourced and pinned. cuDNN is NVIDIA's library of deep learning routines, and NCCL is its library for fast communication between GPUs.

| Layer | Typical package source | Pin how |
|---|---|---|
| Kernel and headers | Distribution | `apt-mark hold` / `versionlock` the kernel and headers, upgrade in a controlled step |
| NVIDIA driver (kernel module) | Distribution or NVIDIA repository; DKMS or precompiled modules | Choose one install method and keep it (mixing the `.run` installer with packages is a classic mess) |
| CUDA toolkit | NVIDIA repository (installed through the `cuda-keyring` package on Debian family); can be several versions side by side under `/usr/local/cuda-X.Y` | Install a specific versioned meta-package, not the unversioned one |
| `nvidia-container-toolkit` | NVIDIA repository | Pin with the driver; restart the container runtime after changes |
| Python and ML libraries | `pip`/`conda` inside a venv or container | Lock files; image digest |
| Cluster software (Slurm, OFED) | Distribution, vendor or your own build | Mirror or build once, package, deploy the same artefact everywhere |

Repository URLs, key-installation commands and package names for NVIDIA software change over time. Always use the instructions in NVIDIA's current installation guide, rather than copying commands from an old page.

Read each row as a decision you have to make. Choose the source, then choose how you will hold it steady.

#### Be wary of installers that bypass the package manager

A vendor `.run` file that copies files into `/usr` produces exactly the unrecorded state this chapter warns about. If you must use one, record what you did in your node build automation, and prefer the packaged route.

#### Reproduce nodes from automation, not memory

The goal is that any node can be rebuilt from a script plus a pinned package set. The script can be Ansible, cloud-init, or a BCM image. Terraform builds machines. Configuration management installs and configures packages on them. The package manager is the engine underneath. Ansible's apt, dnf, package, `yum_repository` and `apt_key` or `deb822_repository` modules express everything in sections 2 to 4 as repeatable tasks.

#### Containers move the problem, they do not remove it

Inside a container image you still run `apt-get install` or `dnf install`, so the same rules apply. Pin versions. Install only what you need, with `--no-install-recommends`. Clean the package cache in the same layer, for example with `rm -rf /var/lib/apt/lists/*`. Build from a base image whose digest you control. A **digest** is the fingerprint of an exact image, so pinning it means the image cannot change under you. The NVIDIA driver, however, is **not** inside the image. The host's driver, plus `nvidia-container-toolkit`, provides it.

#### Supply chain

Anyone who can publish into a repository you trust can run code as root on your nodes. Mirror from the real source, verify signatures, and restrict who can add repositories to nodes. Record which packages are installed, with `dpkg -l` or `rpm -qa`, in your build logs. Then you can answer "which nodes ran the vulnerable version?" quickly.

Before you add any new source to a fleet, decide who is allowed to publish into it.

### How it fails

When a node misbehaves, the symptom often points at one of the failures below. Each item names the message or behaviour you will see, then the usual cause and the first fix to try.

1. **`apt update` errors such as "404 Not Found", "NO_PUBKEY" or "The repository ... does not have a Release file".** The repository moved, the release reached end of life, or the signing key is missing or has rotated. Check the URL in the sources file, the `signed-by` key and the release codename. For end-of-life Ubuntu or CentOS releases, the repository has moved to an archive server.
2. **"E: Unable to locate package".** You forgot `apt update`, you have the wrong release, or the repository (for example `universe`) is not enabled.
3. **Dependency conflict or "held broken packages".** A third-party repository offers a newer library than the distribution's, or a package is held. Read the list of what would change. Do not force it.
4. **The driver disappears after a reboot.** An unattended kernel upgrade rebuilt nothing, or DKMS failed because there were no headers, or the driver was too old for the kernel. Diagnose it with `dkms status`, `journalctl -b -u nvidia-*` and `dmesg | grep -i nvidia`. Prevention is covered in section 4.
5. **"dpkg was interrupted, you must manually run `dpkg --configure -a`".** An install was killed, for example by a full disk or a lost SSH session. Run the command. If the disk is full, free space first. Using `tmux` for long upgrades keeps a dropped session from killing the install. The terminal multiplexer chapter of this book covers `tmux`.
6. **`/var` or `/` is 100% full during an upgrade.** This can corrupt the package database. Check `df -h` and `df -i`, clean the caches with `apt clean` or `dnf clean all`, and free space before you retry.
7. **A "fixed" dependency problem with `--nodeps` or `--force`.** The package database now lies. Later upgrades fail strangely, or they silently break the forced package. Remove the package and reinstall it properly.
8. **"cannot open shared object file".** The library is missing, not in the cache (run `ldconfig`), or not on the search path. Fix it with an rpath, a module, or a corrected install. Do not reach for `LD_LIBRARY_PATH` in `.bashrc`.
9. **Two versions of a library, and the wrong one loads.** A source build into `/usr/local/lib` shadows the packaged copy, or a stale `LD_LIBRARY_PATH` redirects everything. Use `ldd`, `ldconfig -p` and `LD_DEBUG=libs` to see which file is in use, then remove the stray copy.
10. **`./configure` fails on a missing library.** The runtime package is installed, but the **development** package (`-dev`, `-devel`) is not. Install it and run the configure step again. Read `config.log`, searching backward from the end, for the exact failing probe.
11. **The program builds, but `make install` scatters files over `/usr/local`, and later nobody knows where they came from.** Use `--prefix` with a dedicated directory, or use `checkinstall` or `DESTDIR` packaging.
12. **A `Makefile` fails with `missing separator`.** Your recipe lines have spaces where they need tabs. Your editor probably converted the tabs to spaces.
13. **A cloned node boots but has no network, or two nodes share an identity.** The cause is usually a persistent MAC-to-name rule, the same `machine-id`, or the same SSH host keys. Prepare the image before you clone it.
14. **An upgrade overwrote or ignored an edited configuration file.** You probably answered the prompt incorrectly in an unattended run. Find the `.rpmnew` or `.dpkg-dist` files and merge them by hand.
15. **"Could not get lock /var/lib/dpkg/lock-frontend".** Another package tool is running, often the unattended upgrade service. Wait for it to finish. Do not delete the lock files. The console case on the dpkg lock walks through the checks.
16. **"externally-managed-environment" when you run `pip install`.** The system Python is protected, and pip refuses to change it. Create a virtual environment with `python3 -m venv .venv`, and install into that.
17. **"Hash Sum mismatch" or "NO_PUBKEY" during `apt update`.** The downloaded index does not match its checksum, or the repository's key is not trusted on this node. The console cases on these two errors walk through the checks.

Work through the list from the top when the symptom is vague. Start with the failure whose message you recognise.

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Read each output, and decide what the next command should be. Each case below is a common package problem on a Debian or Ubuntu node, and the checks use only the commands from this chapter.

#### Case 1: broken dependencies after an interrupted apt

Situation: an upgrade on a GPU node was cut off when your SSH session dropped. Now `sudo apt install` stops with "dpkg was interrupted" and then lists "unmet dependencies".

What you check first:

1. `df -h /` and `df -i /` to confirm the disk and inodes are not full.
2. `dpkg -l | grep -E '^(iU|iF|iH)'` to list packages that are half-installed or half-configured.
3. `sudo dpkg --configure -a` to finish the interrupted work, and read every line it prints.
4. `sudo apt-get check` to test the database and the dependencies.

What the output tells you: a state code of `iU` means the package is unpacked but not configured. `iF` means configuration failed, and `iH` means the install was half-finished. The message "dpkg was interrupted" means the same thing. Unmet dependencies after that message usually come from the interrupted install, not from a bad repository. If the disk is full, the database may also be damaged, and you should treat that as the first problem to fix.

The fix: free disk space first, with `sudo apt clean` if the cache is the problem. Then run `sudo dpkg --configure -a`, followed by `sudo apt -f install`, which lets apt fix missing dependencies. Then run `sudo apt update` and `sudo apt upgrade`. Do not use `--force-all` or `--nodeps` to get past the error. If one package still fails, read the message it prints, and do not remove a driver or kernel package just to unblock the queue.

#### Case 2: "Hash Sum mismatch" or a NO_PUBKEY error

Situation: `sudo apt update` fails for a vendor repository. The output shows either `Hash Sum mismatch` on one index file, or `NO_PUBKEY` followed by a key ID, and the packages from that repository cannot be installed.

What you check first:

1. Read the full error line. It names the repository URL, the file, and the key ID.
2. `cat /etc/apt/sources.list.d/*.list` and `cat /etc/apt/sources.list.d/*.sources` to see the entry, including `signed-by=` or `Signed-By:`.
3. `ls -l /etc/apt/keyrings/` to confirm the key file exists and is readable.
4. `timedatectl` to confirm the clock is correct, because a wrong clock can make a valid signature look invalid.

What the output tells you: `NO_PUBKEY` means the repository is signed with a key this node does not trust. Either the key was never installed, or the `signed-by` path points to a file that is missing. `Hash Sum mismatch` means the index file that arrived does not match the checksum in the release file. The cause is usually a stale or half-downloaded list, or a mirror that is in the middle of a sync.

The fix: for a hash mismatch, clear the cached lists and try again.

```bash
sudo rm -rf /var/lib/apt/lists/partial/*
sudo apt clean
sudo apt update
```

If the error comes back, wait and try again later, or switch to another mirror. For `NO_PUBKEY`, download the key from the vendor's documented address, check its fingerprint against the vendor's page, and store it in the keyring folder.

```bash
curl -fsSL https://repo.example.com/vendor-key.asc | sudo gpg --dearmor -o /etc/apt/keyrings/vendor.gpg
gpg --show-keys /etc/apt/keyrings/vendor.gpg    # compare the fingerprint with the vendor's page
```

Then make sure the source entry uses `signed-by=/etc/apt/keyrings/vendor.gpg`, and run `sudo apt update` again. Never fix either error with `[trusted=yes]` or `--allow-unauthenticated`. Those switches turn off the check that protects you.

#### Case 3: a held package blocks an upgrade

Situation: you start a planned upgrade on a GPU node. `sudo apt upgrade` prints "The following packages have been kept back", and the NVIDIA driver is not upgraded. Or `sudo apt full-upgrade` stops and names held packages that it would need to change.

What you check first:

1. `apt-mark showhold` to list every package that someone has held.
2. `dpkg -l | grep -i nvidia` and `dpkg -l | grep linux-image` to see the installed driver and kernel versions.
3. `apt policy linux-image-generic` and `apt policy nvidia-driver-XXX` to see which versions are on offer.
4. `sudo apt -s full-upgrade | head -40` to simulate the upgrade and read what it would install or remove.

What the output tells you: a package in `showhold` will not move until someone releases it. "Kept back" means apt would need to install or remove something to upgrade that package, and plain `apt upgrade` will not do that. The simulation shows you the exact change, so read the removal list before you go further.

The fix: if the hold is deliberate, because the driver is validated against the kernel, leave it. Plan the upgrade for a window where you can test it. To move the stack, release the holds on purpose, with `sudo apt-mark unhold <package>` for each package. Upgrade the kernel and the driver together, reboot a canary node first, and check that `nvidia-smi` works before you roll the change out. Do not hold a package just to silence an error, and do not use `--force` to push the upgrade through.

#### Case 4: the dpkg lock is held

Situation: you need to install a package quickly, but `sudo apt install` stops with "Could not get lock /var/lib/dpkg/lock-frontend. It is held by process ...". The message names a process, often `unattended-upgr`.

What you check first:

1. Read the process ID and name from the message.
2. `ps -o pid,ppid,etime,cmd -p <pid>` to see what the process is and how long it has run. The `etime` column shows the elapsed time.
3. `sudo lsof /var/lib/dpkg/lock-frontend` to confirm which process holds the lock.
4. `systemctl status unattended-upgrades` and `tail /var/log/apt/term.log` to see what the other package tool is doing.

What the output tells you: a live process that holds the lock is another package tool at work. A process that started a few minutes ago is usually normal, and the lock will be released when it finishes. The lock belongs to the running process, so if no process holds it, the lock is already free, and the retry will work.

The fix: wait for the other process to finish, and then retry your command. Do not delete the lock files in `/var/lib/dpkg/` or `/var/lib/apt/lists/` while a process is using them, because that can corrupt the database. If the process has been stuck for a long time, confirm that it is the apt or dpkg process and not someone else's work. Then stop it cleanly, with `sudo kill <pid>` first, and not `kill -9`. After it exits, run `sudo dpkg --configure -a` in case it stopped in the middle of an install. Then retry your install.

### Checkpoint questions (20)

<details>
<summary>1. What does a package contain besides files, and what is the difference between `dpkg`/`rpm` and `apt`/`dnf`?</summary>

Picture a node where the package database and the files on disk disagree. A package holds more than its files. It also carries metadata: the name, version and architecture; the dependency declarations; a checksum for each file; the paths of the configuration files; the maintainer scripts; and a digital signature. The low-level tools, `dpkg` and `rpm`, unpack one local package file and update `/var/lib/dpkg` or `/var/lib/rpm`. They do not fetch dependencies. The high-level managers, `apt` and `dnf`, fetch the repository indexes, verify signatures and work out the full set of dependencies. Then they call `dpkg` or `rpm` to do the unpacking.
</details>

<details>
<summary>2. Why is it dangerous to install packages when `/` or `/var` is 100% full or to use `--nodeps` / `--force`?</summary>

Picture a root filesystem that fills up halfway through an upgrade. If you run out of space or inodes in the middle of a transaction, `dpkg` or `rpm` can stop while it writes `/var/lib/dpkg` or `/var/lib/rpm`. That corrupts the package database. Using `--nodeps` or `--force` installs files whose requirements or ownership conflict with the database. Later upgrades can then fail, or they can overwrite files without any warning.
</details>

<details>
<summary>3. How do `rpm`/`dnf` and `dpkg`/`apt` handle modified configuration files during upgrades and removals?</summary>

On RPM systems, if you changed a `%config(noreplace)` file and the package ships a new default, your file is kept. The new default is saved next to it as `.rpmnew`. If your version is replaced instead, it is saved as `.rpmsave`. On Debian and Ubuntu, `dpkg` prompts you, or it honours `--force-confold` in automation. `apt remove` leaves the config files on disk, which shows up as the `rc` state in `dpkg -l`. `apt purge` deletes them.
</details>

<details>
<summary>4. Give the both-family commands to (a) find which installed package owns `/usr/bin/ssh`, (b) verify package file checksums, and (c) find which uninstalled package provides `zlib.h`.</summary>

For (a), use `dpkg -S /usr/bin/ssh` on Debian and Ubuntu, or `rpm -qf /usr/bin/ssh` on RHEL and Rocky. For (b), use `dpkg --verify pkg` or `sudo debsums -s` on Debian and Ubuntu. On RHEL and Rocky, use `rpm -V pkg` or `rpm -Va`. In that output, `S.5....T. c` flags a change in size, digest and modification time on a config file. For (c), use `apt-file search zlib.h` or `dnf provides '*/zlib.h'`.
</details>

<details>
<summary>5. What does a repository GPG signature protect against, and how does modern `apt` (`signed-by=`) improve on the deprecated `apt-key`?</summary>

A repository signature proves that the package metadata and archives came from the repository owner. It also shows that nothing was changed in transit or on a mirror. Modern `apt` stores each vendor's key in `/etc/apt/keyrings/*.gpg`. It binds that key to one repository with `signed-by=` in `/etc/apt/sources.list.d/`. That stops a third-party key from signing packages for the base OS. The deprecated `apt-key` used the old global keyring, which trusted every key for every repository.
</details>

<details>
<summary>7. How can an unattended upgrade cause `nvidia-smi` to fail after the next reboot, and how do you prevent it?</summary>

If `apt upgrade` or `dnf-automatic` installs a newer kernel, such as a `6.x` kernel, and DKMS cannot build `nvidia.ko` for it, the next reboot boots that kernel without a GPU driver. The build can fail because `linux-headers` are missing, or because the driver version is not compatible with the kernel. Prevent this by holding the kernel and driver packages together, with `sudo apt-mark hold` or `sudo dnf versionlock add`. Then test upgrades on a canary node first.
</details>

<details>
<summary>15. In what order does `ld.so` search for shared libraries at runtime, and when must you run `sudo ldconfig`?</summary>

`ld.so` searches in this order. (1) The binary's embedded `DT_RPATH`, if `DT_RUNPATH` is absent. (2) `LD_LIBRARY_PATH`. (3) The binary's `DT_RUNPATH`. (4) `/etc/ld.so.cache`, which is built from `/etc/ld.so.conf` and `/etc/ld.so.conf.d/*.conf`. (5) `/lib` and `/usr/lib`, plus the multiarch equivalents. Run `sudo ldconfig` whenever you add a library to a configured directory or edit a file in `/etc/ld.so.conf.d/`.
</details>

<details>
<summary>16. Why should `LD_LIBRARY_PATH` never be exported globally in `.bashrc`, and how do `-Wl,-rpath` and `$ORIGIN` solve the problem?</summary>

Exporting `LD_LIBRARY_PATH` globally forces every process in your session to scan those directories first, system binaries included. The result is symbol lookup crashes and extra overhead. Linking with `-Wl,-rpath=/opt/obscure/lib` embeds the path in that one executable's ELF header. The relocatable form, `-Wl,-rpath='$ORIGIN/../lib'`, does the same for a tree that moves. You can check the result with `readelf -d prog | grep -E 'RPATH|RUNPATH'`.
</details>

<details>
<summary>18. In a parallel `make -j8` build that fails with `make[3]`, `make[2]`, and `make[1]` errors, how do you find the actual problem?</summary>

The recursive `make[N]` lines at the bottom are only the parent `make` processes unwinding after a child failed. Scroll up above the first `make[3]: *** [file.o] Error 1` line, and ignore any `Error 1 (ignored)` lines. Read the first real compiler or linker diagnostic, and the `Leaving directory` path that comes with it.
</details>
