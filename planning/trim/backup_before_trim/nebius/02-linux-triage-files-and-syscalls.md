---
id: "tr-neb-02"
title: "Linux triage, files, descriptors and syscalls"
sidebar_label: "2. Triage, files, syscalls"
sidebar_position: 2
description: "Interview practice for Linux triage: the 60-second checklist, load and pressure, memory and disk output and the USE method, then file descriptors, strace, disk-full puzzles, inode limits and permission layers, with five console practice cases."
---

# Linux triage, files, descriptors and syscalls

This chapter is the interview-practice version of two Linux topics for the Nebius console round. Part 1 covers triage, which is the fixed order of checks for a slow or sick Linux machine. Part 2 covers file descriptors, `strace`, disk-full puzzles and permission checks. The Linux part of this book teaches each command in depth. This chapter keeps the full source material, so you can practise the reasoning out loud. It also adds the basics for each part, a table of common failures and five console practice cases at the end.

Where the outputs came from. The first version of this material could not be run on the Mac it was written on, because that Mac had no Docker daemon. The scripts were run later on Linux, with limits. They ran in a throwaway container, `ubuntu:24.04`, image digest `sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852`, arm64, on the Docker VM kernel `6.18.37-0-virt` with 2 CPUs and no swap. A container shares the kernel of its host VM and hides parts of it, so some output here differs from a real server. Keep that caveat in mind as you read every output sample below. The source notes name two lists, "What the container run showed" and "Not verified", that describe the differences and the parts that could not run. Those two lists are not in the source file, so they are missing from this chapter. The unverified items are marked in the text where they appear.

## Part 1. Triage method for a sick Linux box

### Basics before you start

In simple words, triage means sorting a problem before you fix it. You ask what is wrong, how bad it is, and which part of the machine to look at first. A Linux server is a computer that runs services on the Linux kernel. The kernel is the core program that manages the CPU, memory, disks and network for every other program.

Some terms come up again and again in this part.

- Process. A running program.
- Thread. One line of work inside a process.
- CPU. The processor that runs the work.
- Run queue. The line of threads that are ready to run and are waiting for a CPU turn.
- Load average. Three numbers that show recent demand on the machine, averaged over 1, 5 and 15 minutes.
- Memory and page cache. Memory is RAM, the fast working memory. The page cache is spare RAM that the kernel uses to keep recently read file data.
- Swap. Disk space that the kernel uses as overflow when RAM runs low. Disks are far slower than RAM.
- Disk I/O. Reads and writes to a disk. I/O means input and output.
- Saturation. More work than a resource can serve, so the extra work waits in a queue.
- Errors. Counted failures, such as a dropped packet or a failed disk read.
- PSI. Pressure stall information. It is a kernel file that shows how long tasks waited for the CPU, memory or I/O.

A tiny example: a user says the box is slow. Before you type any command, you ask since when, for whom and what changed. Then you run ten quick checks in a fixed order and read each line.

### What the interviewer is testing

Suppose a console round that starts with a short, flat sentence from the interviewer: the box is slow, and you have a shell. This chapter serves the first stage of the loop, the Linux console round. Nebius says the technical interviews include "practical tasks in the Linux console" and "coding, troubleshooting, debugging". The job posting asks for debugging "from kernel to application layer". Nebius's own advice for every round, from its interview page, says to say your reasoning aloud, to ask for hints and to offer alternatives.

One candidate reported that the Amsterdam SRE loop opens with an hour of Linux troubleshooting on the command line. That is one anecdote, a hint about format and not a promise. The same report mentioned file descriptors, syscalls and a file the service cannot access even though `chmod` does nothing. Part 2 covers those. Treat the anecdote as a reason to practise the console, not as a fact about the loop.

This round mostly checks whether you have a method, read ordinary output correctly, and let the interviewer follow your thinking. Nobody expects you to know every flag by heart. They expect you to pick a sensible first command, say why you picked it, and know what to do with the answer.

A realistic question in the interviewer's voice: "You have SSH access to a server. The team says it got slow about twenty minutes ago. Show me what you do, and tell me what you are thinking as you do it."

### The core ideas

#### 1. Start with the problem statement, not a tool

Think of the page arriving at night. It says "the box is slow", and you have a prompt open. Your hands want to type `top`, because that is what your hands have done for years. Stop for one minute and ask questions first. The questions cost you almost nothing, and they often reveal that the problem is not what the page says.

Systems Performance, in its chapter on methodologies, calls this the problem statement method and says to use it first. The questions are short. What makes you think there is a problem? Has this system ever performed well? What changed recently, in software, hardware or load? Can the problem be expressed as latency or runtime? Does it affect other people or only you? What is the environment, with versions and configuration? Latency here means how long a request takes, and runtime means how long a job takes to finish.

The book reports solving issues over the phone with these questions alone. In the interview, say the questions aloud and answer them from the system yourself. Two answers matter most. A start time lets you line up logs, deploys and graphs. A user-visible symptom matters because "slow" and "failing" lead to different checks. A slow box still answers requests. A failing box refuses them, times out, or returns errors. **Before you touch a tool, say what you know, what you do not know, and what changed.**

#### 2. A method beats a favourite tool

Consider a senior colleague who always reaches for the same three commands, whatever the problem is. Sometimes those commands find the problem, and sometimes they only make the colleague feel busy. Systems Performance names three anti-methods. The streetlight anti-method picks familiar tools, like looking for lost keys under the lamp because the light is better there. The random-change anti-method changes settings until the problem seems to go away. The blame-someone-else anti-method hands the issue to another team with no data behind the guess.

All three feel productive and all three lose points. A quick self-check during a round is to ask which of the three you are doing right now. If the honest answer is "the command I know best", you have found the streetlight. The streetlight method may find an issue but not the issue. Random change can leave tuning nobody understands and can worsen peak load. Blame wastes other teams' time. In a console round, each of the three shows up as a visible habit, and the interviewer notices it quickly.

An interviewer can always tell whether you are guessing. A sentence like "I will check every resource for errors, saturation and utilisation before I form a theory" shows you are not. It tells the interviewer that you have a plan that covers the whole machine, and that you will not stop at the first thing that looks odd.

The book also lists the ad hoc checklist as a legitimate method. It gives value fastest and it ages. The 60-second checklist below is one, and the USE method stops it becoming a streetlight. USE is a method that checks every resource for utilisation, saturation and errors, and it is covered later in this part.

**Name your method before your first command, and name it again whenever you change direction.**

#### 3. The first 60 seconds, command by command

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

#### 4. Reading load, run queue and pressure correctly

Suppose a senior engineer glancing at a load average of 40 and saying that the box is fine, or that the box is on fire, with equal confidence. Load average is the number everyone reads first and half of them read wrongly. A senior answer needs three facts.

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

#### 5. Reading memory and disk output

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

Here is the interpretation that separates seniors from juniors. `%util` at 100 only says the device was never idle. The book says it may mean little for a virtual device backed by several disks. Its own example has an NVMe device at 100 percent utilisation with an `await` of 0.44 ms and a queue of 0.00. That is busy, not saturated. Saturation in the USE checklist is a queue above 1 or a high `await`.

Also read the `avg-cpu` line above the device table. A high `%iowait` means CPUs were idle while threads waited on I/O. The USE appendix counts it as idle, so a CPU can look idle while the system is slow. This is the case where a dashboard says the CPUs are fine and the users say the app is slow.

**Always check saturation next to utilisation, and say "busy is not the same as saturated" whenever a device shows 100 percent.**

#### 6. The USE method as a sweep

Consider a sweep across a row of machines, one resource at a time, so that nothing is left unchecked. The checklist finds what is obvious. The USE method finds what is missing. For every resource, check utilisation, saturation and errors.

The book defines the three. Utilisation is the percent of time the resource was busy, or for memory the share of capacity used. Saturation is extra work the resource cannot service, usually waiting in a queue. Errors are counts of error events. The method iterates over resources, not tools. You write the full list of questions first and only then look for tools, and unanswered questions become known-unknowns. That order keeps you honest, because the tools are chosen to answer the questions and not the other way round.

The order matters. The book says check errors first because they are objective and quick to interpret. Check saturation second because any non-zero saturation can be a problem. Check utilisation last. The book also says utilisation beyond about 60 percent can hide short bursts of 100 percent, so look at one-second numbers and not five-minute averages. A five-minute average can look calm while a one-second burst is pinning the device.

Table 1.4 condenses Appendix A of Systems Performance for the resources you can check in a console.

| Resource | Utilisation | Saturation | Errors |
|---|---|---|---|
| CPU | `mpstat -P ALL 1`, `vmstat 1` `us`+`sy` | `vmstat 1` `r` above CPU count, `sar -q` | `dmesg` machine check messages |
| Memory | `free -m`, `vmstat 1` | `vmstat 1` `si`/`so`, `sar -B`, OOM in `dmesg` | `dmesg`, ECC tools |
| Network interface | `ip -s link`, `sar -n DEV` | `nstat` `TcpRetransSegs`, `sar -n EDEV` drops | `ip -s link` errors |
| Disk I/O | `iostat -xz 1` `%util` | `iostat` `aqu-sz` above 1 or high `await` | `smartctl`, `/sys` error counters |
| Disk capacity | `df -h` | not meaningful once full | ENOSPC in `strace` or logs |
| File descriptors | `/proc/sys/fs/file-nr`, `ls /proc/PID/fd` against `ulimit -n` | not meaningful | EMFILE in `strace` |
| Tasks and threads | `top` Tasks against `threads-max` | blocked allocation | "can't fork" errors |

Table 1.4: the USE checklist for Linux, condensed from Systems Performance appendix A.

Use the table as a checklist that you carry into the room, not as a list to memorise. Each row asks one question per resource, and the cell in each column tells you which command answers it. When you are stuck, the empty cells are the first things to fill.

