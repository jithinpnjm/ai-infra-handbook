---
id: "tr-neb-02"
title: "Linux triage, files, descriptors and syscalls"
sidebar_label: "2. Triage, files, syscalls"
sidebar_position: 2
description: "Interview practice for Linux triage: the 60-second checklist, load and pressure, memory and disk output, then file descriptors, strace and disk-full puzzles, with five console practice cases."
---

# Linux triage, files, descriptors and syscalls

This chapter is the interview-practice version of two Linux topics for the Nebius console round. Part 1 covers triage, which is the fixed order of checks for a slow or sick Linux machine. Part 2 covers file descriptors and `strace`. The Linux part of this book teaches each command in depth. Use this chapter to practise the reasoning out loud. It also adds the basics for each part, a table of common failures and five console practice cases at the end.

Where the outputs came from. The scripts were run on Linux in a throwaway container (`ubuntu:24.04`, 2 CPUs, no swap). A container shares the kernel of its host VM and hides parts of it, so some output here differs from a real server. Commands marked `(not verified here)` were not run; check their flags on your own system.

## Part 1. Triage method for a sick Linux box

![Triage a sick Linux box](/img/tr/neb-02/01-triage.jpg)

*Figure 8.2.1. The first-minutes triage checks, the command for each and how to read the signal.*

### Basics before you start

In simple words, triage means sorting a problem before you fix it. You ask what is wrong, how bad it is, and which part of the machine to look at first. A Linux server is a computer that runs services on the Linux kernel. The kernel is the core program that manages the CPU, memory, disks and network for every other program.

Some terms come up again and again in this part.

- **Process.** A running program.
- **Thread.** One line of work inside a process.
- **CPU.** The processor that runs the work.
- **Run queue.** The line of threads that are ready to run and are waiting for a CPU turn.
- **Load average.** Three numbers that show recent demand on the machine, averaged over 1, 5 and 15 minutes.
- **Memory and page cache.** Memory is RAM, the fast working memory. The page cache is spare RAM that the kernel uses to keep recently read file data.
- **Swap.** Disk space that the kernel uses as overflow when RAM runs low. Disks are far slower than RAM.
- **Disk I/O.** Reads and writes to a disk. I/O means input and output.
- **Saturation.** More work than a resource can serve, so the extra work waits in a queue.
- **Errors.** Counted failures, such as a dropped packet or a failed disk read.
- **PSI.** Pressure stall information. It is a kernel file that shows how long tasks waited for the CPU, memory or I/O.

A tiny example: a user says the box is slow. Before you type any command, you ask since when, for whom and what changed. Then you run ten quick checks in a fixed order and read each line.

### The core ideas

#### 1. The first 60 seconds, command by command

Imagine the first minute of an investigation as a short list you run in order, without stopping to theorise. Systems Performance, in its introduction, gives a ten-command checklist that fits in the first minute of an investigation. It uses only tools found on most distributions. Table 1.1 restates it with what each line is really asking.

| # | Command | The question it answers |
|---|---|---|
| 1 | `uptime` | Is demand rising or falling? Compare the 1, 5 and 15 minute numbers. |
| 2 | `dmesg -T \| tail` | Did the kernel log errors, including OOM kills? |
| 3 | `vmstat -SM 1` | Run queue, swapping and overall CPU split, one second at a time. |
| 4 | `mpstat -P ALL 1` | Is one CPU busy while the others idle? |
| 5 | `pidstat 1` | Which processes use the CPU, and user or kernel time? |
| 6 | `iostat -sxz 1` | Disk IOPS, throughput, wait time and percent busy. |
| 7 | `free -m` | Memory in use, including the page cache. |
| 8 | `sar -n DEV 1` | Network interface throughput and packets. |
| 9 | `sar -n TCP,ETCP 1` | TCP connection rates and retransmits. |
| 10 | `top` | A sanity overview of everything above. |

Table 1.1: the 60-second checklist, from Systems Performance 2nd edition, section 1.10.1.

Three habits make the list work. Use a one-second interval, because a graph averaged over a minute hides short bursts of saturation. Saturation means a resource has more work than it can serve, so the work waits in a queue. Read the whole screen before you comment. And keep one line per command, even in your head, so you can finish with "CPU is saturated, disk is fine, memory is fine". That closing sentence is the kind of summary an interviewer can follow without seeing your screen.

The tools must be installed before the crisis. The observability tools topic in the Linux part of this book lists the packages. The package `procps` gives `vmstat`, `uptime` and `top`. The package `util-linux` gives `dmesg`. The package `sysstat` gives `iostat`, `mpstat`, `pidstat` and `sar`. The package `iproute2` gives `ss` and `nstat`. A default install may only have the first two, and installing under load takes longer than usual. Check which tools exist before you need them, because a missing tool in the middle of a crisis costs you time you cannot easily win back.

