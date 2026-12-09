import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# process lifecycle
s=Svg(1500,900,'Processes: how they start, run, wait and die')
st=[('Shell','you type a command','grey'),('fork()','copy of the shell\n(new PID)','blue'),('exec()','child loads the\nnew program','orange'),('Running','uses CPU,\nreads files, sockets','green'),('exit()','status code\n(0 = ok)','red'),('wait()','parent collects\nthe status','purple')]
x=25
for i,(a,b,c) in enumerate(st):
    s.box(x,90,225,130,[a]+b.split('\n'),c,size=19,bold_first=True)
    if i<5: s.arrow(x+225,155,x+240,155)
    x+=240
s.text(40,265,'Process states (ps / top, STAT column)',size=24,bold=True,fill='#2b6cb0')
sts=[('R','running or ready\nto run','green'),('S','sleeping, waiting\n(can be woken)','blue'),('D','uninterruptible wait,\nusually disk; cannot\nbe killed','orange'),('T','stopped\n(Ctrl-Z, SIGSTOP)','grey'),('Z','zombie: finished,\nparent has not\ncalled wait()','red')]
x=30
for a,b,c in sts:
    s.box(x,290,275,120,[a]+b.split('\n'),c,size=19,bold_first=True);x+=288
s.text(40,455,'Signals: a message to a process',size=24,bold=True,fill='#c2701a')
sg=[('SIGTERM 15','please stop\n(can clean up)','green'),('SIGKILL 9','stop now\n(cannot be caught)','red'),('SIGHUP 1','reload config /\nterminal closed','blue'),('SIGINT 2','Ctrl-C','orange'),('SIGSTOP / CONT','pause / resume','grey')]
x=30
for a,b,c in sg:
    s.box(x,480,275,110,[a]+b.split('\n'),c,size=19,bold_first=True);x+=288
