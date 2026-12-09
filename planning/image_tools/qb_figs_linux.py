import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# L1 receive path
s=Svg(1500,980,'Linux: how a received packet travels through the host and kernel')
s.text(60,95,'RECEIVE PATH (packet arrives from the wire)',size=26,bold=True,fill='#2b6cb0')
steps=[('NIC','DMA packet into\nring buffer','grey'),('IRQ + NAPI','softirq polls the\nring (net_rx_action)','blue'),('XDP / driver','optional early drop,\nredirect (fast path)','purple'),
 ('sk_buff','kernel packet object\nGRO merges segments','blue'),('tc ingress','qdisc/eBPF hooks','orange')]
x=40
for i,(a,b,c) in enumerate(steps):
    s.box(x,120,250,120,[a]+b.split('\n'),c,size=21,bold_first=True)
    if i<4: s.arrow(x+250,180,x+290,180)
    x+=290
s.arrow(1350,240,1350,300)
s.box(1090,300,360,90,['netfilter PREROUTING','raw, conntrack, mangle, nat (DNAT)'],'yellow',size=20,bold_first=True)
s.arrow(1090,345,830,345)
s.box(470,290,360,110,['ROUTING DECISION','is dst IP one of mine?','ip route / fib lookup'],'red',size=22,bold_first=True)
s.arrow(650,400,650,470,'mine')
s.arrow(470,345,300,345,'not mine')
s.box(60,290,240,110,['ip_forward=1?','yes: FORWARD','no: drop'],'orange',size=20,bold_first=True)
s.arrow(180,400,180,470)
s.box(60,470,240,150,['FORWARD chain','POSTROUTING','qdisc','TX out of NIC'],'orange',size=20,bold_first=True)
s.box(470,470,360,90,['netfilter INPUT','filter table (host firewall)'],'yellow',size=20,bold_first=True)
s.arrow(650,560,650,610)
s.box(470,610,360,100,['Protocol layer','TCP / UDP / ICMP lookup by','4-tuple -> socket'],'blue',size=20,bold_first=True)
s.arrow(650,710,650,760)
s.box(470,760,360,90,['socket receive buffer','epoll wakes the process'],'green',size=20,bold_first=True)
s.arrow(650,850,650,890)
s.box(470,890,360,70,'read() / recv() in user space','green',size=20)
s.text(880,520,'Where to look when it breaks:',size=24,bold=True)
for i,t in enumerate(['ethtool -S eth0   (rx_dropped, rx_missed_errors)','cat /proc/net/softnet_stat   (softirq drops)','nstat -az | grep -i drop   (kernel counters)','conntrack -S / conntrack -L   (table full?)','iptables -t raw -L -v   iptables -L INPUT -v','ip route get <dst>   (routing decision)','ss -tlnp   (is anything listening?)','tcpdump -i eth0 / -i any   (is it arriving?)']):
    s.text(870,560+i*40,t,size=19,mono=True)
s.save(O+'qb-linux-rx.svg')
# L2 transmit + forward
s=Svg(1500,760,'Linux: sending a packet and forwarding a packet')
s.text(60,95,'SEND (process -> wire)',size=26,bold=True,fill='#207448')
send=[('send()','syscall into kernel\ncopy to socket buf','green'),('TCP / UDP','segment, seq numbers,\ncongestion window','blue'),('IP layer','route lookup,\nsource address','red'),
 ('netfilter OUTPUT','then POSTROUTING\n(SNAT/MASQUERADE)','yellow'),('qdisc (tc)','queue, shape,\nfq_codel','orange'),('driver + NIC','DMA from ring,\nTSO/GSO offload','grey')]
x=30
for i,(a,b,c) in enumerate(send):
    s.box(x,120,215,130,[a]+b.split('\n'),c,size=19,bold_first=True)
    if i<5: s.arrow(x+215,185,x+240,185)
    x+=240
s.text(60,340,'FORWARD (router / Kubernetes node / NAT box)',size=26,bold=True,fill='#c2701a')
fw=[('RX','NIC + NAPI + XDP','grey'),('PREROUTING','conntrack, DNAT','yellow'),('route: not mine','ip_forward=1','red'),('FORWARD','filter rules\n(kube, docker, ufw)','yellow'),('POSTROUTING','SNAT / MASQUERADE','yellow'),('TX','qdisc + NIC','grey')]
x=30
for i,(a,b,c) in enumerate(fw):
    s.box(x,370,215,120,[a]+b.split('\n'),c,size=19,bold_first=True)
    if i<5: s.arrow(x+215,430,x+240,430)
    x+=240