The script `triage_first60.sh` runs the ten commands for a few samples each and writes one text file per command. It is read-only and it refuses to run on anything that is not Linux. A missing tool is recorded as a missing tool, which matters because the book calls unanswered questions "known-unknowns" and says that knowing about them is itself useful. A known-unknown is something you know you could not check, and naming it is better than pretending it was clear.

```bash
# code/part20/triage_first60.sh
#!/usr/bin/env bash
# Collect the Linux 60-second checklist (Systems Performance, 2nd ed, section 1.10.1).
# Read-only. Linux only. Usage: triage_first60.sh [OUTDIR]   SAMPLES=5 by default.
# Unverified flags (not in the books): timeout 30, mktemp -d, top -b -n 1.
set -u
if [ "$(uname -s)" != "Linux" ]; then
  echo "triage_first60.sh needs Linux; this is $(uname -s)." >&2
  exit 2
fi
out="${1:-$(mktemp -d /tmp/first60.XXXXXX)}"
mkdir -p "$out"
n="${SAMPLES:-5}"

# run NAME COMMAND...  writes OUTDIR/NAME.txt and notes a missing tool.
run() {
  name="$1"; shift
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "missing tool: $1" | tee "$out/$name.txt" >&2
    return 0
  fi
  timeout 30 "$@" >"$out/$name.txt" 2>&1 || echo "exit $? from: $*" >>"$out/$name.txt"
}

nproc >"$out/nproc.txt"
run uptime  uptime
run dmesg   dmesg -T
tail -n 50 "$out/dmesg.txt" >"$out/dmesg_tail.txt" 2>/dev/null
run vmstat  vmstat -SM 1 "$n"
run mpstat  mpstat -P ALL 1 "$n"
run pidstat pidstat 1 "$n"
run iostat  iostat -sxz 1 "$n"
run free    free -m
run sar_dev sar -n DEV 1 "$n"
run sar_tcp sar -n TCP,ETCP 1 "$n"
run top     top -b -n 1
run ss      ss -s

# PSI exists from Linux 4.20 (Systems Performance, section 6.6.1).
for r in cpu memory io; do
  [ -r "/proc/pressure/$r" ] && cp "/proc/pressure/$r" "$out/psi_$r.txt"
done
echo "wrote $out"
```

**Run the checklist top to bottom without stopping to theorise, then say what each line told you.** In the room, that sentence is your plan for the next minute, and it keeps you from jumping to the one command you like best.

#### 2. Reading load, run queue and pressure correctly

Suppose you watch a senior engineer glance at a load average of 40 and say, with equal confidence, either that the box is fine or that it is on fire. Load average is the number everyone reads first and half of them read wrongly. A senior answer needs three facts.

First, the load average counts demand, not only CPU demand. Since 1993 Linux has included tasks in the uninterruptible state, shown as state D, so threads stuck on disk count too. An uninterruptible task is one that cannot be woken up by a signal, usually because it is waiting for a disk or a network mount to reply. The book says the load is current usage plus queued work. A load of 20 on a 64-CPU machine is headroom. A load of 128 on the same machine means one thread running and one waiting per CPU, on average, if the load is all CPU.

Second, the three numbers are an exponentially damped average, and the damping is slow. Damping here means each new sample has a smaller effect on the average than the one before. In the book's experiment a single CPU-bound thread took about one minute for the 1-minute average to reach about 61 percent of the real load. A problem that started thirty seconds ago barely shows in load. The `r` column of `vmstat` shows it at once, because it counts runnable threads right now, both running and waiting.

Third, the trend carries meaning. If the 1-minute number is lower than the 15-minute number, load is falling and you may have missed the event. If it is higher, things may be getting worse. A trend is often more useful than the single value, because it tells you which way to look next.

Linux 4.20 added pressure stall information, called PSI. It gives a percentage of time that tasks were stalled on cpu, memory or io, averaged over 10, 60 and 300 seconds. A stalled task is one that wants to run but is waiting for the resource. The book's table shows the difference. With 2 CPUs and 3 busy threads, load is 3.0 and CPU pressure is 50.0. With 2 busy threads, load is 2.0 and pressure is 0.0.

You read PSI by comparing the windows. If the 10-second average is higher than the 300-second average, pressure is rising. The book's memory example has 2.84 against 0.32, and its I/O example has 63.11 against 8.62. The file for each resource has a `some` line and, for memory and I/O, a `full` line where all non-idle threads stalled. Read the `some` line first, because it shows that at least one task was waiting, and the `full` line tells you when the whole machine was stuck.

Table 1.2 compares the three. None of them says why.

| Signal | What it counts | Where to read it | Trap |
|---|---|---|---|
| Load average | Running, waiting and uninterruptible tasks | `uptime`, `/proc/loadavg` | Slow to react, includes disk waits |
| Run queue `r` | Runnable threads now | `vmstat 1` | Includes the threads that are running |
| PSI | Percent of time stalled per resource | `/proc/pressure/cpu`, `memory`, `io` | Needs Linux 4.20 or newer |

Table 1.2: three ways to see CPU demand, from Systems Performance chapter 6.

