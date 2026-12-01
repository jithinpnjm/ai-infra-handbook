# Linux ChatGPT images: progress (2026-11-30)
Done + inserted (static/img/linux-prelims/): 01 boot stages, 02 processes, 03 firmware, 04 grub, 05 systemd, 06 kernel, 07 initramfs, 08 boot-troubleshooting, 09 process-monitoring, 10 job-control, 11 memory-overview, 12 oom-killer.
In flight in browser tabs: 13 numa-hugepages (tab-1), 14 cpu-scheduler (seed). Next: 15 cgroups, then 16.. in LINUX_CHATGPT_PROMPTS.md order.
Old Gemini images removed where covered: chapter 01 (all 4), chapter 02 (memory one). Still present: pre-linux-cpu-cgroups in 02 (remove when 14/15 land), and Gemini images in chapters 03-10.
Method: ChatGPT in browser pane, ONE prompt per tab, clear draft first (shared draft), send via aria-label Send, grab img naturalWidth>1000 via canvas JPEG, decode with regex on 'base64,'. Insert with /tmp/ins.py-style script (copy to static/img/linux-prelims, add ![](/img/linux-prelims/NAME) + *Figure:* caption after heading). Duplicate chats from the first merged-prompt mix-up (6b0d98a4..., 6b0d98a8...) are duplicates; ignore.
Tip: tell ChatGPT the repo section path (it has repo access).

## Update (evening 2026-11-30)
Inserted so far: 01-19, 21, 22 (13 numa, 14 cpu-sched, 15 cgroups, 16 links/inodes, 17 disks, 18 mount/lvm, 19 fsck+raid, 21 disk perf, 22 udev). Gemini images removed in ch 01, 02, and most of 03/04 where covered (kept: pre-linux-fs-layout in 03, pre-linux-elf* in 04 until ELF image lands; Gemini images in 05-10 untouched).
In flight: seed = ELF/syscalls (04), tab-1 = journald/time/cron (05), tab-2 = users/permissions (06), tab-3 = shell/text tools (10).
Owner asked (late): ch01 lacks images for Signals (### 4), Shell job control (### 5), Limits (### 7), First resource monitoring (### 8), What a process is (### 2). Queue: dedicated Signals image under '### 4. Signals'; resource-monitoring image under '### 8. First resource monitoring'; then ch02 gaps (CPU basics, Observing CPUs), ch06 (PAM/capabilities/seccomp), ch07 namespaces, ch08 USE method + perf/BPF, ch09 modules/sysctl, ch10 SSH.

## Tab map (9 tabs; cap reached) 2026-11-30 late
seed=ch04 ELF/syscalls(### 3/4 of 04); tab-1=ch05 journald/time/cron; tab-3=ch10 shell/text tools; tab-4=ch01 What a process(### 2); tab-5=ch01 Signals(### 4); tab-6=ch01 First resource monitoring(### 8); tab-7=ch01 init PID1(### 6); tab-8=ch02 virtual memory+hardware(### 2,3); tab-2=ch02 observing memory+tuning(### 6,10).
Order policy (owner): finish chapter-by-chapter so study isn't broken if ChatGPT Go plan hits an image limit. Queue file: planning/linux_queue.json (119 heads without figure).
Grab: window.GRAB(false) in each tab returns SAME/NOT_READY/dataURL; decode+insert via /tmp/fin.sh (dec.py + ins.py).

## 2026-11-30 end of day: ChatGPT image limit hit
Limit message: image creation unavailable until 2026-12-01 ~15:00. Go plan allowed roughly 55 images in one day.
DONE (figures inserted): ch01 all; ch02 all; ch03 all; ch04 all; ch05 all; ch06 sections 1,3,4/5 (users, permissions, ACLs+setuid+sudo); ch07 section 2 (namespace types); ch09; ch10 sections 2-7 (text tools) and SSH+tmux and streams.
TODO (resume tomorrow after 15:00, same chats or fresh):
- ch06: capabilities + seccomp (sec 4,5 of security part); security overview + PAM + SELinux/AppArmor (sec 1,3,6); SSH hardening + failure modes (sec 7, 13)
- ch07: mount ns/OverlayFS + network ns (sec 4,5); PID/user/UTS-IPC-cgroup-time ns (sec 3,6,7); runtime + observing + failure modes (sec 8,10,13)
- ch08: performance method (sec 1-8 of 08), USE method/60-second checklist, tools (tool types, sar, perf, BPF/bpftrace)
- ch10: shell basics (sec 1-5, 7-10 of 10-shell-text-and-ssh.md: terminal/shell, command anatomy, survival kit, help, expansion+quoting, exit status, env/PATH, history, errors)
- Last: remove old Gemini images (docs/prelim-handbook/linux/img/pre-linux-*) in ch05-10 where a new figure covers the topic.
Prompts were sent as short follow-ups: "Next image, same format and style. Topic: ... Sections N of docs/prelim-handbook/linux/NN-....md in the ai-infra-handbook repo." Helper: planning/image_tools/ (SEND/GRAB JS in browser; fin.sh decode+insert).

## 2026-12-01: LINUX COMPLETE
Limit reset; ch06, ch07, ch08, ch10 shell basics all done. Old Gemini images removed from ch03, ch05, ch06, ch07. Build passes. Next: next topic (Networking prelim).
