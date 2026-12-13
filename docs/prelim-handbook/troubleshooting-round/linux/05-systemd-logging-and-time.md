---
id: "tr-linux-05"
title: "systemd, logging, time and cron"
sidebar_label: "5. systemd, logs and time"
sidebar_position: 5
description: "systemd units, targets, timers and journald on GPU and inference nodes; logging, log rotation, clock synchronisation, clock skew and cron."
---

# systemd, logging, time and cron

It is 03:00, and an inference node has not come back to work after a reboot. The GPU endpoint returns nothing, the client reports a certificate error, and the cron job that refreshes the model cache has not run for two days. None of these problems looks like the others. Yet all three come from the same small set of tools: the service manager that starts the software, the logs that record what happened, the clock that every security check depends on, and the scheduler that runs the recurring jobs. This chapter covers each of them in turn, and then gives four cases to practise on.

## 1.15 systemd: units, targets, timers, journald

### Basics before you start

In simple words, systemd is the program that starts, watches and restarts the other programs on a Linux server.

Five words come up again and again in this part.

- **Service manager.** A program that starts other programs at boot, stops them at shutdown, and restarts them when they crash. systemd is the service manager on most modern Linux systems.
- **Daemon.** A program that runs in the background without a terminal, such as the SSH server (`sshd`) or the container runtime (`containerd`). Most of the software on a server is a daemon.
- **Unit.** One thing that systemd manages. A unit is a small text file that says what the thing is, what it needs, and how to run it. The most common unit type is the service.
- **Target.** A named group of units. A target is a checkpoint, such as "the machine is ready for logins".
- **Dependency.** A statement that one unit needs another. A web server may depend on the network, and the network may depend on a driver.

Here is one small example. On a Debian or Ubuntu host, run `systemctl status ssh` to see whether the SSH daemon is running, when it started, and the last few lines of its log. On a RHEL host the same unit is called `sshd`.

Think of systemd as the shift manager of a kitchen. The manager knows which cook must start first, which station depends on which, and who gets a replacement when someone drops out. The cooks do the cooking, and the manager keeps the kitchen running.

On a GPU node most of the troubleshooting starts in one of two places. Either a unit will not start, or a daemon starts but is not ready. This part shows you how to tell which one you have.

### 1. What systemd is

![systemd and unit files](/img/tr/linux-05/01-systemd-units.jpg)

*Figure 1.15.1. systemd as PID 1, the unit types and where unit files live.*

In simple words, systemd is the first program that runs in user space, and it keeps everything else in order.

Every server has to start a long list of daemons in the right order and keep each one alive after a crash. On almost every mainstream distribution (RHEL and clones, Fedora, Debian, Ubuntu, SUSE, Arch), the program that does this is **systemd**. It is the init system and service manager, and it runs as PID 1 (the boot chapter of this book explains the boot chain). It also tracks every process of every service in a **cgroup** (a Linux group of processes that the kernel can measure and limit), mounts filesystems, activates services on demand, runs timers, manages user sessions (`logind`), collects logs (`journald`) and handles device events (`udevd`). Optional parts resolve names (`resolved`), synchronise time (`timesyncd`) and configure networks (`networkd`).

Four design goals shape everything: parallel start-up driven by dependencies, reliable process supervision (no PID files to guess at), on-demand activation, and uniform declarative configuration. The older System V `init` ran a fixed sequence of shell scripts one at a time. Boot was slow, daemons were found through PID files and `ps`, and every script repeated the same boilerplate.

To see what your machine runs, check `ps -p 1 -o comm=` or `readlink -f /sbin/init`, and look for `/usr/lib/systemd` and `/etc/systemd`.

The idea that makes the rest click is that systemd is goal-oriented. You define goals, called units, and each depends on other units. To reach a goal, systemd starts the dependencies first and activates whatever is ready in parallel. After boot it keeps reacting to events: a device appears through udev, a socket receives a connection, a timer fires. So when a service seems stuck, first ask which unit it is waiting for.

### 2. Units

In simple words, a unit is a named thing that systemd manages, and its file says how.

Everything systemd manages is a **unit**, described by a **unit file** in an INI-like syntax: `[Sections]`, `Key=value` lines, and `#` or `;` for comments.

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

The details live in `systemd.unit(5)` and the per-type manual pages (`systemd.service(5)`, `systemd.exec(5)`, `systemd.timer(5)`, `systemd.resource-control(5)`, `systemd.special(7)`). Each manual page is a man page, which you open with `man`, for example `man systemd.service`.

#### Where unit files live, and the precedence rule

In simple words, when two files have the same name, the one in the higher-priority folder wins.

When two files share a name, the higher-priority directory wins. `systemctl -p UnitPath show` prints the search path. From highest to lowest priority:

| Directory | Purpose |
|---|---|
| `/etc/systemd/system.control`, `/run/systemd/system.control` | Dynamic changes made by `systemctl set-property` |
| `/run/systemd/transient` | Transient units from `systemd-run` |
| `/etc/systemd/system` | Your units and overrides (administrator) |
| `/run/systemd/system`, `/run/systemd/generator` | Runtime and generated units (for example from `/etc/fstab`) |
| `/usr/lib/systemd/system` (or `/lib/systemd/system`) | Units shipped by packages; do not edit |

Rule: never modify files in `/usr/lib/systemd/system`. Package upgrades overwrite them. Put new units in `/etc/systemd/system`, and customise vendor units with drop-ins (section 5). A file in `/etc` with the same name as one in `/usr/lib` replaces it entirely.

User services read `~/.config/systemd/user/` and `/etc/systemd/user/` and are managed with `systemctl --user`. To keep them running without a login session, enable lingering with `loginctl enable-linger USER`.

#### Anatomy of a service unit

![Anatomy of a service unit](/img/tr/linux-05/02-service-unit-anatomy.jpg)

*Figure 1.15.2. The three sections of a service unit, the Type values and key options.*

A small GPU metrics exporter starts after the network and the persistence daemon, and restarts itself after a crash:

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

`Exec*=` lines have a rule that surprises people. `$VAR` and `${VAR}` expand variables set by `Environment=` or `EnvironmentFile=`, but no shell is involved, so pipes, redirects, globbing and `&&` do not work. For shell features, call `/bin/sh -c '...'`. `$MAINPID` holds the tracked main PID.

Specifiers start with `%`: `%n` is the full unit name, `%i` and `%I` are the instance of a template (escaped and unescaped), `%H` is the hostname, `%u` is the user, and `%%` is a literal percent sign. A template unit is a unit file whose name has an `@`, such as `name@.service`, and an instance is the value after the `@`. To pass a literal `$`, write `$$`. Prefixes on `Exec*=` commands change how they run: `-` ignores failure, `+` runs with full privileges ignoring `User=` and sandboxing, and `@` sets `argv[0]`. In `EnvironmentFile=`, a `-` before the path makes a missing file non-fatal.

A service does not inherit your shell environment, which explains the classic "works in my shell, fails as a service" complaint. `PATH` is reset to system directories, and `HOME`, `USER`, `LOGNAME` and `SHELL` come from `User=`. Check it with `systemctl show -p Environment NAME` and `systemd-run --pty env`.

#### Service types: how systemd knows a service is started

In simple words, `Type=` tells systemd when a service counts as started, and units that wait for it begin at that moment.

`Type=` tells systemd what the main process does at start-up and when to consider the unit started. Units ordered `After=` this one wait for exactly that moment.

| `Type=` | Behaviour | Typical use |
|---|---|---|
| `simple` (default with `ExecStart=`) | The `ExecStart` process is the service and stays in the foreground; started immediately after fork | Modern foreground daemons, scripts |
| `exec` | Like simple, but started only after `exec()` succeeded (catches missing binaries) | Preferable to `simple` where available |
| `forking` | The process forks and the parent exits; systemd treats the exit as "ready" and tracks the child (`PIDFile=` if it writes one) | Traditional daemons that daemonise themselves |
| `oneshot` | Runs to completion; "started" when it exits. Usually with `RemainAfterExit=yes` so the unit stays active | Setup tasks, `modprobe`, health gates |
| `notify` | The service calls `sd_notify("READY=1")` when ready | Systemd-aware daemons with explicit readiness |
| `dbus` | Ready when the service acquires a D-Bus name | Desktop-style services |

Because systemd tracks processes with cgroups, it knows every process of the service however often they fork. You only have to say whether the main process forks.

#### Common `[Service]` options

In simple words, these options control how a service is started, stopped, restarted and limited.

`Restart=` defaults to `no`, so a daemon that must stay up needs `on-failure` or `always`.

| Option | Meaning |
|---|---|
| `ExecStart=`, `ExecStartPre=`, `ExecStartPost=` | Main command; commands before and after it (a failing `Pre` fails the start) |
| `ExecReload=`, `ExecStop=`, `ExecStopPost=` | Reload command; custom stop (otherwise `SIGTERM`); cleanup after stop |
| `Restart=` | `no` (default), `on-success`, `on-failure`, `on-abnormal`, `on-watchdog`, `always` |
| `RestartSec=` | Delay between restarts (default 100 ms) |
| `StartLimitIntervalSec=`, `StartLimitBurst=` (in `[Unit]`) | Rate limit: too many starts in the interval puts the unit into `failed (start-limit-hit)`; clear with `systemctl reset-failed` |
| `TimeoutStartSec=`, `TimeoutStopSec=` | Wait for start or stop; at the stop timeout systemd sends `SIGTERM`, then `SIGKILL` |
| `KillMode=` (`control-group` default, `process`, `mixed`) | What gets signalled at stop; the default kills every process in the cgroup |
| `User=`, `Group=`, `DynamicUser=yes` | Identity; `DynamicUser` allocates a transient UID |
| `WorkingDirectory=`, `Umask=`, `Nice=` | Execution context |
| `Environment=`, `EnvironmentFile=` | Environment |
| `StandardOutput=` / `StandardError=` (`journal` default, `null`, `file:/path`, `append:/path`, `journal+console`) | Output goes to the journal by default |
| `LimitNOFILE=`, `LimitNPROC=`, `LimitMEMLOCK=`, `LimitCORE=` and the other `Limit*=` | Per-unit `rlimit` ceilings (systemd services ignore `/etc/security/limits.conf`; the boot and processes chapter of this book covers `ulimit`) |
| `RuntimeDirectory=`, `StateDirectory=`, `CacheDirectory=`, `LogsDirectory=` | Directories created and owned by the service user under `/run`, `/var/lib`, `/var/cache`, `/var/log` |
| `RemainAfterExit=yes` | Keep the unit active after the process exits (for `oneshot`) |
| `WatchdogSec=` | Service must ping the watchdog (`sd_notify WATCHDOG=1`) or it is restarted |