The book warns against spending more than five minutes on load averages. Read them, note the trend, move on. The load average is a starting point for a question, and the other two signals answer that question.

When the three signals agree, the answer is easy. The disagreements are the interesting part. A high load with an idle run queue and no pressure points you toward disk waits, because uninterruptible tasks inflate the load without using the CPU. A high run queue with high pressure points you toward CPU. Write down all three before you choose a direction, so that the interviewer can see the reasoning and not only the conclusion.

**Say "load is demand, not just CPU, so I will confirm with the run queue and pressure" before you call a CPU problem.**

#### 3. Reading memory and disk output

Think of a tired engineer staring at `free -m` late at night, seeing a small free number, and panicking. Memory output is where tired engineers misread. The `free -m` line has a column called `free` and a column called `available`. The book's example shows 163 MB free and 1187 MB available on a 1950 MB machine. The page cache holds most of the difference, and the kernel gives it back to applications on demand. The page cache is memory the kernel uses to keep recently read file data, so a full cache is normal and healthy.

The book says `available` is how much memory applications can use without swapping, and that tools differ in what they count. Swapping means moving memory pages out to disk, which is far slower than RAM. Check saturation in `vmstat` next. Swapping shows as non-zero `si` and `so`, and the OOM killer shows in `dmesg` as "Out of memory". OOM stands for out of memory, and the OOM killer is the kernel's last resort that terminates a process to free memory.

The `vmstat` output has a trap in its first line. On the version the book uses, the first row is a summary since boot for some columns, and the memory columns are current. Always compare the later rows. In the book's `vmstat 1 3` example the first row has `so` of 4 and the next two have 0. If you read the first row you would call swapping that never happened. That is a mistake an interviewer may be waiting for.

Table 1.3 shows the columns you will actually say aloud.

| Column | Meaning | Source |
|---|---|---|
| `r` | Threads runnable now, waiting or running | Systems Performance, appendix A note |
| `b` | Threads blocked | How Linux Works, chapter 8 |
| `si`, `so` | Memory swapped in and out | both books |
| `bi`, `bo` | Blocks read in and written out | How Linux Works, chapter 8 |
| `us`, `sy`, `id`, `wa` | CPU split: user, kernel, idle, waiting for I/O | both books |

Table 1.3: the `vmstat` columns for the first minute.

How Linux Works shows both pictures. On a quiet machine idle is around 99 and `si` and `so` stay zero, even if some swap is in use. When memory runs out, buffer and cache shrink, `so` turns non-zero, system time and disk traffic rise, and processes block waiting for pages. That is thrashing, a state where the machine spends so much time moving pages that little real work gets done.

For disks, the book calls `iostat` the first command for disk I/O problems. The extended view `iostat -sxz 1` shows `tps` as IOPS, `await` as average response time in milliseconds, `aqu-sz` as the average queue length, and `%util` as the percent of time the device was busy. IOPS means input and output operations per second. The book says `await` is the most important metric for delivered performance.

A useful way to picture disk numbers is a checkout queue at a supermarket. Utilisation tells you the till was open the whole time. Saturation tells you whether a line formed in front of it. Await tells you how long each customer waited. A till can be open all day and still serve everyone quickly, and a till that is only open half the time can still have a long line when it does open.

Here is the interpretation that separates seniors from juniors. `%util` at 100 only says the device was never idle. The book says it may mean little for a virtual device backed by several disks. Its own example has an NVMe device at 100 percent utilisation with an `await` of 0.44 ms and a queue of 0.00. That is busy, not saturated. Saturation in the USE checklist (utilisation, saturation, errors) is a queue above 1 or a high `await`.

Also read the `avg-cpu` line above the device table. A high `%iowait` means CPUs were idle while threads waited on I/O. The USE appendix counts it as idle, so a CPU can look idle while the system is slow. This is the case where a dashboard says the CPUs are fine and the users say the app is slow.

**Always check saturation next to utilisation, and say "busy is not the same as saturated" whenever a device shows 100 percent.**

#### 4. A sick box inside Kubernetes

Imagine a pod that keeps restarting, and a command prompt that lands you inside a container instead of on the machine you expected. The role asks for Kubernetes experience, so the interviewer may mix the two. Public Token Factory material says a dedicated endpoint has a minimum and maximum number of replicas in a chosen region. Nebius has not published how its nodes are laid out, so what follows is how the books describe nodes and pods. A node is a machine in the cluster, and a pod is a group of one or more containers scheduled onto a node.

Know whether you are on the host or in a container. Systems Performance says that with only container access, analysis is much slower because observability sources and permissions are limited. It suggests a privileged debugging container with the tools installed and shared namespaces where needed. A namespace is a kernel feature that gives a process its own view of things such as processes, network or mounts. Sharing a namespace lets the debugging container see what the target container sees.