Two lines are easy to forget. Software resources count, because running out of file descriptors or threads looks like application errors. A file descriptor is a handle a program holds for an open file or socket, and each process has a limit on how many it may hold. Resource controls count too. The book says a tenant's memory saturation shows as limit-imposed allocation errors even when the host has memory to spare, so a container can be out of memory on a healthy host.

The script `triage_use_sweep.sh` prints one line per resource in this table from `/proc` and `/sys`. It decides nothing. It makes the sweep fast and shows which cells you could not fill.

```bash
# code/part20/triage_use_sweep.sh
#!/usr/bin/env bash
# One line per resource for the USE method (Systems Performance, Appendix A).
# Read-only. Linux only. Prints raw numbers; you decide what they mean.
# Unverified flags (not in the books): df -x, df -i, nstat -az.
set -u
if [ "$(uname -s)" != "Linux" ]; then
  echo "triage_use_sweep.sh needs Linux; this is $(uname -s)." >&2
  exit 2
fi

cpus="$(nproc)"
read -r l1 l5 l15 _ < /proc/loadavg
echo "CPU    U/S  load $l1 $l5 $l15 on $cpus CPUs (load also counts tasks stuck in I/O)"

mem_total=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
mem_avail=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
swap_total=$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo)
swap_free=$(awk '/^SwapFree:/ {print $2}' /proc/meminfo)
echo "MEM    U    available ${mem_avail} kB of ${mem_total} kB; swap free ${swap_free} of ${swap_total} kB"
if dmesg >/dev/null 2>&1; then
  echo "MEM    E    dmesg lines with 'killed': $(dmesg 2>/dev/null | grep -c killed)"
else
  echo "MEM    E    dmesg not readable here (container or dmesg_restrict): known-unknown"
fi

for r in cpu memory io; do
  if [ -r "/proc/pressure/$r" ]; then
    echo "PSI    S    $r: $(head -n 1 /proc/pressure/$r)"
  else
    echo "PSI    S    $r: not available (needs Linux 4.20 or newer with PSI enabled)"
  fi
done

echo "FDS    U    system file-nr (allocated, unused, max): $(cat /proc/sys/fs/file-nr)"
echo "FDS    U    this shell ulimit -n: $(ulimit -n)"
echo "TASKS  U    threads-max: $(cat /proc/sys/kernel/threads-max)"
echo "DISK   U    capacity (df -h):"
df -h -x tmpfs -x devtmpfs 2>/dev/null | sed 's/^/                /'
echo "DISK   U    inodes (df -i):"
df -i -x tmpfs -x devtmpfs 2>/dev/null | sed 's/^/                /'
echo "NET    E    ip -s link (read the errors and dropped lines):"
ip -s link 2>/dev/null | sed 's/^/                /'
echo "NET    S    TCP retransmits (nstat TcpRetransSegs):"
nstat -az TcpRetransSegs 2>/dev/null | sed 's/^/                /'
echo "Known-unknowns: interconnects, per-disk errors, GPU. Use perf, smartctl, dcgmi."
```

**Sweep every resource for errors, then saturation, then utilisation, and say out loud which cells you could not fill.** An empty cell said out loud is a better answer than a confident guess about a number you never saw.

#### 7. RED and golden signals: from the box to the service

Imagine a customer complaint that arrives before any alert fires. The customer says the chat is slow, and the box looks ordinary. A Linux box is not the product. A service on it is. Systems Performance puts it clearly: the USE method is for machine health and the RED method is for user health. They complement each other, so you need both to explain a slow service.

RED means, for every service, check request rate, errors and duration. Duration is how long each request takes. The book says to look at duration with percentiles and not only the average, because an average can hide a slow tail of requests. The request rate is the early clue. If the rate has been steady but duration has risen, the problem is in the architecture, meaning the service itself. If both have risen, the cause may be load, and workload characterisation comes next. Workload characterisation is the work of describing who sends the load, what they ask for and how that changes over time.

Ask that before you log in. If traffic doubled, no tuning of this box fixes the real issue. The same question also protects you from a common interview trap, which is to start tuning a machine that is working correctly under more load than it was built for. In that case the right answer is capacity, and the box needs no tuning at all. Looking at the request rate first can save a great deal of work on the wrong machine.

The golden signals topic shows how the golden signals combine the two. The golden signals are latency, traffic, errors and saturation. Latency, traffic and errors come from RED, and saturation comes from USE. The book's Netflix example bridges the two. For a microservice, utilisation is average CPU across instances, errors are request errors, and saturation is approximated by the gap between p99 latency and the average. The gap is a rough signal that some requests are waiting much longer than the typical one.

For Token Factory the customer-facing metrics Nebius lists are end-to-end latency percentiles, time to first token, token throughput, errors by status code and active replicas. Those are the service-side signals. Nebius has not published how its own on-call maps those to host checks. A reasonable design, and this is reasoning rather than a source fact, is to let the RED-style alert tell you which service is unhealthy and let the USE sweep on one of its nodes tell you why.

Decide whether the problem is load or architecture from the request rate before you tune anything on the box.

#### 8. Hypotheses out loud: the scientific method

Suppose the checklist finishing with one line that looks odd. There is a number that does not fit, and you feel the pull to act on it. When the checklist shows something odd, you need a theory and a test. A theory with no test is only an opinion, and a test with no theory tells you very little. The book gives the steps: question, hypothesis, prediction, test, analysis. It also gives a faster loop, the diagnosis cycle, which is hypothesis, instrumentation, data, hypothesis again. Instrumentation means adding the means to observe the system, such as a tracer or a counter. The advice is to move from theory to data quickly so bad theories die early.

Spoken, it is five short sentences. "My question is why latency rose at ten past. My hypothesis is the CPUs are saturated. If that is true, `vmstat` should show a run queue above the CPU count and `mpstat` should show little idle. I am checking that now. It shows idle at 2 percent, so the hypothesis holds, and next I want to know who is using the CPU."

The prediction is the important sentence. A hypothesis that predicts nothing cannot be tested, and a test without a prediction cannot be wrong. The book tests "noisy neighbours cause slow queries" by predicting that file system time dominates query time. Tracing showed under 5 percent, so the hypothesis died. The book counts ruling out a big component as progress. A dead hypothesis is a useful result, because it removes a branch of the search.

Experiments must be clean. If a change does not fix the problem, reverse it before the next hypothesis, because changing several things at once hides which one mattered. In a console round, say "I will not change anything yet, I only want to read". Reading is safe in a way that changing is not, and the interviewer can see that you know the difference.

A dead hypothesis is worth saying out loud as well. Suppose you suspect a noisy neighbour, which is another tenant on the same host using shared resources. You predict that the slow requests spend most of their time in the file system. The trace then shows that almost none of their time is spent there. You say "that rules it out", and you move to the next branch without argument. Interviewers remember candidates who let go of a theory quickly.

Prefer observational tests on a production machine. Reading `vmstat` costs nothing. Restarting might fix the symptom and destroy the evidence, so say what you would capture first. A process that is restarted loses its memory, its open connections and its logs in memory, and those are often the clues you needed.

**State a prediction with every hypothesis, and say "that rules it out" without embarrassment when the test fails.**

#### 9. Drill-down after the 60 seconds

Think of a database team that is convinced the disks are slow, and an engineer who has to prove or disprove it before anyone changes hardware. The 60 seconds are one stage of three. Systems Performance describes drill-down analysis as monitoring, identification and analysis. Monitoring records statistics and alerts. Identification narrows to a resource on one machine, and the 60-second tools belong here. Analysis traces or profiles to find the cause, with tools such as `strace`, `perf`, BCC tools and bpftrace. BCC and bpftrace are tracing toolkits built on the kernel's eBPF facility, which lets small programs run safely inside the kernel to observe events.

The book's slow-disks story shows the order. A database team says the disks are slow. Sumit, the book's administrator, asks the problem statement questions and learns the claim is a guess. The USE method shows disk utilisation near 80 percent in monitoring graphs. Then `iostat` at one second shows the device hitting 100 percent, with saturation. An off-CPU tracing tool proves the database is blocked on file system reads. Off-CPU means the thread is not running, so the time is spent waiting for something.

Each of those tools answers one narrow question, and the value comes from using them in order. `strace` shows the system calls a process makes, and a system call is the request a program sends to the kernel. `perf` samples where the CPU spends its time. The tracer you pick should follow from the question you have just answered, not from the one you know best.

Then he asks why, and characterises the workload by IOPS, throughput and read-write ratio. The disks are fine and the load is high. A prototype application was growing in memory, shrinking the page cache, so more reads reached the disk. The cache hit ratio was 91 percent here and above 98 percent on similar machines. A cache hit is a read served from memory, and a lower hit ratio means more reads reach the disk.

Notice the shape. Every step was a question that halved the search space. The book calls this latency analysis and compares it to a binary search. Is it on-CPU or off-CPU? If off-CPU, what is it waiting for? If disk, is it queueing or being serviced? Each question throws away half of the possible causes, and that is why the method finds the cause faster than a list of random checks.

Workload characterisation sits beside this. The book's four questions are who causes the load, why, what it looks like, and how it changes over time. The best wins come from removing unnecessary work. A prototype that grows in memory and pushes the cache out is unnecessary work, and removing it helps more than tuning the disk.

The next topics take the three likely branches: files and syscalls, which is Part 2 of this chapter, then CPU, memory and disk, and the network. The Linux part of this book covers the CPU, memory, disk and network branches in depth.

**Finish the identification stage with one named resource before you reach for a tracer.** A named resource gives the tracer a target, and it gives the interviewer a checkpoint.

#### 10. Narrating a one-hour console round

Consider the interviewer watching your keystrokes and your screen, with no way to know what you are thinking. Nebius says to say your reasoning aloud. In a console round that is a skill with a shape. The interviewer sees keystrokes, not reasons, so your words have to carry the reasons.