Before you write a service, pick its `Type=` and its `Restart=` policy. Those two choices decide most of its behaviour.

### 3. Operating systemd: `systemctl`

![Operating systemd with systemctl](/img/tr/linux-05/03-systemctl.jpg)

*Figure 1.15.3. Control, inspect and recover services with systemctl.*

In simple words, `systemctl` is the command you use to ask systemd what is running and to change it.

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

#### Enable and start are two different steps

Enabling creates symlinks in a `.wants/` or `.requires/` directory of the target named in `[Install]`, so the unit is pulled in at boot, but it does not start it now. `disable` removes the links but does not stop the unit. A unit with no `[Install]` section is static: it can be started by hand or by dependency, but not enabled. `mask` is stronger than `disable`. Nothing can start a masked unit, even through a dependency.

#### Reload, restart and daemon-reload

Three similar commands do three jobs. `reload` asks the service to re-read its own config (`ExecReload=`). `restart` stops and starts it. `daemon-reload` makes systemd re-read unit files. After editing a unit, run `daemon-reload`, then `restart`. Skip the first step and systemd warns that the unit file changed on disk.

Every start request becomes a job in a queue. A job waiting on a slow dependency holds up the units behind it, so a job stuck in "running" during boot is the first unit to investigate.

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

`Loaded:` shows the file path and enablement state. `Active:` shows `active (running)`, `active (exited)` for oneshots, `inactive (dead)`, `activating` or `failed`. A failed unit is followed by a `Result` such as `exit-code`, `signal`, `timeout` or `start-limit-hit`. The `CGroup` tree lists every process of the service. The status shows only the newest log lines, so for the full log run `journalctl -u NAME`.

### 4. Dependencies and ordering

![Dependencies and ordering](/img/tr/linux-05/04-dependencies-ordering.jpg)

*Figure 1.15.4. Pull-in dependencies versus start order, and the Wants plus After pair.*

In simple words, dependencies say what must also start, and ordering says what must start first. The two are separate settings.

Two ideas control how systemd starts units, and they are easy to confuse. Requirement dependencies say what else must also start. Ordering dependencies say in which order, once both are going to start. By themselves, `Requires=` and `Wants=` order nothing, so both units start in parallel. To start A after B and pull B in, you need two settings: `Wants=B` (or `Requires=B`) and `After=B`.

| Directive | Meaning |
|---|---|
| `Wants=B` | Start B when this unit starts, but do not care whether B succeeds. Soft; the recommended default, because failures do not cascade |
| `Requires=B` | Start B. If B fails to start or is later stopped, this unit is stopped too. Hard dependency |
| `Requisite=B` | B must already be active, or this unit fails immediately |
| `BindsTo=B` | Like `Requires=`, and this unit also stops when B goes inactive for any reason. Used for devices and mounts |
| `PartOf=B` | Stop and restart of B propagates to this unit; B's start does not start this |
| `Conflicts=B` | Starting this unit stops B (and vice versa) |
| `After=B` / `Before=B` | Ordering: start after or before B (stop in reverse order) |
| `OnFailure=B` | Start B when this unit fails (alerts, remediation) |
| `Condition*=` / `Assert*=` | If a condition is false the unit is skipped silently (`Condition`), or it fails (`Assert`) |
| `StopWhenUnneeded=yes` | Stop this unit when nothing needs it any more |

Why soft versus hard matters: imagine a login prompt that hard-requires a database server. If that server fails, you cannot log in to fix it. `Wants=` keeps a failure local. A missing data disk may stop an application, but it should not stop `sshd`. Use `Requires=` or `BindsTo=` only when a unit is genuinely useless or dangerous without the other.

systemd also adds dependencies itself. A service gets `Requires=` and `After=` `sysinit.target` and `basic.target`, and `Conflicts=` and `Before=` `shutdown.target`. Mounts depend on their devices, and units that use sockets depend on the socket units. Turn the defaults off for early-boot units with `DefaultDependencies=no`. See what systemd computed with `systemctl list-dependencies --all NAME` and `systemctl show -p After,Requires NAME`.

The `[Install]` section works in reverse. `WantedBy=multi-user.target` means "when this unit is enabled, add it to that target's wants." The other keys are `RequiredBy=`, `Alias=`, `Also=` and `DefaultInstance=` (templates). Some units can only start through activation. For example, `dbus-daemon.service` has `RefuseManualStart=yes`.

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

Add ordering only where readiness really matters. For `forking` or `simple` services, "started" may not mean "ready". The Fabric Manager forks and may need seconds to finish NVSwitch initialisation after systemd considers it started. If readiness is the problem, add a health gate: a `Type=oneshot` unit with `RemainAfterExit=yes` whose `ExecStart=` script polls the hardware (`nvidia-smi nvlink -s`, or compare `nvidia-smi -L | wc -l` to the expected GPU count) and fails after a timeout. Then order `kubelet` after the gate. Section 9 shows a complete gate. Verify packaged unit names against your driver version.

### 5. Overriding units: drop-ins

![Drop-ins and targets](/img/tr/linux-05/05-dropins-targets.jpg)

*Figure 1.15.5. The safe override flow and the boot targets.*

In simple words, a drop-in is a small file that changes one setting of a vendor unit, so the package update does not erase your change.

Vendor units change whenever packages update, so never edit them. A drop-in changes one setting and leaves the rest of the unit alone.

A drop-in is a `*.conf` file in `/etc/systemd/system/NAME.service.d/`. It holds only the sections and keys you add or change. systemd applies drop-ins in lexical order, so prefix them with numbers (`10-limits.conf`, `50-gpu.conf`). `systemctl edit NAME` creates and opens `override.conf` and runs `daemon-reload` on save. `systemctl edit --full NAME` copies the whole unit into `/etc`, but that copy no longer receives vendor updates.

