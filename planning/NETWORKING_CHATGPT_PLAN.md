# Networking prelim ChatGPT images plan (started 2026-12-01)
Same pipeline as Linux (see LINUX_CHATGPT_PROGRESS.md). Files in docs/prelim-handbook/networking/. Image names 60a.. onward in static/img/linux-prelims/ (shared folder).
Order (file | insert-under heading | topic):
01 | ### 1. The whole journey in one picture | 2.1 sections 1-3: journey, process/URL, name resolution
01 | ### 4. Step 2: the socket, the route and the source address | 2.1 sections 4-5: socket/route/source addr, IP to Ethernet ARP/NDP
01 | ### 6. Step 4: the switch, the router, NAT and the Internet | 2.1 sections 6-7: switch, router, NAT, TCP establishment
01 | ### 8. Step 6: TLS handshake (HTTPS) | 2.1 sections 8-10: TLS, HTTP, transfer/teardown
01 | ### 11. Timing: reading `curl -w` | 2.1 sections 11-12: curl -w timing, symptom to layer map
01 | ### 1. Two ways to build a network | 2.2 sections 1-2
01 | ### 3. Layered models | 2.2 sections 3-4: OSI/TCP-IP, encapsulation
01 | ### 7. Where the layers live: Linux and AI fabrics | 2.2 sections 7-8
02: 2.3 Ethernet (1-3, 5, 6, 7+10), 2.4 IP (2,3,4+5,6,7,8+10), 2.5 routing (1-2,3,4-5,6-8,10-11)
03: 2.6 TCP (1+3, 4, 5-6, 7, 8-9), 2.7 (1 UDP, 2-3 ICMP/ping, 4 traceroute, 5 MTU, 6-7)
04: 2.8 DNS (1-2, 3-4, 5-6, 10-11), 2.9 DHCP/NAT (1, 2-4, 6), 2.10 HTTP/TLS (1, 2-3, 4+6)
05: 2.18 (2-3, 10), 2.17 (1,3), 2.20 (1-2, 3-4, 7-10)
06: 2.22 (1-2, 3-4, 5+8), 2.23 (1-2, 3-6), 2.24 (1,3, 4, 5-6, 8-9), 2.25 (1-2, 4-5, 7), 2.26 (1-2, 7)
07: 2.30 (1-3, 4-6, 7)
Progress: see git log / grep linux-prelims in networking files.

## 2026-12-01: NETWORKING images complete (41 figures, ch01-07). Next: Kubernetes prelim (docs/prelim-handbook/kubernetes, 6 chapters). Same pipeline; /tmp/n.sh = dec+ins (ins.py takes networking/xx.md paths).