Use three beats for every command: why you run it, the run, then what it rules in or out. "I am checking `dmesg` for OOM kills because the service may have been killed. Nothing in the tail, so memory kills are unlikely." Short, plain, and each sentence carries a decision. The first beat is the reason, the second is the action, and the third is the decision. A command with no decision after it is a command you should not have run.

Nebius has not published a structure for the hour. The plan in Table 1.5 is a default, not Nebius's format.

| Minutes | Do this | Say this |
|---|---|---|
| 0 to 5 | Problem statement, ask what changed | "I will ask before I look." |
| 5 to 10 | The 60-second checklist | "Ten checks, one line each." |
| 10 to 20 | USE sweep, name the resource | "CPU saturated, disk and memory fine." |
| 20 to 40 | Hypothesis loop and drill-down | "My prediction is X. Testing." |
| 40 to 50 | Mitigation, then confirm it worked | "I will stop the bleeding, then find the cause." |
| 50 to 60 | Summary and follow-ups | "Cause, evidence, fix, what I would add." |

Table 1.5: a time plan for a console round. This is an inference, not Nebius's format.

Mitigation comes before root cause, as the incident topic explains. Mitigation is the step that reduces harm to users, and root cause is the deeper reason the harm happened. Say it explicitly. "If users are failing now I would first remove the bad node from rotation, then keep investigating with the evidence still on it." The order is deliberate. A candidate who fixes the cause first and never stops the harm looks careless, even when the fix is correct. Removing the node from rotation stops it from receiving new traffic, but it does not destroy the state you need to study.

Ask for hints as options. "I see two directions, the disk and the network. The disk looks normal, so I would go to the network unless you want me elsewhere." That follows the official advice to ask for hints and offer alternatives. The interviewer then has an easy way to steer you, and you have shown that you are not stuck.

If you are stuck, go back to the method. "I have no hypothesis, so I return to USE and find the resources I have not checked." That beats silence. A method gives you something to do next, even when the cause is still unclear.

**Narrate in three beats, why, run, meaning, and keep a running list of what is ruled out.** A running list is also a good summary at the end of the hour, because it shows what you covered.

#### 11. A sick box inside Kubernetes

Imagine a pod that keeps restarting, and a command prompt that lands you inside a container instead of on the machine you expected. The role asks for Kubernetes experience, so the interviewer may mix the two. Public Token Factory material says a dedicated endpoint has a minimum and maximum number of replicas in a chosen region. Nebius has not published how its nodes are laid out, so what follows is how the books describe nodes and pods. A node is a machine in the cluster, and a pod is a group of one or more containers scheduled onto a node.

Know whether you are on the host or in a container. Systems Performance says that with only container access, analysis is much slower because observability sources and permissions are limited. It suggests a privileged debugging container with the tools installed and shared namespaces where needed. A namespace is a kernel feature that gives a process its own view of things such as processes, network or mounts. Sharing a namespace lets the debugging container see what the target container sees.

Know that cgroups limit the pod and that you can read the limit. A cgroup is a kernel group of processes that shares resource limits. How Linux Works shows `memory.max` and `pids.current` in the cgroup file system, and Systems Performance says PSI is tracked per cgroup2. So `memory.max` might explain a kill that host-level `free` never showed. The host can have plenty of memory while one container is at its own limit.

Know that Kubernetes Events disappear. Production Kubernetes says Events are stored in etcd and, by default, retained for one hour. etcd is the key-value store that holds the cluster state. If the incident is older than that, `kubectl describe pod` will not show the story, and you need logs and metrics.

**Say whether you are checking the host or the container, and check the limit as a resource.** A container without a visible limit is a question you should ask out loud.

### How to answer out loud

These outlines are for rehearsal. Say each answer aloud in under two minutes. Suppose yourself saying each one to a camera, then listening back to find the places where you hesitated. The hesitation is usually where the outline needs one more concrete word.

#### Question 1. "A server is slow. What do you do in the first minute?"

Imagine the interviewer has just said the word "slow" and is waiting for your first sentence. Start with the question, not the command.

1. Ask the problem statement questions: what is slow, since when, what changed, who is affected.
2. Say your method: the 60-second checklist, then USE.
3. Name the commands in order: `uptime`, `dmesg -T | tail`, `vmstat 1`, `mpstat -P ALL 1`, `pidstat 1`, `iostat -sxz 1`, `free -m`, `sar -n DEV 1`, `sar -n TCP,ETCP 1`, `top`.
4. Say what you will conclude: CPU, memory, disk or network, each as errors, saturation, utilisation.
5. Follow-up: "What if all of that looks normal?" The box may be healthy, so check the service with RED and its dependencies.

#### Question 2. "Load average is 40 on a 16-core machine. Is that bad?"

Think of the number on the screen and the interviewer watching your face as you read it. Do not answer yes or no yet.

1. Say load is demand, so 40 on 16 means about 2.5 per CPU, if it is CPU load.
2. Say Linux also counts uninterruptible tasks, so it might be disk.
3. Check `vmstat 1`: `r` above 16 means CPU, `b` and `wa` high means I/O.
4. Check the trend: 1 minute against 15 minutes.
5. Check PSI if the kernel has it.
6. Follow-up: "Why not just look at CPU percent?" Utilisation hides saturation, and averages hide bursts.

#### Question 3. "CPU is mostly idle but the app is slow. Why?"

Imagine the dashboard showing a calm CPU and a user complaining about every click. The contradiction is the question.

1. Say idle CPU means the CPU is not the limit, so look at waiting.
2. Check `%iowait` and `iostat` for disk, and `b` in `vmstat` for blocked threads.
3. Check memory: swapping, page cache shrinkage, cgroup limits.
4. Check network waits: retransmits, connection counts.
5. Check software limits: threads, file descriptors, locks.
6. Name how to prove it: off-CPU analysis, which the CPU and disk topics in the Linux part cover.

#### Question 4. "How do you know the disk is the bottleneck?"

Consider the interviewer pointing at a single busy disk and asking if that proves anything. It does not, and the answer shows how carefully you read.

1. Say you need three things together: the device is busy, requests are queueing or slow, and the application is blocked on it.
2. Show it: `iostat -sxz 1` for `%util`, `aqu-sz` and `await`, then a per-process view.
3. State the trap: `%util` at 100 does not prove saturation, and the book's example shows 100 percent with 0.44 ms `await`.
4. Follow-up: "What next?" Workload characterisation: who reads or writes, how much, what mix.

#### Question 5. "How do you decide whether the problem is the host or the service?"

Imagine the page says the service is failing, and the box looks fine. The interviewer wants to hear how you separate the two.

1. Say you look at RED for the service and USE for the host.
2. Request rate steady and duration up points to the service or its host, rate up as well points to load.
3. Say you compare with a healthy node, because comparison is the cheapest analysis. The book's case study splits traffic between a slow and a fast machine and runs the same commands on both.
4. Follow-up: "What if you only see the container?" Say what you cannot see and ask for host access or a debug container.

### Worked scenarios

Each scenario uses output printed in a book, so the numbers are real and the interpretation is the point. The matching reproduction scripts are in the source code folder `code/part20/`, which this study chapter does not include. On Linux you can create a milder version of each broken state with `triage_repro.py`. Read each scenario as a short case file: the symptom, the evidence, the reasoning and the sentence you would say.

#### Scenario 1: load of 85 on a 48-CPU machine

Imagine two servers running the same service, one of them clearly slower to the users. The book's case study prints `uptime` on both. Server A shows load averages of 85.09, 89.25 and 91.26. Server B shows 17.94, 16.92 and 16.62. A first `mpstat 10` on A reports 48 CPUs and about 2 percent idle. On B it reports 64 CPUs and about 78 percent idle.

Step 1 is the trend. On A the 1-minute number is lower than the 15-minute one, so the load is slightly falling. On B it is slightly rising. Neither is a sudden event.

Step 2 is load per CPU. On A it is 85.09 divided by 48, about 1.77. On B it is 17.94 divided by 64, about 0.28. A has more demand than CPUs. B has plenty of room.

Step 3 confirms it is CPU load. The book found `vmstat` run queues similar to the load averages, with little disk I/O in `iostat` and little network I/O in `sar`. When the run queue matches the load, the load is mostly threads that want the CPU and cannot get it.

Step 4 is the book's estimate. With 85 on 48 CPUs the book says threads were waiting about 77 percent of the time, from 85 divided by 48 minus 1. It says removing the waiting should speed things up about four times. That is the book's rough arithmetic and not a measurement. The book says that magnitude corresponded to the observed three to four times latency difference.

The answer to say aloud: server A is CPU saturated, so its latency is queueing time, and B is fast because it is not saturated. The next hypothesis is why A uses more CPU per request. The book went on to compare processor configuration and to suspect hyperthread contention above 50 percent utilisation. Hyperthreading lets one physical core run two threads, and the two threads can slow each other down. The CPU topics in the Linux part cover that next step.

Run the findings on these numbers with the tests, which use the same text:

```bash
python3 -m pytest -q code/part20/test_triage.py
```

On Linux, `python3 triage_repro.py cpu` starts twice as many busy processes as CPUs. Expect the `vmstat` `r` column to climb above the CPU count within seconds, and the load average to climb slowly over a minute or more. That slow climb is the damping described in the load average part above, and it is worth watching with your own eyes.

#### Scenario 2: the disk is 100 percent busy

Suppose the `iostat` line on screen with a red number in the utilisation column, and the whole team looking at you. The book's `iostat -sxz 1` example prints, for `nvme0n1`, 1642 transactions per second, 9064 kB per second, an `await` of 0.44, an `aqu-sz` of 0.00, an `areq-sz` of 5.52 and a `%util` of 100.00. The `avg-cpu` line above it shows 31.63 percent `%iowait`, 40.31 percent idle and 1.53 percent `%steal`. Steal is time a virtual CPU spends waiting because the hypervisor ran another guest.

The tempting answer is "the disk is saturated". Apply the method instead.