For list-valued keys (`ExecStartPre=`, `Environment=`, `After=`), each assignment adds to the list, and an empty assignment resets it. To replace `ExecStart=`, clear it first:

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/containerd --config /etc/containerd/gpu-config.toml
```

Verify with `systemctl cat NAME` (the file plus every drop-in) or `systemctl show NAME -p ExecStart`. Check syntax with `systemd-analyze verify /etc/systemd/system/NAME.service`.

#### Transient units and runtime changes

Transient units from `systemd-run` leave nothing behind. Three examples: `sudo systemd-run --unit=backup --on-active=10m /usr/local/bin/backup.sh` (a one-off timer), `systemd-run --scope -p MemoryMax=2G ./job` (a limited scope), and `systemd-run --pty --wait -p ProtectSystem=strict /bin/bash` (a test of a sandbox). Runtime changes use `systemctl set-property NAME MemoryMax=4G CPUQuota=200%`. This applies at once and persists as a drop-in under `/etc/systemd/system.control/`. Add `--runtime` to make the change temporary.

### 6. Targets

In simple words, a target is a checkpoint that groups units, such as "networking is up" or "the machine accepts logins".

A target is a unit with no process of its own. It is a named synchronisation point that groups other units and is reached once its dependencies are up. Unlike SysV runlevels, several targets can be active at once.

| Target | Meaning |
|---|---|
| `default.target` | A link to the target the system boots to (`multi-user.target` or `graphical.target`) |
| `sysinit.target` | Early initialisation (special mounts, swap, local filesystems, udev, random seed) |
| `basic.target` | Basic system ready: sockets, timers, paths and slices activated |
| `local-fs.target`, `remote-fs.target`, `swap.target` | Local filesystems, network filesystems and swap are mounted |
| `network.target` | Network stack configured (weak meaning: interfaces may not be up) |
| `network-online.target` | The network is actually usable. Units that need an address (NFS, `kubelet`, `slurmd`) order `After=` and `Wants=` it. It waits for a wait-online service that can stall boot if an interface never comes up |
| `multi-user.target` | Non-graphical multi-user system (runlevel 3) |
| `graphical.target` | Multi-user plus graphical login (runlevel 5) |
| `rescue.target` | Single-user shell with basic filesystems (runlevel 1) |
| `emergency.target` | Minimal shell, root filesystem read-only |
| `shutdown.target`, `poweroff.target`, `reboot.target` | Shutdown paths |
| `timers.target`, `sockets.target`, `paths.target` | Groups of those unit types |
| `time-sync.target`, `nss-lookup.target` | Semantic markers other units order against |

The old names still work as aliases (`runlevel3.target` is `multi-user.target`), and `who -r` still reports a runlevel. `systemctl get-default` shows the default. `systemctl set-default multi-user.target` changes it (servers should not run `graphical.target`). `systemctl isolate rescue.target` starts the target and stops everything outside its dependency set. Isolation needs `AllowIsolate=yes` on the target.

Dependencies form a graph, not a tree. Render it with `systemd-analyze dot 'multi-user.target' | dot -Tsvg > g.svg`. During boot, watch jobs with `systemctl list-jobs`. A slow unit (an NFS mount, `network-online`, an unreachable LDAP server) delays everything ordered after it, and `systemd-analyze blame` and `critical-chain` find the culprit. If a boot is slow, check the critical chain before you change any service.

### 7. Timers: the cron replacement

![Timers versus cron](/img/tr/linux-05/06-timers-vs-cron.jpg)

*Figure 1.15.6. A timer paired with a service, compared with a cron line.*

In simple words, a timer is a unit that starts a service on a schedule, and it remembers a run that was missed while the machine was off.

A weekly trim is due on Sunday morning, but the machine was off. A cron job would simply be missed. A timer unit (`X.timer`) activates a service (`X.service`) and gives you more. You get logs in the journal with the unit's context, a controlled cgroup with limits and sandboxing, ordering after other units, catch-up on missed runs (`Persistent=true`), a randomised delay against thundering herds, and `systemctl list-timers` for the next and last run. A weekly trim of `/data`:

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

Enable the timer, not the service: `sudo systemctl enable --now fstrim-data.timer`.

Realtime (calendar) triggers use `OnCalendar=` in the format `DayOfWeek Year-Month-Day Hour:Minute:Second`, with `*` wildcards, lists (`Mon,Fri`), ranges (`Mon..Fri`), steps (`*:0/15` every 15 minutes) and shorthands (`hourly`, `daily`, `weekly`). Always test an expression with `systemd-analyze calendar 'Mon..Fri 02:30'` (add `--iterations=5` for more). Add `UTC` or a zone name when the zone matters. Monotonic triggers count from an event. `OnBootSec=` fires after boot, and `OnUnitActiveSec=` fires after the unit last activated, which means "every N minutes since the last run".

`Persistent=true` stores the last run time on disk and runs a missed job at next start. `RandomizedDelaySec=` spreads load across machines. `AccuracySec=` defaults to one minute so systemd can combine wake-ups (set `1s` for precision). A timer's `oneshot` service cannot overlap itself, so you rarely need `flock`. If you cannot find a cron job, it may be a timer: `systemctl list-timers --all`.

#### Timer troubleshooting

When a timer does not fire, check four things in order. First, is the timer enabled and active (`systemctl status fstrim-data.timer`)? Second, is the expression valid and does it give the next run you expect (`systemd-analyze calendar`)? Third, when did it last run and what did the service log (`systemctl list-timers --all`, then `journalctl -u fstrim-data.service`)? Fourth, did the service fail or time out (`systemctl status fstrim-data.service`)? A timer whose service failed will still fire the next time, so a single failure is not a dead timer.

### 8. Resource control, slices and host protection

![systemd resource control](/img/tr/linux-05/07-resource-control.jpg)

*Figure 1.15.7. The slice hierarchy, resource limits and protecting host services.*

In simple words, resource control puts a ceiling on how much CPU, memory and disk a group of processes may use, so one job cannot starve the rest of the machine.

A runaway training job can consume every byte of memory on a shared node, and the same pressure then reaches `sshd` and `kubelet`. Resource control sets ceilings and priorities per cgroup, so one workload cannot take the node down. systemd puts every service, scope and session into a cgroup. Slices decide where it sits in the hierarchy, and resource properties on a unit apply to its cgroup. The cgroup controllers that do the limiting are covered in the memory and CPU chapter of this book.

| Property | Meaning |
|---|---|
| `CPUAccounting=`, `MemoryAccounting=`, `IOAccounting=`, `TasksAccounting=` | Turn on statistics (shown by `systemctl status` and `systemd-cgtop`); mostly on by default |
| `CPUWeight=` (1 to 10000, default 100) | Relative share under contention |
| `CPUQuota=` (e.g. `200%`) | Hard cap: percent of one CPU (100% = one core) |
| `AllowedCPUs=`, `AllowedMemoryNodes=` | cpuset: restrict to cores and NUMA nodes |
| `MemoryLow=` | Best-effort protection: the kernel avoids reclaiming this much |
| `MemoryHigh=` | Throttle threshold: above it the unit is slowed and reclaimed before any kill |
| `MemoryMax=` | Hard limit: exceeding it triggers the cgroup's OOM kill |
| `TasksMax=` | Limit on processes and threads (anti fork-bomb) |
| `IOWeight=`, `IOReadBandwidthMax=`, `IOWriteBandwidthMax=` (e.g. `IOReadBandwidthMax=/dev/nvme0n1 500M`) | Block I/O control |
| `DeviceAllow=`, `DevicePolicy=` | Which device nodes (e.g. `/dev/nvidia0 rw`) the unit may access |
| `Delegate=yes` | Hand the cgroup subtree to the service so it manages sub-cgroups (container runtimes, kubelet, Slurm) |
| `Slice=` | Put the unit in a named slice |
| `OOMScoreAdjust=`, `OOMPolicy=` | OOM killer preference, and what to do when a process is OOM-killed |

Inspect and set limits with `systemd-cgls`, `systemd-cgtop` (live per-cgroup CPU, memory and I/O), `systemctl set-property NAME MemoryMax=8G`, and `systemctl show NAME -p MemoryCurrent,CPUUsageNSec,TasksCurrent`.

#### Per-user limits

Each login runs under `user-UID.slice`. A template drop-in `/etc/systemd/system/user-.slice.d/10-defaults.conf` (the trailing `-` applies it to all user slices) sets defaults for every user. For one user, use their UID, as in `user-1007.slice.d/20-limits.conf`:

```ini
[Slice]
TasksAccounting=yes
CPUAccounting=yes
MemoryAccounting=yes
TasksMax=1250
CPUQuota=800%
MemoryMax=64G
```

On a shared login node this caps CPU, memory and tasks per user, however many shells they open. `nice` does not limit memory, and `ulimit` applies per process.

Session behaviour lives in `/etc/systemd/logind.conf` (or `logind.conf.d/`). Set `KillUserProcesses=no`, because `yes` kills `tmux`, `screen` and `nohup` jobs at logout. `RemoveIPC=` frees shared memory and semaphores at last logout, which can surprise MPI users, so set it to `no` on compute hosts if needed.

#### Protecting the host from GPU workloads

The usual failure is short and brutal. A job exhausts memory or saturates I/O, OOM and reclaim storms stall `sshd`, `journald` and `kubelet`, and the node goes `NotReady` and cannot even be reached over SSH. A leaked process holding `/dev/nvidiactl` can also block a GPU reset. Defences:

- Keep workloads and system daemons in separate top-level slices, and give the system daemons priority. Use a drop-in for `system.slice` with `CPUWeight=200` and `MemoryLow=2G`. Do not put `MemoryHigh` or `MemoryMax` on `system.slice` itself, because it contains `sshd`, `kubelet` and `containerd`, and a cap there makes the kernel throttle or kill the daemons you want to protect.
- In Kubernetes, use the kubelet's `systemReserved`, `kubeReserved` and `enforceNodeAllocatable` so `kubepods.slice` stays below node capacity.
- Set `OOMScoreAdjust=-900` for `sshd`, `journald`, `kubelet` and `slurmd`, so the OOM killer prefers job processes.
- Give job slices a `MemoryMax=` so a runaway job dies inside its own cgroup (Slurm does this with its cgroup plugin and `--mem`).
- Handle `SIGTERM` and set `TimeoutStopSec=` long enough for GPU jobs to checkpoint and release devices. A `SIGKILL` in the middle of a DMA transfer (a direct memory transfer by the device) can leave the device needing a reset.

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

### 9. systemd on GPU and inference nodes

![systemd on GPU nodes](/img/tr/linux-05/08-systemd-gpu-nodes.jpg)

*Figure 1.15.8. GPU stack services, boot ordering, restart policy and a health gate before kubelet.*

In simple words, a GPU node runs a few NVIDIA daemons under systemd, and the inference server depends on them. Get their order and their restart rules right, and most boot failures disappear.

#### The GPU daemons you will meet

A GPU node usually runs three NVIDIA services next to the driver. Unit names depend on how the packages were installed, so list them on your own image first.

| Unit | What it does | Typical trouble |
|---|---|---|
| `nvidia-persistenced.service` | The persistence daemon. It keeps the driver initialised while no job runs, so the first CUDA call is fast and the device state stays put. It runs as its own user | Fails when `/dev/nvidia*` is missing, or when the daemon and the kernel module have different versions |
| `nvidia-fabricmanager.service` | Sets up the NVSwitch fabric on boards where GPUs are linked through NVSwitch (HGX-class systems). Without it, GPU-to-GPU traffic over the switch does not work | Must match the driver version exactly. A version mismatch fails at start |
| `nvidia-dcgm.service` and `dcgm-exporter` | DCGM (Data Center GPU Manager) is NVIDIA's health and telemetry service. Its host engine runs as a service. `dcgm-exporter` reads DCGM and serves GPU metrics for Prometheus, on port 9400 by default | The exporter starts but reports no GPUs when the host engine is not running. The exporter may run as a container instead of a unit |

Check what your node has with one command:

```bash
systemctl list-unit-files | grep -iE 'nvidia|dcgm|fabric'
systemctl is-active nvidia-persistenced nvidia-fabricmanager 2>/dev/null
systemctl show nvidia-fabricmanager -p ActiveState,SubState,Result,ExecMainStatus
```

`ActiveState` and `SubState` show the state. `Result` explains a failure, and `ExecMainStatus` holds the exit code of the main process.

#### Ordering the inference stack

An inference server needs the GPUs initialised and, on NVSwitch boards, the fabric up. Put that order in a drop-in, not in the vendor unit:

```ini
# sudo systemctl edit inference-server.service
[Unit]
After=nvidia-persistenced.service nvidia-fabricmanager.service
Wants=nvidia-persistenced.service nvidia-fabricmanager.service
```

`After=` sets the order. `Wants=` pulls the units in. Use `Requires=` only when the server is useless without the fabric. That choice has a price. A fabric restart then also stops the server, which is correct for safety but turns a short fabric blip into an endpoint outage.

`After=` only orders the start. It does not mean the GPUs are ready for work. For readiness, add a health gate: a oneshot unit that waits until the expected number of GPUs is visible, and fails after a timeout.

```ini
# /etc/systemd/system/gpu-gate.service
[Unit]
Description=Wait until every expected GPU is visible
After=nvidia-persistenced.service nvidia-fabricmanager.service
Wants=nvidia-persistenced.service nvidia-fabricmanager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/wait-for-gpus.sh 8
TimeoutStartSec=150

[Install]
WantedBy=multi-user.target
```

```bash
#!/bin/bash
# /usr/local/sbin/wait-for-gpus.sh EXPECTED
# Poll nvidia-smi for up to 120 seconds. Exit 0 when the count matches.
expected="$1"
for i in $(seq 1 60); do
  n=$(nvidia-smi -L 2>/dev/null | wc -l)
  if [ "$n" -eq "$expected" ]; then
    exit 0
  fi
  sleep 2