Know that cgroups limit the pod and that you can read the limit. A cgroup is a kernel group of processes that shares resource limits. How Linux Works shows `memory.max` and `pids.current` in the cgroup file system, and Systems Performance says PSI is tracked per cgroup2. So `memory.max` might explain a kill that host-level `free` never showed. The host can have plenty of memory while one container is at its own limit.

Know that Kubernetes Events disappear. Production Kubernetes says Events are stored in etcd and, by default, retained for one hour. etcd is the key-value store that holds the cluster state. If the incident is older than that, `kubectl describe pod` will not show the story, and you need logs and metrics.

**Say whether you are checking the host or the container, and check the limit as a resource.** A container without a visible limit is a question you should ask out loud.

### Common mistakes and weak answers

Imagine the interviewer's notes at the end of the console round. The weak answers leave the same few marks on the page, and each one can be fixed with a single sentence you practise in advance.

- Typing `top` and saying "CPU is high". Say which method you are following and check saturation, not only percent used.
- Treating load average as CPU percent. Say it counts uninterruptible tasks and lags, then confirm with `vmstat` `r` and PSI.
- Calling a disk saturated because `%util` is 100. Say busy is not saturated, then show `aqu-sz` and `await`.
- Reading the first `vmstat` line. Say it covers the time since boot and look at the next rows.
- Using `free` as the memory number. Say `available` is the number, because the page cache is reclaimable.
- Restarting first. Say what you would capture before the restart and what the restart would destroy.
- Changing three things at once. Say one change, one prediction, and reverse it if it fails.
- Going quiet. Say your next question aloud. When stuck, return to USE and name the resource you have not checked.
- Pretending to know Nebius's setup. Say it is unpublished and give your reasoning.

### How it fails

In simple words, these are the triage failures that come up most often. Each row gives the symptom a user or an interviewer sees, the evidence that proves the cause, and the fix. Read each row from left to right.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Load average read as CPU percent | Load of 40 on 16 CPUs, and the team says CPU is the problem, but CPU looks busy only in part | Load counts uninterruptible tasks waiting on disk. `vmstat` `b` and `wa` are high, `r` is low, PSI `io` is high | Read the run queue and PSI, then pick the direction. Start with I/O if `r` is low |
| 2 | Disk called saturated because `%util` is 100 | `iostat` shows 100 percent on one device, and the app is slow | The device was never idle. `aqu-sz` is near 0 and `await` is under 1 ms | Check `aqu-sz` and `await` first. Then find the process doing the I/O |
| 3 | First `vmstat` row read as current | A swap alarm on a box that is not swapping | The first row summarises some columns since boot | Read the later rows only |
| 4 | `free` read as "no memory left" | A panic about memory on a healthy box | Most of the difference is page cache, which the kernel gives back. `available` is the true number | Check `available`, `si` and `so`, then `dmesg` for OOM lines |
| 5 | `%iowait` ignored | CPUs look idle, but users say the app is slow | Threads wait on I/O while CPUs sit idle. The USE appendix counts this as idle | Check `b`, `wa`, `iostat` `await` and the per-process view |
| 6 | Restart before evidence is captured | The problem disappears for a while, and then returns with no cause found | A restart clears memory, open connections and in-memory logs | Capture `/proc`, `lsof` and logs first, then decide on a restart |
| 7 | Several changes at once | Service improves, but nobody knows why, and it may worsen under peak load | Changes hide each other's effect | One change, one prediction, and reverse the change if it fails |
| 8 | Streetlight habit | The same three commands run for every problem | No method is named, so no resource is checked in order | Name the method, then return to USE and list unchecked resources |
| 9 | Tuning a healthy box under more load | Kernel settings change again and again with no effect | Request rate has doubled. RED (rate, errors, duration) shows load, not architecture | Check the request rate first. The answer may be capacity, not tuning |
| 10 | Restarting or blaming the network without a test | Many rounds of change, and the team still cannot say what failed | No prediction was stated, so no test could show that a theory was wrong | State the prediction for each hypothesis, then run the test that could prove it wrong |

## Part 2. Files, descriptors, syscalls and permissions

### Basics before you start

In simple words, a file descriptor is a small number that a program uses as a handle for an open file, socket or pipe. A syscall, short for system call, is a request a program sends to the kernel, such as open a file, read bytes or send a packet. The `strace` tool shows those requests as they happen. An inode is the record the filesystem keeps for each file, with its type, permissions and where its data lives.

Some terms come up again and again in this part.

- **File descriptor.** A small number for one open file, socket or pipe in one process.
- **Errno.** A short error name the kernel returns, such as `EACCES` or `ENOSPC`.
- **Inode.** The filesystem record for one file. A file's name is a directory entry that points to its inode.
- **Block.** A fixed-size piece of disk space that holds file data.
- ulimit and RLIMIT. The per-process limits a program may use, such as the number of open files.
- **Mount.** A filesystem attached at a path. A mount can be read-only or can forbid running programs.
- **Namespace.** A kernel feature that gives a process its own view of mounts, IDs or processes. Containers use it.
- **Capability.** A piece of root power, such as the power to bypass file permissions, that can be removed separately from full root.