Utilisation is high, because the device was never idle in the interval. Saturation is not shown, because the queue length is zero and the wait is under half a millisecond. Errors are not in `iostat`, so check `/sys`, `smartctl` or the logs. The 5.52 kB request size suggests random I/O that could not be merged, as the book describes for `areq-sz`. Merged means the kernel combined neighbouring requests into one larger request, which is cheaper for the device.

The 31.63 percent `%iowait` says threads waited on I/O while CPUs were idle. That is worth a second look, because the USE appendix counts `%iowait` as idle time. The next step is per-process I/O, then workload characterisation.

The answer to say aloud: the disk is busy and the work is small random I/O, but it is not queueing, so the device is not the limit by itself. I want to know which process issues those 1642 operations per second and whether the application is blocked on them.

The test `test_iostat_busy_is_not_saturated` asserts a utilisation finding and no saturation finding for this text. On Linux, `python3 triage_repro.py disk` writes and syncs a temporary file in a loop and cleans up after itself. Watch it with `iostat` in a second window, and notice how the `%util` column rises while the `await` stays small.

#### Scenario 3: swapping with a quiet run queue

Think of a machine where the CPU graph is full, the run queue looks quiet and the memory is quietly moving to disk. The book's memory exercise prints `vmstat 1` output with a nearly idle first line and then rows like `2 0 418036 68172 68 3808 0 4692 4520 4692 1060 1939 61 38 0 1 0`. Reading with the header, `swpd` is 418036, `free` is 68172, `buff` is 68, `cache` is 3808, `si` is 0, `so` is 4692, `bi` is 4520 and `bo` is 4692. Idle is 0. The run queue `r` is only 1 or 2.

Start with saturation, as the USE method says. The `so` column is non-zero in live rows, so memory is saturated. The buffer and cache are tiny, which suggests the kernel has little left to cache files with. The `bi` and `bo` columns show block traffic that matches the swap rate.

Now the surprise. The CPU is fully used with `us` around 60 and `sy` around 40, but the run queue is small. The book does not say how many CPUs this machine has, so the run queue alone cannot show saturation. What can be said is that idle reached zero, and that high system time is consistent with kernel paging work. That is a hypothesis, and the prediction is that tracing or per-process page faults would show a process with a growing resident set. The resident set is the part of a process's memory that is currently held in RAM.

The next test is observational. Ask `ps -o pid,min_flt,maj_flt PID` for major faults, check `dmesg` for OOM kills, check `free` for `available`, and read `/proc/pressure/memory`. A major fault is one that needs a disk read to satisfy, which is the signature of swapping or paging in a file. Each check is a read, so none of them changes the machine.

The answer to say aloud: memory is saturated and the machine is swapping, so the fix is to find the process that grew, stop it or limit it, and not to add CPU. Adding CPU to a machine that is swapping gives the kernel more processors to spend on paging, and the problem stays.

The first `vmstat` row is the trap. In the `vmstat 1 3` sample from the observability chapter it has `so` of 4 and later rows have none. The test `test_vmstat_first_row_is_marked_and_ignored` shows the findings code skips it. On Linux, `python3 triage_repro.py mem --mb 256` holds touched memory for a minute. It will not cause swapping on a machine with spare memory, so it practises reading `free` and does not reproduce the book's output.

### Drill questions

Answer each without notes. Then open the answer.

<details><summary>1. What are the first three questions in the problem statement method?</summary>

What makes you think there is a problem, has this system ever performed well, and what changed recently? The book adds latency or runtime, who is affected, and what the environment is.

</details>

<details><summary>2. What is the 60-second checklist, in order?</summary>

`uptime`, `dmesg -T | tail`, `vmstat -SM 1`, `mpstat -P ALL 1`, `pidstat 1`, `iostat -sxz 1`, `free -m`, `sar -n DEV 1`, `sar -n TCP,ETCP 1`, and `top`.

</details>

<details><summary>3. Why does the 1-minute load average lag behind a new CPU hog?</summary>

Load averages are exponentially damped. In the book's experiment, a single busy thread took about a minute for the 1-minute average to reach about 61 percent of its true load. The `r` column in `vmstat` reacts at once.

</details>

<details><summary>4. What does Linux count in the load average besides runnable tasks?</summary>

Tasks in the uninterruptible state, usually waiting on disk I/O. This has been so since 1993, so a high load can be an I/O problem and not a CPU problem.

</details>

<details><summary>5. How do you read PSI, and when is pressure rising?</summary>

Each file under `/proc/pressure` gives the percent of time tasks stalled, averaged over 10, 60 and 300 seconds. Pressure is rising when the 10-second value is higher than the 300-second value. It needs Linux 4.20 or newer.

</details>

<details><summary>6. Why is the first row of `vmstat` dangerous?</summary>

On the version in the book it is a summary since boot for some columns, mixed with current memory values. A swap or CPU figure there describes the whole uptime, not the last second. Read later rows.

</details>

<details><summary>7. `iostat` shows 100 percent `%util`. Is the disk saturated?</summary>

Not necessarily. `%util` only says the device was never idle. Saturation means a queue above 1 or a high `await`. The book's example is at 100 percent with a 0.44 ms `await` and a zero queue.

</details>

<details><summary>8. In what order does the USE method check the three metrics, and why?</summary>

Errors first because they are objective and quick, then saturation because any non-zero saturation can matter, then utilisation. Look at one-second values, since long averages hide bursts.

</details>

<details><summary>9. Which question does RED answer that USE does not?</summary>

User health. USE is machine health. RED, with request rate, errors and duration, shows whether the service has a problem and whether it is load, if the rate rose, or architecture, if the rate is steady and duration rose.

</details>

<details><summary>10. Name the five steps of the scientific method and the rule about experiments.</summary>

Question, hypothesis, prediction, test, analysis. If an experimental change does not fix the problem, reverse it before the next hypothesis, because changing several things at once hides which one mattered.

</details>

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
| 9 | Tuning a healthy box under more load | Kernel settings change again and again with no effect | Request rate has doubled. RED shows load, not architecture | Check the request rate first. The answer may be capacity, not tuning |
| 10 | Restarting or blaming the network without a test | Many rounds of change, and the team still cannot say what failed | No prediction was stated, so no test could show that a theory was wrong | State the prediction for each hypothesis, then run the test that could prove it wrong |

## Part 2. Files, descriptors, syscalls and permissions

### Basics before you start

In simple words, a file descriptor is a small number that a program uses as a handle for an open file, socket or pipe. A syscall, short for system call, is a request a program sends to the kernel, such as open a file, read bytes or send a packet. The `strace` tool shows those requests as they happen. An inode is the record the filesystem keeps for each file, with its type, permissions and where its data lives.

Some terms come up again and again in this part.

- File descriptor. A small number for one open file, socket or pipe in one process.
- Errno. A short error name the kernel returns, such as `EACCES` or `ENOSPC`.
- Inode. The filesystem record for one file. A file's name is a directory entry that points to its inode.
- Block. A fixed-size piece of disk space that holds file data.
- ulimit and RLIMIT. The per-process limits a program may use, such as the number of open files.
- Mount. A filesystem attached at a path. A mount can be read-only or can forbid running programs.
- Namespace. A kernel feature that gives a process its own view of mounts, IDs or processes. Containers use it.
- Capability. A piece of root power, such as the power to bypass file permissions, that can be removed separately from full root.

A tiny example: the log says `Too many open files`. That message names the resource that ran out. You do not start by changing a setting. You ask which resource the error names, then you check that resource with a read-only command.

### What the interviewer is testing

Picture the first stage of the loop. The video call is running, a shared terminal opens, and the interviewer says that a service on this box is broken and asks you to find out why. The Linux console round is built this way, and it rewards a calm sequence of checks more than a memorised list of commands.

This part serves the first stage of the loop, the Linux console round. Nebius states that the technical interviews include "Practical tasks in the Linux console" and cover coding, troubleshooting and debugging [official: nebius.com/careers/interviews/sre]. The job posting asks for debugging from kernel to application layer. The official reading list names Systems Performance, which covers this in chapters 5 and 8, and The Linux Programming Interface, which was not read for this chapter.

One candidate reported an Amsterdam SRE loop whose first stage was one hour of Linux server troubleshooting through the command line. The topics that candidate remembered were file descriptors, syscalls, and a file the service cannot access where chmod does not help [report]. That is one anecdote, not a rule. It is still a good guide, because these topics show whether you understand the kernel boundary or only know commands. Anyone who can explain what sits between a program and the disk can work through a new error on the spot.

The skills under test are narrow. Can you name the resource that ran out and prove it from `/proc`? Can you find the one failing line in a trace? Can you check the permission layers in order? Each question is answerable in a minute if you know where to look.

A realistic question: "The inference gateway on this node logs `cannot open /var/lib/gw/state.db: Permission denied`. The file is mode 666 and the service runs as root. I have started a shell for you. Tell me what you are doing and why."

### The core ideas

A ticket arrives in the middle of the night with one of three messages in its body. Each message points at a different kernel object, and each object has its own limit. The sections below go through those objects one at a time.

#### 1. A descriptor is a small number that points at a kernel object

Picture a process that has just opened a log file. The program holds the number 3 and passes it to every later `read` and `write`. The program never sees the file itself. Behind that number the kernel keeps three things, and each has its own limit and its own error.

It helps to walk through what happens on one `open` call. The program passes a file name. The kernel walks the directory names until it reaches the inode. It then creates an open file description, which is the record of this one open, with its own offset. Finally it places a pointer to that record in the first free slot of the process's table, and returns the slot number to the program. The program never touches the inode directly. Each later `read` or `write` names only the slot, and the kernel follows the pointers from there. Once you hold that walk in your head, each error in this part has an obvious place on the path.

Each process has a table that maps small numbers to open files. Each entry points to an open file description, which stores the offset and the flags. The offset is the position where the next read or write happens. The description points to an inode, which holds the type, the permissions and the location of the data. Names live in directories, and a directory is itself an inode that lists names and the inodes they point to. This model comes from How Linux Works, chapter 4, and Systems Performance, chapter 8.