s.box(30,540,690,170,['Rules to remember','Same ethernet segment: ARP resolves next-hop MAC.','Different subnet: packet goes to the default gateway MAC,','the destination IP stays the final target.'],'blue',size=21,bold_first=True,anchor='start')
s.box(760,540,710,170,['Cheat list','sysctl net.ipv4.ip_forward   (router on/off)','conntrack -L   (NAT state)   ip neigh   (ARP table)','ip -s link   (errors, drops)   tc -s qdisc   (queue drops)'],'grey',size=21,bold_first=True,anchor='start')
s.save(O+'qb-linux-tx-fwd.svg')
# L3 troubleshooting
s=Svg(1500,900,'Linux troubleshooting: 60 seconds, then follow the resource')
s.box(500,80,500,90,['Symptom: slow, hung, or failing','Start with uptime, dmesg -T | tail, journalctl -p err -b'],'red',size=21,bold_first=True)
cols=[('CPU','blue',['top / htop  (us sy wa st)','mpstat -P ALL 1','pidstat 1','load > cores = CPU bound','high sy = kernel / syscalls','high st = noisy neighbour (VM)','cpu.stat nr_throttled']),
('MEMORY','green',['free -h  (look at available)','vmstat 1  (si/so = swapping)','dmesg | grep -i oom','ps aux --sort=-%mem | head','/proc/PID/status  VmRSS','OOM kill = exit code 137','memory.events (cgroup)']),
('DISK','orange',['df -h   df -i  (inodes!)','iostat -x 1  (await, %util)','iotop / pidstat -d','lsof +L1  (deleted but open)','dmesg  (I/O errors, ext4/xfs)','mount: read-only after errors','smartctl -a /dev/sdX']),
('NETWORK','purple',['ip -br a   ip r   ip neigh','ss -tulpn   ss -s','ping, then curl -v, then mtr','dig / getent hosts  (DNS)','ethtool -S, ip -s link','nstat -az  (retransmits)','tcpdump -nn -i any host X'])]
x=30
for t,c,items in cols:
    s.box(x,260,350,70,t,c,size=26,bold_first=True)
    s.arrow(x+175,170,x+175,260) if False else None
    for i,it in enumerate(items): s.text(x+10,375+i*44,it,size=19,mono=True)
    x+=365
s.arrow(750,170,750,215);s.text(780,200,'which resource is saturated?',size=20,fill='#4a5560')
s.box(30,720,1440,140,['Method: Utilisation, Saturation, Errors for every resource (USE).  Then find the process (ps, pidstat, lsof, strace -p PID -f).','Then read the logs (journalctl -u svc -S "10 min ago", dmesg -T). Change one thing at a time. Write down what you saw.','Exit codes: 1 generic, 2 misuse, 126 not executable, 127 not found, 128+N killed by signal N (137 = SIGKILL, 143 = SIGTERM, 139 = SIGSEGV).'],'grey',size=19,anchor='start')
s.save(O+'qb-linux-troubleshoot.svg')
# L4 container = ns + cgroups
s=Svg(1500,820,'What a container really is: namespaces + cgroups + a root filesystem')
s.box(520,80,460,90,['One normal Linux process','started by runc with isolation turned on'],'blue',size=22,bold_first=True)
ns=[('pid','own PID 1,\nsees only its tree'),('net','own interfaces,\nroutes, iptables'),('mnt','own mounts and\nroot filesystem'),('uts','own hostname'),('ipc','own shm / queues'),('user','root inside =\nunprivileged outside'),('cgroup','own cgroup view')]
s.text(40,230,'NAMESPACES = what the process can SEE',size=26,bold=True,fill='#6b46c1')
x=30
for n,d in ns:
    s.box(x,255,200,110,[n]+d.split('\n'),'purple',size=19,bold_first=True);x+=205
s.text(40,420,'CGROUPS v2 = what the process can USE',size=26,bold=True,fill='#c2701a')
cg=[('cpu.max','quota/period\nthrottling'),('cpu.weight','relative share'),('memory.max','hard limit,\nOOM kill'),('memory.high','soft limit,\nreclaim'),('io.max','disk bandwidth'),('pids.max','fork-bomb guard')]
x=30
for n,d in cg:
    s.box(x,445,235,110,[n]+d.split('\n'),'orange',size=19,bold_first=True,mono=False);x+=242
s.text(40,610,'ROOTFS + SECURITY',size=26,bold=True,fill='#207448')
rs=[('OverlayFS','read-only image layers +\nwritable layer on top'),('capabilities','drop root powers\n(NET_ADMIN etc.)'),('seccomp','allow-list of syscalls'),('AppArmor / SELinux','mandatory access control')]
x=30
for n,d in rs:
    s.box(x,635,355,110,[n]+d.split('\n'),'green',size=19,bold_first=True);x+=362
s.text(40,790,'Inspect: lsns, ls -l /proc/PID/ns, nsenter -t PID -n ip a, systemd-cgls, cat /sys/fs/cgroup/<path>/memory.max',size=19,mono=True)
s.save(O+'qb-linux-container.svg')
# L5 boot
s=Svg(1500,560,'Linux boot, step by step (and where each stage fails)')
st=[('Firmware','UEFI/BIOS, POST,\nfind boot device','grey','no boot device'),('Bootloader','GRUB loads kernel\n+ initramfs','orange','grub rescue>'),('Kernel','decompress, init CPU,\nmemory, drivers','blue','kernel panic'),('initramfs','tiny root fs, loads\ndisk drivers, finds /','purple','cannot find root'),('systemd (PID 1)','mounts, targets,\nstarts services','green','emergency shell'),('Login / services','multi-user.target\nssh, kubelet...','green','unit failed')]
x=25
for i,(a,b,c,f) in enumerate(st):
    s.box(x,90,225,150,[a]+b.split('\n'),c,size=19,bold_first=True)
    s.box(x,305,225,70,f,'red',size=18,mono=True)
    if i<5: s.arrow(x+225,165,x+240,165)
    x+=240
s.text(40,270,'Typical failure at each stage:',size=20,fill='#4a5560')
s.box(30,410,1440,120,['Debug: journalctl -b -1 (previous boot), systemctl --failed, systemd-analyze blame, dmesg -T, cat /proc/cmdline.','Rescue: boot to rescue/emergency target, remount rw (mount -o remount,rw /), fix /etc/fstab, regenerate initramfs (update-initramfs -u / dracut -f), grub-install.'],'grey',size=19,anchor='start')
s.save(O+'qb-linux-boot.svg')