done
echo "expected $expected GPUs, saw $n" >&2
exit 1
```

Then make the inference server start after the gate, with `After=gpu-gate.service` in its drop-in. A failed gate shows up in `systemctl status gpu-gate.service`, with the message from the script in the journal.

#### Restart policies for GPU services

`Restart=` decides when systemd starts the unit again. Pick the value by the exit that should trigger a restart.

| `Restart=` | Restarts when | Use on a GPU node |
|---|---|---|
| `no` | Never (the default) | One-shot jobs and gates |
| `on-failure` | Non-zero exit, signal (other than a clean exit), timeout, or watchdog | Most daemons, including the inference server |
| `on-abnormal` | Signal, timeout or watchdog, but not a plain non-zero exit | Daemons whose error exits should stop, not loop |
| `on-success` | Clean exit only | Periodic jobs driven by a loop |
| `always` | Any exit, including a clean one | Only for something that must never stop, and only with a start limit |

A restart policy without a limit can become a crash loop. Pair `on-failure` with a start limit and a delay, so a broken GPU does not turn into a log flood:

```ini
# /etc/systemd/system/inference-server.service.d/10-restart.conf
[Unit]
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Restart=on-failure
RestartSec=10s
```

With these values, five failed starts inside five minutes put the unit into `failed (start-limit-hit)`. That is the right outcome for a broken device, because the unit stops and tells you so. It is the wrong place to raise the burst until the problem goes away.

#### Units that fail at boot

A GPU unit often fails at boot for a reason that has nothing to do with the unit itself. The common causes are:

- The device node is not there yet. `/dev/nvidia0` appears only after the driver module loads, so a service that starts too early cannot open it.
- A dependency did not start, so the unit reports `Dependency failed for`.
- The network is not online, so a unit that pulls a container image or mounts NFS fails on its first attempt.
- The DKMS module was not built for the new kernel, so the driver never loads.
- A mount is missing, and the unit needs it.

Guard against the first cause with a condition. A condition skips the unit when the device is absent, and that is safe when absence is normal, such as a CPU-only node in the same image. An assertion fails loudly instead, which is better when absence is a real error.

```ini
[Unit]
ConditionPathExists=/dev/nvidiactl
```

Use `Condition` for "this node may not have a GPU", and `AssertPathExists` for "this node must have a GPU". A unit skipped by a condition shows as `inactive (dead)` with a note that the condition failed, not as `failed`, so check the status text before you assume a crash.

First look at boot failures with `systemctl list-units --failed` and `journalctl -b -u nvidia-fabricmanager`. Then check the order with `systemd-analyze critical-chain inference-server.service`.

#### Drop-ins for GPU nodes

Drop-ins are the safe way to adjust GPU and RDMA services. For example, an RDMA agent that pins memory needs a higher memlock limit:

```ini
# /etc/systemd/system/rdma-agent.service.d/10-memlock.conf
[Service]
LimitMEMLOCK=infinity
```

Name drop-ins with numbers so the order is clear (`10-memlock.conf` is read before `50-gpu.conf`). After any change, run `systemctl cat NAME` to see the merged result, and `systemctl daemon-reload` before you restart.

#### Boot timing: blame and critical-chain

When a GPU node boots slowly, measure first. Three commands cover most cases:

```bash
systemd-analyze                              # total boot time, split into firmware, loader, kernel and userspace
systemd-analyze blame | head -15             # slowest units, by their own start-up time
systemd-analyze critical-chain multi-user.target
```

`blame` lists units by their own start time. A long line at the top is a slow unit, but it may not delay anything. `critical-chain` shows the chain of units that actually held up the target, with the time each one took after its dependency was ready. If a unit appears in the critical chain, it sets the boot time, and speeding up anything else does not help. When a unit appears in `blame` but not in the chain, it runs in parallel and does not matter for boot time.

### 10. Journald and `journalctl`

![journald and journalctl](/img/tr/linux-05/09-journald.jpg)

*Figure 1.15.9. Journal sources, storage, filters, retention and rate limits.*

In simple words, journald is the log collector that systemd runs. It stores messages in one searchable file set, and `journalctl` reads it.

`systemd-journald` collects the stdout and stderr of every service, `syslog()` messages, kernel messages and audit records into a structured, indexed binary journal. Each entry carries fields such as `_SYSTEMD_UNIT`, `_PID`, `_UID`, `_HOSTNAME`, `PRIORITY`, `SYSLOG_IDENTIFIER`, `_BOOT_ID` and, for containers, `CONTAINER_ID`.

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

#### Filters you use under pressure

Most journal questions need three filters: the unit, the boot, and the severity. Add a time window when you know roughly when the event happened.

```bash
journalctl -u nvidia-fabricmanager -b -p warning --no-pager
journalctl -u kubelet --since "2026-12-12 02:00" --until "2026-12-12 03:00" --no-pager
journalctl -b -1 -p err --no-pager      # errors from the boot before the last one
```

Use `-p` with a range such as `-p warning..err` when you want only the middle levels.

#### Persistence and limits

In simple words, a journal that lives only in memory disappears at reboot, so a crash leaves nothing to read.

The default `Storage=auto` writes to `/var/log/journal` only if that directory exists. Otherwise the journal lives in `/run/log/journal` (memory) and is lost at reboot, so `journalctl -b -1` fails after a crash. Where post-mortems matter, set persistence explicitly:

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

Apply with `sudo systemctl restart systemd-journald`. Create `/var/log/journal` first with `sudo systemd-tmpfiles --create --prefix /var/log/journal`.

#### Disk usage and vacuum

In simple words, the journal grows until a limit stops it, and vacuum is how you shrink it by hand.

Check the size first with `journalctl --disk-usage`. Then free space with a vacuum command:

```bash
journalctl --disk-usage
sudo journalctl --vacuum-size=2G       # delete archived files until the total is under 2 GB
sudo journalctl --vacuum-time=14d      # delete archived entries older than 14 days
sudo journalctl --vacuum-files=5       # keep at most five archived files
```

A vacuum removes archived journal files only. It does not touch the active journal file, so a vacuum may free less than you expect on a node where one file is huge. The lasting fix is `SystemMaxUse=` and `SystemKeepFree=`, which make journald enforce the limit on its own. `SystemKeepFree=` keeps free space on the filesystem for other programs, and that protects a root partition that also holds the operating system.

#### Rate limiting

Rate limiting drops messages from a service that logs faster than its burst allows, and the journal reports "Suppressed N messages from X". That can hide the very errors you need. Raise the limits for chatty GPU and kubelet logs, globally in `journald.conf`, or per unit with `LogRateLimitIntervalSec=` and `LogRateLimitBurst=` in the unit's `[Service]` section. Search for the warning with `journalctl | grep Suppressed` to see whether any unit lost lines.

On large GPU nodes, size the journal explicitly and ship logs off the node. Options include rsyslog `imjournal`, `systemd-journal-remote`, Fluent Bit, Vector, Promtail with Loki, and an OpenTelemetry collector. Treat the on-node journal as a short buffer. Before you rely on a node's logs after a reboot, confirm `Storage` is `persistent`.

### 11. Debugging and analysing

![Debugging a failed service](/img/tr/linux-05/10-debugging-service.jpg)

*Figure 1.15.10. A step-by-step flow for a service that will not start, and boot analysis.*

In simple words, these are the tools to reach for, in the order you usually need them.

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

Common messages: `Unit X not found` is usually a wrong name or a missing `daemon-reload`. `Job for X failed because the control process exited with error code` means read `journalctl -xeu X`. `start request repeated too quickly` means the start limit was hit, so run `reset-failed`, fix the cause, and lengthen `RestartSec`. `Dependency failed for X` points to a `Requires` dependency, and `Unit is masked` means it cannot be started at all.

Status codes point at a layer. `status=203/EXEC` means the `ExecStart` binary cannot run (path, permissions, a `noexec` mount, wrong architecture, bad shebang). `200/CHDIR` and `217/USER` mean a bad `WorkingDirectory=` or `User=`. `226/NAMESPACE` is a sandbox mount problem. `status=1/FAILURE` is the program's own exit. `signal=KILL` means the OOM killer or a timeout, and `Result: timeout` means the unit ran past its time limit. Start with the status code, then read the journal for that unit.

### How it fails

In simple words, these are the systemd and journal failures seen most often, with the cause and the fix for each.

1. **The unit was edited but still behaves the old way.** `daemon-reload` was skipped, the file is in the wrong directory, or a drop-in overrides it. Check with `systemctl cat`, then run `daemon-reload` and `restart`.
2. **You assumed ordering from `Requires=` or `Wants=`.** Both start in parallel, so add `After=`.
3. **A hard dependency cascades a failure.** A login or the whole node becomes unavailable because an optional service failed. Prefer `Wants=`.
4. **The service works in a shell but not as a unit.** The environment, user, working directory, limits, sandbox (`PrivateTmp`, `ProtectSystem`), SELinux context or `PATH` differ. Reproduce with `systemd-run --pty -p User=...` and read `journalctl -xeu`.
5. **`Type=simple` for a program that daemonises.** systemd thinks the service died when the parent exits. Use `forking` with `PIDFile=`, or run the program in the foreground.
6. **`Type=forking` for a foreground program.** The start hangs until the timeout.
7. **`Restart=always` causes a crash loop.** It floods the logs and hits the start limit. Fix the cause, add `RestartSec`, and rely on `OnFailure=`.
8. **`start-limit-hit`.** Run `systemctl reset-failed NAME` after you fix the cause, and adjust `StartLimitBurst` only with a reason.
9. **Shell syntax in `ExecStart`.** Pipes, `&&` and redirects fail or misbehave. Wrap the command in `/bin/sh -c`.
10. **`limits.conf` is ignored.** Set `Limit*=` in the unit, or `DefaultLimitNOFILE=` in `system.conf`.
11. **`network-online.target` stalls the boot.** The wait-online service is waiting for an unused NIC. Configure it to wait for specific links.
12. **An `fstab` mount for an absent device hangs boot for 90 seconds.** Use `nofail` and `x-systemd.device-timeout=`.
13. **A timer never fires.** The timer was never enabled (only the service), `OnCalendar` is invalid (check with `systemd-analyze calendar`), the time zone differs, or the machine was off without `Persistent=true`.
14. **The journal is lost after a reboot or crash.** `Storage=auto` with no `/var/log/journal`. Make it persistent.
15. **Journal rate limiting hides the key message.** Raise the limits for that unit or globally.
16. **`KillUserProcesses=yes` kills `tmux` at logout.** Set it to `no`.
17. **cgroup driver mismatch.** The runtime uses `cgroupfs` while systemd manages cgroups, giving odd limits and "unknown cgroup" errors. Align both on the systemd driver.
18. **Memory limits on `system.slice` make OOM or reclaim hit `sshd` and `kubelet`.** Use `MemoryLow` and `OOMScoreAdjust`, and cap the workloads instead.
19. **A masked or disabled unit still starts.** A socket or timer started it. Check `systemctl list-sockets` and `list-timers`, and disable the trigger too.
20. **`systemctl isolate` drops your SSH session.** It stops every unit outside the target, including `sshd` if it is not part of that target.
21. **A GPU service fails at boot because the device node is not there yet.** Add `ConditionPathExists=` or `AssertPathExists=`, and order the unit after the driver. A service that starts before `/dev/nvidia*` exists fails at once, and its start limit then blocks the retries that would have worked.
22. **The journal fills the disk.** `journalctl --disk-usage` shows the size, and the partition shows the fill. Vacuum the archives, then set `SystemMaxUse=` and `SystemKeepFree=`. Check that no other service is writing huge logs through the journal.
23. **A `systemctl edit --full` copy goes stale.** The full copy keeps the old settings after a package update, and the fix you wanted never arrives. Prefer a drop-in, which keeps the vendor unit under control of the package.

### Checkpoint questions (22)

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

`Wants=` and `Requires=` only say what must start. Ordering comes from `After=` and `Before=`. Without `After=`, systemd starts both at the same time. You need `Wants=B.service` (or `Requires=`) and `After=B.service`.
</details>

<details>
<summary>7. What does `systemctl enable` actually do on disk, and how do `enable`, `start`, and `mask` differ?</summary>

`enable` reads `[Install]` (such as `WantedBy=multi-user.target`) and creates a symlink in `/etc/systemd/system/multi-user.target.wants/`, so the unit starts at boot. It does not start it now unless you pass `--now`. `start` runs it immediately without enabling it. `mask` links the unit name to `/dev/null`, so nothing can start it by hand or by dependency.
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

`systemd` runs `ExecStart=` directly through `execve()`, not through a shell, so shell operators become literal arguments unless you wrap the command in `/bin/sh -c '...'`. In a template unit (`name@.service`), `%i` is the escaped instance string, `%I` the unescaped one, `%n` the full unit name, and `%H` the hostname. Use `$$` for a literal `$`.
</details>

<details>
<summary>11. How do `systemd` targets differ from SysV runlevels, and what is the difference between `network.target` and `network-online.target`?</summary>

Several targets can be active at once, and they form a dependency graph. `network.target` only means the low-level network stack started, so interfaces may not have addresses yet. `network-online.target` waits until `systemd-networkd-wait-online` or `NetworkManager-wait-online` confirms interfaces are configured and routable.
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

Create `/etc/systemd/system/user-.slice.d/10-defaults.conf` with `TasksMax=1250`, `CPUQuota=800%` and `MemoryMax=64G`. These apply to every user's `user-UID.slice` across all their SSH sessions, and you can override one user with `user-1007.slice.d/`. Set `KillUserProcesses=no` in `/etc/systemd/logind.conf` so logging out does not kill detached `tmux`, `screen` or `nohup` jobs.
</details>

<details>
<summary>17. What does `Delegate=yes` do in a service unit, and which AI infrastructure daemons require it?</summary>

It gives the service ownership of its own `cgroup v2` subtree, so it can create and manage child cgroups without conflicting with PID 1. `containerd`, `dockerd`, `kubelet` and `slurmd` require it.
</details>

<details>
<summary>18. How do you make `systemd-journald` persistent across reboots, and what is the danger of default rate limiting on GPU nodes?</summary>

Create `/var/log/journal` (so `Storage=auto` persists), or set `Storage=persistent` in `/etc/systemd/journald.conf.d/50-persistent.conf` with `SystemMaxUse=10G` and `SystemKeepFree=2G`, then restart `systemd-journald`. Default rate limiting drops lines during a burst and writes "Suppressed N messages", which can discard critical Xid or NCCL crash tracebacks unless you raise the limits.
</details>

<details>
<summary>19. What do `systemd-analyze blame`, `critical-chain`, `verify`, and `security` do?</summary>

`blame` lists units by initialisation time. `critical-chain` prints the tree of time-critical dependencies that delayed the target. `verify` checks unit files for syntax errors, missing executables and dependency cycles. `security` audits a service's sandboxing (`ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges=yes`, `DeviceAllow=`) and scores its exposure from `0` to `10`.
</details>

<details>
<summary>20. What do the `systemd` exit status codes `203/EXEC`, `200/CHDIR`, `217/USER`, and `226/NAMESPACE` mean?</summary>

`203/EXEC`: the `ExecStart=` binary could not run (missing, not executable, `noexec` mount, missing `#!` interpreter, wrong architecture). `200/CHDIR`: `WorkingDirectory=` does not exist. `217/USER`: the `User=` or `Group=` account does not exist. `226/NAMESPACE`: a sandboxing mount-namespace directive such as `ReadWritePaths=` or `PrivateTmp=` failed.
</details>