The manual pages support each box. `/proc/PID/fd` has one link per open descriptor. `/proc/PID/fdinfo` shows `pos`, the flags, `mnt_id`, and since Linux 5.14 the `ino` field. The counter in `/proc/sys/fs/file-nr` counts open file descriptions, which the manual calls allocated file handles.

Deleting a name lowers the link count, while an open description keeps pointing at the inode. That detail drives the deleted-file puzzle in the blocks and inodes topic below. A descriptor also need not be a disk file. The proc_pid_fd manual says pipes and sockets read as `type:[inode]`, and objects such as epoll instances read as `anon_inode:[eventpoll]`. An epoll instance is the kernel object a program uses to wait on many sockets at once.

**When someone says a process leaked files, ask what kind of descriptor leaked.** Sockets, pipes, regular files and epoll instances each point to a different bug.

#### 2. Three ceilings: per process, per system, and the cap on the cap

A server accepts connections until one day it stops, and the log fills with `Too many open files`. The text comes from one of two errors, and the open(2) manual defines both. The difference tells you where to look, so check the error name before you touch any setting.

A simple way to keep the two apart is to ask who is refusing. With `EMFILE` the process has used up its own allowance, so only that process fails and the other services on the host keep working. With `ENFILE` the whole machine has run out of the shared pool, so every process that needs a new descriptor starts to fail, and even the tools you would use to investigate may stop working.

`EMFILE` means the per-process limit was reached. That limit is `RLIMIT_NOFILE`, with a soft value and a hard value. The kernel enforces the soft value, and an unprivileged process may raise it up to the hard value. The getrlimit(2) manual also says a child inherits its parent's limits, so the value in your own shell says nothing about a service that systemd started.

`ENFILE` means the system-wide limit was reached. That limit is `/proc/sys/fs/file-max`, and `/proc/sys/fs/file-nr` shows allocated handles, free handles and the maximum. The proc_sys_fs manual says the kernel log then contains `VFS: file-max limit <number> reached`. A third file, `/proc/sys/fs/nr_open`, caps how high `RLIMIT_NOFILE` can go, and its default is 1048576.

| Symptom | Limit | Where to read it | Who can raise it |
|---|---|---|---|
| `EMFILE` | RLIMIT_NOFILE soft | `/proc/PID/limits`, line Max open files | the process up to its hard limit, or the unit file |
| Raise refused | RLIMIT_NOFILE hard | same file, second column | privileged process, never above nr_open |
| `ENFILE` | `fs.file-max` | `/proc/sys/fs/file-nr` | root through sysctl |
| `ENOSPC` from `inotify_add_watch` | `max_user_watches` | `/proc/sys/fs/inotify/` | root through sysctl |
| `EMFILE` from `inotify_init` | `max_user_instances` | same directory | root through sysctl |

For a service run by systemd, the limit comes from the unit file. The systemd.exec manual describes `LimitNOFILE=` as a soft and hard pair, written as one value or as `soft:hard`. It says the hard limit nowadays defaults to 524288, and it warns that `select(2)` cannot use descriptors above 1023. It also says descriptors are accounted like other memory, so the reasoning here is to cap memory with `MemoryMax=` and leave the hard limit alone. That is reasoning, not a quote from the manual.

Systems Performance gives the method in its USE appendix. USE stands for utilisation, saturation and errors, and the appendix applies those three questions to each resource. Per-process utilisation is `echo /proc/PID/fd/* | wc -w` against `ulimit -n`. System-wide it is `file-nr` against `file-max`. The book says saturation may not make sense here. Errors are `strace` seeing `EMFILE`, or the `opensnoop -x` tool.

**Before you raise any limit, find out whether the process is leaking.** A higher limit on a leaking process only delays the same outage.

#### 3. Read /proc and lsof before you attach a tracer

The process is still alive, and that is good news. The cheapest evidence needs no tracer and does not slow the service. Read the limit, count the descriptors, and group them by what they point at. Each step takes a few seconds, and together they tell you whether you are looking at a leak or a limit that is simply too low.

```bash
pid=$(pidof gateway)
grep 'Max open files' /proc/$pid/limits
ls /proc/$pid/fd | wc -l
ls -l /proc/$pid/fd | awk 'NR > 1 {print $NF}' | sort | uniq -c | sort -rn | head
```

Read the three commands as a short chain. The first finds the process and asks for its limit. The second counts how many descriptors it holds right now. The third groups them by what they point at, so a single target that repeats rises to the top of the list. If you have time for only one command, run the grouping, because the count alone does not say what is leaking.

The last line shows the shape of the leak. One regular file repeated hundreds of times points to a missing `close`. Hundreds of `socket:[...]` entries point to connections nobody closed. A path ending in ` (deleted)` is the subject of the blocks and inodes topic below.

Reading the links under `/proc/PID/fd` is governed by a ptrace access check, and `fdinfo` files are readable only by the process owner. Run the commands as root or as that user. If you see permission errors here, you are not looking at the bug yet. You are looking at your own access.

`lsof` gives the same view with more columns. How Linux Works, chapter 8, lists `COMMAND`, `PID`, `USER`, `FD`, `TYPE`, `DEVICE`, `SIZE/OFF`, `NODE` and `NAME`. The `FD` column holds a purpose such as `cwd` or `txt`, or a number with an access letter such as `3u`. The `NODE` column is the inode. The lsof manual adds `-p PID` for one process, `+D DIR` for a directory tree, and `+L1` for open files whose link count is below one, which means files deleted while open.

A quick walk through the output helps. The first line of the grouped listing is the biggest pile. If it is a regular file path repeated many times, you have a missing `close` in some code path that opens that file. If it is a line of socket entries, the leak is in network code, and the next question is which connections stay open after their requests finish. Either way you now have a name to take to the developers, which is more useful than a count.

**Use `/proc` first.** It needs no extra package and cannot be missing from a minimal image. Use `lsof` when you want one listing across many processes.

#### 4. strace: how to read what it prints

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

#### 5. Blocks, inodes, and files that are deleted but still open

A disk alert fires at 95 percent. You run `du` and the numbers add up to far less than the alert claims. Or a create fails with `No space left on device` while `df -h` shows half the disk free. Both puzzles exist because a filesystem has two resources, not one. It has a pool of data blocks, and it has a database of inodes. Either pool can run out while the other still has room.

How Linux Works, chapter 4, describes a traditional Unix filesystem as a pool of data blocks plus a database of inodes. An inode records the type, the permissions and where the data lives. A directory inode lists names and the inodes they refer to. The link count is the number of directory entries that point to an inode, and removing a file lowers it by one. When it reaches zero, no names remain and the kernel can delete the inode and its data.

A short walk shows why the two disk puzzles look alike. Suppose a process writes a 20 MB log. The blocks that hold those 20 MB belong to the inode. Removing the name removes one directory entry, so the link count drops to zero. The process still holds its descriptor, though, so the kernel keeps the inode alive. Until the process closes that descriptor, the blocks stay in use. `df` keeps counting them, while `du` no longer finds the file because it has no name left to walk to.

The two commands answer different questions, and that is the whole reason to run both. `df` asks the filesystem how many blocks and inodes are in use. `du` adds up the sizes of the files it can reach by name. A block with no name is counted by `df` and invisible to `du`, and an inode pool that is full can refuse a create while bytes remain free.

On a filesystem with a fixed inode pool, many tiny files can use every inode while most blocks stay free. The symptom is `ENOSPC` on create. `df -h` shows free bytes and `df -i` shows 100 percent inode use. Running both commands is the fastest way to tell the two pools apart. The kernel tmpfs documentation shows the same split in two mount options, `size` and `nr_inodes`, and says the default for `nr_inodes` is half the number of physical RAM pages. Scenario 3 in Part 2 builds a tiny tmpfs to reproduce the error without root.

The fix for an inode shortage differs from the fix for a block shortage. Deleting a few large files may do nothing for inodes if the directory still holds a million tiny ones, and deleting the wrong files wastes the few minutes you have. Count first, then choose what to remove, and say which pool you freed.

The other puzzle is the deleted file that still holds space. A process opened a log file, and then someone or a rotation tool ran `rm`. The name is gone, so `ls` and `du` cannot see it, but the process still holds a descriptor. The kernel keeps the blocks until that descriptor closes, so `df` still counts them. The proc_pid_exe manual says an unlinked path is shown with ` (deleted)` appended, and the lsof manual says `+L1` selects open files that were unlinked.

Two things here are not sourced from a manual. That the kernel keeps the blocks until the last descriptor closes is standard Unix behaviour. The ` (deleted)` marker on `/proc/PID/fd` links, as opposed to `/proc/PID/exe`, is not quoted from a manual either. Scenario 2 in Part 2 checked both in the container. The link read `/tmp/ch04-s2.Fi38Mc/app.log (deleted)`, `df` used space did not move after `rm`, and it fell by about 20 MB after the truncate.

If the process is still running, you can usually fix this without a restart. Copy what you want out of `/proc/PID/fd/N`, then truncate through the same link, which frees the blocks while the process keeps writing. The lasting fix is to make the writer reopen its file after rotation, so that the old descriptor is closed for good.

The rescue step deserves a plain explanation, because it sounds risky. The file under `/proc/PID/fd/N` is the same file the process writes to, reached through a second name. Copying it first gives you a safe record. Truncating it through that link sets its length to zero, which frees the blocks. The process keeps its descriptor and keeps writing from its current offset, so the file may show a hole of zeros for a moment, but the disk space comes back. Nothing is restarted, and no other process loses its place.

Log rotation is the usual way this happens. A tool renames or deletes the old log and starts a fresh one, but a service that opened the old file keeps writing into it. The new log stays small, the old file grows in the dark, and the disk fills while every directory listing looks normal. Many logging setups send a signal or call a reopen function for this reason. When you find a deleted file held open after a rotation, the question to ask the team is whether the writer was told to reopen.