A tiny example: the log says `Too many open files`. That message names the resource that ran out. You do not start by changing a setting. You ask which resource the error names, then you check that resource with a read-only command.

### The core ideas

A ticket arrives in the middle of the night with one of three messages in its body. Each message points at a different kernel object, and each object has its own limit. The sections below go through those objects one at a time.

#### 1. A descriptor is a small number that points at a kernel object

Picture a process that has just opened a log file. The program holds the number 3 and passes it to every later `read` and `write`. The program never sees the file itself. Behind that number the kernel keeps three things, and each has its own limit and its own error.

It helps to walk through what happens on one `open` call. The program passes a file name. The kernel walks the directory names until it reaches the inode. It then creates an open file description, which is the record of this one open, with its own offset. Finally it places a pointer to that record in the first free slot of the process's table, and returns the slot number to the program. The program never touches the inode directly. Each later `read` or `write` names only the slot, and the kernel follows the pointers from there. Once you hold that walk in your head, each error in this part has an obvious place on the path.

Each process has a table that maps small numbers to open files. Each entry points to an open file description, which stores the offset and the flags. The offset is the position where the next read or write happens. The description points to an inode, which holds the type, the permissions and the location of the data. Names live in directories, and a directory is itself an inode that lists names and the inodes they point to. This model comes from How Linux Works, chapter 4, and Systems Performance, chapter 8.

The manual pages support each box. `/proc/PID/fd` has one link per open descriptor. `/proc/PID/fdinfo` shows `pos`, the flags, `mnt_id`, and since Linux 5.14 the `ino` field. The counter in `/proc/sys/fs/file-nr` counts open file descriptions, which the manual calls allocated file handles.

Deleting a name lowers the link count, while an open description keeps pointing at the inode. That detail explains the deleted-but-open file case at the end of this chapter. A descriptor also need not be a disk file. The proc_pid_fd manual says pipes and sockets read as `type:[inode]`, and objects such as epoll instances read as `anon_inode:[eventpoll]`. An epoll instance is the kernel object a program uses to wait on many sockets at once.

**When someone says a process leaked files, ask what kind of descriptor leaked.** Sockets, pipes, regular files and epoll instances each point to a different bug.

#### 2. strace: how to read what it prints

A process hangs on startup, or exits with a vague error, and the logs say nothing useful. `strace` shows every system call the program makes, in order, with its result. How Linux Works, chapter 8, presents it as the tool to reach for when logs fail, especially for missing files.

A line reads as the call name, its arguments, an equals sign and the result. The book's `strace cat not_a_file` ends in a line you can read at a glance.

```text
openat(AT_FDCWD, "not_a_file", O_RDONLY) = -1 ENOENT (No such file or directory)
```

A successful `openat` returns the new descriptor, which is 3 in the book's trace of `cat /dev/null`. A failure returns `-1`, the errno name and its description. The discipline is simple. Find the first failing call that matters, name the errno, and say what resource it points to. Most of a long trace is the program checking for files it may not need, so the failure you want is usually not the first one you see.

Take a worked example. Suppose a line reads `openat(AT_FDCWD, "/etc/gw/tls.pem", O_RDONLY) = -1 EACCES`. The call name tells you the program tried to open a file for reading. The path tells you which file it wanted. The errno tells you the kernel refused on permissions, not that the file is missing. The next step is therefore the path walk in the permission layers below, and not a change to the file itself. Reading one line this way, call by call, is what the interviewer wants to see you do out loud.

The strace manual defines the options you need. `-f` follows child processes, and with `-p PID` it attaches to all threads. `-o FILE` writes to a file, and `-ff` writes one file per process. `-T` prints the time spent in each call, and `-ttt` prints epoch timestamps. `-s N` raises the string limit, which defaults to 32 characters.

Four more options save the most time. `-e trace=%file` traces every call that takes a file name, and `%desc` and `%network` do the same for descriptors and sockets. `-e status=failed` prints only calls that returned an error. `-y` prints the path next to each descriptor number. `-c` prints a summary table whose `errors` column shows which calls fail.

```bash
strace -f -e trace=%file -e status=failed -o /tmp/gw.trace -p "$pid"
strace -c -p "$pid"          # summary; stop it with Ctrl-C
strace -f -yy -T -p "$pid"   # paths, socket info, call durations
```

Now the warning interviewers like. Systems Performance, chapter 5, explains that this `strace` sets breakpoints on entry and exit of every system call through `ptrace`, even when you filter with `-e`. Each breakpoint stops the program and hands control to the tracer, so the cost adds up on programs that make many calls. Syscall-heavy applications can slow down by an order of magnitude, and the book's `dd` example slows by a factor of 73.

The safe answer has three parts. Prefer `/proc`, `lsof` and logs. If you must trace, attach to one process briefly and write to a file. For system-wide work, name the tools the book lists: `perf trace`, Ftrace, and BCC or bpftrace tools such as `opensnoop`. None of those were run for this chapter.

