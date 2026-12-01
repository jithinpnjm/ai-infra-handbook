---
id: "ph-linux-05"
title: "systemd, logging, time and cron"
sidebar_label: "5. systemd, logs and time"
sidebar_position: 5
description: "systemd units, targets, timers and journald; logging, log rotation, time synchronisation and cron."
---

# systemd, logging, time and cron

## 1.15 systemd: units, targets, timers, journald

### 1. What systemd is

![systemd as the control plane of Linux user space: unit types, precedence, lifecycle, commands and troubleshooting](/img/linux-prelims/05-systemd-control-plane.jpg)

*Figure: systemd unit types, file precedence and drop-ins, lifecycle, journald, daily commands and boot-time troubleshooting.*

Every server has to start a long list of daemons in the right order and keep each one alive after a crash. On almost every mainstream distribution (RHEL and clones, Fedora, Debian, Ubuntu, SUSE, Arch), the program that does this is **systemd**. It is the init system and service manager, and it runs as PID 1 (chapter 1.14). It also tracks every process of every service in a **cgroup**, mounts filesystems, activates services on demand, runs timers, manages user sessions (`logind`), collects logs (`journald`) and handles device events (`udevd`). Optional parts resolve names (`resolved`), synchronise time (`timesyncd`) and configure networks (`networkd`).

Four design goals shape everything: **parallel start-up driven by dependencies**, **reliable process supervision** (no PID files to guess at), **on-demand activation**, and **uniform declarative configuration**. The older System V `init` ran a fixed sequence of shell scripts one at a time, so boot was slow, daemons were found through PID files and `ps`, and every script repeated the same boilerplate.

To see what your machine runs, check `ps -p 1 -o comm=` or `readlink -f /sbin/init`, and look for `/usr/lib/systemd` and `/etc/systemd`.

The idea that makes the rest click is that systemd is **goal-oriented**. You define goals, called units, and each depends on other units. To reach a goal, systemd starts the dependencies first and activates whatever is ready in parallel. After boot it keeps reacting to events: a device appears through udev, a socket receives a connection, a timer fires. So when a service seems stuck, first ask which unit it is waiting for.

### 2. Units

Everything systemd manages is a **unit**, described by a **unit file** in an INI-like syntax: `[Sections]`, `Key=value` lines, `#` or `;` for comments.

| Unit type | Suffix | Purpose |
|---|---|---|
| Service | `.service` | A daemon or one-off command: the most common type |
| Target | `.target` | A named group or synchronisation point of units (replaces runlevels) |
| Socket | `.socket` | A listening socket or FIFO that triggers a service on first connection |
| Mount / Automount | `.mount` / `.automount` | A filesystem mount (generated from `/etc/fstab`) / mount on first access |
| Swap | `.swap` | A swap device or file |
| Device | `.device` | A udev-tagged device node as a dependency |
| Path | `.path` | Watches a file or directory and activates a service on change |
| Timer | `.timer` | Time-based activation of a service (cron replacement) |
| Slice | `.slice` | A node in the cgroup hierarchy for resource control (`system.slice`, `user.slice`) |
| Scope | `.scope` | A group of externally created processes (login sessions, containers) |

The details live in `systemd.unit(5)` and the per-type manual pages (`systemd.service(5)`, `systemd.exec(5)`, `systemd.timer(5)`, `systemd.resource-control(5)`, `systemd.special(7)`).

#### Where unit files live (and the precedence rule)

When two files share a name, the higher-priority directory wins. `systemctl -p UnitPath show` prints the search path. From highest to lowest priority:

| Directory | Purpose |
|---|---|
| `/etc/systemd/system.control`, `/run/systemd/system.control` | Dynamic changes made by `systemctl set-property` |
| `/run/systemd/transient` | Transient units from `systemd-run` |
| **`/etc/systemd/system`** | **Your** units and overrides (administrator) |
| `/run/systemd/system`, `/run/systemd/generator` | Runtime and generated units (for example from `/etc/fstab`) |
| **`/usr/lib/systemd/system`** (or `/lib/systemd/system`) | Units shipped by packages; **do not edit** |

**Rule: never modify files in `/usr/lib/systemd/system`.** Package upgrades overwrite them. Put new units in `/etc/systemd/system`, and customise vendor units with **drop-ins** (section 5). A file in `/etc` with the same name as one in `/usr/lib` **replaces** it entirely.

User services read `~/.config/systemd/user/` and `/etc/systemd/user/` and are managed with `systemctl --user`. To keep them running without a login session, enable lingering with `loginctl enable-linger USER`.

#### Anatomy of a service unit

A small GPU metrics exporter that starts after the network and the persistence daemon, and restarts itself after a crash:

```ini
# /etc/systemd/system/gpu-exporter.service
[Unit]
Description=GPU metrics exporter
Documentation=https://example.com/docs/gpu-exporter
After=network-online.target nvidia-persistenced.service
Wants=network-online.target
Requires=nvidia-persistenced.service

[Service]
Type=simple
User=exporter
Group=exporter
ExecStart=/usr/local/bin/gpu-exporter --listen 127.0.0.1:9400
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=5s
LimitNOFILE=65536
Environment=EXPORTER_LOG=info
EnvironmentFile=-/etc/default/gpu-exporter

[Install]
WantedBy=multi-user.target
```

`[Unit]` holds identity, dependencies, ordering and conditions (`ConditionPathExists=`, `ConditionVirtualization=`). `[Service]` describes behaviour (other unit types use `[Socket]`, `[Timer]`, `[Mount]`, `[Slice]`). `[Install]` tells `systemctl enable` which targets should want this unit, and the runtime ignores it.

`Exec*=` lines have a rule that surprises people. `$VAR` and `${VAR}` expand variables set by `Environment=` or `EnvironmentFile=`, but **no shell is involved**, so pipes, redirects, globbing and `&&` do not work. For shell features call `/bin/sh -c '...'`. `$MAINPID` holds the tracked main PID.

**Specifiers** start with `%`: `%n` full unit name, `%i`/`%I` the instance of a template (escaped/unescaped), `%H` hostname, `%u` user, `%%` a literal percent. To pass a literal `$`, write `$$`. Prefixes on `Exec*=` commands change how they run: `-` ignores failure, `+` runs with full privileges ignoring `User=` and sandboxing, `@` sets `argv[0]`. In `EnvironmentFile=`, a `-` before the path makes a missing file non-fatal.

A service does not inherit your shell environment, which explains the classic "works in my shell, fails as a service" complaint. `PATH` is reset to system directories, and `HOME`, `USER`, `LOGNAME` and `SHELL` come from `User=`. Check it with `systemctl show -p Environment NAME` and `systemd-run --pty env`.

#### Service types: how systemd knows a service is "started"

`Type=` tells systemd what the main process does at start-up and when to consider the unit started. Units ordered `After=` this one wait for exactly that moment.

| `Type=` | Behaviour | Typical use |
|---|---|---|
| **`simple`** (default with `ExecStart=`) | The `ExecStart` process **is** the service and stays in the foreground; started immediately after fork | Modern foreground daemons, scripts |
| **`exec`** | Like simple, but started only after `exec()` succeeded (catches missing binaries) | Preferable to `simple` where available |
| **`forking`** | The process forks and the parent exits; systemd treats the exit as "ready" and tracks the child (`PIDFile=` if it writes one) | Traditional daemons that daemonise themselves |
| **`oneshot`** | Runs to completion; "started" when it exits. Usually with `RemainAfterExit=yes` so the unit stays active | Setup tasks, `modprobe`, health gates |
| **`notify`** | The service calls `sd_notify("READY=1")` when ready | Systemd-aware daemons with explicit readiness |
| **`dbus`** | Ready when the service acquires a D-Bus name | Desktop-style services |

Because systemd tracks processes with cgroups, it knows every process of the service however often they fork. You only have to say whether the main process forks.

#### Common [Service] options

`Restart=` defaults to `no`, so a daemon that must stay up needs `on-failure` or `always`.

| Option | Meaning |
|---|---|
| `ExecStart=`, `ExecStartPre=`, `ExecStartPost=` | Main command; commands before/after it (a failing `Pre` fails the start) |
| `ExecReload=`, `ExecStop=`, `ExecStopPost=` | Reload command; custom stop (otherwise `SIGTERM`); cleanup after stop |
| `Restart=` | `no` (default), `on-success`, `on-failure`, `on-abnormal`, `on-watchdog`, `always` |
| `RestartSec=` | Delay between restarts (default 100 ms) |
| `StartLimitIntervalSec=`, `StartLimitBurst=` (in `[Unit]`) | Rate limit: too many starts in the interval puts the unit into `failed (start-limit-hit)`; clear with `systemctl reset-failed` |
| `TimeoutStartSec=`, `TimeoutStopSec=` | Wait for start/stop; at stop timeout systemd sends `SIGTERM`, then `SIGKILL` |
| `KillMode=` (`control-group` default, `process`, `mixed`) | What gets signalled at stop; default kills **every process in the cgroup** |
| `User=`, `Group=`, `DynamicUser=yes` | Identity; `DynamicUser` allocates a transient UID |
| `WorkingDirectory=`, `Umask=`, `Nice=` | Execution context |
| `Environment=`, `EnvironmentFile=` | Environment |
| `StandardOutput=`/`StandardError=` (`journal` default, `null`, `file:/path`, `append:/path`, `journal+console`) | Output goes to the journal by default |
| `LimitNOFILE=`, `LimitNPROC=`, `LimitMEMLOCK=`, `LimitCORE=` and the other `Limit*=` | Per-unit `rlimit` ceilings (**systemd services ignore `/etc/security/limits.conf`**; chapter 1.8) |
| `RuntimeDirectory=`, `StateDirectory=`, `CacheDirectory=`, `LogsDirectory=` | Directories created and owned by the service user under `/run`, `/var/lib`, `/var/cache`, `/var/log` |
| `RemainAfterExit=yes` | Keep the unit active after the process exits (for `oneshot`) |
| `WatchdogSec=` | Service must ping the watchdog (`sd_notify WATCHDOG=1`) or it is restarted |