**Always put the question in two halves.** Out of bytes, or out of inodes? Then ask who still holds the files that someone deleted.

#### 6. Permission checks beyond the mode bits

Back to the opening question. The file is mode 666 and the service still cannot open it. The mode bits are one layer of several, and the errno narrows the list before you check anything. Treat the mode as the first of several layers, not as the whole answer.

The path comes first. The path_resolution(7) manual says the kernel walks a path one component at a time and needs search permission on each directory. A missing search bit gives `EACCES`. A file with mode 666 inside a directory with mode 600 cannot be opened by anyone except root, and chmod on the file does not help. The file is fine, and the door in front of it is locked.

Think of a path as a set of rooms. You need permission to pass through each room on the way to the file, and the file itself is the last door. A missing search bit on any room, even one you did not expect, stops the walk before the file is reached. That is why the check starts with the directories and not with the file.

Next is who the process really is. The mode bits use the effective user ID and the group IDs of the process, including supplementary groups. Look at the process, not at your shell. `/proc/PID/status` shows `Uid` and `Groups`. A service started by systemd has the groups its unit gave it. If you added the account to a group later, a running process probably keeps its old list. That is reasoning from the credentials manual, and a test in the container agreed with it. A running `sleep` started as user `u` showed `Groups: 1001`, and after `usermod -aG g1 u`, `id u` listed two groups while the running process still showed only `1001`.

Then come the classes. The path_resolution manual says the owner bits apply when the effective user ID equals the file owner, the group bits when the group matches, and the other bits otherwise. Only the first matching class counts. This is the surprising part, and it trips people up because the group bits look like they should help. For the owner they do not, because the owner class is decided first and the search stops there. If the service owns the file and the owner bits are `r--`, it cannot write even when the group bits say `rw-`, because the group bits are never consulted for that process.

Then the ACL. The acl(5) manual says that when a mask entry exists, the group bits of the mode are the mask. The mask is the most that any named user or named group can receive. So `chmod 640` on a file with a named entry of `rw-` sets the mask to `r--`, and the named user can only read. `getfacl` prints `#effective:` beside such an entry, and `ls -l` shows a trailing `+` according to Supercomputers for Linux SysAdmins, chapter 12. Scenario 5 in Part 2 reproduces it.

Then the mount. The mount manual lists `ro`, `noexec` and `nosuid`. A read-only mount gives `EROFS` on any write. A `noexec` mount refuses to run binaries from it, and the execute bit is never consulted. A `nosuid` mount ignores setuid bits and file capabilities. A read-only bind mount makes only that mount read-only, and the manual says the original filesystem stays writable. Scenarios 4 and 7 in Part 2 reproduce the first two.

Then the inode flags. The chattr manual says an immutable file cannot be modified, deleted, renamed or linked, and cannot be opened for writing. Only a process with `CAP_LINUX_IMMUTABLE` can set or clear the flag. `ls -l` does not show it, so use `lsattr`. The error is `EPERM`, so an `EPERM` in a root shell should make you think of this flag. Scenario 8 in Part 2 reproduces it.

Then mandatory access control. The capabilities manual says `CAP_DAC_OVERRIDE` bypasses discretionary checks, meaning mode bits and ACLs. The AppArmor manual says a confined process is restricted even as root, and that profiles run in enforce or complain mode. For evidence, the ausearch manual gives `ausearch --start today -m avc -i` for SELinux denials, and the Kubernetes AppArmor page says denials appear in `dmesg` and in `journalctl`. The commands `getenforce`, `ls -Z` and `restorecon` were not verified against a manual, so check them before you quote them.

Last come capabilities and user namespaces, covered in the containers topic below. `/proc/PID/status` shows the sets as `CapEff` and `CapBnd`.

| Layer | What is checked | Evidence on the box |
|---|---|---|
| Path | search permission on each directory | `namei -l PATH`, `strace -e trace=%file` |
| Identity | effective user, group, supplementary groups | `/proc/PID/status` |
| Mode class | first matching class only | `stat -c '%U %G %a'` |
| ACL | named entries limited by the mask | `getfacl` |
| Mount | `ro`, `noexec`, `nosuid` | `/proc/self/mountinfo`, `findmnt` |
| Inode flags | immutable, append-only | `lsattr` |
| MAC | SELinux, AppArmor policy | `ausearch -m avc`, `dmesg` |
| Capabilities, userns | bypass rights, ID mapping | `CapEff`, `/proc/PID/uid_map` |

The table is a checklist, and the rows are not a random list. The top rows are the cheapest and most common causes, and the lower rows need more privilege or more knowledge of the host. Work downward only when the rows above come back clean. In practice most real cases are settled by the path or the mode class in the first few minutes, and the rest of the table is there for the cases that survive that first pass.

Both `namei -l` and `findmnt` ran in the container. Neither is quoted from a manual in the sources, so check the flags on your box. The helper `ch04_access_check.py` models the path walk, class order, ACL mask, mounts, immutable flag and root bypass, and its 11 tests cover each rule.

**In the interview, say the layers in this order, and say which one the errno points to.** That shows you do not guess.

#### 7. Containers and Kubernetes change the answer

A pod that works on your laptop fails in the cluster with `Permission denied` or `Read-only file system`. The cause is almost always a setting, not a bug in the application. Four settings are worth knowing well enough to recite, and each one turns a familiar Linux rule into a container rule.

A useful habit is to ask what the container is before asking what the process is. A container is an ordinary process with its own view of the filesystem, a set of capabilities, an ID mapping and a list of mounts. The pod spec can change each of those four things. If a file works on your laptop and fails in the cluster, one of them differs, and the pod spec usually tells you which one.

Read-only root filesystem. The Kubernetes security context page says `readOnlyRootFilesystem` mounts the container's root filesystem as read-only, so any write returns `EROFS`. The app must write only to volumes. The companion manifest below gives two `emptyDir` volumes. The volumes page says an `emptyDir` is created when the pod is assigned to a node, survives container crashes, and is deleted permanently when the pod leaves the node. Production Kubernetes, chapter 4, adds that writes to the container's own filesystem are lost on restart.

```yaml
# code/part20/ch04_ro_rootfs_pod.yaml
# Companion to scenario 7: a read-only root filesystem in Kubernetes.
# The container can write only to the two emptyDir mounts. Writing anywhere else
# fails with "Read-only file system" (EROFS).
apiVersion: v1
kind: Pod
metadata:
  name: ro-rootfs-demo
spec:
  containers:
    - name: app
      image: busybox:1.36
      command: ["sh", "-c", "touch /tmp/ok && echo tmp-ok; touch /etc/nope; echo etc-exit=$?; sleep 3600"]
      securityContext:
        readOnlyRootFilesystem: true
        allowPrivilegeEscalation: false
        runAsNonRoot: true
        runAsUser: 10001
        capabilities:
          drop: ["ALL"]
      volumeMounts:
        - name: tmp
          mountPath: /tmp
        - name: cache
          mountPath: /var/cache/app
  volumes:
    - name: tmp
      emptyDir: {}
    - name: cache
      emptyDir: {}
```

Walk through a real pod failure the same way. A job writes a checkpoint to a mounted volume and fails with `Permission denied`. First confirm the errno in the application log. Then exec into the container and read the process's user and groups from `/proc/self/status`. Next compare the owner of the mounted directory with that user, using `ls -ln` so that numbers show instead of names. If the owner and the process do not match, the next question is whether `fsGroup` was set and whether the volume type honours it. Only after those checks do you consider capabilities and policy profiles. The order keeps the search short.

The fsGroup setting. The security context page says that when `fsGroup` is set, Kubernetes by default recursively changes ownership and permissions of the volume contents at mount time. That can be slow on large volumes, and `fsGroupChangePolicy: OnRootMismatch` skips the change when the root directory already matches. The field has been stable since 1.23. Think of `fsGroup` as the setting that makes a shared volume writable for a group the process belongs to, without the image having to know that group in advance.

User namespaces. The user_namespaces manual says a new namespace starts with no ID mapping, and unmapped IDs show up as the overflow ID, 65534 by default. A process that creates one gets full capabilities inside it and none in the parent, so root in the container has no override over files owned by an unmapped ID. The Kubernetes page says pods opt in with `hostUsers: false`, that the feature is stable since 1.36 and first appeared in 1.28, and that it needs idmap mounts, which in practice means Linux 6.3 or later. It also says `runAsUser` and `fsGroup` refer to IDs inside the container, so volume ownership does not change.

In plain words, a user namespace is a private phone book for IDs. Inside the container, uid 0 can be a root that is not root on the host, and files written by the host user appear under a different number inside. That is why `ls -ln` matters here. The number on disk and the number the process sees can differ, and a permission check uses the mapped value.

Dropped capabilities and policy modules. A manifest with `capabilities: drop: ["ALL"]` leaves uid 0 without `CAP_DAC_OVERRIDE`, so even root follows the mode bits. AppArmor and SELinux settings in the pod spec add the policy layer. Production Kubernetes, chapter 12, shows a Pod Security Policy example. The Kubernetes documentation says it was removed in 1.25, so take the ideas from the book and not the object itself.

**When a pod fails to read or write a file, ask five questions in order.** Which errno? Is the root read-only? Which user and groups does the process have inside the container? Does the volume owner match `fsGroup`? Are capabilities dropped or a policy profile applied?

### How to answer out loud

Rehearse the order of speech. The interviewer is not only listening for the right command. They want to hear the sequence of reasoning you would follow on a real box, one step at a time, with a reason before each command.

A good answer sounds like a colleague thinking out loud. Say what you suspect, say what the next command should show, then run it and compare the result with what you expected. Nobody expects you to remember every flag. They do expect you to know which question each command answers.

#### Question 1. "A service logs Too many open files. What do you do?"

