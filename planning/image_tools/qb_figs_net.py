import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# N1 packet across subnets
s=Svg(1500,640,'What changes and what stays the same as a packet crosses a router')
hosts=[('Host A','10.0.1.10\nMAC aa:aa','blue',40),('Router','eth0 10.0.1.1 MAC r1\neth1 10.0.2.1 MAC r2','orange',560),('Host B','10.0.2.20\nMAC bb:bb','green',1160)]
for n,d,c,x in hosts: s.box(x,90,300,130,[n]+d.split('\n'),c,size=21,bold_first=True)
s.arrow(340,155,560,155);s.arrow(860,155,1160,155)
s.box(40,290,620,140,['Frame 1 (A to router)','src MAC aa:aa   dst MAC r1','src IP 10.0.1.10   dst IP 10.0.2.20','TTL 64'],'blue',size=20,bold_first=True,anchor='start')
s.box(820,290,640,140,['Frame 2 (router to B)','src MAC r2   dst MAC bb:bb   (changed)','src IP 10.0.1.10   dst IP 10.0.2.20  (same)','TTL 63  (decremented)'],'green',size=20,bold_first=True,anchor='start')
s.arrow(660,360,820,360,'router rewrites L2')
s.box(40,470,1420,140,['Rules: MAC addresses change at every hop; IP addresses stay end to end (unless NAT rewrites them).','A host sends to its default gateway MAC when the destination is off-subnet (ARP for the gateway IP).','Router: lookup longest-prefix match, decrement TTL, ARP for next hop, send. TTL 0 -> ICMP Time Exceeded (this is how traceroute works).'],'grey',size=19,anchor='start')
s.save(O+'qb-net-hops.svg')
# N2 TCP
s=Svg(1500,860,'TCP: connection setup, teardown and the states you see in ss')
s.text(180,110,'Client',size=28,bold=True);s.text(1120,110,'Server',size=28,bold=True)
ys=[160,260,360]
labs=[('SYN  seq=x',True),('SYN+ACK  seq=y ack=x+1',False),('ACK  ack=y+1',True)]
for y,(l,r) in zip(ys,labs):
    if r: s.arrow(250,y,1100,y+50);
    else: s.arrow(1100,y,250,y+50)
    s.text(675,y+(10 if r else 12),l,size=20,anchor='middle',fill='#2b6cb0')
s.text(40,215,'SYN_SENT',size=19,mono=True);s.text(40,415,'ESTABLISHED',size=19,mono=True);s.text(1180,215,'SYN_RCVD',size=19,mono=True)
s.text(1180,410,'ESTABLISHED',size=19,mono=True)
s.text(60,500,'Close:  FIN -> ACK, then FIN -> ACK (each side closes its own half).',size=21)
st=[('FIN_WAIT_1/2','closer, waiting','blue'),('TIME_WAIT','closer waits 2xMSL (60s);\nmany = short connections, normal','orange'),('CLOSE_WAIT','peer closed, WE did not\nclose(): application bug','red'),('LISTEN','server socket ready','green')]
x=40
for a,b,c in st:
    s.box(x,540,345,120,[a]+b.split('\n'),c,size=19,bold_first=True,mono=False);x+=358
s.box(40,700,1420,130,['Symptoms: SYN_SENT forever = no answer (firewall drop / wrong IP).  Connection refused = host up, nothing listening (RST).','Many SYN_RECV = SYN flood or backlog full.  Retransmits (nstat TcpRetransSegs) = loss or congestion.  Resets = app crash or middlebox.','Tools: ss -tan state established | wc -l,  ss -ti (rtt, cwnd),  tcpdump -nn "tcp[tcpflags] & (tcp-syn|tcp-rst) != 0"'],'grey',size=19,anchor='start')
s.save(O+'qb-net-tcp.svg')
# N3 DNS
s=Svg(1500,700,'DNS: what happens when you resolve api.example.com')
s.box(40,110,230,100,['App','getaddrinfo()'],'blue',size=20,bold_first=True)
s.arrow(270,160,340,160)
s.box(340,110,260,100,['/etc/nsswitch.conf','files, then dns'],'grey',size=19,bold_first=True)
s.arrow(600,160,670,160)
s.box(670,110,260,100,['/etc/hosts + cache','systemd-resolved'],'purple',size=19,bold_first=True)
s.arrow(930,160,1000,160,'miss')
s.box(1000,110,260,100,['Resolver','/etc/resolv.conf'],'orange',size=19,bold_first=True)
s.arrow(1130,210,1130,250)
s.box(900,250,230,100,['Root (.)','who has .com?'],'red',size=19,bold_first=True)
s.arrow(900,300,870,300)
s.box(640,250,230,100,['TLD (.com)','who has example.com?'],'red',size=19,bold_first=True)
s.arrow(640,300,610,300)
s.box(380,250,230,100,['Authoritative','A 203.0.113.9 TTL 300'],'green',size=19,bold_first=True)
s.text(40,290,'recursive resolver asks',size=20,fill='#4a5560');s.text(40,320,'each tier, caches the answer',size=20,fill='#4a5560')
s.box(40,450,1420,210,['Debug ladder:  getent hosts name (what the app sees)  ->  dig name (what DNS says)  ->  dig @8.8.8.8 name (bypass local resolver)','dig +trace name (walk from the root)   resolvectl status   cat /etc/resolv.conf','NXDOMAIN = name does not exist.  SERVFAIL = upstream broken.  Timeout = resolver unreachable (UDP/TCP 53 blocked).','Kubernetes: pods use CoreDNS at the kube-dns ClusterIP;  search path svc.cluster.local with ndots:5 causes extra lookups.','Common bug: wrong search domain, stale TTL cache, IPv6 AAAA answer slow, /etc/resolv.conf overwritten.'],'grey',size=19,anchor='start')
s.save(O+'qb-net-dns.svg')
# N4 troubleshooting ladder
s=Svg(1500,860,'Network troubleshooting ladder: bottom up, one layer at a time')
lad=[('L1/L2 link','ip -br link   ethtool eth0   (link up? speed? errors?)','grey','cable, NIC, switch port, VLAN, duplex'),
('L2 neighbour','ip neigh   arping -I eth0 GW','blue','ARP FAILED = wrong VLAN / subnet / cable'),
('L3 IP + route','ip -br a   ip route   ip route get DST','green','no default route, wrong mask, overlapping subnets'),
('L3 reachability','ping GW, ping DST, mtr DST, tracepath (MTU)','orange','ICMP blocked is NOT proof of failure'),
('L4 port','ss -tlnp (server)   nc -vz host port   curl -v','purple','refused = no listener, timeout = firewall/drop'),
('Firewall / NAT','iptables -S   nft list ruleset   conntrack -L','red','DROP rules, rp_filter, conntrack full'),
('L7 app','curl -v --resolve   openssl s_client   dig','yellow','TLS cert, SNI, HTTP status, DNS name')]
y=90
for a,b,c,d in lad:
    s.box(30,y,260,90,a,c,size=21,bold_first=True)
    s.box(300,y,640,90,b,'white',size=19,mono=True)
    s.box(950,y,520,90,d,c,size=19)
    y+=105
s.text(40,845,'Capture: tcpdump -nn -i any "host A and port 443" -w cap.pcap   then look for SYN without SYN-ACK, RST, retransmits, ICMP unreachable.',size=18)
s.save(O+'qb-net-ladder.svg')