Before you write a service, pick its `Type=` and its `Restart=` policy. Those two choices decide most of its behaviour.

### 3. Operating systemd: `systemctl`

![systemd unit types, systemctl, dependencies, ordering and drop-in overrides](/img/linux-prelims/31a-systemctl-deps-dropins.jpg)

*Figure: unit types, systemctl essentials, Wants/Requires vs After/Before, and drop-in overrides.*

```bash
systemctl list-units --type=service --state=failed
systemctl list-unit-files              # installed units and their enablement state
systemctl status sshd                  # state, cgroup tree, recent log lines
systemctl is-active sshd; systemctl is-enabled sshd; systemctl is-failed sshd
sudo systemctl start|stop|restart|reload NAME
sudo systemctl reload-or-restart NAME  # reload if supported, else restart
sudo systemctl enable NAME             # start at boot (symlinks per [Install]); does NOT start now
sudo systemctl enable --now NAME       # enable and start
sudo systemctl disable NAME            # remove boot-time links
sudo systemctl mask NAME               # link to /dev/null: cannot be started, even by dependency
sudo systemctl daemon-reload           # re-read unit files after you edit them (does NOT restart units)
sudo systemctl reset-failed [NAME]     # clear failed state / start-limit
systemctl cat NAME                     # unit file(s) plus drop-ins as systemd sees them
systemctl show NAME -p ActiveState,SubState,MainPID,ExecStart,Restart
systemctl list-dependencies NAME       # what it needs (--reverse: what needs it)
systemctl list-timers --all
systemctl list-jobs                    # queued start/stop jobs (spot the slow one at boot)
systemctl get-default; sudo systemctl set-default multi-user.target
sudo systemctl isolate rescue.target   # switch to a target, stopping units not part of it
systemctl --user ...                   # per-user manager
```

**Enable and start are two different steps.** Enabling creates symlinks in a `.wants/` or `.requires/` directory of the target named in `[Install]`, so the unit is pulled in at boot, but it does not start it now. `disable` removes the links but does not stop the unit. A unit with no `[Install]` section is "static": it can be started by hand or by dependency but not enabled. **`mask` is stronger than `disable`**: nothing can start a masked unit, even through a dependency.

Three similar commands, three jobs. `reload` asks the service to re-read its own config (`ExecReload=`). `restart` stops and starts it. `daemon-reload` makes systemd re-read unit files. After editing a unit, run `daemon-reload`, then `restart`; skip the first and systemd warns that the unit file changed on disk.

Every start request becomes a **job** in a queue. A job waiting on a slow dependency holds up the units behind it, so a job stuck in "running" during boot is the first unit to investigate.

Here is `systemctl status` for `sshd`:

```text
● sshd.service - OpenBSD Secure Shell server
     Loaded: loaded (/lib/systemd/system/ssh.service; enabled; vendor preset: enabled)
     Active: active (running) since Fri 2025-04-16 08:15:41 UTC; 1 month 1 day ago
   Main PID: 1110 (sshd)
      Tasks: 1 (limit: 4915)
     Memory: 5.1M
     CGroup: /system.slice/ssh.service
             └─1110 "sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups"
Apr 16 08:15:41 node1 systemd[1]: Started OpenBSD Secure Shell server.
```

`Loaded:` shows the file path and enablement state. `Active:` shows `active (running)`, `active (exited)` for oneshots, `inactive (dead)`, `activating` or `failed` (followed by a `Result` such as `exit-code`, `signal`, `timeout` or `start-limit-hit`). The `CGroup` tree lists every process of the service. The status shows only the newest log lines, so for the full log run `journalctl -u NAME`.

### 4. Dependencies and ordering

Two ideas control how systemd starts units, and they are easy to confuse. **Requirement dependencies** say what else must also start. **Ordering dependencies** say in which order, once both are going to start. By themselves, `Requires=` and `Wants=` order nothing, so both units start in parallel. To start A after B and pull B in, you need two settings: `Wants=B` (or `Requires=B`) **and** `After=B`.

| Directive | Meaning |
|---|---|
| `Wants=B` | Start B when this unit starts, **but do not care whether B succeeds**. Soft; the recommended default, because failures do not cascade |
| `Requires=B` | Start B; **if B fails to start or is later stopped, this unit is stopped too**. Hard dependency |
| `Requisite=B` | B must **already** be active, or this unit fails immediately |
| `BindsTo=B` | Like `Requires=`, and this unit also stops when B goes inactive for any reason. Used for devices and mounts |
| `PartOf=B` | Stop/restart of B propagates to this unit; B's start does not start this |
| `Conflicts=B` | Starting this unit stops B (and vice versa) |
| `After=B` / `Before=B` | Ordering: start after / before B (stop in reverse order) |
| `OnFailure=B` | Start B when this unit fails (alerts, remediation) |
| `Condition*=` / `Assert*=` | If a condition is false the unit is **skipped silently** (`Condition`) or **fails** (`Assert`) |
| `StopWhenUnneeded=yes` | Stop this unit when nothing needs it any more |

Why soft versus hard matters: imagine a login prompt that hard-requires a database server. If that server fails, you cannot log in to fix it. `Wants` keeps a failure local. A missing data disk may stop an application, but it should not stop `sshd`. Use `Requires` or `BindsTo` only when a unit is genuinely useless or dangerous without the other.

systemd also adds dependencies itself. A service gets `Requires=` and `After=` `sysinit.target` and `basic.target`, and `Conflicts=` and `Before=` `shutdown.target`. Mounts depend on their devices, and units that use sockets depend on the socket units. Turn the defaults off for early-boot units with `DefaultDependencies=no`. See what systemd computed with `systemctl list-dependencies --all NAME` and `systemctl show -p After,Requires NAME`.

The `[Install]` section works in reverse: `WantedBy=multi-user.target` means "when this unit is enabled, add it to that target's wants." The other keys are `RequiredBy=`, `Alias=`, `Also=` and `DefaultInstance=` (templates). Some units can only start through activation, for example `dbus-daemon.service` has `RefuseManualStart=yes`.

On a GPU node you want `containerd` to start after the Fabric Manager, and `kubelet` after `containerd`, without editing a vendor unit. Each `systemctl edit` creates a drop-in:

```ini
# sudo systemctl edit containerd.service   -> /etc/systemd/system/containerd.service.d/override.conf
[Unit]
After=nvidia-fabricmanager.service nvidia-persistenced.service
Wants=nvidia-fabricmanager.service nvidia-persistenced.service
```

```ini
# sudo systemctl edit kubelet.service
[Unit]
After=containerd.service nvidia-fabricmanager.service
Requires=containerd.service
```

Add ordering only where readiness really matters. For `forking` or `simple` services, "started" may not mean "ready": the Fabric Manager forks and may need seconds to finish NVSwitch initialisation after systemd considers it started. If readiness is the problem, add a **health gate**: a `Type=oneshot` unit with `RemainAfterExit=yes` whose `ExecStart=` script polls the hardware (`nvidia-smi nvlink -s`, or compare `nvidia-smi -L | wc -l` to the expected GPU count) and fails after a timeout. Then order `kubelet` after the gate. Verify packaged unit names against your driver version.

### 5. Overriding units: drop-ins

Vendor units change whenever packages update, so never edit them. A drop-in changes one setting and leaves the rest of the unit alone.

A drop-in is a `*.conf` file in `/etc/systemd/system/NAME.service.d/`. It holds only the sections and keys you add or change, and systemd applies drop-ins in lexical order, so prefix them with numbers (`10-limits.conf`, `50-gpu.conf`). `systemctl edit NAME` creates and opens `override.conf` and runs `daemon-reload` on save. `systemctl edit --full NAME` copies the whole unit into `/etc`, but that copy no longer receives vendor updates.