s.box(30,630,1440,250,['In simple words: a program is a recipe; a process is someone cooking it. fork() clones the cook, exec() hands the clone a different recipe, wait() is the parent checking the dish is finished.','Exit code = 128 + signal number when killed: 137 = SIGKILL, 143 = SIGTERM, 139 = segfault.','Everything about a process lives in /proc/PID: status, cmdline, fd/ (open files), limits, maps, cgroup, ns/.','Tools: ps -ef, ps aux --sort=-%mem, top / htop, pstree -p, lsof -p PID, strace -p PID, kill -TERM PID, pkill name, nice / renice (priority), jobs / bg / fg.','Zombie cleanup: fix or restart the PARENT. In containers PID 1 must reap children (tini / --init).','Orphan: parent died; PID 1 adopts it.   Daemon: long-running background service, usually managed by systemd.'],'grey',size=17,anchor='start')
s.save(O+'qb-linux-process.svg')
# memory
s=Svg(1500,880,'Memory: virtual addresses, RAM, page cache, swap and the OOM killer')
s.box(30,90,330,130,['Process','sees its own big private','address space'],'blue',size=19,bold_first=True)
s.arrow(360,155,430,155)
s.box(430,90,330,130,['Kernel (MMU)','maps virtual pages to','physical RAM on demand'],'orange',size=19,bold_first=True)
s.arrow(760,155,830,155)
s.box(830,90,640,130,['Physical RAM is used for','1. process memory (anonymous: heap, stack)   2. page cache (file data)','3. kernel memory (slab, buffers)   4. free'],'green',size=18,bold_first=True)
s.arrow(1150,220,1150,280,'memory short?')
s.box(830,280,310,120,['Reclaim first','drop page cache (cheap),','write back dirty pages'],'yellow',size=18,bold_first=True)
s.box(1160,280,310,120,['Then swap','push idle anonymous pages','to disk (slow)'],'orange',size=18,bold_first=True)
s.arrow(985,400,985,450);s.arrow(1315,400,1315,450)
s.box(830,450,640,110,['Still no memory: OOM killer','picks a process by oom_score and sends SIGKILL','(exit 137; dmesg: "Out of memory: Killed process")'],'red',size=18,bold_first=True)
s.box(30,280,760,280,['Read free -h correctly','total: all RAM','used: process memory (not cache)','buff/cache: file cache, reclaimable: this is GOOD','available: what a new program can get without swapping','free: unused (small is normal on a healthy box)','','swap used + vmstat si/so > 0 for long = real memory pressure'],'grey',size=18,bold_first=True,anchor='start')
s.box(30,600,1440,250,['In simple words: virtual memory is a hotel booking; the kernel hands out real rooms (RAM) only when a guest arrives.','The page cache is the kernel using empty rooms to keep recently read files handy.','VSZ = reserved addresses, RSS = actually in RAM. Big VSZ alone is not a leak.','Containers: limits.memory becomes cgroup memory.max. Over it, the container gets OOM-killed (OOMKilled, exit 137) without the whole node being affected.','Tools: free -h, vmstat 1 (si/so), top (RES), ps aux --sort=-%mem, /proc/meminfo, /proc/PID/status (VmRSS), smem, dmesg -T | grep -i oom, slabtop.','Leak signs: RSS of one process grows without bound; check with pmap -x PID or heap profilers (valgrind, tracemalloc for Python).','NUMA: on 2-socket servers memory near the CPU is faster (numactl --hardware). Huge pages (2 MB) reduce page-table overhead for big databases and GPU workloads.'],'blue',size=17,anchor='start')
s.save(O+'qb-linux-memory.svg')
# filesystem + permissions
s=Svg(1500,960,'Files: path, inode, data blocks, links and permissions')
s.box(30,90,300,110,['/var/log/app.log','a path (a name)'],'blue',size=19,bold_first=True)
s.arrow(330,145,400,145)
s.box(400,90,330,110,['inode 12345','owner, group, mode,','size, times, block pointers'],'orange',size=18,bold_first=True)
s.arrow(730,145,800,145)
s.box(800,90,330,110,['data blocks','the actual bytes on disk'],'green',size=19,bold_first=True)
s.box(1160,90,310,110,['Note','the name is NOT in the inode:','it lives in the directory'],'grey',size=17,bold_first=True)
s.text(40,245,'ls -l  and the mode bits',size=24,bold=True,fill='#2b6cb0')
s.box(30,270,720,150,['-rwxr-x---  1  alice  ops  4096  Dec 9  deploy.sh','type | owner rwx | group r-x | others ---','rwx = 4+2+1.  rwxr-x--- = 750.  chmod 750 deploy.sh','chown alice:ops deploy.sh   (first char: - file, d dir, l symlink)'],'white',size=17,mono=True,bold_first=False,anchor='start')
s.box(780,270,690,150,['Directory permissions','r = list names, w = create/delete entries, x = enter (cd, access files)','setuid = run as owner, setgid = inherit group,','sticky (/tmp) = only the owner may delete','umask 022 means new files are 644, new dirs 755'],'yellow',size=17,bold_first=True,anchor='start')
s.text(40,465,'Links',size=24,bold=True,fill='#c2701a')
s.box(30,490,720,130,['Hard link: another name for the SAME inode','same filesystem only; file survives until every name is gone','ln file hard'],'green',size=17,bold_first=True,anchor='start')
s.box(780,490,690,130,['Symbolic link: a tiny file holding a path','can cross filesystems; breaks (dangles) if the target moves','ln -s /real/path link'],'purple',size=17,bold_first=True,anchor='start')
s.box(30,650,1440,280,['"No space left" but df shows free space? Check inodes: df -i (millions of tiny files), deleted-but-open files: lsof +L1, quotas, a read-only remount (dmesg).','df -h = filesystem usage; du -sh * = what is large; lsblk / blkid = devices and UUIDs; findmnt, mount = what is mounted; /etc/fstab = mounts at boot (use nofail for optional disks).','Layers: disk -> partition (GPT) -> optional LVM/RAID -> filesystem (mkfs ext4/xfs) -> mount point.','Everything is a file: devices in /dev, process info in /proc, kernel settings in /sys; sockets and pipes are files too (descriptors).','Descriptors: 0 stdin, 1 stdout, 2 stderr.   cmd > out 2>&1   redirects both.   cmd | cmd2 pipes output to input.   Open-file limit: ulimit -n, /proc/PID/limits.','In simple words: the inode is the file\'s ID card, the directory is a phone book that maps names to ID cards, and the data blocks are the storage room.','Find things: find / -name x -mtime -1;  grep -rn text dir;  locate;  ls -lh;  stat file;  file name.'],'grey',size=16,anchor='start')
s.save(O+'qb-linux-files.svg')
# systemd and users/logs
s=Svg(1500,900,'systemd: how a service is defined, started and observed')
s.box(30,90,640,340,['/etc/systemd/system/myapp.service','','[Unit]','Description=My app','After=network-online.target','Wants=network-online.target','','[Service]','User=app','ExecStart=/usr/bin/myapp --port 8080','Restart=on-failure','RestartSec=5','LimitNOFILE=65536','','[Install]','WantedBy=multi-user.target'],'white',size=14,mono=True,anchor='start')
s.box(700,90,770,150,['Sections','[Unit] what and in which order (After= sets order, Wants= soft dependency, Requires= hard)','[Service] how to run it (ExecStart, User, Restart, limits, environment)','[Install] which target pulls it in on boot (enable)'],'blue',size=16,bold_first=True,anchor='start')
s.box(700,260,770,160,['Commands','systemctl daemon-reload     (after editing a unit file)','systemctl enable --now myapp     start now and at boot','systemctl status|restart|stop myapp     systemctl is-active|is-enabled','systemctl --failed     systemctl list-timers     systemctl edit myapp (drop-in)'],'green',size=16,bold_first=True,anchor='start')
s.text(40,465,'Where to read what happened',size=24,bold=True,fill='#c2701a')
s.box(30,490,720,150,['journalctl -u myapp -f          follow the service','journalctl -u myapp --since "1 hour ago" -p err','journalctl -b -1          previous boot','dmesg -T | tail          kernel messages (OOM, disk, NIC)'],'orange',size=16,mono=True,anchor='start')
s.box(780,490,690,150,['Logs live in the journal and /var/log (syslog, auth.log).','logrotate rotates files so disks do not fill.','Time matters: chrony / timedatectl keep clocks right;','wrong time breaks TLS, Kerberos, log correlation.'],'yellow',size=16,bold_first=True,anchor='start')
s.box(30,670,1440,210,['Service will not start: systemctl status (exit code) -> journalctl -u (error text) -> run the ExecStart command by hand as that user -> check paths, permissions, ports in use (ss -tlnp), missing env.','Restart loop "start request repeated too quickly": fix the cause, then systemctl reset-failed.   Cron vs timer: timers are units with logs and Persistent=true; cron is simpler (crontab -e).','Users: useradd / usermod -aG / passwd; sudo -l shows what you may run; /etc/passwd, /etc/group, /etc/sudoers (edit with visudo).   SSH: keys in ~/.ssh, authorized_keys 600, ~/.ssh 700.','In simple words: systemd is the building manager: it starts every service in the right order, restarts the ones that fall over, and writes everything down in the journal.'],'grey',size=16,anchor='start')
s.save(O+'qb-linux-systemd.svg')
