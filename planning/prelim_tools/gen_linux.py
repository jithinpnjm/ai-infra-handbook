import json
L='part-01-linux/'
def ch(f,drop=()): return {"file":L+f,"drop":list(drop)}
files=[
("linux/01-boot-and-processes.md","ph-linux-01","Boot and processes","1. Boot and processes",1,"How a Linux machine boots, and how processes, signals, limits and resource monitoring work.",[
 ch("14-boot-firmware-grub-kernel-initramfs.md",["Hardware/firmware settings that matter","GRUB installation","How GRUB boots","Chainloading","SysV init, briefly","The `rc*.d` link farm","Cloning images","DHCP server configuration","PXELINUX configuration","Boot storms"]),
 ch("08-processes-signals-and-job-control.md",["Viewing threads with `ps m`","Narrowing `lsof` output","Partitions, per-process I/O","9. Control groups"])]),
("linux/02-memory-and-cpu.md","ph-linux-02","Memory, CPU scheduling and cgroups","2. Memory and CPU",2,"Virtual memory, swap, the OOM killer, NUMA, the CPU scheduler and cgroups.",[
 ch("17-memory-management-virtual-memory-numa-huge-pages-oom.md",["9. Allocators and heap behaviour","Pinned (page-locked) memory","Host memory budget for a training node"]),
 ch("18-cpu-scheduling-and-cgroups-v1-and-v2.md")]),
("linux/03-files-and-storage.md","ph-linux-03","Files, filesystems and storage","3. Files and storage",3,"Paths, inodes and links, disks, partitions, filesystems, mounting, LVM, RAID and NVMe.",[
 ch("03-files-and-the-directory-hierarchy-paths-links-inodes.md"),
 ch("12-disks-partitions-and-filesystems.md",["Rotational disk mechanics","### Interfaces","Interfaces","Reading a partition table with `parted -l`","Partition tables on an LVM system","An MBR example with fdisk","How the kernel learns about a new table","Alignment examples","Alignment (*How Linux Works","Filesystem families and their history","What `mkfs` runs behind","Short and long mount options","Remounting a filesystem","Removable media","Swap partitions in detail","Swap files in detail","Special filesystem details","Running `fsck` by hand","Checking ext3 and ext4","The worst case","Quotas"]),
 ch("13-lvm-raid-and-nvme.md",["A worked two-disk example","Moving, removing and renaming","Implementation: how it fits together","Device mapper inventory","Encryption: dm-crypt","Multipath","Caching layers","NVMe over Fabrics","NVMe naming and containers"])]),
("linux/04-devices-and-syscalls.md","ph-linux-04","Devices, /proc and system calls","4. Devices and syscalls",4,"Device files, sysfs, procfs, udev, and how a program runs: ELF, system calls, libraries and strace.",[
 ch("10-devices-udev-sysfs-and-procfs.md",["Consoles, parallel ports and audio","Writing your own rule","udev versus systemd `.link`"]),
 ch("11-how-a-program-runs-system-calls-libraries-elf-strace-and-ldd.md",["Symbol versioning and glibc","glibc versus musl","Preloading and debugging the loader","Python and extension modules","Other process-inspection tools","7. Application performance: a first method"])]),
("linux/05-systemd-logging-and-time.md","ph-linux-05","systemd, logging, time and cron","5. systemd, logs and time",5,"systemd units, targets, timers and journald; logging, log rotation, time synchronisation and cron.",[
 ch("15-systemd-units-targets-timers-journald.md",["Older init systems","7. Templates and instances","8. Socket, path and automount activation","11. Sandboxing and service hardening","13. The other built-in services","15. Shutdown, rescue and legacy"]),
 ch("16-logging-time-synchronisation-cron-and-batch-jobs.md",["rsyslog in a nutshell","Classic ntpd setup","8. One-time tasks"])]),
("linux/06-users-permissions-and-security.md","ph-linux-06","Users, permissions and Linux security","6. Users and security",6,"Users, groups, permissions, ACLs, sudo, PAM, capabilities, seccomp, SELinux and AppArmor, SSH hardening.",[
 ch("06-users-groups-permissions-acls-sudo-and-user-environments.md",["Why `/etc` is split","`getty` and `login`","6. Shell startup files","8. Identity in a cluster"]),
 ch("21-linux-security-capabilities-selinux-apparmor-seccomp-pam-ssh-hardening.md",["Process credentials: real, effective","Setuid, setgid and sticky bits","Passwords and authentication factors","Secure Boot and module signing","10. Hardening AI/HPC nodes","12. Kubernetes admission control"])]),
("linux/07-containers-on-linux.md","ph-linux-07","Containers on Linux: namespaces","7. Containers on Linux",7,"Namespaces, mount and network namespaces, OverlayFS and what a container runtime does.",[
 ch("19-namespaces-the-kernel-feature-behind-containers.md",["GPUs inside containers","12. Other flavours of"])]),
("linux/08-performance-and-troubleshooting.md","ph-linux-08","Performance method and tools","8. Performance and tools",8,"The USE method, the 60-second checklist, drill-down, and the main observability tools: sar, perf, bpftrace.",[
 ch("23-performance-methodology-use-workload-characterisation-drill-down.md",["13. AI-specific measures of efficiency","The USE table for a GPU server","9. Scalability, modelling and queueing","10. Capacity planning","11. Statistics you must get right","12. Visualisation and monitoring","14. Two worked case studies"]),
 ch("24-observability-tools-perf-ftrace-bpf-and-bpftrace.md",["3. Observability sources","5. Observing the observability","perf probe","perf sched, mem","perf in AI workflows","### Documentation","7. Ftrace","9. Joining the host tools","11. Worked examples"])]),
("linux/09-modules-and-sysctl.md","ph-linux-09","Kernel modules and sysctl","9. Modules and sysctl",9,"Kernel modules, DKMS, and how sysctl parameters are read, set and made persistent.",[
 ch("22-kernel-modules-dkms-and-sysctl-tuning-for-gpu-nodes.md",["Why large fleets avoid compiling","4. The NVIDIA driver stack","5. Module signing","Parameters that matter on GPU/HPC nodes","7. Troubleshooting flow"])]),
("linux/10-shell-text-and-ssh.md","ph-linux-10","The command line, text tools and SSH","10. Shell, text tools, SSH",10,"Shell basics, redirection and pipes, grep, sed, awk, find and xargs, and working remotely with SSH.",[
 ch("02-the-command-line-shells-commands-pipes-and-redirection.md",["11. Mac or Linux","12. Daily patterns for AI and HPC","Reading a man page without getting lost"]),
 ch("04-text-processing-essentials-grep-sed-awk-find-xargs-sort.md",["10. Recipes for AI and HPC work"]),
 ch("05-working-remotely-ssh-keys-file-transfer-tmux-and-editors.md",["7. Editors: enough to survive anywhere","6. Running commands on many nodes","8. Out-of-band access","Network filesystems: an introduction"])]),
]
spec=[{"out":o,"id":i,"title":t,"label":lb,"pos":pos,"desc":d,"chapters":c} for (o,i,t,lb,pos,d,c) in files]
json.dump(spec,open('spec_linux.json','w'),indent=1)