For list-valued keys (`ExecStartPre=`, `Environment=`, `After=`), each assignment adds to the list, and an empty assignment resets it. To replace `ExecStart=`, clear it first:

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/containerd --config /etc/containerd/gpu-config.toml
```

Verify with `systemctl cat NAME` (file plus every drop-in) or `systemctl show NAME -p ExecStart`, and check syntax with `systemd-analyze verify /etc/systemd/system/NAME.service`.

**Transient units** from `systemd-run` leave nothing behind: `sudo systemd-run --unit=backup --on-active=10m /usr/local/bin/backup.sh` (one-off timer), `systemd-run --scope -p MemoryMax=2G ./job` (limited scope), `systemd-run --pty --wait -p ProtectSystem=strict /bin/bash` (test a sandbox). **Runtime changes** use `systemctl set-property NAME MemoryMax=4G CPUQuota=200%`, which applies at once and persists as a drop-in under `/etc/systemd/system.control/` (add `--runtime` to make it temporary).

### 6. Targets

![systemd targets and timers](/img/linux-prelims/50a-targets-timers.jpg)

*Figure: targets, isolate, default target, timer units and OnCalendar.*

A **target** is a unit with no process of its own: a named synchronisation point that groups other units and is reached once its dependencies are up. Unlike SysV runlevels, several targets can be active at once.

| Target | Meaning |
|---|---|
| `default.target` | A link to the target the system boots to (`multi-user.target` or `graphical.target`) |
| `sysinit.target` | Early initialisation (special mounts, swap, local fs, udev, random seed) |
| `basic.target` | Basic system ready: sockets, timers, paths, slices activated |
| `local-fs.target`, `remote-fs.target`, `swap.target` | Local filesystems, network filesystems, swap are mounted |
| `network.target` | Network *stack* configured (weak meaning: interfaces may not be up) |
| **`network-online.target`** | The network is actually usable; units that need an address (NFS, `kubelet`, `slurmd`) order `After=` and `Wants=` it. It waits for a "wait-online" service that can stall boot if an interface never comes up |
| `multi-user.target` | Non-graphical multi-user system (runlevel 3) |
| `graphical.target` | Multi-user plus graphical login (5) |
| `rescue.target` | Single-user shell with basic filesystems (1) |
| `emergency.target` | Minimal shell, root filesystem read-only |
| `shutdown.target`, `poweroff.target`, `reboot.target` | Shutdown paths |
| `timers.target`, `sockets.target`, `paths.target` | Groups of those unit types |
| `time-sync.target`, `nss-lookup.target` | Semantic markers other units order against |

The old names still work as aliases (`runlevel3.target` is `multi-user.target`), and `who -r` still reports a runlevel. `systemctl get-default` shows the default, `systemctl set-default multi-user.target` changes it (servers should not run `graphical.target`), and `systemctl isolate rescue.target` starts the target and **stops everything outside its dependency set**. Isolation needs `AllowIsolate=yes` on the target.

Dependencies form a **graph**, not a tree. Render it with `systemd-analyze dot 'multi-user.target' | dot -Tsvg > g.svg`. During boot, watch jobs with `systemctl list-jobs`. A slow unit (an NFS mount, `network-online`, an unreachable LDAP server) delays everything ordered after it, and `systemd-analyze blame` and `critical-chain` find the culprit. If a boot is slow, check the critical chain before you change any service.

### 9. Timers: the cron replacement

A weekly trim is due on Sunday morning but the machine was off. A cron job would simply be missed. A **timer** unit (`X.timer`) activates a service (`X.service`) and gives you more: logs in the journal with the unit's context, a controlled cgroup with limits and sandboxing, ordering after other units, catch-up on missed runs (`Persistent=true`), a randomised delay against thundering herds, and `systemctl list-timers` for the next and last run. A weekly trim of `/data`:

```ini
# /etc/systemd/system/fstrim-data.service
[Unit]
Description=Trim /data
[Service]
Type=oneshot
ExecStart=/usr/sbin/fstrim -v /data

