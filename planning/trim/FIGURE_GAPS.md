# Figure gap audit (2026-12-14) — owner order: K8s, then Linux + Networking revisit, then Observability + Nebius, GPU last

Method: ChatGPT reads the pushed chapter (troubleshooting-round path), one concept per image, ~6 per batch. Insert with /tmp/imgrx/ins.py (recreate from memory file notes if /tmp cleared). Do not edit a chapter while a trim agent is on it.

## K8s gaps (batch 1 sent: NetworkPolicy x2, Service debug tree, Service types/traffic policy, DNS debug tree, pod-networking debug)
- Batch 2: scheduling x4 (taints/tolerations/affinity/nodeSelector; resource fit + requests vs allocatable + ResourceQuota/LimitRange; priority + preemption; Pending debug flow), autoscaling x2 (HPA algorithm + stuck HPA; cluster autoscaler + GPU nodes).
- Batch 3: probes (liveness/readiness/startup) 5.9; K8s7 bring-up troubleshooting tree; K8s7 node lifecycle (cordon/drain/replace); 5.25 GPU node drain + taints; 5.19 node lifecycle/day-2; 5.22 crictl/nsenter node toolkit.
- Maybe: K8s1 none; K8s2 pod-phase figures ok; K8s4 ServiceAccount token flow.

## Linux/Networking revisit (check each part with 0-1 figures and 4k+ words)
- linux/07 1.20 console practice (0 figs; dropped lab-roadmap fig), linux/08 1.25 benchmarking (0), linux/12 shell scripting (1 fig for 8.4k words), linux/13 playbook sections 4-6 (0), linux/11 packages (5 ok).
- Dropped by trim (could regenerate): linux-03 17-choosing-tuning, linux-03 15-finding-slow-storage, linux-04 07-address-space, linux-07 12-lab-roadmap.
- networking/05 2.17 overlays (0 figs), networking/06 2.24 (0), 2.26 packet capture (0), networking/04 DHCP/NAT ok, networking/01 ok.
- linux/10 1.9..10.3 SSH 8.5k words with 2 figs.

## Observability (0 figs): 01 parts 1-4 + console; 02 parts 1-5.
## Nebius (0 figs): 01-06 — console-round flows, triage method, post-mortem template, on-call.
## GPU last: gaps in 6.3 Fabric Manager (0), 6.5/6.6 scenarios (0), 6.8 GFD (0), 6.11 topology manager (0), Slurm 6.14-6.16 (0), 6.20-6.21 Kueue/JobSet (0), 6.23 RDMA (0), 6.29 nccl-tests, 6.31 GPUDirect, 6.32 playbook, 6.33 Multus, 6.34 Network Operator, 6.25/6.26, 6.28 UFM.