<details>
<summary>21. Why is `ConditionPathExists=/dev/nvidiactl` safer on a shared image than `AssertPathExists=`, and how does a skipped unit show in `systemctl status`?</summary>

A condition skips the unit when the device is missing. That suits an image that runs on both GPU and CPU-only nodes, because the unit is simply not needed on the CPU-only ones. An assertion makes the unit fail, which is right only where the device must exist. A skipped unit shows as `inactive (dead)` with the failed condition noted, not as `failed`, so do not read it as a crash.
</details>

<details>
<summary>22. Where does the journal live when `Storage=auto`, and why does a vacuum sometimes free less space than you expect?</summary>

With `Storage=auto` the journal lives in `/var/log/journal` when that directory exists, and in `/run/log/journal` (memory) when it does not. A vacuum deletes archived journal files only, and it leaves the active file untouched. A single large active file can hold a lot of space until it rotates, so the lasting fix is `SystemMaxUse=` and `SystemKeepFree=`.
</details>

## 1.16 Logging, time synchronisation, cron and batch jobs

### Basics before you start

In simple words, logs are the written record of what the machine did, time is what puts that record in order, and cron is the schedule that runs jobs without a person.

Several terms come up in this part.

- **Log.** A stream of messages that a program writes about what it is doing. A good log line says when something happened, where, which program, and what went wrong.
- **Log rotation.** The routine that renames and trims log files so they do not grow forever.
- **Clock.** The counter in the machine that says what time it is. Each server has its own clock, and the clocks drift apart unless something corrects them.
- **NTP (Network Time Protocol).** A standard way to set a computer's clock from other clocks over the network. A time daemon (`chronyd` or `systemd-timesyncd`) is the program that does this.
- **Stratum.** A number that says how many steps a time server is from a trusted clock. Lower is closer to the source.
- **cron.** The classic scheduler. It reads a table of jobs (a crontab) and runs each one at the times you set.
- **Environment.** The set of named values, such as `PATH`, that a program inherits when it starts. A cron job and your shell have different environments.

Here is one tiny example. Run `logger -t demo "hello from the shell"`, then `journalctl -t demo -n 1`. You wrote one message, and you read it back from the journal.

Most failures in this part come from one of three gaps. The log did not contain the message you needed, the clock on two machines disagreed, or the job ran in a different environment from the one you tested in.

### 1. System logging

![Logging and rotation](/img/tr/linux-05/11-logging-rotation.jpg)

*Figure 1.16.1. The syslog pipeline, facilities and severities, key log files and logrotate.*

In simple words, a logger is a service that receives messages from programs and files them somewhere useful.

Programs report what they do to a system logger. A program calls `syslog()` or writes to `/dev/log` (a Unix datagram socket, which is a local channel for sending small messages), and the logger sorts each message into files, the console, a database or another machine. On a systemd system, journald receives these messages along with service stdout and stderr and kernel messages. A traditional daemon such as rsyslog may run alongside it. On some Fedora and RHEL defaults, journald is the only logger. Many applications skip all of this and write their own files: databases, web servers, Slurm, Kubernetes components and vendor daemons.

A syslog line holds four things: timestamp, host, program with PID, and message.

```text
Aug 19 17:59:48 duplex sshd[484]: Server listening on 0.0.0.0 port 22.
```

Behind the text, each message also carries a facility (the category of the sender) and a severity (urgency). Zero is the most urgent and seven the least, so a smaller number matters more.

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

The facility list is fixed: `kern`, `user`, `mail`, `daemon`, `auth` and `authpriv`, `syslog`, `cron` and others, plus `local0` to `local7` for your own applications. In the journal, severity is called priority (`PRIORITY=`, `journalctl -p`). The protocol is described in RFC 3164 (the original) and RFC 5424 (the current one, with structured data).

#### Checking what your machine runs

```bash
ps -p 1 -o comm=                         # systemd?
systemctl is-active systemd-journald rsyslog syslog-ng 2>/dev/null
ls /etc/rsyslog.conf /etc/rsyslog.d 2>/dev/null
ls -l /var/log | head -30                # syslog/messages, auth.log/secure, kern.log, cron, dmesg, wtmp, btmp, lastlog
ls -ld /var/log/journal                  # does the journal persist?
journalctl --disk-usage
```

`syslog` or `messages` holds general messages. `auth.log` or `secure` holds logins and `sudo`. Service subdirectories (`nginx/`, `slurm/`) hold their own logs. `wtmp` (read with `last`), `btmp` (`lastb`, failed logins) and `lastlog` are binary, so do not `cat` them.

#### Journal versus syslog

| | journald | rsyslog / syslog-ng |
|---|---|---|
| Storage | Binary, indexed, structured fields, per-boot | Plain text files |
| Scope | One machine, rich queries (`journalctl`) | Strong at aggregation across machines and many outputs (files, databases, Kafka, Elasticsearch) |
| Captures | Service stdout and stderr, syslog, kernel, audit | Syslog protocol sources (plus the journal through `imjournal`) |
| Rotation | Self-managed by size and age | `logrotate` |

Most hosts run journald as the collector. Either query it with `journalctl` and ship logs with an agent, or forward to rsyslog when you need text files and network forwarding (`ForwardToSyslog=yes` or `imjournal`). Pick one forwarding path only, or every message appears twice.

### 2. Searching and monitoring logs

In simple words, the right search starts with three filters: the time window, the unit or program, and the severity. Everything else is a refinement.

The journal options are in the journald section of part 1.15. The questions you ask most often are these.

| Question | Command |
|---|---|
| Last four hours | `journalctl -S -4h` (or `--since`); `-U` or `--until` for the end |
| One unit | `journalctl -u slurmd`, `-u 'nvidia-*'` |
| This or previous boot | `journalctl -b`, `-b -1`, `--list-boots`. Did the last shutdown finish cleanly? `journalctl -r -b -1` and look for "Journal stopped" |
| Kernel messages | `journalctl -k [-b -1]` |
| Severity | `journalctl -p err`, `-p warning..err` |
| Text | `journalctl -g 'kernel.*memory'` (regex; shows only matching lines, so take the timestamp and use `-S` to see the surrounding messages) |
| By field | `journalctl _PID=8792`, `_UID=1000`, `_COMM=python`, `SYSLOG_IDENTIFIER=gpu-health`. Field names: `journalctl -N`. Values: `journalctl -F FIELD` |
| Follow live | `journalctl -f` (`-fu UNIT`) |

`-S` accepts a relative time (`-4h`) or an absolute one. `journalctl --list-boots` shows boot IDs with their time ranges.