# /etc/systemd/system/fstrim-data.timer
[Unit]
Description=Weekly trim of /data
[Timer]
OnCalendar=Sun *-*-* 03:00:00
RandomizedDelaySec=30min
Persistent=true
AccuracySec=1min
[Install]
WantedBy=timers.target
```

Enable the **timer**, not the service: `sudo systemctl enable --now fstrim-data.timer`.

**Realtime (calendar)** triggers use `OnCalendar=` in the format `DayOfWeek Year-Month-Day Hour:Minute:Second`, with `*` wildcards, lists (`Mon,Fri`), ranges (`Mon..Fri`), steps (`*:0/15` every 15 minutes) and shorthands (`hourly`, `daily`, `weekly`). Always test an expression with `systemd-analyze calendar 'Mon..Fri 02:30'` (add `--iterations=5` for more). Add `UTC` or a zone name when the zone matters. **Monotonic** triggers count from an event: `OnBootSec=` fires after boot, `OnUnitActiveSec=` after the unit last activated ("every N minutes since the last run").

`Persistent=true` stores the last run time on disk and runs a missed job at next start. `RandomizedDelaySec=` spreads load across machines. `AccuracySec=` defaults to one minute so systemd can combine wake-ups (set `1s` for precision). A timer's `oneshot` service cannot overlap itself, so you rarely need `flock`. If you cannot find a cron job, it may be a timer: `systemctl list-timers --all`.

### 10. Resource control, slices and host protection

![systemd resource control, slices, host protection and debugging with systemd-analyze](/img/linux-prelims/30a-systemd-resource-debug.jpg)

*Figure: systemd slices, CPU/memory limits, host protection, debugging workflow and boot analysis.*

A runaway training job can consume every byte of memory on a shared node, and the same pressure then reaches `sshd` and `kubelet`. Resource control sets ceilings and priorities per cgroup so one workload cannot take the node down. systemd puts every service, scope and session into a cgroup, slices decide where it sits in the hierarchy, and resource properties on a unit apply to its cgroup (chapter 1.18 explains the controllers).

| Property | Meaning |
|---|---|
| `CPUAccounting=`, `MemoryAccounting=`, `IOAccounting=`, `TasksAccounting=` | Turn on statistics (shown by `systemctl status`, `systemd-cgtop`); mostly on by default |
| `CPUWeight=` (1-10000, default 100) | Relative share under contention |
| `CPUQuota=` (e.g. `200%`) | Hard cap: percent of one CPU (100% = one core) |
| `AllowedCPUs=`, `AllowedMemoryNodes=` | cpuset: restrict to cores and NUMA nodes |
| `MemoryLow=` | Best-effort protection: the kernel avoids reclaiming this much |
| `MemoryHigh=` | Throttle threshold: above it the unit is slowed and reclaimed before any kill |
| `MemoryMax=` | Hard limit: exceeding it triggers the cgroup's OOM kill |
| `TasksMax=` | Limit processes + threads (anti fork-bomb) |
| `IOWeight=`, `IOReadBandwidthMax=`, `IOWriteBandwidthMax=` (e.g. `IOReadBandwidthMax=/dev/nvme0n1 500M`) | Block I/O control |
| `DeviceAllow=`, `DevicePolicy=` | Which device nodes (e.g. `/dev/nvidia0 rw`) the unit may access |
| `Delegate=yes` | Hand the cgroup subtree to the service so it manages sub-cgroups (container runtimes, kubelet, Slurm) |
| `Slice=` | Put the unit in a named slice |
| `OOMScoreAdjust=`, `OOMPolicy=` | OOM killer preference; what to do when a process is OOM-killed |

Inspect and set limits with `systemd-cgls`, `systemd-cgtop` (live per-cgroup CPU, memory, I/O), `systemctl set-property NAME MemoryMax=8G`, and `systemctl show NAME -p MemoryCurrent,CPUUsageNSec,TasksCurrent`.

**Per-user limits.** Each login runs under `user-UID.slice`. A template drop-in `/etc/systemd/system/user-.slice.d/10-defaults.conf` (the trailing `-` applies it to all user slices) sets defaults for every user; for one user, use their **UID**, as in `user-1007.slice.d/20-limits.conf`:

```ini
[Slice]
TasksAccounting=yes
CPUAccounting=yes
MemoryAccounting=yes
TasksMax=1250
CPUQuota=800%
MemoryMax=64G
```

On a shared login node this caps CPU, memory and tasks per user however many shells they open. `nice` does not limit memory, and `ulimit` applies per process.

Session behaviour lives in `/etc/systemd/logind.conf` (or `logind.conf.d/`). Set `KillUserProcesses=no`, because `yes` kills `tmux`, `screen` and `nohup` jobs at logout. `RemoveIPC=` frees shared memory and semaphores at last logout, which can surprise MPI users, so set it to `no` on compute hosts if needed.

**Protecting the host from GPU workloads.** The usual failure is short and brutal: a job exhausts memory or saturates I/O, OOM and reclaim storms stall `sshd`, `journald` and `kubelet`, and the node goes `NotReady` and cannot even be reached over SSH. A leaked process holding `/dev/nvidiactl` can also block a GPU reset. Defences:

- Keep workloads and system daemons in **separate top-level slices**, and give the system daemons priority: a drop-in for `system.slice` with `CPUWeight=200` and `MemoryLow=2G`. **Do not** put `MemoryHigh` or `MemoryMax` on `system.slice` itself, because it contains `sshd`, `kubelet` and `containerd`, and a cap there makes the kernel throttle or kill the daemons you want to protect.
- In Kubernetes, use the kubelet's `systemReserved`, `kubeReserved` and `enforceNodeAllocatable` so `kubepods.slice` stays below node capacity.
- Set `OOMScoreAdjust=-900` for `sshd`, `journald`, `kubelet` and `slurmd` so the OOM killer prefers job processes.
- Give job slices a `MemoryMax=` so a runaway job dies inside its own cgroup (Slurm does this with its cgroup plugin and `--mem`).
- Handle `SIGTERM` and set `TimeoutStopSec=` long enough for GPU jobs to checkpoint and release devices. A `SIGKILL` in the middle of a DMA transfer can leave the device needing a reset.

```bash
sudo mkdir -p /etc/systemd/system/system.slice.d
cat <<'EOF' | sudo tee /etc/systemd/system/system.slice.d/50-host-priority.conf
[Slice]
CPUWeight=200
MemoryLow=2G
EOF
sudo systemctl daemon-reload          # applies slice properties; slices are not restarted
systemctl show system.slice -p CPUWeight,MemoryLow
```

A daemon that serves a particular NIC or GPU can be pinned with `CPUAffinity=0-7`, `NUMAPolicy=bind` and `NUMAMask=0` in `[Service]`. Start with the slices and the OOM settings, and keep host work and job work apart.

### 12. Journald and `journalctl`

![journald and logging, time synchronisation and cron versus systemd timers](/img/linux-prelims/27-journald-time-cron.jpg)

*Figure: journalctl filters, persistent journal, rsyslog and logrotate, chrony and timedatectl, cron syntax versus systemd timers.*

`systemd-journald` collects the stdout and stderr of every service, `syslog()` messages, kernel messages and audit records into a **structured, indexed binary journal**. Each entry carries fields such as `_SYSTEMD_UNIT`, `_PID`, `_UID`, `_HOSTNAME`, `PRIORITY`, `SYSLOG_IDENTIFIER`, `_BOOT_ID` and, for containers, `CONTAINER_ID`.

```bash
journalctl -b                       # this boot; -b -1 previous boot; --list-boots
journalctl -u sshd -u containerd    # by unit (repeatable; globs ok: -u 'nvidia-*')
journalctl -u kubelet -f            # follow
journalctl -k                       # kernel messages (dmesg)
journalctl -p err                   # priority err and worse; -p warning..err ranges
journalctl --since "2025-06-01 10:00" --until "1 hour ago"
journalctl -n 100 --no-pager; journalctl -e     # last lines; jump to end
journalctl -x                       # add explanatory catalog text
journalctl -o json-pretty -n 1; journalctl -o cat   # output formats; cat = message only
journalctl _SYSTEMD_UNIT=slurmd.service _PID=1234    # match fields (AND); use + for OR
journalctl --disk-usage; journalctl --verify
sudo journalctl --vacuum-size=2G; sudo journalctl --vacuum-time=14d
journalctl --field _SYSTEMD_UNIT    # list values seen for a field
```

Read a journal from another disk with `journalctl -D /mnt/var/log/journal`. Normal users see only their own messages unless they are in `systemd-journal` or `adm`.

**Persistence and limits.** The default `Storage=auto` writes to `/var/log/journal` only if that directory exists. Otherwise the journal lives in `/run/log/journal` (memory) and is lost at reboot, so `journalctl -b -1` fails after a crash. Where post-mortems matter, set persistence explicitly:

```ini
# /etc/systemd/journald.conf.d/50-persistent.conf
[Journal]
Storage=persistent
Compress=yes
SystemMaxUse=10G
SystemKeepFree=2G
SystemMaxFileSize=500M
MaxRetentionSec=1month
RateLimitIntervalSec=30s
RateLimitBurst=10000
ForwardToSyslog=no
```

Apply with `sudo systemctl restart systemd-journald` (create `/var/log/journal` first with `sudo systemd-tmpfiles --create --prefix /var/log/journal`).

**Rate limiting** drops messages from a service that logs faster than the burst allows, and the journal reports "Suppressed N messages from X". That can hide the very errors you need, so raise the limits for chatty GPU and kubelet logs (globally, or per unit with `LogRateLimitIntervalSec=` and `LogRateLimitBurst=`).

On large GPU nodes, size the journal explicitly and ship logs off the node (rsyslog `imjournal`, `systemd-journal-remote`, Fluent Bit, Vector, Promtail with Loki, an OpenTelemetry collector). Treat the on-node journal as a short buffer. Before you rely on a node's logs after a reboot, confirm `Storage` is `persistent`.

### 14. Debugging and analysing

| Tool | Use |
|---|---|
| `systemctl status`, `journalctl -u NAME -b` | First look: state, `Result`, last messages |
| `systemctl cat`, `show`, `list-dependencies [--reverse]` | The effective unit, properties, relationships |
| `systemd-analyze verify FILE` | Static check: syntax, missing files and units, ordering cycles |
| `systemd-analyze blame`, `critical-chain [UNIT]`, `plot > boot.svg` | Boot time, slow units, the chain that actually delays a target |
| `systemd-analyze calendar EXPR` | Validate `OnCalendar` |
| `systemd-analyze security [UNIT]` | Sandboxing exposure score |
| `systemd-analyze cat-config systemd/journald.conf` | Merged configuration including `.d` files |
| `systemd-cgls`, `systemd-cgtop`, `systemd-run` | Cgroup tree, live usage, transient experiments |
| `systemctl list-jobs` | What is the boot waiting for? |

Common messages: `Unit X not found` is usually a wrong name or a missing `daemon-reload`. `Job for X failed because the control process exited with error code` means read `journalctl -xeu X`. `start request repeated too quickly` means the start limit was hit: `reset-failed`, fix the cause, lengthen `RestartSec`. `Dependency failed for X` points to a `Requires` dependency, and `Unit is masked` means it cannot be started at all.

Status codes point at a layer. `status=203/EXEC` means the `ExecStart` binary cannot run (path, permissions, a `noexec` mount, wrong architecture, bad shebang). `200/CHDIR` and `217/USER` mean a bad `WorkingDirectory=` or `User=`. `226/NAMESPACE` is a sandbox mount problem. `status=1/FAILURE` is the program's own exit. `signal=KILL` means the OOM killer or a timeout, and `Result: timeout` means the unit ran past its time limit. Start with the status code, then read the journal for that unit.

### How it fails

1. **The unit was edited but still behaves the old way.** `daemon-reload` was skipped, the file is in the wrong directory, or a drop-in overrides it. Check with `systemctl cat`, then `daemon-reload` and `restart`.
2. **You assumed ordering from `Requires=` or `Wants=`.** Both start in parallel, so add `After=`.
3. **A hard dependency cascades a failure.** A login or the whole node becomes unavailable because an optional service failed. Prefer `Wants=`.
4. **The service works in a shell but not as a unit.** The environment, user, working directory, limits, sandbox (`PrivateTmp`, `ProtectSystem`), SELinux context or `PATH` differ. Reproduce with `systemd-run --pty -p User=...` and read `journalctl -xeu`.
5. **`Type=simple` for a program that daemonises.** systemd thinks the service died when the parent exits. Use `forking` with `PIDFile=`, or run the program in the foreground.
6. **`Type=forking` for a foreground program.** The start hangs until the timeout.
7. **`Restart=always` causes a crash loop.** It floods the logs and hits the start limit. Fix the cause, add `RestartSec`, rely on `OnFailure=`.
8. **`start-limit-hit`.** Run `systemctl reset-failed NAME` after fixing the cause, and adjust `StartLimitBurst`.
9. **Shell syntax in `ExecStart`.** Pipes, `&&` and redirects fail or misbehave. Wrap the command in `/bin/sh -c`.
10. **`limits.conf` is ignored.** Set `Limit*=` in the unit, or `DefaultLimitNOFILE=` in `system.conf`.
11. **`network-online.target` stalls the boot.** The wait-online service is waiting for an unused NIC. Configure it to wait for specific links.
12. **An `fstab` mount for an absent device hangs boot for 90 s.** Use `nofail` and `x-systemd.device-timeout=`.
13. **A timer never fires.** The timer was never enabled (only the service), `OnCalendar` is invalid (`systemd-analyze calendar`), the time zone differs, or the machine was off without `Persistent=true`.
14. **The journal is lost after reboot or crash.** `Storage=auto` with no `/var/log/journal`. Make it persistent.
15. **Journal rate limiting hides the key message.** Raise the limits for that unit or globally.
16. **`KillUserProcesses=yes` kills `tmux` at logout.** Set it to `no`.
17. **cgroup version or driver mismatch.** The runtime uses `cgroupfs` while systemd manages cgroups, giving odd limits and "unknown cgroup" errors. Align both on the systemd driver.
18. **Memory limits on `system.slice` make OOM or reclaim hit `sshd` and `kubelet`.** Use `MemoryLow` and `OOMScoreAdjust`, and cap the workloads instead.
19. **A masked or disabled unit still starts.** A socket or timer started it. Check `systemctl list-sockets` and `list-timers`, and disable the trigger too.
20. **`systemctl isolate` drops your SSH session.** It stops every unit outside the target, including `sshd` if it is not part of that target.

### Checkpoint questions (20)

<details>
<summary>1. What limitations of System V `init` did `systemd` solve, and how do you identify which `init` system is running as `PID 1`?</summary>

SysV `init` ran shell scripts one after another and tracked daemons through fragile PID files and `ps` grepping. It had no dependency-based parallelism, no process supervision and no resource control. `systemd` starts units in parallel across a dependency graph, tracks every process of a service in its own `cgroup`, activates services on demand from sockets, timers, paths and devices, and captures stdout and stderr in `journald`. Check PID 1 with `ps -p 1 -o comm=` or `readlink -f /sbin/init`.
</details>

<details>
<summary>2. Name ten `systemd` unit types and the role of each.</summary>

`.service` runs daemons and one-shot commands. `.target` groups units into milestones. `.socket` handles socket activation. `.mount` and `.automount` manage mounts. `.timer` covers calendar and monotonic schedules. `.path` watches files with `inotify`. `.slice` is a node in the `cgroup` hierarchy. `.scope` groups processes created outside systemd, such as sessions and containers. `.device` represents hardware nodes from `udev`. `.swap` represents swap space.
</details>

<details>
<summary>3. In what order does `systemd` search unit directories, and why must you never edit files in `/usr/lib/systemd/system`?</summary>

From highest to lowest priority: `/etc/systemd/system.control` (`systemctl set-property`), `/run/systemd/transient` (`systemd-run`), `/etc/systemd/system` (administrator units and drop-ins), `/run/systemd/system` and `/run/systemd/generator`, and finally `/usr/lib/systemd/system` (vendor defaults). Package upgrades overwrite `/usr/lib/systemd/system`, so put custom units and `.d/*.conf` drop-ins in `/etc/systemd/system`.
</details>

<details>
<summary>4. Contrast `Type=simple`, `Type=exec`, `Type=forking`, `Type=oneshot`, and `Type=notify`.</summary>

`simple` counts as started as soon as systemd forks. `exec` waits until `execve()` succeeds. `forking` waits for the parent to exit after daemonising. `oneshot` waits for the command to finish, often with `RemainAfterExit=yes`. `notify` waits for the daemon to send `READY=1` through `sd_notify`.
</details>

<details>
<summary>5. Distinguish `Wants=`, `Requires=`, `Requisite=`, `BindsTo=`, `PartOf=`, and `Conflicts=`.</summary>

`Wants=` pulls in the other unit but ignores its failure (the recommended default). `Requires=` stops this unit if the dependency fails. `Requisite=` fails at once unless the dependency is already active. `BindsTo=` works like `Requires=` and also stops this unit if the dependency disappears at runtime. `PartOf=` passes stops and restarts from the parent. `Conflicts=` stops the other unit when this one starts.
</details>

<details>
<summary>6. Why is `Requires=B.service` alone insufficient to make `A.service` start after `B.service`?</summary>

`Wants=` and `Requires=` only say what must start. Ordering comes from `After=` and `Before=`. Without `After=`, systemd starts both at the same time. You need `Wants=B.service` (or `Requires=`) **and** `After=B.service`.
</details>

<details>
<summary>7. What does `systemctl enable` actually do on disk, and how do `enable`, `start`, and `mask` differ?</summary>

`enable` reads `[Install]` (such as `WantedBy=multi-user.target`) and creates a symlink in `/etc/systemd/system/multi-user.target.wants/`, so the unit starts at boot; it does not start it now unless you pass `--now`. `start` runs it immediately without enabling it. `mask` links the unit name to `/dev/null`, so nothing can start it by hand or by dependency.
</details>

<details>
<summary>8. What is the difference between `systemctl reload`, `systemctl restart`, and `systemctl daemon-reload`?</summary>

`reload` runs `ExecReload=` (such as `kill -HUP $MAINPID`) so the daemon re-reads its config without dropping connections. `restart` stops and starts the process. `daemon-reload` makes PID 1 re-read unit files and `/etc/fstab` without restarting running services, so a changed running unit still needs a `restart`.
</details>

<details>
<summary>9. How do you safely override a vendor unit's `ExecStart=` using a drop-in file?</summary>

Run `sudo systemctl edit NAME`, which creates `/etc/systemd/system/NAME.service.d/override.conf`. Write an empty `ExecStart=` line before the new one so the list is cleared first:
`[Service]`
`ExecStart=`
`ExecStart=/usr/bin/my-daemon --new-flag`
</details>

<details>
<summary>10. Why do pipes (`|`), redirects (`>`), and `&&` fail inside `ExecStart=`, and how do specifiers `%i`, `%I`, `%n`, and `%H` work?</summary>

`systemd` runs `ExecStart=` directly through `execve()`, not through a shell, so shell operators become literal arguments unless you wrap the command in `/bin/sh -c '...'`. In a template unit (`name@.service`), `%i` is the escaped instance string, `%I` the unescaped one, `%n` the full unit name, `%H` the hostname. Use `$$` for a literal `$`.
</details>

<details>
<summary>11. How do `systemd` targets differ from SysV runlevels, and what is the difference between `network.target` and `network-online.target`?</summary>

Several targets can be active at once and they form a dependency graph. `network.target` only means the low-level network stack started, so interfaces may not have addresses yet. `network-online.target` waits until `systemd-networkd-wait-online` or `NetworkManager-wait-online` confirms interfaces are configured and routable.
</details>

<details>
<summary>12. What are the three advantages of socket activation (`.socket`), and how does `Accept=true` differ from `Accept=false`?</summary>

It starts rarely used daemons on demand. It allows parallel boot without explicit `After=` ordering, because PID 1 opens the listening socket at once and queues connections while the daemon starts. And it allows restarts without dropping the listening socket. `Accept=true` starts a separate `name@<conn>.service` instance per connection (like `inetd`). `Accept=false` passes the listening socket (`$LISTEN_FDS`) to one persistent daemon.
</details>

<details>
<summary>13. How do `OnCalendar=` and monotonic timers (`OnBootSec=`, `OnUnitActiveSec=`) work, and what do `Persistent=true` and `RandomizedDelaySec=` do?</summary>

`OnCalendar=` fires on wall-clock schedules such as `Mon..Fri *-*-* 02:30:00` (validate with `systemd-analyze calendar`). Monotonic timers fire relative to boot or to the last run. `Persistent=true` saves the last trigger time so a missed run executes at once when the machine boots. `RandomizedDelaySec=` adds jitter to prevent a thundering herd across a fleet.
</details>

<details>
<summary>14. Contrast `CPUWeight=`, `CPUQuota=`, `MemoryLow=`, `MemoryHigh=`, `MemoryMax=`, and `TasksMax=`.</summary>

`CPUWeight=` (`1` to `10000`, default `100`) sets a proportional share under contention. `CPUQuota=` (for example `200%`, two cores) sets a hard CPU ceiling. `MemoryLow=` protects memory from reclaim on a best-effort basis. `MemoryHigh=` throttles the cgroup and forces aggressive reclaim when exceeded. `MemoryMax=` triggers the cgroup OOM killer when exceeded. `TasksMax=` caps processes and threads.
</details>

<details>
<summary>15. Why must you never set `MemoryMax=` on `system.slice`, and how do you protect `sshd` and `kubelet` from GPU job OOM storms?</summary>

`system.slice` holds critical host services (`sshd`, `kubelet`, `containerd`, `slurmd`, `journald`), and a `MemoryMax=` there makes the kernel throttle or OOM-kill them. Set `CPUWeight=200` and `MemoryLow=2G` on `system.slice` instead, and `OOMScoreAdjust=-900` on `sshd` and `kubelet`. Enforce `MemoryMax=` on workload slices (`kubepods.slice`, `user-.slice`, Slurm job cgroups).
</details>

<details>
<summary>16. How do you enforce aggregate CPU, memory, and process limits per login user on a shared cluster login node, and why set `KillUserProcesses=no`?</summary>

Create `/etc/systemd/system/user-.slice.d/10-defaults.conf` with `TasksMax=1250`, `CPUQuota=800%` and `MemoryMax=64G`. These apply to every user's `user-UID.slice` across all their SSH sessions; override one user with `user-1007.slice.d/`. Set `KillUserProcesses=no` in `/etc/systemd/logind.conf` so logging out does not kill detached `tmux`, `screen` or `nohup` jobs.
</details>

<details>
<summary>17. What does `Delegate=yes` do in a service unit, and which AI infrastructure daemons require it?</summary>

It gives the service ownership of its own `cgroup v2` subtree, so it can create and manage child cgroups without conflicting with PID 1. `containerd`, `dockerd`, `kubelet` and `slurmd` require it.
</details>

<details>
<summary>18. How do you make `systemd-journald` persistent across reboots, and what is the danger of default rate limiting on GPU nodes?</summary>

Create `/var/log/journal` (so `Storage=auto` persists) or set `Storage=persistent` in `/etc/systemd/journald.conf.d/50-persistent.conf` with `SystemMaxUse=10G` and `SystemKeepFree=2G`, then restart `systemd-journald`. Default rate limiting drops lines during a burst and writes "Suppressed N messages", which can discard critical Xid or NCCL crash tracebacks unless you raise the limits.
</details>

<details>
<summary>19. What do `systemd-analyze blame`, `critical-chain`, `verify`, and `security` do?</summary>

`blame` lists units by initialisation time. `critical-chain` prints the tree of time-critical dependencies that delayed the target. `verify` checks unit files for syntax errors, missing executables and dependency cycles. `security` audits a service's sandboxing (`ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges=yes`, `DeviceAllow=`) and scores its exposure from `0` to `10`.
</details>

<details>
<summary>20. What do the `systemd` exit status codes `203/EXEC`, `200/CHDIR`, `217/USER`, and `226/NAMESPACE` mean?</summary>

`203/EXEC`: the `ExecStart=` binary could not run (missing, not executable, `noexec` mount, missing `#!` interpreter, wrong architecture). `200/CHDIR`: `WorkingDirectory=` does not exist. `217/USER`: the `User=` or `Group=` account does not exist. `226/NAMESPACE`: a sandboxing mount-namespace directive such as `ReadWritePaths=` or `PrivateTmp=` failed.
</details>

## 1.16 Logging, time synchronisation, cron and batch jobs

### 1. System logging

![System logging, searching logs and log rotation](/img/linux-prelims/52a-logging.jpg)

*Figure: syslog/rsyslog, /var/log, searching logs and logrotate.*

Programs report what they do to a system logger. A program calls `syslog()` or writes to `/dev/log` (a Unix datagram socket), and the logger sorts each message into files, the console, a database or another machine. On a systemd system, journald receives these messages along with service stdout/stderr and kernel messages. A traditional daemon such as rsyslog may run alongside it (on some Fedora and RHEL defaults journald is the only logger). Many applications skip all of this and write their own files: databases, web servers, Slurm, Kubernetes components, vendor daemons.

A syslog line holds four things: timestamp, host, program with PID, and message.

```text
Aug 19 17:59:48 duplex sshd[484]: Server listening on 0.0.0.0 port 22.
```

Behind the text, each message also carries a **facility** (the category of the sender) and a **severity** (urgency). **0 is the most urgent and 7 the least**, so a smaller number matters more.

| Severity | Name | Meaning |
|---|---|---|
| 0 | `emerg` | System unusable |
| 1 | `alert` | Act immediately |
| 2 | `crit` | Critical condition |
| 3 | `err` | Error |
| 4 | `warning` | Warning |
| 5 | `notice` | Normal but significant |
| 6 | `info` | Informational |
| 7 | `debug` | Debug detail |

The facility list is fixed: `kern`, `user`, `mail`, `daemon`, `auth`/`authpriv`, `syslog`, `cron` and others, plus `local0` to `local7` for your own applications. In the journal, severity is called priority (`PRIORITY=`, `journalctl -p`). The protocol is described in RFC 3164 (original) and RFC 5424 (current, with structured data).

#### Checking what your machine runs

```bash
ps -p 1 -o comm=                         # systemd?
systemctl is-active systemd-journald rsyslog syslog-ng 2>/dev/null
ls /etc/rsyslog.conf /etc/rsyslog.d 2>/dev/null
ls -l /var/log | head -30                # syslog/messages, auth.log/secure, kern.log, cron, dmesg, wtmp, btmp, lastlog
ls -ld /var/log/journal                  # does the journal persist?
journalctl --disk-usage
```

`syslog` or `messages` holds general messages, `auth.log` or `secure` holds logins and `sudo`, and service subdirectories (`nginx/`, `slurm/`) hold their own logs. `wtmp` (read with `last`), `btmp` (`lastb`, failed logins) and `lastlog` are binary, so do not `cat` them.

#### Journal versus syslog

| | journald | rsyslog / syslog-ng |
|---|---|---|
| Storage | Binary, indexed, structured fields, per-boot | Plain text files |
| Scope | One machine, rich queries (`journalctl`) | Strong at **aggregation across machines** and many outputs (files, databases, Kafka, Elasticsearch) |
| Captures | Service stdout/stderr, syslog, kernel, audit | Syslog protocol sources (plus journal via `imjournal`) |
| Rotation | Self-managed by size/age | `logrotate` |

Most hosts run journald as the collector. Either query it with `journalctl` and ship logs with an agent, or forward to rsyslog when you need text files and network forwarding (`ForwardToSyslog=yes` or `imjournal`). **Pick one forwarding path only, or every message appears twice.**

### 2. Searching and monitoring logs

The full set of options is in chapter 1.15 section 12. The questions you ask most often:

| Question | Command |
|---|---|
| Last four hours | `journalctl -S -4h` (or `--since`); `-U`/`--until` for the end |
| One unit | `journalctl -u slurmd`, `-u 'nvidia-*'` |
| This/previous boot | `journalctl -b`, `-b -1`, `--list-boots`; did the last shutdown finish cleanly? `journalctl -r -b -1` and look for "Journal stopped" |
| Kernel messages | `journalctl -k [-b -1]` |
| Severity | `journalctl -p err`, `-p warning..err` |
| Text | `journalctl -g 'kernel.*memory'` (regex; shows only matching lines, so take the timestamp and use `-S` to see surrounding messages) |
| By field | `journalctl _PID=8792`, `_UID=1000`, `_COMM=python`, `SYSLOG_IDENTIFIER=gpu-health`; field names `journalctl -N`, values `journalctl -F FIELD` |
| Follow live | `journalctl -f` (`-fu UNIT`) |

`-S` accepts a relative time (`-4h`) or an absolute one. `journalctl --list-boots` shows boot IDs with their time ranges.

**Trusted fields begin with an underscore** (`_SYSTEMD_UNIT`, `_PID`, `_UID`, `_HOSTNAME`). journald adds them from kernel-verified credentials, so the client cannot forge them. Fields without an underscore (`MESSAGE`, `SYSLOG_IDENTIFIER`, `PRIORITY`) come from the sender, so treat them as a claim, not a fact.

Reading the full journal needs root or membership in `adm` or `systemd-journal`. For text logs the classic tools apply: `grep`, `less +F`, `tail -F` (follows through rotation), `zgrep` for `.gz` files, and `sort | uniq -c | sort -rn` to count messages by type. `tail -f` is fine for watching one service while debugging, but it is not monitoring.

On a GPU node:

```bash
journalctl -k | grep -iE 'xid|nvrm|nvidia|mce|edac|nvme|pcie|aer|oom|segfault|tainted|call trace'
journalctl -b -p err                           # errors of this boot
journalctl -u slurmd -u munge --since -2h      # scheduler and its auth daemon
grep -E 'Out of memory|oom-kill' /var/log/kern.log
last -x; lastb | head                          # login history, failed attempts
journalctl _COMM=sshd -g 'Failed'              # failed SSH logins
```

Pick the unit and the time window first, then add the severity.

### 3. Rotating logs

Text logs grow without limit, so **logrotate** renames them: it deletes the oldest file, shifts each number up, renames the current file to `.1`, and creates a fresh empty one. Distributions run it once a day from cron or `logrotate.timer`. Global settings are in `/etc/logrotate.conf`, and each package adds a file in `/etc/logrotate.d/`:

```text
# /etc/logrotate.d/slurm
/var/log/slurm/*.log {
    daily
    rotate 14                # keep 14 old copies
    compress
    delaycompress            # compress the one before last (gives programs time to close the file)
    missingok
    notifempty
    create 0640 slurm slurm
    sharedscripts
    postrotate
        systemctl kill -s HUP --kill-whom=main slurmctld 2>/dev/null || true
    endscript
}
```

`daily`/`weekly`/`monthly` set the schedule, `size 500M` rotates by size, `rotate N` keeps N copies, `maxage N` limits age. Two options matter most for daemons: **`copytruncate`** copies the log then truncates the original in place (for programs that cannot reopen their log, but it may lose lines in the copy window), and **`postrotate` ... `endscript`** runs a command after rotation, typically telling the daemon to reopen its log. `dateext` uses a date suffix, `create mode user group` sets the new file's owner, and `su user group` rotates as that user.

Test before you trust it: `sudo logrotate -d /etc/logrotate.d/slurm` (dry run) and `sudo logrotate -f /etc/logrotate.conf` (force). State lives in `/var/lib/logrotate/status`.

The subtle part is open files. A process holding a log open keeps writing to the same **inode** after the rename, so new messages land in `app.log.1` until the process reopens its log. If the daemon is told to reopen (SIGHUP, or `copytruncate`), writing continues in the new file. A process that never reopens after the log is deleted leaves a large deleted-but-open file that still uses disk space; find it with `lsof +L1` (chapter 1.12). This is the standard "disk full, though the logs were rotated" bug.

The journal needs no logrotate: it trims itself with `SystemMaxUse=`, `SystemKeepFree=` and `MaxRetentionSec=` (or `journalctl --vacuum-size=2G`). Container runtimes rotate separately: Docker uses `max-size` and `max-file`, and the kubelet uses `containerLogMaxSize` and `containerLogMaxFiles`. Unrotated container JSON logs are a classic reason a node's `/var` fills up.

### 5. Final notes on logging

A log line is only useful if someone, or something, can read it later without asking you what it means. Treat logging as a pipeline, not a file. Use JSON lines with a consistent schema, keep time in UTC, and put a request or job ID in every message. Avoid multi-line stack traces (they break line-based shippers). Never rely on a human tailing a file. And remember the trust model: the original syslog authenticated nothing and travelled unencrypted, and modern servers add per-message encryption and sender authentication, but an application's claim about who it is can still be false.

### 6. Time

![Time on Linux, NTP/chrony and cron](/img/linux-prelims/51a-time-cron.jpg)

*Figure: system vs hardware clock, chrony, timedatectl, cron syntax and cron vs timers.*

Two nodes disagree about the time by a few minutes, and jobs that land on the wrong one are rejected by authentication. Nothing looks broken and nothing points at the clock. More depends on time than most people expect: Munge, Kerberos, JWT and TLS compare timestamps, and so do `make`, `rsync`, backups, logs, distributed databases and schedulers.

#### The clocks

The **system clock** is kept by the kernel: seconds and nanoseconds since 1970-01-01 00:00:00 UTC (the epoch; `date +%s`). It has no time zones or daylight saving, which is why servers should run in UTC. The **hardware clock** (RTC) is a battery-backed chip that keeps time while the machine is off, and the kernel reads it at boot. `hwclock --systohc` copies system time to the RTC, `--hctosys` does the reverse, and `timedatectl set-local-rtc 0` keeps the RTC in UTC.

Both clocks drift, so a machine running for months must be disciplined by a time protocol. Do not keep fixing drift by hand with `date -s`, because a clock that jumps backward can mangle time-based events. A network time daemon **slews** the clock for small errors (speeds up or slows down slightly) and **steps** it only for large ones.

Three clocks matter to a programmer. `CLOCK_REALTIME` is wall time and jumps when someone sets it. `CLOCK_MONOTONIC` never jumps back, so use it to measure durations. `CLOCK_TAI` is the third. Leap seconds are handled either by smearing (Google and many clouds) or by stepping, and a fleet should not mix the two.

#### Time zones

The zone comes from `/etc/localtime`, a link to a binary file under `/usr/share/zoneinfo/` (the IANA tz database: `UTC`, `Asia/Kolkata`). Set it with `timedatectl set-timezone UTC`; list names with `timedatectl list-timezones`. For one command or shell, set `TZ`: `TZ=Asia/Kolkata date`. Daylight-saving changes can make cron jobs run twice or not at all, which is one more reason to run servers in UTC.

```bash
date; date -u; date +%s; date -d @1700000000
timedatectl                       # local time, UTC, RTC time, zone, "System clock synchronized: yes", "NTP service: active"
timedatectl set-timezone UTC; timedatectl set-ntp true
sudo hwclock --show; sudo hwclock --systohc --utc
```

#### Network time: NTP

NTP synchronises a machine to a hierarchy of servers ranked by **stratum** (distance from a trusted clock): stratum 0 are reference clocks (GPS, atomic), stratum 1 servers connect to them, stratum 2 sync to stratum 1, and so on. A client measures several servers, filters out the bad ones, and steers the local clock.

| Implementation | Notes |
|---|---|
| **`chrony`** (`chronyd`, `chronyc`) | The recommended full NTP client/server; default on RHEL-family; handles intermittent connectivity, VMs, fast convergence, leap-second smearing, and can serve a cluster |
| **`systemd-timesyncd`** | Small SNTP client; fine for a single host that needs roughly correct time; not a server, limited diagnostics |
| **`ntpd`** | The classic; being replaced by chrony/ntpsec |
| **PTP** (`linuxptp`: `ptp4l`, `phc2sys`) | Sub-microsecond with hardware-timestamping NICs and PTP-aware switches; trading, telecom, some AI fabrics, and clouds that expose PTP clocks to VMs (`/dev/ptp*`) |

**Use exactly one time service per host** and disable the others (before installing chrony: `systemctl disable --now systemd-timesyncd`). The chrony config is `/etc/chrony/chrony.conf` (Debian/Ubuntu) or `/etc/chrony.conf` (RHEL):

```text
pool 2.pool.ntp.org iburst maxsources 4           # upstream; 'iburst' speeds up the first sync
server time.internal.example.com iburst prefer
makestep 1.0 3          # allow a big step only in the first 3 updates if offset > 1 s, otherwise slew
rtcsync                 # keep the RTC in sync
driftfile /var/lib/chrony/drift
allow 10.0.0.0/16       # serve time to the cluster (on the head/management node)
local stratum 10 orphan # keep serving time even if upstream is lost (isolated cluster)
logdir /var/log/chrony
```

On a cluster, use two tiers. Head nodes sync with site NTP servers, and compute nodes point only at the head nodes (`server head iburst`), so even a cluster with no outside connectivity keeps consistent time. For diskless boot, put the NTP address in DHCP option 42. In clouds, prefer the provider's internal time source (`169.254.169.123` on AWS, `metadata.google.internal` on GCP).

```bash
chronyc tracking                  # offset from true time, frequency error, stratum, leap status
chronyc sources -v                # '^*' = current best, '^+' = acceptable, '^-' excluded, '^?' unreachable; Reach 377 = last 8 polls ok
chronyc sourcestats; chronyc activity
chronyc makestep                  # force an immediate step (use sparingly)
timedatectl timesync-status       # for systemd-timesyncd
journalctl -u chrony -u chronyd --since -1h
```

Read `chronyc tracking` first. On a LAN, `System time` of microseconds to low milliseconds is good. Confirm `Leap status: Normal`. A `Stratum` of 16 or "Not synchronised" means no usable source.

How time problems show up in clusters:

- **Munge credentials** live five minutes by default. A node whose clock differs by more than that rejects them, and Slurm reports "Invalid credential" or "Credential expired", which looks like a network or key problem. Check `date` and `chronyc tracking` on both ends before touching anything.
- **Kerberos** tolerates five minutes of skew. TLS certificates show as "not yet valid" or "expired", and `kubeadm` joins, etcd and leases fail once skew grows.
- **Correlating logs** across nodes needs sub-second agreement, or you cannot trace a hung training job through 64 nodes.
- **VMs**: the guest clock may jump after live migration, suspend or a paused instance. Chrony with `makestep` plus the paravirtual clock (`kvm-clock`, `ptp_kvm`) handles this; check `cat /sys/devices/system/clocksource/clocksource0/current_clocksource`.
- Running `makestep` manually during a job steps time under running software. The config `makestep 1.0 3` acts only early at boot, so later corrections slew.
- A firewall blocking UDP 123 shows `Reach 0` in `chronyc sources`.
- GPU profiler timestamps (Nsight) come from their own clocks. Aligning traces across nodes needs synchronised host clocks, and PTP for microsecond alignment.

Before you debug a Slurm or authentication failure, check the clock on both ends.

### 7. Scheduling recurring tasks: cron

cron is the classic periodic scheduler, present on almost every Unix system. The `crond` daemon wakes every minute and runs jobs from crontab files. Each job is a command with five time fields in front:

```text
# minute  hour  day-of-month  month  day-of-week   command
  15      09    *             *      *             /home/juser/bin/spmake
```

| Field | Range |
|---|---|
| minute | 0-59 |
| hour | 0-23 |
| day of month | 1-31 |
| month | 1-12 (or `jan`..`dec`) |
| day of week | 0-7 (0 and 7 are Sunday; or `sun`..`sat`) |

`*` matches every value, `5,14` is a list, `1-5` a range, `*/15` a step. Shortcuts: `@reboot`, `@hourly`, `@daily`, `@weekly`, `@monthly`. Examples: `*/10 * * * *` every ten minutes; `0 3 * * 1-5` 03:00 on weekdays; `30 2 1 * *` 02:30 on the first of each month.

**The classic trap:** if both day-of-month and day-of-week are restricted (neither is `*`), the job runs when **either** field matches. That is a logical OR, so the schedule fires more often than people expect.

#### Where crontabs live

- **User crontabs** are in `/var/spool/cron/crontabs/` (Debian) or `/var/spool/cron/` (RHEL). Edit only with `crontab -e` (checks syntax) and list with `crontab -l`. Be careful with `crontab -r`, which deletes the crontab with no confirmation and sits next to `-e`. These files have no user field.
- **System crontabs** are `/etc/crontab` and `/etc/cron.d/`, with an extra sixth field, the user: `42 6 * * * root /usr/local/bin/cleansystem >/dev/null 2>&1`. Scripts in `/etc/cron.hourly`, `.daily`, `.weekly` and `.monthly` run via `run-parts`. On Debian, names must not contain dots, and scripts must be executable. `anacron` catches up on jobs missed while a machine was off.
- Access control uses `/etc/cron.allow` and `/etc/cron.deny`.

#### Cron's environment (the cause of most "works in my shell" failures)

Cron runs commands with a minimal environment: only `HOME`, `LOGNAME`, `SHELL=/bin/sh` and `PATH=/usr/bin:/bin`. No login startup files, no terminal, working directory is the user's home. Work around it: use absolute paths, set `PATH=` and `SHELL=/bin/bash` at the top of the crontab if needed, source what you need explicitly, avoid `~` and aliases, and escape `%` as `\%` (as in `date +\%F`).

Output goes to the owner by mail if a mailer exists, otherwise it is discarded. Redirect it yourself with `>> /var/log/job.log 2>&1` or `| logger -t myjob`, and set `MAILTO=` to redirect or silence mail. Cron logs each job start to syslog or the journal (`journalctl -u cron`, `/var/log/cron` on RHEL).

#### Making cron jobs safe

```bash
# /etc/cron.d/gpu-health
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
MAILTO=""
*/5 * * * * root flock -n /run/lock/gpu-health.lock timeout 120 /usr/local/bin/gpu-health.sh 2>&1 | logger -t gpu-health
```

- `flock -n` prevents overlapping runs.
- `timeout` kills a hang. A script stuck on a dead NFS mount accumulates processes until the node falls over.
- **Randomise the start on a fleet** (`sleep $((RANDOM % 300))`, or `RandomizedDelaySec` in timers) so hundreds of nodes do not hit the same API at `:00`.
- Log to the journal or a file, and alert on failure. A heartbeat (`curl -fsS https://healthcheck/ping` at the end of a successful run) catches jobs that silently stopped.
- Make jobs idempotent (chapter 1.9) so they tolerate re-runs and missed runs.