The errno you read decides the next command. Think of it as a label on a returned envelope. The label does not say what is inside, but it tells you which office to send the envelope to. The wording below follows the open(2), getrlimit(2) and path_resolution(7) manual pages.

| Errno | Plain meaning | First thing to check |
|---|---|---|
| `ENOENT` | A path part is missing or a symlink dangles | the exact path in the trace, the working directory, the mount namespace |
| `EACCES` | Refused by modes, an ACL, a directory without search permission, noexec, or a policy module | every directory on the path, then the permission layers below |
| `EPERM` | The operation needs ownership or a capability | immutable flag, capabilities, ID mapping |
| `EROFS` | The file is on a read-only filesystem | mount flags, pod security context |
| `EMFILE` | Per-process descriptor limit | `/proc/PID/fd` against `/proc/PID/limits` |
| `ENFILE` | System-wide open file limit | `/proc/sys/fs/file-nr` |
| `ENOSPC` | No room to create: blocks, inodes or watches | `df -h`, `df -i`, deleted-but-open files |
| `EDQUOT` | A block or inode quota is used up | the user's quota |
| `ETXTBSY` | Writing to an executable that is running | stop it, or write a new file and rename it |

The helper `ch04_strace_errors.py` parses lines like these, counts failures by call and errno, and prints a hint for each. Its tests use lines quoted from the two books.

**When you read a trace, look for the first unexpected failure and ignore the noise.** Most programs probe for optional files and get `ENOENT` many times, and that is normal.

### Common mistakes and weak answers

Reaching for chmod first shows you treat permissions as one layer. Say the errno and the layer list, then check the path, the mask and the mount. A candidate who types chmod in the first minute loses the chance to show the reasoning, and the interviewer watches for that reasoning more than for the command.

Saying "just increase ulimit" hides a leak and ignores that the limit belongs to the unit or runtime. A higher number changes the symptom and leaves the cause in place, so the outage returns later with more damage. Say you would confirm a leak first, then pick a number for a stated reason.

Attaching strace to the busiest process ignores the documented overhead. Say you would read `/proc` first, then attach briefly to one process with a filter and an output file.

Mixing up the two disk puzzles loses points because `df -h` and `df -i` answer different questions. Say both commands in every no-space answer, then ask about deleted-but-open files.

Stating a default you did not check is worse than saying you are unsure. Say how you would verify it.

### How it fails

In simple words, these are the file and permission failures that come up most often. Each row gives the symptom, the evidence that proves the cause, and the fix.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Raising the limit on a leaking process | `Too many open files` returns an hour after every restart, even with a higher limit | `/proc/PID/fd` count near the soft limit, with one target repeated or many sockets | Fix the missing `close` in code. Raise `LimitNOFILE=` only with a stated count |
| 2 | `EMFILE` and `ENFILE` confused | A system-wide fix is applied for a per-process error, or the reverse | The errno name is not read. `/proc/PID/limits` and `file-nr` give different answers | Read the errno first. Check the process limit or the system pool to match it |
| 3 | Shell `ulimit -n` used as the service limit | The number looks fine in the shell, but the service still fails at a low count | A child inherits limits from its parent, and systemd sets the service limit in its unit | Read `/proc/PID/limits` of the running service, then change the unit file |
| 4 | `du` trusted over `df` | Disk alert at 92 percent, and `du` shows a small total | Deleted-but-open file. `lsof +L1` lists it with link count 0 | Copy out what you need, truncate through `/proc/PID/fd/N`, then fix the writer's reopen after rotation |
| 5 | `df -h` only, on an `ENOSPC` error | Create fails while `df -h` shows free space | Inode pool exhausted. `df -i` shows near 100 percent | Count the files, remove or archive the right ones, and stop the writer that makes them |
| 6 | `chmod` on the file, not the path | `chmod 777` changes nothing, and `Permission denied` stays | A directory on the path lacks search permission, or a mount is `noexec` or read-only | Use `namei -l` and `findmnt`, then fix the layer the errno points to |
| 7 | ACL mask lowered by `chmod` | A named user can only read, and `getfacl` shows `rw-` | The mask is the group bits of the mode, and `getfacl` prints `#effective:` | Set the mask with `setfacl -m m::rw` and check the named entry again |
| 8 | `strace` on the busiest production process | The service slows sharply while the trace runs | `ptrace` stops the process on every call, even with a filter | Read `/proc`, `lsof` and logs first. If tracing, attach briefly with a filter and `-o` |
| 9 | Root assumed to write everywhere | `Operation not permitted` even as root | Immutable flag set, or capabilities dropped, or a policy module denies the write | Run `lsattr`, check `CapEff` in `/proc/PID/status`, and check the policy log |
| 10 | Pod works locally and fails in the cluster | `Permission denied` or `Read-only file system` only in the cluster | `readOnlyRootFilesystem`, a `runAsUser` mismatch, `fsGroup` not matching, or dropped capabilities | Read the pod spec, the in-container user and groups, and the volume owner with `ls -ln`. Mount an `emptyDir` for writes |

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone. Say each step out loud, as you would in the round.

