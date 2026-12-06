import json
N='part-02-networking/'
def ch(f,drop=()): return {"file":N+f,"drop":list(drop)}
files=[
("networking/01-how-networks-work.md","ph-net-01","How networks work: a packet's journey and the layers","1. Packet journey and layers",1,"What happens when you curl a URL end to end, and the layered model, encapsulation and the planes of a network.",[
 ch("01-what-happens-when-you-curl-a-url-a-packet-s-journey-end-to-end.md",["The same journey in AI infrastructure"]),
 ch("02-how-networks-work-layers-encapsulation-the-tcp-ip-model.md",["Taming complexity","AI fabrics in the model","Circuit switching","Fixed versus variable length frames","A note on the OSI model","Quality of service"])]),
("networking/02-ethernet-ip-and-routing.md","ph-net-02","Ethernet, IP addressing and host routing","2. Ethernet, IP and routing",2,"Frames, MAC addresses, switching, ARP, subnetting, IPv6 basics, the routing table and multi-homed hosts.",[
 ch("03-ethernet-and-l2-frames-mac-addresses-switching-arp-and-ndp.md",["Physical layers, media and optics","Switching modes and latency","Inside a network device","Wi-Fi (802.11) in contrast","Connecting Wi-Fi from the command line","AI fabrics at layer 2"]),
 ch("04-ip-addressing-subnetting-and-cidr-ipv4-and-ipv6-with-practice.md",["Number systems you need","Address planning for AI clusters","GCP/VPC notes","Rail-optimised and L3-to-the-host","A worked cluster plan"]),
 ch("05-routing-on-a-host-routing-tables-default-gateways-and-forwarding.md",["Case study: a GPU server with six networks","IPv6 routing on a host"])]),
("networking/03-tcp-udp-icmp-and-diagnostic-tools.md","ph-net-03","TCP, UDP, ICMP, MTU and the diagnostic tools","3. TCP, UDP, ICMP, tools",3,"TCP handshake, windows and congestion control, UDP, ICMP, ping, traceroute and mtr, and MTU problems.",[
 ch("06-tcp-in-depth-handshake-windows-congestion-control-retransmission.md",["Transport models: DoD, OSI, RINA","TCP and AI workloads","QUIC and where TCP is going","Well-known ports and /etc/services"]),
 ch("07-udp-icmp-and-the-diagnostic-tools-ping-traceroute-mtr.md",["Jumbo frames for AI clusters"])]),
("networking/04-dns-dhcp-nat-http-tls.md","ph-net-04","DNS, DHCP, NAT, HTTP and TLS","4. DNS, DHCP, NAT, TLS",4,"How DNS resolution works and fails, DHCP, NAT and PAT, HTTP basics, TLS and certificates.",[
 ch("08-dns-in-depth-resolution-records-resolvers-and-caching.md",["DNS in HPC and AI clusters","Security: DNSSEC","Running your own DNS"]),
 ch("09-dhcp-nat-and-pat.md",["PXE boot of bare-metal","Routers that run Linux","NAT and the fabric"]),
 ch("10-http-tls-and-pki-basics.md",["Generating certificates","TLS and PKI in Kubernetes and AI platforms"])]),
("networking/05-datacenter-fabric-and-load-balancing.md","ph-net-05","Data-centre fabric, overlays and load balancing","5. Fabric and load balancing",5,"Leaf-spine design, oversubscription, failure domains, VXLAN overlays, and L4/L7 load balancing and ECMP.",[
 ch("18-data-center-topologies-clos-leaf-spine-oversubscription-failure-domain.md",["AI back-end designs: rails","Scheduled (cell-based) fabrics","Dragonfly, torus","Multi-planar scale-out","Inference data centres and the front-end","A design exercise and calculator","Network design patterns","Five-stage fabrics"]),
 ch("17-overlays-vxlan-and-evpn.md",["Segment routing and SD-WAN","FRR EVPN leaf","Overlays for AI clusters and containers","Complexity and virtualization","Route types","Behaviours that make EVPN practical","Common EVPN/VXLAN pitfalls"]),
 ch("20-load-balancing-l4-l7-ecmp-hashing-and-proxies.md",["L7 tools: HAProxy, nginx, Envoy","Load balancing for AI inference","L4 tools: IPVS"])]),
("networking/06-linux-networking.md","ph-net-06","Linux networking in practice","6. Linux networking",6,"Inspecting interfaces and counters, netfilter and conntrack, policy routing, bonding, MTU and tuning, namespaces and container networking, tcpdump.",[
 ch("22-linux-networking-inspecting-state-with-ip-ss-and-counters.md",["Dispatcher scripts","NetworkManager configuration and unmanaged","Remote procedure calls","Learning the socket interface","Unix domain sockets","Performance methodology","Observability tools in practice"]),
 ch("23-linux-networking-netfilter-nftables-conntrack-and-nat.md",["A router/NAT gateway ruleset","Performance notes for large nodes","iptables quick map"]),
 ch("24-linux-networking-policy-routing-bonding-mtu-nic-and-stack-tuning.md",["VRF on Linux","5.6 Busy polling","Beyond the kernel stack","fwmark-based and UID-based routing","Common PBR patterns in clusters"]),
 ch("25-linux-networking-namespaces-veth-bridges-and-container-networking.md",["Networking for GPU and HPC pods","Docker networking"]),
 ch("26-packet-capture-from-scratch-tcpdump-tshark-and-wireshark.md",["tshark and Wireshark","Decoding the protocols you meet in AI","Capturing at scale and in awkward places","BPF-based tracing for networking"])]),
("networking/07-troubleshooting-method.md","ph-net-07","Network troubleshooting method and case studies","7. Troubleshooting method",7,"A structured troubleshooting method, decision trees and real case studies.",[
 ch("30-network-troubleshooting-method-and-case-studies.md",["Case 8: PFC storm","Case 11: Asymmetric ECMP","Case 12: Multicast","Case 14: Silent corruption","AI-fabric symptoms","Case 6: BGP route dampening","Case 7: TCP checksum offload"])]),
]
spec=[{"out":o,"id":i,"title":t,"label":lb,"pos":pos,"desc":d,"chapters":c} for (o,i,t,lb,pos,d,c) in files]
json.dump(spec,open('spec_net.json','w'),indent=1)
