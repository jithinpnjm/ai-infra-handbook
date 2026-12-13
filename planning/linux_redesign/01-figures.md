# Figure briefs: Linux chapter 01, boot and processes

Six figures for `docs/prelim-handbook/linux/01-boot-and-processes.md`. Each figure shows one idea. Labels are taken from the chapter's own words. Each figure has one orange label that names what goes wrong or what to check.

Existing chapter images (`/img/linux-prelims/...jpg`) stay in place. These briefs are for the new or redrawn figures only.

---

## Figure 1: boot stages overview

- Slug: `01-boot-stages-overview`
- Section: 1.14, `### 1. The big picture`
- One idea: boot is seven hand-offs, and each stage loads the next one.
- Labels (6):
  - `Stage 1: firmware`
  - `Stage 2: boot loader`
  - `Stage 3: kernel`
  - `Stage 4: root filesystem`
  - `Stage 5: init as PID 1`
  - `Stage 7: login service`
- Steps:
  1. Power on. The firmware runs POST and picks a boot device.
  2. The boot loader finds the kernel image on disk and loads it with its parameters.
  3. The kernel initialises devices and drivers.
  4. The kernel mounts the root filesystem, using the initramfs when needed.
  5. The kernel starts `init` as PID 1.
  6. `init` starts the rest of the system.
  7. A login service becomes available.
- Orange label: `Hangs before the GRUB menu: check firmware or the boot loader`

---

## Figure 2: initramfs hand-off to PID 1

- Slug: `02-initramfs-handoff-pid1`
- Section: 1.14, `### 5. The initial RAM filesystem (initramfs)`, ending at `### 6. init`
- One idea: the initramfs is a temporary root in RAM that finds the real root, then `switch_root` hands control to the real `init`.
- Labels (7):
  - `initramfs (temporary root in RAM)`
  - `/init`
  - `storage and RAID modules`
  - `mount the real root`
  - `switch_root`
  - `real init (PID 1)`
  - `(initramfs) prompt`
- Steps:
  1. The boot loader loads the kernel and the initramfs into memory.
  2. The kernel unpacks the initramfs as a temporary root filesystem in RAM.
  3. The kernel runs `/init` from it.
  4. `/init` loads the storage, RAID, LVM, LUKS and network modules.
  5. `/init` mounts the real root.
  6. `switch_root` replaces the temporary root with the real one.
  7. `switch_root` execs the real `init`, which has PID 1.
- Orange label: `(initramfs) prompt: read the device message before typing anything`

---

## Figure 3: process lifecycle with zombie and orphan

- Slug: `03-process-lifecycle-zombie-orphan`
- Section: 1.8, `### 2. What a process is`, under `#### Where processes come from: fork and exec` and `#### Zombies and orphans`
- One idea: a child is created by fork, runs by exec, exits with a status, and stays a zombie until its parent calls wait.
- Labels (8):
  - `fork()`
  - `copy-on-write`
  - `exec`
  - `exit status`
  - `wait()`
  - `zombie (state Z)`
  - `orphan`
  - `PID 1 reaps`
- Steps:
  1. The parent calls `fork()`, and the child is a copy with a new PID.
  2. Both share memory pages copy-on-write.
  3. The child calls `exec` to run a different program. The PID stays the same.
  4. The child exits and leaves its exit status in the process table.
  5. The parent calls `wait()` and collects the status. The entry is gone.
  6. If the parent never calls `wait()`, the child is a zombie.
  7. If the parent exits first, the child is an orphan. The kernel gives it to PID 1, which reaps it.
- Orange label: `Zombie stays: restart or signal the parent, because kill cannot remove it`

---

## Figure 4: signals, who can catch what

- Slug: `04-signals-catch-or-not`
- Section: 1.8, `### 4. Signals`, under `#### What a process can do with a signal`
- One idea: most signals can be caught by a handler, but SIGKILL and SIGSTOP are always acted on by the kernel.
- Labels (8):
  - `SIGTERM (15)`
  - `SIGHUP (1)`
  - `SIGINT (2)`
  - `SIGKILL (9)`
  - `SIGSTOP (19)`
  - `handler runs`
  - `default action`
  - `cannot be caught`
- Steps:
  1. A sender runs `kill` with a signal, or the kernel sends one, such as Ctrl-C.
  2. The kernel delivers the signal to the process.
  3. If the process has a handler for it, the handler runs. This covers SIGTERM, SIGHUP and SIGINT.
  4. If there is no handler, the default action applies. For SIGTERM that is terminate.
  5. SIGKILL and SIGSTOP skip the handler. The kernel acts on them directly.
  6. Escalate in order: try `kill` (SIGTERM) first, and use `kill -9` (SIGKILL) only when the process does not respond.
- Orange label: `kill -9 on a D-state process does nothing until the I/O ends`

---

## Figure 5: process states R S D T Z and how to find them

- Slug: `05-process-states-and-how-to-find-them`
- Section: 1.8, `#### Process states`, with the commands from `### 3. Looking at processes from outside` (`ps`)
- One idea: each process is in exactly one state letter, and the letter tells you whether a kill can work.
- Labels (8):
  - `R running / runnable`
  - `S interruptible sleep`
  - `D uninterruptible sleep`
  - `T stopped`
  - `Z zombie`
  - `ps axo stat,pid,wchan,comm`
  - `/proc/PID/wchan`
  - `PPID`
- Steps:
  1. Run `ps axo stat,pid,wchan,comm` to list each process with its state letter.
  2. Read the first letter. R and S are normal. Most processes sit in S.
  3. T means stopped. `kill -CONT` resumes it.
  4. D means waiting in the kernel. Read `/proc/PID/wchan` (and `/proc/PID/stack` as root) to see where it waits.
  5. Z means a finished process. Find its parent with `ps axo stat,ppid,pid,comm`.
  6. Fix the cause for D (mount or device) or the parent for Z. Do not expect kill to work for either.
- Orange label: `D state: do not kill it, fix the NFS mount or the device first`

---

## Figure 6: first resource-monitoring commands

- Slug: `06-first-resource-monitoring-commands`
- Section: 1.8, `### 8. First resource monitoring: CPU time, memory, I/O`
- One idea: CPU, memory and I/O each have a command that answers one narrow question, and you read them in a fixed order.
- Labels (8):
  - `uptime: load average`
  - `nproc: CPU threads`
  - `vmstat 2: second line`
  - `free -h: available`
  - `top: P sorts by CPU`
  - `iostat -xz 2: await`
  - `pidstat -u -r -d -t 2`
  - `sar: history`
- Steps:
  1. Run `uptime` and compare the load with `nproc`.
  2. Run `vmstat 2` and read the second line. Check `r`, `b`, `si`, `so` and `wa`.
  3. Run `free -h` and read the available figure, not free.
  4. Run `top`, press `P` to sort by CPU, and press `1` for per-CPU rows.
  5. Run `iostat -xz 2` and read `await` for slow disks.
  6. Run `pidstat -u -r -d -t 2` to see which process uses CPU, memory and disk.
  7. Run `sar` to look back at what happened earlier.
- Orange label: `Load high, CPUs idle: check b and wa in vmstat before anything else`