Trusted fields begin with an underscore (`_SYSTEMD_UNIT`, `_PID`, `_UID`, `_HOSTNAME`). journald adds them from kernel-verified credentials, so the client cannot forge them. Fields without an underscore (`MESSAGE`, `SYSLOG_IDENTIFIER`, `PRIORITY`) come from the sender, so treat them as a claim, not a fact.

Reading the full journal needs root, or membership in `adm` or `systemd-journal`. For text logs the classic tools apply: `grep`, `less +F`, `tail -F` (which follows through rotation), `zgrep` for `.gz` files, and `sort | uniq -c | sort -rn` to count messages by type. `tail -f` is fine for watching one service while you debug, but it is not monitoring.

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

In simple words, log rotation renames the current log to a numbered copy, starts a fresh file, and deletes the oldest copy once you have kept enough of them.

Text logs grow without limit, so logrotate renames them. It deletes the oldest file, shifts each number up, renames the current file to `.1`, and creates a fresh empty one. Distributions run it once a day, from cron or `logrotate.timer`. Global settings are in `/etc/logrotate.conf`, and each package adds a file in `/etc/logrotate.d/`:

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

`daily`, `weekly` and `monthly` set the schedule. `size 500M` rotates by size, `rotate N` keeps N copies, and `maxage N` limits age. Two options matter most for daemons. `copytruncate` copies the log and then truncates the original in place. Use it for programs that cannot reopen their log, but it may lose lines in the copy window. `postrotate` ... `endscript` runs a command after rotation, typically telling the daemon to reopen its log. `dateext` uses a date suffix, `create mode user group` sets the new file's owner, and `su user group` rotates as that user.

Test before you trust it: `sudo logrotate -d /etc/logrotate.d/slurm` (dry run) and `sudo logrotate -f /etc/logrotate.conf` (force). State lives in `/var/lib/logrotate/status`.

#### Open files and the deleted-but-open trap

The subtle part is open files. A process that holds a log open keeps writing to the same inode (the kernel's record of a file's data) after the rename. New messages therefore land in `app.log.1` until the process reopens its log. If the daemon is told to reopen (SIGHUP, or `copytruncate`), writing continues in the new file. A process that never reopens after the log is deleted leaves a large deleted-but-open file that still uses disk space. Find it with `lsof +L1` (the boot and processes chapter of this book covers `lsof`). This is the standard "disk full, though the logs were rotated" bug.

The journal needs no logrotate. It trims itself with `SystemMaxUse=`, `SystemKeepFree=` and `MaxRetentionSec=`, or you can run `journalctl --vacuum-size=2G` by hand. Container runtimes rotate separately. Docker uses `max-size` and `max-file`, and the kubelet uses `containerLogMaxSize` and `containerLogMaxFiles`. Unrotated container JSON logs are a classic reason a node's `/var` fills up.

### 4. Final notes on logging

In simple words, a log line is useful only if someone can read it later without asking what it means.

A log line is only useful if someone, or something, can read it later without asking you what it means. Treat logging as a pipeline, not a file. Use JSON lines with a consistent schema, keep time in UTC, and put a request or job ID in every message. Avoid multi-line stack traces, because they break line-based shippers. Never rely on a human tailing a file.

Remember the trust model too. The original syslog authenticated nothing and travelled unencrypted. Modern servers add per-message encryption and sender authentication, but an application's claim about who it is can still be false.

### 5. Time

![Time synchronisation](/img/tr/linux-05/12-time-sync.jpg)

*Figure 1.16.2. Hardware and system clocks, NTP strata, verifying chrony and why skew hurts.*

In simple words, every security check that compares two timestamps depends on the clocks agreeing. When the clocks disagree, the checks fail in ways that look like network or key problems.

Two nodes disagree about the time by a few minutes, and jobs that land on the wrong one are rejected by authentication. Nothing looks broken and nothing points at the clock. More depends on time than most people expect. Munge, Kerberos, JWT and TLS compare timestamps, and so do `make`, `rsync`, backups, logs, distributed databases and schedulers.

#### The clocks

The system clock is kept by the kernel. It counts seconds and nanoseconds since 1970-01-01 00:00:00 UTC, which is called the epoch. Check it with `date +%s`. It has no time zones and no daylight saving, which is why servers should run in UTC. The hardware clock (the RTC, or real-time clock) is a battery-backed chip that keeps time while the machine is off. The kernel reads it at boot. `hwclock --systohc` copies system time to the RTC, `--hctosys` does the reverse, and `timedatectl set-local-rtc 0` keeps the RTC in UTC.

Both clocks drift, so a machine running for months must be disciplined by a time protocol. Do not keep fixing drift by hand with `date -s`, because a clock that jumps backward can mangle time-based events. A network time daemon slews the clock for small errors, which means it speeds up or slows down slightly. It steps the clock only for large errors.

Three clocks matter to a programmer. `CLOCK_REALTIME` is wall time, and it jumps when someone sets it. `CLOCK_MONOTONIC` never jumps back, so use it to measure durations. `CLOCK_TAI` is the third. Leap seconds are handled either by smearing (spreading the extra second over a day, as Google and many clouds do) or by stepping. A fleet should not mix the two.

#### Time zones

The zone comes from `/etc/localtime`, which is a link to a binary file under `/usr/share/zoneinfo/`. That directory holds the IANA tz database, with names such as `UTC` and `Asia/Kolkata`. Set it with `timedatectl set-timezone UTC`, and list names with `timedatectl list-timezones`. For one command or shell, set `TZ`, as in `TZ=Asia/Kolkata date`. Daylight-saving changes can make cron jobs run twice or not at all, which is one more reason to run servers in UTC.

```bash
date; date -u; date +%s; date -d @1700000000
timedatectl                       # local time, UTC, RTC time, zone, "System clock synchronized: yes", "NTP service: active"
timedatectl set-timezone UTC; timedatectl set-ntp true
sudo hwclock --show; sudo hwclock --systohc --utc
```

#### Network time: NTP

NTP synchronises a machine to a hierarchy of servers ranked by stratum, which is the distance from a trusted clock. Stratum 0 are reference clocks such as GPS receivers and atomic clocks. Stratum 1 servers connect to them, stratum 2 sync to stratum 1, and so on. A client measures several servers, filters out the bad ones, and steers the local clock.

| Implementation | Notes |
|---|---|
| `chrony` (`chronyd`, `chronyc`) | The recommended full NTP client and server. It is the default on the RHEL family. It handles intermittent connectivity, VMs and fast convergence, supports leap-second smearing, and can serve a cluster |
| `systemd-timesyncd` | A small SNTP client. Fine for a single host that needs roughly correct time. It is not a server and has limited diagnostics |
| `ntpd` | The classic daemon, being replaced by chrony and ntpsec |
| PTP (`linuxptp`: `ptp4l`, `phc2sys`) | Sub-microsecond accuracy with hardware-timestamping NICs and PTP-aware switches. Used in trading, telecom, some AI fabrics, and clouds that expose PTP clocks to VMs (`/dev/ptp*`) |

Use exactly one time service per host, and disable the others. Before you install chrony, run `systemctl disable --now systemd-timesyncd`. The chrony config is `/etc/chrony/chrony.conf` on Debian and Ubuntu, or `/etc/chrony.conf` on RHEL:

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

On a cluster, use two tiers. Head nodes sync with site NTP servers. Compute nodes point only at the head nodes (`server head iburst`), so even a cluster with no outside connectivity keeps consistent time. For diskless boot, put the NTP address in DHCP option 42. In clouds, prefer the provider's internal time source, such as `169.254.169.123` on AWS or `metadata.google.internal` on GCP.

```bash
chronyc tracking                  # offset from true time, frequency error, stratum, leap status
chronyc sources -v                # '^*' = current best, '^+' = acceptable, '^-' excluded, '^?' unreachable; Reach 377 = last 8 polls ok
chronyc sourcestats; chronyc activity
chronyc makestep                  # force an immediate step (use sparingly)
timedatectl timesync-status       # for systemd-timesyncd
journalctl -u chrony -u chronyd --since -1h
```

Read `chronyc tracking` first. On a LAN, a `System time` offset of microseconds to low milliseconds is good. Confirm `Leap status: Normal`. A `Stratum` of 16, or "Not synchronised", means there is no usable source.

#### Clock skew and TLS

In simple words, a TLS certificate is valid only between two dates. If the node's clock is outside those dates, the certificate looks broken, even though the certificate is fine.

TLS is the protocol that encrypts connections to registries, APIs and dashboards. Each certificate carries a "not before" date and a "not after" date. A client compares those dates with its own clock. A node that is minutes behind sees a new certificate as "not yet valid". A node that is far ahead sees a certificate that still has weeks left as expired. Either way, the error points at the certificate, not at the clock.

```bash
date -u                                          # what this node believes the time is
openssl x509 -noout -dates -in /etc/kubernetes/pki/apiserver.crt     # the validity window of a local certificate
openssl s_client -connect registry.internal:443 -servername registry.internal </dev/null 2>/dev/null | openssl x509 -noout -dates
```

A curl error such as `SSL certificate problem: certificate is not yet valid` or `SSL certificate problem: certificate has expired` on a node that has a fresh certificate is a clock question first. Check `chronyc tracking` before you renew anything.

#### Kerberos

In simple words, Kerberos tickets are valid for a short window, and the ticket system refuses to work if the clocks are too far apart.

Kerberos tolerates a clock skew of five minutes by default. A larger skew fails with a message such as `Clock skew too great`. Check the ticket state with `klist` and try to get a ticket with `kinit`. If `kinit` works on a node with a good clock and fails on one with a bad clock, the clock is the cause.

#### Distributed training logs

Multi-node training writes a log from every rank, and you read those logs side by side. A hang in one rank shows as a timeout in another, and the order of events only makes sense if the timestamps agree.

The same goes for NCCL timeouts and collective operations. If one node is a few seconds behind, its log lines seem to arrive after the peers have already moved on, and the cause of the hang looks like the wrong node. Sub-second agreement is needed to trace a stuck job across 64 nodes. A quick skew check across nodes:

```bash
for h in node01 node02 node03; do echo -n "$h "; ssh "$h" 'date +%s.%N'; done
```

Differences of a few milliseconds are fine for most jobs. For microsecond traces, such as GPU profiler timelines from Nsight, use PTP, because NTP is not accurate enough at that scale.

#### Prometheus and clock offset

Prometheus records a sample with the timestamp of the scrape, which comes from the Prometheus server's clock. The target's clock matters for two things. Metrics that carry their own timestamp inherit the target's clock error. And events compared across hosts, such as an alert firing on one node and a log line on another, only line up when the clocks agree.