**When a cron job does not run:** is `crond` running (`systemctl status cron`)? Did the crontab install (`crontab -l`)? A missing trailing newline in an `/etc/cron.d` file breaks it, as do wrong permissions (system files must be owned by root and not group- or world-writable) and, on Debian, a dot in the file name. Check the time and zone with `date` and read the log with `journalctl -u cron --since -1h`. Then run the command exactly as cron does: `env -i HOME=$HOME SHELL=/bin/sh PATH=/usr/bin:/bin sh -c 'command'`. Finally check whether the account is locked (`pam_nologin`, expired password, `/etc/cron.deny`).

### 9. cron versus systemd timers

| | cron | systemd timers |
|---|---|---|
| Configuration | One line; universal, simple | Two unit files (timer + service) |
| Tracking | Child of `crond`; output by mail/redirect | Own cgroup; `journalctl -u`; resource limits and sandboxing |
| Dependencies | None | Full systemd ordering (`After=network-online`, mount checks) |
| Missed runs | `anacron` | `Persistent=true` |
| Spreading load | Manual `sleep` | `RandomizedDelaySec=`, `AccuracySec=` |
| Overlap | Manual `flock` | A running `oneshot` service is not started twice |
| Times | 5-field syntax | `OnCalendar` plus monotonic (`OnBootSec`, `OnUnitActiveSec`) |
| Portability | Everywhere | systemd systems only |