Each case uses the commands from this chapter. Commands that were not run in the source material are marked `(not verified here)`. Check their flags on your own system before you run them.

#### Case 1: strace a hanging process

Situation: a batch worker starts, writes one line to its log, and then does nothing. Its CPU use is near zero. A restart brings it back, and then it hangs again at the same point. The interviewer asks you to find out where it is stuck.

What you check first:

1. Read the state and the age of the process. `ps -o pid,stat,etime,comm -p PID` (not verified here) shows the state letter and how long it has run.
2. Read the state line in `/proc`. Run `grep -E '^(State|Threads)' /proc/PID/status`.
3. List what the process holds. Run `ls -l /proc/PID/fd` and look for sockets and regular files.
4. Trace the process for a short time and write to a file. Run `strace -f -e trace=%file -e status=failed -o /tmp/worker.trace -p PID`, let it run for about thirty seconds, then press Ctrl-C.
5. Get a summary of the calls. Run `strace -c -p PID` for a few seconds and read the `errors` column.

What the output tells you: strace prints a call when it starts and the result when it returns. The last call in the trace that has no result yet is the call the process is blocked in. A `connect` to a remote address that never returns points to the network path or a missing DNS answer. A `read` on a socket with no reply points to a peer that does not answer. A `futex` wait points to a lock held by another thread, and a repeated `openat` with `ENOENT` in a loop points to a missing config file. Those readings are reasoning, and they are not verified here. The `-e status=failed` filter shows the failing calls, so an `EACCES` on a path is a permission question for the permission layers in Part 2.

The fix: fix the blocked call, not the whole process. For a missing path, correct the config or create the file in the right place. For a refused permission, walk the path and check each directory. For a blocked connect, check the remote host and the DNS name, then add a timeout in the code. For a lock wait, find the thread that holds the lock. Save the trace file and the `/proc/PID/fd` listing before any restart, because the restart clears them.

<details><summary>Checkpoint: how do you find the call a process is blocked in?</summary>

Look at the last call in the trace that has no result yet. strace prints the call first and the result when it returns, so a blocked call is the last open line. Then name the resource it waits for, such as a path, a socket or a lock.

</details>

#### Case 2: lsof for a deleted file that fills a disk

Situation: an alert says `/var` is at 95 percent. Log rotation ran last night. `du -xsh /var/log` shows about 2 GB, but `df -h /var` reports about 95 percent used. The service is still running.

What you check first:

1. Compare the two views of the same disk. Run `df -h /var` and `df -i /var`.
2. Count the names. Run `du -xsh /var/*` and compare the total with the `df` used figure.
3. List the open files whose names are gone. Run `lsof +L1 /var` and read the SIZE/OFF, NODE and NAME columns.
4. Confirm the holder. Run `ls -l /proc/PID/fd | grep deleted` for the process that `lsof` named.
5. Confirm the growth. Run `stat -L /proc/PID/fd/N` twice, a minute apart, and compare the `size` value.

What the output tells you: `df` counts far more used space than `du` can reach by name. `lsof +L1` lists a file with a link count of 0, a large size, and one process as the holder. If the size grows between the two `stat` runs, the writer is still writing into the deleted file, which is the rotation problem in Part 2. If `df -i` is at 100 percent, the cause is the inode pool and the fix is different.

The fix: copy the part you need to a different filesystem with free space, because copying onto the full disk may fail. Then truncate through the same link with `: > /proc/PID/fd/N`. Run `df -h /var` again to confirm the space came back. Do not delete the log directory. The lasting fix is for the team to make the writer reopen its log after rotation, or to send the reopen signal their logging tool expects. Ask the owner before you truncate a log that someone may need for an audit.

<details><summary>Checkpoint: why does df still count space that du cannot find?</summary>

The file has no name left, because rotation removed it, but the process still holds an open descriptor. The kernel keeps the blocks until the last descriptor closes, so `df` counts them while `du` cannot reach them.

</details>

#### Case 3: /proc inspection of a runaway process

Situation: one worker process uses a full CPU core, and its memory use grows by the minute. The team wants it stopped, but a responder asks you to keep the evidence first.

What you check first:

1. Find the process and its command line. Run `pidof worker` or `ps -eo pid,pcpu,rss,comm --sort=-pcpu | head` (not verified here) to get the PID.
2. Read the command line. Run `tr '\0' ' ' < /proc/PID/cmdline` (not verified here) to see the exact arguments.
3. Read the state, threads and memory. Run `grep -E '^(State|Threads|VmRSS)' /proc/PID/status`. Run it again after a minute.
4. Count the descriptors and compare with the limit. Run `ls /proc/PID/fd | wc -l` and `grep 'Max open files' /proc/PID/limits`.
5. Read the I/O counters for the process. Run `cat /proc/PID/io` (not verified here), which needs the same user or root.
6. Read system pressure. Run `cat /proc/pressure/cpu` and `cat /proc/pressure/memory`.