node_exporter has a timex collector that reports the kernel's clock state. The metric `node_timex_offset_seconds` is the estimated offset from the reference clock. `node_timex_sync_status` is `1` when the kernel reports a synchronised clock. `node_timex_maxerror_seconds` is the upper bound of the error. An alert rule for drift looks like this:

```yaml
# alert rule (Prometheus)
- alert: NodeClockOffsetHigh
  expr: abs(node_timex_offset_seconds) > 0.05
  for: 10m
  labels:
    severity: warning
  annotations:
    summary: "Clock on {{ $labels.instance }} is more than 50 ms off"
```

Also alert on `node_timex_sync_status == 0` for a node that should be synchronised. A node that is not synchronised can still show a small offset for a short time, so the sync status is the earlier signal.

#### Cluster symptoms of time problems

- Munge credentials live five minutes by default. A node whose clock differs by more than that rejects them, and Slurm reports "Invalid credential" or "Credential expired". That looks like a network or key problem. Check `date` and `chronyc tracking` on both ends before you touch anything.
- Kerberos tolerates five minutes of skew. TLS certificates show as "not yet valid" or "expired", and `kubeadm` joins, etcd and leases fail once the skew grows.
- Correlating logs across nodes needs sub-second agreement, or you cannot trace a hung training job through 64 nodes.
- VMs: the guest clock may jump after live migration, a suspend, or a paused instance. Chrony with `makestep` and the paravirtual clock (`kvm-clock`, `ptp_kvm`) handles this. Check the clock source with `cat /sys/devices/system/clocksource/clocksource0/current_clocksource`.
- Running `makestep` manually during a job steps the time under running software. The config line `makestep 1.0 3` acts only early at boot, so later corrections slew.
- A firewall that blocks UDP 123 shows `Reach 0` in `chronyc sources`.
- GPU profiler timestamps (Nsight) come from their own clocks. Aligning traces across nodes needs synchronised host clocks, and PTP for microsecond alignment.

Before you debug a Slurm or authentication failure, check the clock on both ends.

### 6. Scheduling recurring tasks: cron

![Cron in practice](/img/tr/linux-05/13-cron.jpg)

*Figure 1.16.3. The crontab fields, where crontabs live, the minimal environment and a reliability checklist.*

In simple words, cron is a small daemon that wakes every minute, checks a table of jobs, and runs the ones that are due.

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
| month | 1-12 (or `jan` to `dec`) |
| day of week | 0-7 (0 and 7 are Sunday; or `sun` to `sat`) |

`*` matches every value. `5,14` is a list, `1-5` is a range, and `*/15` is a step. Shortcuts include `@reboot`, `@hourly`, `@daily`, `@weekly` and `@monthly`. Examples: `*/10 * * * *` runs every ten minutes, `0 3 * * 1-5` runs at 03:00 on weekdays, and `30 2 1 * *` runs at 02:30 on the first of each month.

The classic trap: if both day of month and day of week are restricted (neither is `*`), the job runs when either field matches. That is a logical OR, so the schedule fires more often than people expect.

#### Where crontabs live

User crontabs are in `/var/spool/cron/crontabs/` on Debian, or `/var/spool/cron/` on RHEL. Edit them only with `crontab -e`, which checks the syntax, and list them with `crontab -l`. Be careful with `crontab -r`, which deletes the crontab with no confirmation and sits next to `-e`. These files have no user field.

System crontabs are `/etc/crontab` and `/etc/cron.d/`, and they have an extra sixth field, the user: `42 6 * * * root /usr/local/bin/cleansystem >/dev/null 2>&1`. Scripts in `/etc/cron.hourly`, `.daily`, `.weekly` and `.monthly` run through `run-parts`. On Debian, names must not contain dots, and scripts must be executable. `anacron` catches up on jobs missed while a machine was off.

Access control uses `/etc/cron.allow` and `/etc/cron.deny`.

#### Cron's environment: the cause of most "works in my shell" failures

Cron runs commands with a minimal environment: only `HOME`, `LOGNAME`, `SHELL=/bin/sh` and `PATH=/usr/bin:/bin`. It runs no login startup files and has no terminal, and the working directory is the user's home. Work around it with absolute paths. Set `PATH=` and `SHELL=/bin/bash` at the top of the crontab if you need them. Source what you need explicitly, avoid `~` and aliases, and escape `%` as `\%`, as in `date +\%F`.

Proxy and registry variables are a common gap. If your proxy is set in `~/.bashrc`, cron never sees it, so the job reaches the network directly and fails. Put the variables in the crontab or in the script itself.

Output goes to the owner by mail if a mailer exists, and is otherwise discarded. Redirect it yourself with `>> /var/log/job.log 2>&1` or `| logger -t myjob`. Set `MAILTO=` to redirect or silence mail. Cron logs each job start to syslog or the journal (`journalctl -u cron`, or `/var/log/cron` on RHEL).

#### Making cron jobs safe

```bash
# /etc/cron.d/gpu-health
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
MAILTO=""
*/5 * * * * root flock -n /run/lock/gpu-health.lock timeout 120 /usr/local/bin/gpu-health.sh 2>&1 | logger -t gpu-health
```

`flock -n` prevents overlapping runs. It tries to take a lock file, and if another run holds the lock it exits at once instead of waiting. Without that, a slow run and the next scheduled run pile up.

`timeout` kills a hang. A script stuck on a dead NFS mount accumulates processes until the node falls over.

Randomise the start on a fleet (`sleep $((RANDOM % 300))`, or `RandomizedDelaySec` in timers), so hundreds of nodes do not hit the same API at `:00`.

Log to the journal or a file, and alert on failure. A heartbeat helps too. A curl call at the end of a successful run, such as `curl -fsS https://healthcheck/ping`, catches jobs that silently stopped. Make jobs idempotent, which means a job that can run twice without harm, so they tolerate re-runs and missed runs.

#### Missed runs

Plain cron does not run a job that was due while the machine was off. Only `anacron` catches up on daily, weekly and monthly jobs, and `@reboot` runs at each boot. A systemd timer with `Persistent=true` runs a missed job at the next start, which is why the fleet maintenance jobs in section 7 are timers. If a job must not be skipped, make it a timer, or keep a heartbeat so a missing run is visible.

#### When a cron job does not run

Is `crond` running (`systemctl status cron`)? Did the crontab install (`crontab -l`)? A missing trailing newline in an `/etc/cron.d` file breaks it. Wrong permissions break it too: system files must be owned by root and not writable by group or others. On Debian, a dot in the file name breaks it as well.

Check the time and zone with `date`, and read the log with `journalctl -u cron --since -1h`. Then run the command exactly as cron does:

```bash
env -i HOME=$HOME SHELL=/bin/sh PATH=/usr/bin:/bin sh -c 'command'
```

If the command works here and fails in your shell, the environment is the cause. Finally, check whether the account is locked (`pam_nologin`, an expired password, or `/etc/cron.deny`).

### 7. Cron versus systemd timers

In simple words, cron is the simple tool that runs everywhere, and a systemd timer is the stronger tool on a systemd host.

| | cron | systemd timers |
|---|---|---|
| Configuration | One line; universal, simple | Two unit files (timer and service) |
| Tracking | Child of `crond`; output by mail or redirect | Own cgroup; `journalctl -u`; resource limits and sandboxing |
| Dependencies | None | Full systemd ordering (`After=network-online`, mount checks) |
| Missed runs | `anacron` | `Persistent=true` |
| Spreading load | Manual `sleep` | `RandomizedDelaySec=`, `AccuracySec=` |
| Overlap | Manual `flock` | A running `oneshot` service is not started twice |
| Times | Five-field syntax | `OnCalendar` plus monotonic (`OnBootSec`, `OnUnitActiveSec`) |
| Portability | Everywhere | systemd systems only |

A practical rule: use timers for fleet maintenance shipped in an image or by configuration management (trimming, health snapshots, cleaning, certificates). Use cron for quick user jobs, third-party jobs and compatibility. Whichever you choose, know where jobs live: `crontab -l -u root`, `/etc/cron*`, `systemctl list-timers --all`, and `ls /etc/systemd/system/*.timer`.

### How it fails

In simple words, these are the logging, time and cron failures seen most often, with the cause and the fix for each.

1. **Disk fills up from logs.** Causes: unrotated application or container logs, a missing `copytruncate`, a deleted but open log, or an unbounded journal. Set limits and rotation everywhere, and consider a separate `/var/log` filesystem or a quota.
2. **Logs are lost on reboot.** The journal lives only in memory. Use persistent storage, and ship logs off the node.
3. **Messages go missing.** journald or rsyslog rate limits drop a burst, UDP syslog drops packets, or a forwarder dies. Use reliable transport and queues, and raise the limits.
4. **Messages appear twice.** journald forwards to rsyslog, which also reads the journal. Pick one path.
5. **Timestamps look wrong, or logs arrive out of order.** Clock skew or mixed time zones. Use UTC and NTP.
6. **The clock is wrong after boot.** A dead RTC battery or a VM resume. Use `makestep`, `hwclock --systohc`, and `chrony-wait`.
7. **Two time daemons fight** (`timesyncd` with `chronyd` or `ntpd`). Disable all but one.
8. **Slurm, Munge or Kerberos authentication fails, then recovers when the time is corrected.** Check the time first.
9. **A cron job never runs, fails, or runs twice, or never runs at a daylight-saving change.** Causes: syntax, permissions, a dot in a `cron.d` name, a stopped daemon, the wrong user or zone, the minimal environment, relative paths, an unescaped `%`, or no terminal.
10. **Overlapping cron runs pile up** when there is no lock and a dependency hangs. Use `flock` and `timeout`.
11. **A thousand nodes hit the same service at `:00`.** Randomise the start times.
12. **`crontab -r` instead of `-e` wipes a crontab.** Keep crontabs in version control or in `/etc/cron.d`.
13. **`at` jobs fail silently** because the environment is captured at submission and the output is mailed. Redirect the output.
14. **Logs contain secrets or personal data and are widely readable.** Scrub them, restrict access, and keep retention minimal.
15. **A log rotation signal kills the daemon** when `SIGHUP` is not handled. Use `copytruncate` or the daemon's own reopen command.
16. **TLS fails with "not yet valid" or "has expired" after a node reboot or VM resume.** The clock is wrong, and the certificate is fine. Check `chronyc tracking` and `date -u` first.
17. **Prometheus shows gaps, or cross-node graphs do not line up.** Check `node_timex_offset_seconds` and `node_timex_sync_status` on the affected nodes, and alert on them.
18. **A cron job works by hand but fails from cron, because a proxy or registry variable lives in `~/.bashrc`.** Cron never reads that file. Set the variable in the crontab or inside the script.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, and a fix. Work through the checks before you change anything. Say the symptom, look wide, find the layer, get evidence, make the smallest fix, and then check that the symptom is gone.