A practical rule: use timers for fleet maintenance shipped in an image or by configuration management (trimming, health snapshots, cleaning, certificates), and cron for quick user jobs, third-party jobs and compatibility. Whichever you choose, know where jobs live: `crontab -l -u root`, `/etc/cron*`, `systemctl list-timers --all`, `ls /etc/systemd/system/*.timer`.

### How it fails

1. **Disk fills up from logs.** Unrotated application or container logs, a missing `copytruncate`, a deleted but open log, or an unbounded journal. Set limits and rotation everywhere, and consider a separate `/var/log` filesystem or quota.
2. **Logs are lost on reboot.** The journal lives only in memory. Use persistent storage, and ship logs off the node.
3. **Messages go missing.** journald or rsyslog rate limits drop a burst, UDP syslog drops packets, or a forwarder dies. Use reliable transport and queues, and raise limits.
4. **Messages appear twice.** journald forwards to rsyslog, which also reads the journal. Pick one path.
5. **Timestamps look wrong or logs arrive out of order.** Clock skew or mixed time zones. Use UTC and NTP.
6. **The clock is wrong after boot.** A dead RTC battery or a VM resume. Use `makestep`, `hwclock --systohc`, `chrony-wait`.
7. **Two time daemons fight** (`timesyncd` with `chronyd` or `ntpd`). Disable all but one.
8. **Slurm, Munge or Kerberos authentication fails, then recovers when time is corrected.** Check time first.
9. **A cron job never runs, fails, or runs twice or never at a daylight-saving change.** Causes: syntax, permissions, a dot in a `cron.d` name, a stopped daemon, wrong user or zone, minimal environment, relative paths, an unescaped `%`, no terminal.
10. **Overlapping cron runs pile up** when there is no lock and a dependency hangs. Use `flock` and `timeout`.
11. **A thousand nodes hit the same service at `:00`.** Randomise start times.
12. **`crontab -r` instead of `-e` wipes a crontab.** Keep crontabs in version control or `/etc/cron.d`.
13. **`at` jobs fail silently** because the environment is captured at submission and output is mailed. Redirect output.
14. **Logs contain secrets or personal data and are widely readable.** Scrub them, restrict access, keep retention minimal.
15. **A log rotation signal kills the daemon** when `SIGHUP` is not handled. Use `copytruncate` or the daemon's own reopen command.

