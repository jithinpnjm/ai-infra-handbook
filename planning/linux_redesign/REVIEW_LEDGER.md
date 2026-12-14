# Review ledger (decide at the end, after all volumes are written)

Rule from the owner: do NOT trim now. Build everything in full. Record here, per chapter, what looks over-covered or under-covered, then decide together at the end.

## Over-covered candidates (maybe optional or cut later)
- Ch1: legacy BIOS/MBR and GRUB device-name notation, ltrace, real-time policies, host-only vs generic initramfs, core-dump/kdump detail.

## Under-covered / possibly missing
- Ch1: container/Kubernetes-node view of OOM, exit codes, PID 1 (mostly belongs to K8s chapters; cross-check later).

## Known figure glitches (regenerate if wanted)
- Ch1 GRUB-prompt figure: "suppresses mboot messages".
- Ch1 /proc figure: stray "//proc/PID/stack".

## Chapter 2 (memory, CPU, cgroups)
- Figure glitches: scheduler figure labels two run queues "CPU2" and repeats the "Migration has a cost" box; "Observing CPUs" figure is very dense (17 panels, small text); memory-troubleshooting and CPU-troubleshooting figures were drawn from the ORIGINAL chapter (the new failure-modes sections are not in the repo yet), so they match the source, not every new case.
- Possible over-coverage: section 3 memory hardware, real-time scheduling classes, cgroups v1 detail.
- Verify against target K8s version: memory.high usually unset by default; kubelet failSwapOn default.
- Section numbering: CPU part gap at 11 filled with the new failure-modes section.

## Chapter 3 (files and storage)
- 18 figures in static/img/tr/linux-03/, all spell-checked by eye. Figure 17 (choosing/tuning) lists btrfs and ZFS with the same key-facts text.
- Over-coverage candidates: MBR/legacy partition detail, ext4 tuning knobs, ZFS/btrfs mentions, filesystem internals (block groups), fio detail.
- Under-coverage: Kubernetes PV/PVC and CSI view of storage (belongs in K8s volume); ephemeral-storage eviction.
- Text: some paragraph lead-ins were stripped by script; read once for odd sentences. Sample outputs are illustrative.

## Chapter 4 (devices and syscalls)
- Text only so far; figures in progress.
- Verify on real hardware: udevadm trigger --action=change /dev/nvidia0, nvidia-container-cli sample output, Secure Boot modprobe message.
- Over-coverage candidates: ltrace, ELF section-header detail, USB inventory.
- Ch4 figures: 12 in static/img/tr/linux-04/. Figure 11 (GPU device nodes) has a garbled small label in the lower diagram ("NVtime / Toolkit"); the top row is correct. Figures 11 and 12 were drawn from facts in the prompt (new sections not in the original Prelims chapter), so check them against the text once.
- Ch5 fig 05 (drop-ins and targets): step numbers start at 2 (no step 1) and continue 2..16 across both halves. Ch5 fig 01: 'Dependencies first, then parallel startup' wording is loose.

## Chapter 5/6 notes (added 2026-12-13)
- Ch5 agent uncertainties: DCGM unit names, fabricmanager/persistenced behaviour.
- Ch6 agent uncertainties: default /dev/nvidia* group and mode vary by distro; visudo/AVC/ausearch/exit-code-159 outputs written from memory; checkpoints 16-18 reference an outside book by title; four paragraphs open with bold term definitions.
- Ch6 figure 02-capabilities: heading typo "Capabillity" in "The Five Capabillity Sets" (regeneration did not take) - redo or accept.
- Ch7 agent uncertainties: awk memory line, Alpine 3.20 URLs, capsh/rootless unshare lines untested; K8s/containerd defaults from memory.
- Ch8 agent uncertainties: DCGM field IDs/units, Xid 13/43 wording, ftrace trigger syntax, sysbench/fio/stress-ng flags untested; 1.25 benchmarking is new content from main ch25.
- Ch6 fig 02 'Capabillity'; ch7 fig 09 'logs –previous' en-dash; ch8 fig 02 'Inform.ation' glitch. Ch8: more figures possible for ftrace, ss/lsof, sar, fio/benchmarking.
- Ch9 figs: 01 'mmod' should be rmmod; 02 'mpdates'; 03 'drivet' small typos.
- Net-01 agent: internal pointers like 'chapter 2.8' kept as-is; remap to plain wording at final pass. Ch11 fig 01 typo 'papendency'. Ch13 playbook uses 39 scenarios instead of 4 inline cases.

## Networking agents (net-01..03)
- net-01: internal 'chapter 2.x' pointers kept; some new facts from general knowledge (TLS1.3 record +1 byte, RoCE go-back-N wording, ICMP rate limit note); outputs illustrative.
- net-02: 2.4 checkpoint 1 wording changed ("nine valid mask octet values"); checkpoints 2.5 #8 and #13 still cite other books ("Networking and Kubernetes ch.2", "How Linux Works ch.9"); unverified: ICMP type 3 code 13, Netplan bond parameter names, rdisc6, dadfailed flag, arping -D exit code.
- net-03: new ss/tcpdump/nstat/conntrack/iperf3 commands written from memory, untested; checkpoint 2 cites a book chapter text replaced with plain wording; kept source numbers (2xMSL 60s, syn retries ~127s).
- net-01 fig 04 shows 100 B example payload vs chapter's 37 B example (labelled example).
- net-05 fig 02 shows 'GPU 6' twice on server B (label typo).

## 2026-12-13 additions
- k8s-01 fig 02: "kubectl get pods ~w" shows tilde instead of -w (image artefact).
- net-04..07 and K8s 1-6 agent uncertainties: new commands (etcdutl restore flags, kubeadm certs renew, crictl socket, tshark field names, nstat counters, resolvectl syntax, dig/delv DNSSEC) were written from memory and not run on a live system; version facts (resync 10h, node-monitor-grace-period, kube-proxy hash jumps, kernel 5.x notes, CVE ids) kept from source unverified; K8s-04 uses `--subresource=log` in new text but `logs` in checkpoint 17, make consistent; k8s-03 GPU networking/Flannel/Calico sections have no checkpoints; `nc -zvu` unreliable for UDP.
- k8s-02 fig 02 typo "untlerated" (should be tolerated); fig 05 typo "Endpoislice" (EndpointSlice). Regenerate if time.
- k8s-03 fig 01 typo 'lisener' (listener) in 'Kernel forwards packets' box
- k8s-05 fig 01 typo 'ProstFilter' (PostFilter)
- k8s-05 fig 04 resource-fit: garbled word near 'without requests ... LimitRange' warning box
- linux-13 fig 08 fstab: stray quote in 'fixed and tolerant')' label
- obs-01 fig 04 alertmanager: typo 'soneone' (someone)
- neb-05 fig 03 promql: minor garbled text in panel 7 right box
- k8s-08 fig 01 nfd-gfd: 'Silent misplacement' label slightly garbled (accepted)