Say the order. Confirm the errno first, because `EMFILE` is per process and `ENFILE` is system-wide. Read the evidence without tracing: the entries in `/proc/PID/fd`, the soft limit in `/proc/PID/limits`, and `file-nr` against `file-max`. Group the descriptors by target to see what leaked.

Then decide. A count at the limit with one repeated file or many sockets is a leak, so restart and file the bug. A count far below the limit means the limit may suit a connection-heavy service badly, so raise `LimitNOFILE=` and justify the number. Name the trade-off: a raised limit hides a leak.

#### Question 2. "df shows the disk is full but du finds nothing. Why?"

Check deleted-but-open files first with `lsof +L1`, because they are the commonest surprise on log-heavy hosts. Then a filesystem mounted over a directory that holds files, then another mount that `du -x` skipped, then inodes if the error is `ENOSPC` with free bytes.

State the fix in two steps. Immediately, copy out and truncate through `/proc/PID/fd/N`. Permanently, make the writer reopen after rotation. The trade-off is that truncating loses content, so copy first. A likely follow-up is what `du` shows after the process exits. The space is freed and the numbers agree again. Another follow-up is why you cannot simply delete the file again, and the answer is that the name is already gone, so the only handle left is the descriptor. That is the whole reason for the `/proc` route.

#### Question 3. "The file is 666 and root runs the service, but it cannot open it."

Do not start with chmod. Say the mode bits are one layer of several and name the errno you expect. `EACCES` means check the path walk, the ACL mask, noexec and policy modules. `EPERM` means the immutable flag and capabilities. `EROFS` means the mount. Then run `strace -e trace=%file -e status=failed` on that one process to see the failing call and path.

Name the classic traps. A directory on the path without search permission. An ACL mask that a later `chmod` lowered. An immutable flag that `ls -l` never shows. A service that is root only in name, in a container with every capability dropped. If asked how root can be refused, answer that `CAP_DAC_OVERRIDE` is missing, a mandatory policy denies it, or the file is immutable.

#### Question 4. "How would you use strace on production, and what do you look at?"

Open with the risk. `ptrace` breakpoints on every syscall slowed the book's `dd` by a factor of 73, so you read `/proc`, `lsof` and logs first. If you trace, attach to one process briefly with `-p PID`, add `-f` for threads, filter with `-e trace=%file` or `-e status=failed`, and write to a file with `-o`.

Then say how you read it. Find the first failing call, read the errno, use `-T` for slow calls and `-c` for a count of failures. For a hung process, the last line is probably the call it is blocked in. Close with `perf trace` or a BPF tool for system-wide work.

#### Question 5. "A pod works locally and fails in the cluster with Permission denied."

Ask for the errno and name `Read-only file system` as the other common one. List the pod-level causes: `readOnlyRootFilesystem`, a non-root `runAsUser` against root-owned image files, `fsGroup` not matching the volume, dropped capabilities, an AppArmor or SELinux profile, and user namespaces. Read the pod spec and `/proc/self/status` inside the container, and check the volume owner with `ls -ln`, because numbers show the real mapping.

### Worked scenarios

Each scenario has a script in the source code folder `code/part20/`, which this study chapter does not include. Every script refuses to run as root unless it needs root, works only inside a directory from `mktemp -d`, and cleans up on exit. Run `bash SCRIPT answer` to print the answer key without running anything. Scripts that need a mount use a throwaway user and mount namespace. If the kernel disables that, they exit with status 77. All eight scripts and the bonus script were run in the container.

If you want to practise, run each script with the word answer first. That shows you what the right conclusion looks like before you read the output. It is also the order you would follow in an interview, where you name the cause before you look for proof.

The scripts are `ch04_s1_emfile.sh`, `ch04_s2_deleted_open.sh`, `ch04_s3_inodes.sh`, `ch04_s4_noexec.sh`, `ch04_s5_acl_mask.sh`, `ch04_s6_dir_search.sh`, `ch04_s7_readonly_mount.sh` and `ch04_s8_immutable.sh`, numbered like the scenarios.

A bonus script, `ch04_s9_userns_ids.sh`, prints how a user namespace maps IDs.

#### Scenario 1: the gateway that stops accepting

Problem. The log says `Too many open files` and new requests fail. Restarting fixes it for about an hour.

Reasoning. A restart that helps for a while is the signature of a leak. Compare the descriptor count with the soft limit of that process, then look at what the descriptors point at. The script runs a leaker that lowers its own soft limit to 24 and opens one file until `open` fails. Real output: 23 entries in `/proc/PID/fd` against a soft limit of 24, 19 of them the same data file, and `file-nr` at `702 0 604700`. The helper printed `verdict: close to the limit`.

<details><summary>Answer key</summary>

The process holds almost as many descriptors as its soft `RLIMIT_NOFILE`, and nearly all point at one file, so a `close` is missing. It is `EMFILE`, not `ENFILE`, because the system counter is far from its maximum. Restart for recovery, or use `prlimit` with privilege. The lasting fix is in the code.

</details>

#### Scenario 2: the disk that is full of nothing

Problem. An alert says a filesystem is 92 percent used. `du -sh /var/log` shows 3 GB on a 100 GB volume, and someone deleted the big log an hour ago.

Reasoning. `du` walks names and `df` asks the filesystem for used blocks. If they disagree, some blocks have no name, and the usual owner is a process that still has the file open. In plain terms, the blocks are still in use but nothing in the directory tree points at them any more. A quick test is to ask whether the used number moves after the delete. If it does not, the blocks are held by a descriptor. The script holds a 20 MB file open, removes the name, then rescues and truncates it through `/proc`. Real output: used space was 27069364 KB before and after `rm`, `stat -L` showed `size=20971520 bytes, links=0`, `lsof` listed the file with `NLINK` 0, and after the truncate the size was 0 and used space fell to 27048884 KB.

<details><summary>Answer key</summary>

`rm` removed the name but the process holds a descriptor, so the blocks stay allocated. Find it with `lsof +L1` or a scan of `/proc/*/fd`. Copy out what you need, truncate with `: > /proc/PID/fd/N`, and fix the writer to reopen after rotation. `df -i` rules out inodes.

</details>

#### Scenario 3: no space left, but half the disk is free

Problem. A batch job writing many tiny files fails with `No space left on device`, and `df -h` shows 60 percent free.

Reasoning. A create needs an inode, so check `df -i`. The script mounts a private tmpfs with `size=8m` and `nr_inodes=40` in a throwaway namespace and creates files until the error appears. Real output: `created 39 files, then: ... No space left on device`, `df -h` showing 8.0M available at 0% used, and `df -i` showing 40 inodes, 40 used, 100%. It needed the unconfined seccomp profile described at the top of Part 2.

<details><summary>Answer key</summary>

The inode pool is exhausted. Remove or archive the tiny files, find which directory owns them, and stop the writer from making millions of small files. For a real ext4 volume you can create it with more inodes next time. For ext4, `mkfs.ext4 -N 20000` worked in the container, and `dumpe2fs -h` showed the inode count change from 4096 to 20000 on a 16 MB image file.

</details>

#### Scenario 4: mode 755 and still Permission denied

Problem. An installer drops a script on a data volume. It is mode 755 and owned by the right user, yet running it prints `Permission denied`, and `chmod +x` changes nothing.

Reasoning. Correct bits with a refusal on execute point at the mount. The mount manual says `noexec` means no direct execution of binaries. The script mounts a tmpfs with `noexec` and tries four things: run the file, show the options, run it through `sh`, and remount with `exec`. Real output: the direct run printed `Permission denied` with exit status 126, `mountinfo` listed `rw,noexec,relatime`, and `sh run.sh` printed `it ran`. Correction found by running it: `mount -o remount,exec` failed with `EINVAL`, because mount(8) resends the tmpfs `uid=` and `gid=` options, which a remount rejects. The script now uses `mount -o remount,bind,exec`, which printed `it ran` on the direct run.

<details><summary>Answer key</summary>

The filesystem is `noexec`, so `execve` fails with `EACCES` before the mode bits matter. Prove it with the mount options and with `strace` showing `execve` returning `EACCES`. Run the program from another mount, or remount only if policy allows.

</details>

#### Scenario 5: the ACL that a chmod cancelled

Problem. A deploy script gives the service account write access through an ACL. A hardening job later runs `chmod 640` on the file. The service can only read, though `getfacl` still shows `rw-`.

Reasoning. With a mask present, the group bits of the mode are the mask, and the mask limits named entries. The script grants a made-up numeric user ID write access, runs `chmod 640`, prints `getfacl` before and after, and widens the mask. Real output after the `chmod 640`: `-rw-r-----+` in `ls -l`, and `user:12345:rw-	#effective:r--` with `mask::r--` in `getfacl`. After `setfacl -m m::rw` the mask line was `mask::rw-`.

<details><summary>Answer key</summary>

The named entry is intact but the mask is `r--`, so the effective right is read-only. Fix it with `setfacl -m m::rw FILE`. The helper `ch04_access_check.py` models this rule.

</details>

#### Scenario 6: readable file, locked directory

Problem. A secrets file is mode 644 and the service, its owner, still gets `Permission denied`. A colleague already ran `chmod 777` on it.

Reasoning. The path walk comes before the file. The directory above has mode 600, so it has no search bit, and opening anything below it fails with `EACCES`. The script builds this, shows that even `chmod` on the file fails, and shows that `ls` of the directory works while opening a file inside does not. Real output on Linux as user `u`: `cat` printed `Permission denied`, `chmod 777` on the file printed `cannot access ... Permission denied`, `ls` of the directory listed `app.conf`, `namei -l` showed `app.conf - Permission denied` under a `drw-------` directory, and `strace` printed `openat(...) = -1 EACCES`.