### Checkpoint questions (20)

<details>
<summary>1. What are syslog facility and severity, and what are the eight severity levels from `0` to `7`?</summary>

The facility names the subsystem that produced the message (`kern`, `user`, `mail`, `daemon`, `auth`/`authpriv`, `cron`, `local0`–`local7`). The severity shows urgency, from `0` highest to `7` lowest: `0` `emerg`, `1` `alert`, `2` `crit`, `3` `err`, `4` `warning`, `5` `notice`, `6` `info`, `7` `debug`.
</details>

<details>
<summary>2. How do processes submit messages to the local system logger, and how do you test logging from a shell script?</summary>

A program calls the C library's `syslog()`, which writes datagrams to the Unix socket `/dev/log`. `systemd-journald` listens there, and rsyslog can pick messages up through `imuxsock` or `imjournal`. From a shell: `logger -p local3.warning -t gpu-health "XID 79 on GPU 3"`.
</details>

<details>
<summary>3. In `/etc/rsyslog.conf`, what do `mail.err`, `*.*;auth,authpriv.none`, `-/var/log/syslog`, and `@@logs.example.com:514` mean?</summary>

`mail.err` matches `mail` messages at `err` (`3`) and more severe. `*.*;auth,authpriv.none` matches every facility except `auth` and `authpriv`. The leading `-` turns off the synchronous `fsync()` after every line. `@@` forwards over TCP to port `514`, while a single `@` uses UDP, which can lose messages.
</details>

