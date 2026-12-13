---
id: "qb-10"
title: "Linux: your chapters matched to free online videos and courses"
sidebar_label: "9. Linux: chapter to video map"
sidebar_position: 9
description: "Which free video, talk or course to watch for each Linux section of the question bank, in the order to study."
---

# Linux: your chapters matched to free online videos and courses

Use this page next to the Linux chapter. For each topic: read the section, watch the matching video, then do the **try it** line in a terminal. Links were found by search and listed as found; open one before you rely on it, because videos move.

## How to use it

1. Read the section in [Linux questions](./01-linux-questions.md).
2. Watch only the part of the video that matches (the "Watch for" column). You do not need whole talks.
3. Type the **Try it** commands on a real Linux box, a VM, or a container.
4. Say the answer aloud in your own words.

## Topic to video map

| Linux chapter section | What to learn | Watch or read | Try it |
|---|---|---|---|
| Simple words: S3 to S4, C. Processes and signals | process, fork/exec, memory map, signals, pipes | [Greybeard Qualification (Linux Internals) part 1: process structure and IPC](https://rosetta.to/u/googletechtalks/greybeard-qualification-linux-internals-part-1-process-structure-and-ipc) (about 52 min) | `ps -ef --forest`, `cat /proc/self/maps`, `kill -l` |
| C. Processes, file descriptors | exec, copy-on-write, daemons, file descriptors | [Greybeard part 2: execution, scheduling, processes and threads](https://rosetta.to/u/googletechtalks/greybeard-qualification-linux-internals-part-2-execution-scheduling-processes-th) (about 48 min) | `ls -l /proc/$$/fd`, `lsof -p PID`, `ulimit -n` |
| D. Memory | virtual memory, paging, file mapping | Greybeard part 3 (memory management), found on the same mirror site as parts 1 and 2 | `free -h`, `vmstat 1`, `cat /proc/meminfo` |
| G. Everyday troubleshooting | method first: USE (utilisation, saturation, errors) | [Gregg: Performance Analysis Methodology, LISA 2012](https://www.youtube.com/watch?v=abLan0aXJkw) | write the USE checklist for CPU, memory, disk, network |
| G. Everyday troubleshooting | the first 60 seconds on a slow server | [Gregg: performance checklists for SREs, SREcon 2016 (slides)](https://www.slideshare.net/slideshow/srecon-2016-performance-checklists-for-sres/60678560) | `uptime`, `dmesg -T`, `vmstat 1`, `mpstat -P ALL 1`, `pidstat 1`, `iostat -xz 1`, `free -m`, `sar -n DEV 1`, `top` |
| G. Troubleshooting tools overview | which tool shows what | [Gregg: Linux Performance Tools, Velocity 2015, video 1](https://www.youtube.com/watch?v=FJW8nGV4jxY) and [video 2](https://www.youtube.com/watch?v=zrr2nUln9Kk); [slides](https://www.brendangregg.com/Slides/Velocity2015_LinuxPerfTools/) | follow the tool map in the slides on your own machine |
| D, E, G together | the whole system, one talk | [Gregg: Linux Systems Performance, PerconaLive 2016](https://www.youtube.com/watch?v=CbmEDXq7es0) or [YOW 2020 version](https://www.youtube.com/watch?v=_Lf-h5TDTN0) | pick one; watch the observability and methodology parts first |
| G. Troubleshooting, repeatable method | CPU, memory, storage, network, in order | [Flavio Copes: Linux server troubleshooting (free, 5 modules, 25 lessons)](https://flaviocopes.com/courses/linux-troubleshooting/) | do one module per sitting |
| G. Troubleshooting, school style | system troubleshooting and performance | [School of SRE: system troubleshooting and performance](https://kstm.shinshu-u.ac.jp/school-of-sre/level102/system_troubleshooting_and_performance/introduction/) | read the chapters in order |
| Everything above, as an interview checklist | file descriptors, pipes, page cache, boot process | [mxssl SRE interview prep guide](https://www.Github.com/mxssl/sre-interview-prep-guide) | tick each topic when you can explain it aloud |

## The one-day order (if time is short)

1. **30 min:** your chapter's "Linux in simple words" and the 60-second checklist figure.
2. **40 min:** Gregg's methodology talk (LISA 2012), first half only. Goal: say "USE: utilisation, saturation, errors, for every resource".
3. **50 min:** Greybeard part 1 or 2, depending on which you find weaker (processes or file descriptors).
4. **30 min:** type the Try it commands. Break something on purpose: fill a tmp file, kill a process with `kill -9`, watch `dmesg`.
5. **20 min:** say five answers aloud: what happens when you type `ls`, what a load average is, what an OOM kill looks like, how to find a deleted but open file (`lsof +L1`), how to see what a hung process is doing (`strace -p PID`).

## Three things worth adding to your Linux notes

These are common in Linux troubleshooting interviews and are covered in the videos above.

- **File descriptors.** Every open file, socket and pipe is a number in `/proc/PID/fd`. A leak shows up as "too many open files". Check `ls /proc/PID/fd | wc -l` against `ulimit -n` (or `cat /proc/PID/limits`).
- **strace.** It shows the system calls a process makes. `strace -p PID` shows what a hung process is waiting for; `strace -c command` counts calls; `strace -e trace=network` shows only network calls.
- **Page cache.** Linux uses spare memory to cache files, so "free" memory looks low while "available" is fine. Judge memory pressure by `available`, swapping (`vmstat` si and so) and OOM messages in `dmesg`.

## What I could not confirm

- The Greybeard series is listed on a third-party mirror (rosetta.to); I did not find its original playlist link. Search "Greybeard Qualification Linux Internals Google TechTalks" on YouTube if the mirror fails.
- Gregg's talks repeat each other. You do not need all of them.
- I did not verify prices or contents of paid courses, so none are listed.