```bash
# code/part20/ch04_s6_dir_search.sh
#!/usr/bin/env bash
# Scenario 6: the file is readable by everyone but open() says "Permission denied".
# The directory above it has no search (x) permission. chmod on the FILE cannot help.
# Run as a normal user on Linux: bash ch04_s6_dir_search.sh   (answer key: ... answer)
# Safe: temp dir only.
set -u
if [ "${1:-}" = answer ]; then
  cat <<'KEY'
Cause: opening a path needs search (x) permission on every directory on the way down. The
       directory had r-- but no x, so the kernel stops at that directory with EACCES.
Proof: strace -e trace=%file shows openat(...) = -1 EACCES. namei -l (if installed) shows the
       directory with no x. ls DIR works (read) while stat DIR/file fails (search).
Not the cause: the file's own mode.
Fix now: chmod u+x (or the right class) on the directory. Check EVERY parent, not only the last.
Fix for good: give directories 755 or 750 by default; use setgid directories for shared groups.
KEY
  exit 0
fi
[ "$(uname -s)" = Linux ] || { echo "Linux only. Use a Linux VM or container." >&2; exit 2; }
[ "$(id -u)" -ne 0 ] || { echo "Run as a normal user, not root." >&2; exit 2; }
W=$(mktemp -d "${TMPDIR:-/tmp}/ch04-s6.XXXXXX") || exit 1
trap 'chmod -R u+rwx "$W" 2>/dev/null; rm -rf "$W"' EXIT
mkdir "$W/secret"
echo "token" > "$W/secret/app.conf"
chmod 644 "$W/secret/app.conf"
chmod 600 "$W/secret"            # r and w for the owner, but no x
echo "--- 1. the file looks fine"
ls -ld "$W/secret"
echo "--- 2. open it"
cat "$W/secret/app.conf"; echo "exit status: $?"
echo "--- 3. chmod on the file does nothing for this"
chmod 777 "$W/secret/app.conf" 2>&1 | head -1
cat "$W/secret/app.conf" 2>&1 | head -1
echo "--- 4. reading the directory works, searching it does not"
ls "$W/secret" 2>&1 | head -2
echo "--- 5. the walk, if namei and strace exist"
command -v namei >/dev/null && namei -l "$W/secret/app.conf" 2>&1 | tail -3
command -v strace >/dev/null && strace -e trace=%file cat "$W/secret/app.conf" 2>&1 | grep -E 'EACCES' | head -2
echo "--- 6. fix"
chmod 700 "$W/secret"
cat "$W/secret/app.conf"
```

<details><summary>Answer key</summary>

The directory lacks the search bit, so the kernel cannot descend through it, and the file's own mode never matters. Check every parent directory, not just the last. `namei -l` prints the mode of each component if it is installed. Use 755 or 750 as the default for directories that hold readable files.

</details>

#### Scenario 7: mode 777 and Read-only file system

Problem. A container writes a lock file at startup and crashes with `Read-only file system`. The directory is mode 777 and owned by the service user.

Reasoning. The error text is the clue. `Permission denied` is `EACCES`, and `Read-only file system` is `EROFS`, which the open(2) manual lists for a write on a read-only filesystem. The script makes a bind mount, remounts it read-only as the mount manual describes, and shows writes and deletes failing inside the namespace while the original directory stays writable outside. Kubernetes gives the same effect with `readOnlyRootFilesystem: true`, shown in the manifest in the containers topic above. The lesson for the console is that a read-only mount beats the mode bits. Even a directory that everyone can write to returns `EROFS` once the mount is read-only, because the mount check runs first. Real output: `Read-only file system` on the write and on `rm`, mount flags `ro,relatime`, the read printed `one`, and the outside write printed `write ok`. It needed the unconfined seccomp profile. The pod manifest's container settings were also run with Docker: `docker run --read-only --user 10001 --cap-drop ALL` on `busybox@sha256:73aaf090f3d85aa34ee199857f03fa3a95c8ede2ffd4cc2cdb5b94e566b11662` printed `tmp-ok`, then `touch: /etc/nope: Read-only file system` and `etc-exit=1`. That is the same kernel behaviour, not a Kubernetes run.

<details><summary>Answer key</summary>

The mount is read-only, so any write returns `EROFS` before any ownership check. Write to a mounted volume such as `emptyDir`, or fix the path the app uses. Keep the root read-only and give the app scratch space instead.

</details>

#### Scenario 8: root cannot delete the file

Problem. A config file resists every change. `rm -f` as root says `Operation not permitted`, and the file is owned by root with mode 644.

Reasoning. `Operation not permitted` is `EPERM`, a different error from `EACCES`. With root and normal modes, think of inode flags. `ls -l` does not show them and `lsattr` does. The script needs root or passwordless sudo and a filesystem such as ext4 or XFS. It sets the flag on one temp file, shows the refusals and `lsattr`, and clears the flag on exit. Real output as root with `--cap-add LINUX_IMMUTABLE`: the append, `chmod` and both `rm` calls printed `Operation not permitted`, `lsattr` printed `----i---------e-------`, and after `chattr -i` the write worked. Correction found by running it: root in a default container does not have `CAP_LINUX_IMMUTABLE`, so `chattr +i` itself failed with `Operation not permitted` and the script exited with status 77. This confirms the capability rule in the permission layers above. It also worked on a tmpfs.

<details><summary>Answer key</summary>

The file has the immutable attribute. Mode, owner and ACL are not the cause. Run `lsattr`, then `chattr -i` as root after finding out who set it and why.

</details>

#### Bonus: how a user namespace maps IDs

The bonus script `ch04_s9_userns_ids.sh` prints how a user namespace maps IDs. Use it to see the mapping that the containers topic above describes. An unmapped ID shows up as the overflow ID, 65534 by default, as the user_namespaces manual describes.

### Drill questions

Answer these without notes, then open the answers. Imagine a colleague on the next desk asking them one at a time while you keep typing.

<details><summary>1. What is the difference between EMFILE and ENFILE, and where do you read each limit?</summary>

`EMFILE` is the per-process limit, `RLIMIT_NOFILE`, read in `/proc/PID/limits` as Max open files. `ENFILE` is the system-wide limit, `/proc/sys/fs/file-max`, and `/proc/sys/fs/file-nr` shows allocated, free and maximum.

</details>

<details><summary>2. Why does ulimit -n in your shell not tell you the limit of a running service?</summary>

A child inherits its parent's limits at creation, so each process has its own values. A service started by systemd gets them from its unit. Read `/proc/PID/limits` of the service itself.

</details>

<details><summary>3. Give the Systems Performance command for per-process descriptor use.</summary>

`echo /proc/PID/fd/* | wc -w`, compared with `ulimit -n` for that process. System-wide, compare `file-nr` with `file-max`.

</details>

<details><summary>4. What do socket:[2248868] and anon_inode:[eventpoll] mean in /proc/PID/fd?</summary>

The first is a socket, and the number is its inode, which you can look up under `/proc/net`. The second is an epoll instance, a descriptor with no file behind it.

</details>

<details><summary>5. strace slows a process badly. Why, and what do you use for system-wide work?</summary>

It uses `ptrace` breakpoints on entry and exit of all system calls, even when you filter, so syscall-heavy programs can slow by an order of magnitude. The book's example is a factor of 73. Use `perf trace`, Ftrace, or a BCC or bpftrace tool, which buffer events in the kernel.

</details>

<details><summary>6. df -h shows 40 percent free and a create fails with ENOSPC. Name two causes.</summary>

The inode pool is exhausted, which `df -i` shows. Or an inotify watch limit was reached, if the failing call was `inotify_add_watch`. On a tmpfs it can also be the `nr_inodes` mount option.

</details>

<details><summary>7. df shows far more used than du does. What is the cause and the fix without a restart?</summary>

A deleted file is still held open by a process. Find it with `lsof +L1`. Copy out what you need from `/proc/PID/fd/N`, then truncate through the same link, and make the writer reopen its file after rotation.

</details>

<details><summary>8. Root cannot write a file. Which errno suggests an immutable flag, and how do you see it?</summary>

`EPERM`, printed as Operation not permitted. `ls -l` does not show the flag, so use `lsattr`. Clearing it needs `CAP_LINUX_IMMUTABLE`.

</details>

<details><summary>9. A named-user ACL entry says rw-, yet the user cannot write. What do you check?</summary>

The mask. With a mask entry present, the group bits of the mode are the mask, and it limits named entries. A `chmod 640` sets it to `r--`. `getfacl` prints `#effective:` beside the entry. Fix it with `setfacl -m m::rw`.

</details>

<details><summary>10. Why does a pod with a read-only root fail writing /etc even as root?</summary>

`readOnlyRootFilesystem` mounts the root read-only, and a read-only mount returns `EROFS` before ownership or mode is checked. Give the app a writable volume such as `emptyDir` for the paths it really writes.

</details>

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

Each case uses the commands from this chapter. Commands that were not run in the source material are marked `(not verified here)`. Check their flags on your own system before you run them. The full list is at the end of this section.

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

What the output tells you: `df -i` at or near 100 percent with plenty of free bytes is the inode pool running out, not the block pool. The `find` count shows which directory owns the files. A single directory with hundreds of thousands of entries is the usual source. The `lsof` output names the process that keeps creating them. Scenario 3 in Part 2 shows the same pattern on a small tmpfs.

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

### Not verified here

The commands and flags below appear in the sections above, but the source material did not run them in the container. Check them on your system before you rely on them in the round.

- `ps -o pid,stat,etime,comm`, `ps -eo pid,pcpu,rss,comm --sort=-pcpu`
- `tr '\0' ' ' < /proc/PID/cmdline`
- `cat /proc/PID/io`, `cat /proc/PID/wchan`, `cat /proc/PID/stack`
- `renice +19 -p PID`, `kill -STOP PID`, `kill -TERM PID` (standard signals, but not run here)
- `find /data -xdev -printf '%h\n'`, `ls -f`
- `umount -l`
- The hung-task text in `dmesg`
- `getenforce`, `ls -Z`, `restorecon`, the exact flags of `namei -l` and `findmnt`, which the source ran in the container but did not check against a manual
- The two source lists, "What the container run showed" and "Not verified", which are not in the source file