<details>
<summary>4. What is the difference between trusted (`_PID`, `_UID`, `_SYSTEMD_UNIT`) and untrusted (`MESSAGE`, `SYSLOG_IDENTIFIER`) fields in `systemd-journald`?</summary>

Trusted fields begin with an underscore (`_PID`, `_UID`, `_GID`, `_COMM`, `_EXE`, `_SYSTEMD_UNIT`). `journald` attaches them from kernel-verified socket credentials (`SO_PEERCRED`), so the logging process cannot forge them. Untrusted fields (`MESSAGE`, `SYSLOG_IDENTIFIER`) are supplied by the client.
</details>

<details>
<summary>5. Give `journalctl` commands for: (a) the last 4 hours of `slurmd`, (b) errors from the previous boot, (c) kernel messages matching `xid|nvrm`, and (d) binary login records (`wtmp`, `btmp`, `lastlog`).</summary>

(a) `journalctl -u slurmd -S -4h`. (b) `journalctl -b -1 -p err`. (c) `journalctl -k -g 'xid|nvrm'`. (d) `/var/log/wtmp`, `/var/log/btmp` and `/var/log/lastlog` are binary login databases read with `last`, `lastb` (failed logins) and `lastlog`, not with `journalctl` or `cat`.
</details>

<details>
<summary>6. How does `logrotate` rotate a log file, and why does a daemon keep writing into `app.log.1` unless signaled or configured with `copytruncate`?</summary>

`logrotate` shifts the old numbered files up, renames `app.log` to `app.log.1`, and creates a fresh `app.log` with a new inode. Open file descriptors point to the inode, not the name, so the daemon keeps writing to `app.log.1` until `postrotate` sends `SIGHUP`. The alternative is `copytruncate`, which copies `app.log` and truncates the original inode in place.
</details>

<details>
<summary>7. What do `delaycompress`, `missingok`, `notifempty`, and `sharedscripts` do in a `/etc/logrotate.d/` config?</summary>

`delaycompress` waits to compress `.1` until the next rotation, giving processes time to close the old file. `missingok` ignores a missing log without error. `notifempty` skips rotation when the file is empty. `sharedscripts` runs `postrotate` once for the whole wildcard match rather than once per file.
</details>

<details>
<summary>8. What happens if `logrotate` deletes an old log file that a process still holds open without ever reopening?</summary>

The directory entry is removed, but the kernel cannot free the data blocks until the descriptor is closed. `df -h` shows the disk full while `du -sh /var/log` shows little. Find the process with `sudo lsof +L1`, then restart or signal it.
</details>

<details>
<summary>9. What five categories of logs must be shipped off-node to a central store on a production GPU cluster?</summary>

First, kernel ring buffer hardware and driver events (`Xid`, `NVRM`, PCIe `AER`, `MCE`, `EDAC` ECC errors, `OOM` kills, NVMe resets). Second, NVIDIA infrastructure daemons (`nvidia-fabricmanager`, `nvidia-persistenced`, `dcgm`). Third, scheduler and container runtime daemons (`slurmd`, `munge`, `containerd`, `kubelet`). Fourth, authentication and audit logs (`sshd`, `sudo`, `auditd`). Fifth, out-of-band BMC System Event Logs (`SEL`).
</details>

<details>
<summary>10. What is the difference between the Linux kernel's system clock (`CLOCK_REALTIME` vs `CLOCK_MONOTONIC`) and the hardware RTC (`hwclock`)?</summary>

The kernel system clock counts seconds and nanoseconds since the 1970 UTC epoch. `CLOCK_REALTIME` is wall-clock time and can step or slew. `CLOCK_MONOTONIC` counts forward from boot and never jumps back, so it measures intervals. The RTC is a battery-backed motherboard chip that the kernel reads at boot; inspect or update it with `sudo hwclock --show` and `sudo hwclock --systohc --utc`.
</details>

<details>
<summary>11. Why should all cluster servers keep both `/etc/localtime` and the RTC in `UTC`?</summary>

UTC removes daylight-saving jumps (which can make cron jobs run twice or be skipped) and makes log timestamps line up across the cluster and containers. Use `timedatectl set-timezone UTC` and `timedatectl set-local-rtc 0`.
</details>

<details>
<summary>12. Why do NTP daemons slew the clock rather than stepping it during normal operation, and what does `makestep 1.0 3` in `chrony.conf` do?</summary>

Stepping the clock backward breaks timers, distributed locks, database transactions and builds. Normally `chronyd` slews by adjusting the kernel tick frequency. `makestep 1.0 3` lets it step at once, but only during the first `3` updates after startup and only when the offset exceeds `1.0` second.
</details>

<details>
<summary>13. How should NTP be architected on an internal HPC/AI cluster so compute nodes stay synchronized even if the internet link goes down?</summary>

Head nodes sync with external upstream servers, serve time to the internal subnet with `allow 10.0.0.0/16`, and use `local stratum 10 orphan` so they keep serving when upstream is lost. Every compute node points only at the head nodes (`server head.cluster iburst`), so the cluster shares one coherent clock even when cut off.
</details>

<details>
<summary>14. In `chronyc sources -v` and `chronyc tracking`, what do `^*`, `^+`, `^?`, octal `Reach 377` vs `0`, and `Stratum 16` indicate?</summary>

`^*` is the selected primary source, `^+` an acceptable source combined in, `^?` an unreachable source. `Reach` is an 8-bit shift register in octal: `377` (`11111111`) means the last eight polls all succeeded, `0` means none did (as when UDP `123` is blocked). `Stratum 16` means unsynchronised.
</details>

<details>
<summary>15. Why does a 6-minute clock skew on a single compute node break Slurm job launch, and what else fails under clock skew?</summary>

`munge` credentials (used by `slurmctld` and `slurmd`) and Kerberos tickets have a default five-minute window (`300 s`), so a node skewed by six minutes rejects credentials as expired or not yet valid. Skew also breaks X.509 and TLS certificate checks, Kubernetes `kubelet` lease renewals and cross-node log correlation.
</details>

<details>
<summary>16. State the five time fields of a `crontab` entry and explain the POSIX `cron` trap when both day-of-month and day-of-week are specified.</summary>

Minute (`0-59`), hour (`0-23`), day of month (`1-31`), month (`1-12`), day of week (`0-7`, with `0` and `7` both Sunday). If both day of month and day of week are restricted (not `*`), `cron` runs the job when **either** matches: a logical OR, not an AND.
</details>

<details>
<summary>17. How do `/etc/crontab` and `/etc/cron.d/*` differ from `crontab -e`, and why can a file dropped into `/etc/cron.d/` be silently ignored on Debian/Ubuntu?</summary>

System crontabs have a sixth field naming the user (such as `root`) before the command. Per-user crontabs edited with `crontab -e` (stored in `/var/spool/cron/`) have no user field. On Debian and Ubuntu, `cron` silently ignores a file in `/etc/cron.d/` if its name contains a dot, if it lacks a trailing newline, or if it is not owned by `root` with mode `0644`.
</details>

<details>
<summary>18. Give five reasons a script that runs fine in your interactive `bash` session fails inside `cron`.</summary>

First, `cron` sets a minimal `PATH=/usr/bin:/bin` (no `/usr/local/bin` or `/usr/sbin`). Second, it runs `SHELL=/bin/sh` (`dash` on Ubuntu), not `bash`. Third, it does not source `~/.bashrc` or `~/.bash_profile`. Fourth, it starts in `$HOME` with no controlling terminal. Fifth, it turns unescaped `%` in the command line into newlines.
</details>

<details>
<summary>19. What is the difference between `at`, `batch`, `anacron`, and `systemd-run --on-active=`?</summary>

`at` schedules a one-time command at a set time and inherits your current environment. `batch` runs a one-time job only when the load average drops below `1.5`. `anacron` runs daily, weekly and monthly jobs on machines that are not powered on 24/7. `systemd-run --on-active=30m` creates a transient timer and service with full cgroup and `journalctl` tracking.
</details>

<details>
<summary>20. How do you prevent a periodic health-check cron job across 500 GPU nodes from overlapping with itself, hanging on a dead mount, or causing a thundering herd?</summary>

Wrap the command in `flock -n /run/lock/health.lock` to skip a run while the previous one is active. Add `timeout 120` to kill hung probes on dead NFS or GPU calls. Add random jitter (`sleep $((RANDOM % 300))`, or `RandomizedDelaySec=` in a timer) so nodes do not all hit the service at once.
</details>