These four cases use only the commands and ideas from this part. Read each output, and decide what the next command should be.

#### Case 1: service flaps, then start-limit-hit

Situation: on an inference node, the inference server restarts every few seconds after a driver update. After a minute it stops, and `systemctl status` shows `failed` with the Result `start-limit-hit`.

What you check first:

1. `systemctl status inference-server` to read the state, the `Result`, and the last few log lines.
2. `journalctl -u inference-server -b --no-pager | tail -50` to read the full error from the start of each attempt.
3. `systemctl show inference-server -p NRestarts,Restart,RestartUSec,StartLimitBurst,StartLimitIntervalUSec,ExecMainStatus` to see how many restarts happened, and the policy that stopped them.
4. `ls /dev/nvidia* && nvidia-smi -L` to see whether the GPUs and driver are present now.

What the output tells you: `start-limit-hit` means the unit tried too many times within the interval, so systemd refused further starts. A high `NRestarts` confirms a crash loop. The journal error tells you the cause. For example, `CUDA error: no CUDA-capable device is detected` with `ExecMainStatus=1` points to the driver or device, not to the server. If `/dev/nvidia*` is missing, the driver module did not load after the update.

The fix: repair the cause first. For a missing device, check the driver with `dkms status` and `dmesg | grep -i nvidia`, and load the module again after the fix. Then run `sudo systemctl reset-failed inference-server` and `sudo systemctl start inference-server`. To keep a future loop from flooding the logs, use `Restart=on-failure` with `RestartSec=10s` and a start limit, as in section 9. Do not raise `StartLimitBurst` to hide the crash.

#### Case 2: a unit never starts because of a dependency

Situation: after a reboot, the inference server stays `inactive (dead)`. Nobody started it, and no error appears in its own log.

What you check first:

1. `systemctl status inference-server` to read the Result and any "Dependency failed for" line.
2. `systemctl list-dependencies inference-server` to see every unit it needs.
3. `systemctl status nvidia-fabricmanager` and `systemctl status gpu-gate.service` to check the units it depends on.
4. `systemctl list-jobs` to see whether a start job is queued and waiting.
5. `systemctl is-enabled inference-server` and `systemctl cat inference-server` to check for a mask or a stale drop-in.

What the output tells you: `Dependency failed for` points to a `Requires=` dependency that failed or was stopped. A queued job that never leaves `list-jobs` means the unit waits for something it orders after, often `network-online.target` or a mount. `masked` in `is-enabled` means something linked the unit to `/dev/null`. If a unit is ordered `After=` a gate that never finishes, the gate's own status tells you why.

The fix: repair the failed dependency first, and check its journal with `journalctl -b -u nvidia-fabricmanager`. If the server only needs the other unit to be running and not to be perfect, change `Requires=` to `Wants=` in the drop-in and run `daemon-reload`. Run `sudo systemctl unmask inference-server` if a mask is in place, and then `sudo systemctl start inference-server`. Confirm the order with `systemd-analyze critical-chain inference-server.service`.

#### Case 3: clock skew makes TLS fail

Situation: after a VM resumed from a pause, image pulls and calls to an internal API fail with certificate errors. The certificates are valid, and the same calls worked yesterday.

What you check first:

1. `date -u` and `timedatectl` to compare the local time with what you expect, and to read `System clock synchronized`.
2. `chronyc tracking` to read the offset, the stratum and the leap status.
3. `chronyc sources -v` to see whether any time source is reachable.
4. `openssl s_client -connect api.internal:443 -servername api.internal </dev/null 2>/dev/null | openssl x509 -noout -dates` to compare the certificate dates with the local clock.

What the output tells you: a `System time` offset of several minutes, `Leap status: Not synchronised`, or `Reach 0` on every source means the node has no working time. A certificate that shows as `notBefore` later than `date -u` confirms the clock is behind. A certificate that is fresh but shows an error about being expired means the clock is ahead. Either way, the certificate is not the cause.

The fix: restore the path to a time source first. Check that UDP 123 is open to the chosen server, or use the cloud's internal time source. Then bring the clock back with `sudo chronyc makestep`. Run it while the node is idle, because a step under running software can upset it. Confirm with `chronyc tracking` and `timedatectl`, and then retry the TLS call. Finally, check that `current_clocksource` is a sensible value, so the next resume does not repeat the jump.

#### Case 4: a cron job works by hand but not from cron

Situation: a GPU health script works fine when you run it over SSH. The cron entry runs the same script every five minutes, but the health reports never arrive, and the log shows errors.

What you check first:

1. `journalctl -u cron --since -1h` to see that the job started, and what the exit or mail said.
2. `crontab -l` or `cat /etc/cron.d/gpu-health` to read the exact line, and check the file ends with a newline.
3. `env -i HOME=$HOME SHELL=/bin/sh PATH=/usr/bin:/bin sh -c '/usr/local/bin/gpu-health.sh'` to run the job with the cron environment.
4. `grep -n '%' /etc/cron.d/gpu-health` to find any unescaped percent sign.

What the output tells you: a `command not found` line in the cron output means `PATH` is missing the directory. A failure that appears only in the `env -i` run, and not in your shell, points to a missing variable such as a proxy or a registry address. A line with `ModuleNotFoundError` means the Python environment is not on the cron path. A `%` in the command that produces odd lines means the escaping is wrong.

The fix: use absolute paths in the script, and set `PATH` and any proxy variables at the top of the cron file. Escape every `%` as `\%`. Redirect output to a log with `2>&1 | logger -t gpu-health`, and wrap the job with `flock -n` and `timeout 120` so a hang cannot pile up. Run the cron line again with `sudo run-parts` or wait one interval, and check the journal once more.


### Checkpoint questions (22)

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

The kernel system clock counts seconds and nanoseconds since the 1970 UTC epoch. `CLOCK_REALTIME` is wall-clock time and can step or slew. `CLOCK_MONOTONIC` counts forward from boot and never jumps back, so it measures intervals. The RTC is a battery-backed motherboard chip that the kernel reads at boot. Inspect or update it with `sudo hwclock --show` and `sudo hwclock --systohc --utc`.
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

`^*` is the selected primary source, `^+` an acceptable source combined in, `^?` an unreachable source. `Reach` is an 8-bit shift register in octal. `377` (`11111111`) means the last eight polls all succeeded, and `0` means none did (as when UDP `123` is blocked). `Stratum 16` means unsynchronised.
</details>

<details>
<summary>15. Why does a 6-minute clock skew on a single compute node break Slurm job launch, and what else fails under clock skew?</summary>

`munge` credentials (used by `slurmctld` and `slurmd`) and Kerberos tickets have a default five-minute window (`300 s`), so a node skewed by six minutes rejects credentials as expired or not yet valid. Skew also breaks X.509 and TLS certificate checks, Kubernetes `kubelet` lease renewals and cross-node log correlation.
</details>

<details>
<summary>16. State the five time fields of a `crontab` entry and explain the POSIX `cron` trap when both day-of-month and day-of-week are specified.</summary>

Minute (`0-59`), hour (`0-23`), day of month (`1-31`), month (`1-12`), day of week (`0-7`, with `0` and `7` both Sunday). If both day of month and day of week are restricted (not `*`), `cron` runs the job when either matches: a logical OR, not an AND.
</details>

<details>
<summary>17. How do `/etc/crontab` and `/etc/cron.d/*` differ from `crontab -e`, and why can a file dropped into `/etc/cron.d/` be silently ignored on Debian/Ubuntu?</summary>

System crontabs have a sixth field naming the user (such as `root`) before the command. Per-user crontabs edited with `crontab -e` (stored in `/var/spool/cron/`) have no user field. On Debian and Ubuntu, `cron` silently ignores a file in `/etc/cron.d/` if its name contains a dot, if it lacks a trailing newline, or if it is not owned by `root` with mode `0644`.
</details>

<details>
<summary>18. Give five reasons a script that runs fine in your interactive `bash` session fails inside `cron`.</summary>

First, `cron` sets a minimal `PATH=/usr/bin:/bin` (no `/usr/local/bin` or `/usr/sbin`). Second, it runs `SHELL=/bin/sh` (`dash` on Ubuntu), not `bash`. Third, it does not source `~/.bashrc` or `~/.bash_profile`, so proxy and registry variables set there are missing. Fourth, it starts in `$HOME` with no controlling terminal. Fifth, it turns unescaped `%` in the command line into newlines.
</details>

<details>
<summary>19. What is the difference between `at`, `batch`, `anacron`, and `systemd-run --on-active=`?</summary>

`at` schedules a one-time command at a set time and inherits your current environment. `batch` runs a one-time job only when the load average drops below `1.5`. `anacron` runs daily, weekly and monthly jobs on machines that are not powered on 24/7. `systemd-run --on-active=30m` creates a transient timer and service with full cgroup and `journalctl` tracking.
</details>

<details>
<summary>20. How do you prevent a periodic health-check cron job across 500 GPU nodes from overlapping with itself, hanging on a dead mount, or causing a thundering herd?</summary>

Wrap the command in `flock -n /run/lock/health.lock` to skip a run while the previous one is active. Add `timeout 120` to kill hung probes on dead NFS or GPU calls. Add random jitter (`sleep $((RANDOM % 300))`, or `RandomizedDelaySec=` in a timer) so nodes do not all hit the service at once.
</details>

<details>
<summary>21. Why is a missed daily job on a GPU node that was powered off overnight handled differently by plain cron and by a systemd timer with `Persistent=true`, and which node_exporter metric shows the clock offset?</summary>

Plain cron skips a job that was due while the machine was off. A systemd timer with `Persistent=true` records its last run and starts the missed job at the next boot. The clock offset is shown by `node_timex_offset_seconds`, and `node_timex_sync_status` shows whether the kernel reports a synchronised clock.
</details>

<details>
<summary>22. Why does a Kerberos error of "Clock skew too great" appear on one node and not on its neighbours, and what is the default tolerance?</summary>

Kerberos compares the ticket timestamps with the local clock. A node whose clock is outside the default tolerance of five minutes rejects the ticket, while neighbours with a good clock accept it. Compare `date -u` and `chronyc tracking` on the two nodes to find the one that drifted.
</details>