What the output tells you: `State: R` means the process is running. A `VmRSS` that rises between two reads means the resident memory is growing. A descriptor count close to the limit points to a leak, as in Part 2. A rising read or write count in `io` points to heavy I/O and not a CPU loop. A high CPU `some` figure in PSI confirms that the CPU is the limit for the whole box, not only for this process.

The fix: copy the status, limits and descriptor list into a file first, because a stop or a restart clears the live view. Then reduce the harm. You can lower its priority with `renice +19 -p PID` (not verified here), or pause it with `kill -STOP PID` (not verified here), which keeps its memory so you can still read it. When the evidence is saved, end it with `kill -TERM PID` and fix the code that grows. Do not add CPU to a box that is saturated by one process.

<details><summary>Checkpoint: which two /proc reads show that a process is running and that its memory is growing?</summary>

The `State` line in `/proc/PID/status` shows whether the process is running, for example `R`. Two readings of the `VmRSS` line, taken a minute apart, show whether its resident memory is growing.

</details>

#### Case 4: inode exhaustion on a data volume

Situation: a batch job fails with `No space left on device` when it writes new output files to `/data`. `df -h /data` shows 40 percent of the bytes free. The job wrote millions of small files last week.

What you check first:

1. Compare bytes with inodes. Run `df -h /data` and `df -i /data`.
2. Confirm the mount is the one you think. Run `findmnt -T /data` (not verified here; the source ran `findmnt` in the container but did not check its flags).
3. Find the directory with the most entries. Run `find /data -xdev -printf '%h\n' | sort | uniq -c | sort -rn | head` (not verified here).
4. Count the entries in that directory without sorting them. Run `ls -f /data/PATH | wc -l` (not verified here).
5. Find the writer. Run `lsof +D /data/PATH | head`, and expect a slow answer on a large directory.

What the output tells you: `df -i` at or near 100 percent with plenty of free bytes is the inode pool running out, not the block pool. The `find` count shows which directory owns the files. A single directory with hundreds of thousands of entries is the usual source. The `lsof` output names the process that keeps creating them. The container test reproduced the same pattern on a small tmpfs.

The fix: stop or slow the writer first, and confirm with its owner that the job can pause. Then count before you remove. Pack the small files into one archive, or move them to an agreed place, and say which pool you freed. Do not delete a directory tree that the owner has not approved. For the long term, the volume needs more inodes, or the job must write fewer, larger files. An ext4 volume can be created with more inodes, as the container test showed with `mkfs.ext4 -N 20000`. That is a provisioning step, because `mkfs` erases the volume, so it does not apply to a live disk.

<details><summary>Checkpoint: what do df -h and df -i each answer?</summary>

`df -h` answers how many bytes of blocks are used and free. `df -i` answers how many inodes, the file records, are used and free. A create can fail when the inode pool is full even while bytes remain free.

</details>

#### Case 5: a process stuck in D state

Situation: a service stops answering. `ps` shows its state as `D`. Restarting it does nothing, and `kill -9` does not end it.

What you check first:

1. Confirm the state. Run `grep State /proc/PID/status`. The state reads `D (disk sleep)` when the process waits in the kernel.
2. Find the kernel function it waits in. Run `cat /proc/PID/wchan` (not verified here). Run `cat /proc/PID/stack` as root (not verified here).
3. Check runnable and blocked threads across the box. Run `vmstat 1 5` and read the `b` and `wa` columns.
4. Check pressure from I/O. Run `cat /proc/pressure/io`.
5. Check each device. Run `iostat -sxz 1 3` and read `await` and `%util` for each device.
6. Check the mounts and the kernel log. Run `findmnt` to see whether the path is a network mount, then run `dmesg -T | tail -n 50` and look for hung-task messages (not verified here).

What the output tells you: a `D` state with a high `b` count, a high `wa` and a high I/O pressure figure means the process waits on I/O. A high `await` on one device points to that disk. A network mount in `findmnt` that stops answering points to the server or the network path. The `wchan` name shows the kernel area of the wait, which helps you choose between the disk, the block layer and the network file system. The reading of these names is reasoning and is not verified here.

The fix: a `D` state process cannot be ended with a signal until its I/O call returns. `kill -9` is queued, and it does nothing until the wait ends. Collect `dmesg`, `wchan`, the `vmstat` and `iostat` output, and the `findmnt` line before you reboot, because a reboot clears them. Then fix what the process waits for: the disk path, the storage array, or the network file system server and its network path. Lazy unmounting with `umount -l` (not verified here) is an option for a dead network mount, but only with the owner's agreement. After the wait ends, the process exits or can be stopped, and you restart the service.

<details><summary>Checkpoint: why does kill -9 not end a process in D state?</summary>

State D means uninterruptible sleep. The process waits inside a kernel I/O call that cannot be interrupted by a signal, so the kill is queued and takes effect only when the call returns. Fix the thing the process waits for.

</details>
