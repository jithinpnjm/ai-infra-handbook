---
id: "ph-linux-05"
title: "systemd, logging, time and cron"
sidebar_label: "5. systemd, logs and time"
sidebar_position: 5
description: "systemd units, targets, timers and journald; logging, log rotation, time synchronisation and cron."
---

# systemd, logging, time and cron

## Interview quick pass

**systemd (30–45 sec).** PID 1 manages units and their dependencies. A unit's `Wants/Requires` describe dependency relationships; `After/Before` describe ordering, not requirement. Targets group units into system states. Use drop-ins for local overrides rather than editing vendor unit files, then `systemctl daemon-reload` and verify the effective unit.

**Logs and time (30 sec).** The journal records structured events; query by boot, unit, priority and time. Reliable incident timelines require correct time synchronisation (chrony or systemd-timesyncd), UTC-aware timestamps and consistent clocks across nodes.

**First checks:** `systemctl --failed`, `systemctl status UNIT`, `systemctl cat UNIT`, `systemctl show UNIT`, `journalctl -b -u UNIT`, `journalctl -p warning..alert -b`, `timedatectl`, `chronyc tracking`.


## 1.15 systemd: units, targets, timers, journald

### 1. What systemd is

![systemd as the control plane of Linux user space: unit types, precedence, lifecycle, commands and troubleshooting](/img/linux-prelims/05-systemd-control-plane.jpg)

*Figure: systemd unit types, file precedence and drop-ins, lifecycle, journald, daily commands and boot-time troubleshooting.*

If you have ever stared at a login prompt on a fresh server and wondered what started everything behind it, this is the place to begin.

Every server has to start a long list of daemons in the right order, and keep each one alive after a crash. On almost every mainstream distribution (RHEL and clones, Fedora, Debian, Ubuntu, SUSE, Arch), the program that does this job is **systemd**. It is the init system and the service manager, and it runs as PID 1 (chapter 1.14). Starting daemons is only the beginning of its work. It tracks every process of every service in a **cgroup**. It mounts filesystems, activates services on demand, runs timers, and manages user sessions through `logind`. It also collects logs through `journald` and handles device events through `udevd`, which is part of the systemd project. It resolves names through `resolved`, synchronises time through `timesyncd` and configures networks through `networkd`.

Four design goals shape everything it does. The first is **parallel start-up driven by dependencies**. The second is **reliable process supervision** with no PID files to guess at. The third is **on-demand activation**, and the fourth is **uniform declarative configuration**. Instead of running a fixed sequence of scripts, systemd starts units in parallel wherever their dependencies allow.

Before systemd, the older System V, or `SysV`, `init` started a fixed sequence of shell scripts, one at a time. That made boot slow. It relied on PID files and `ps` to find daemons, repeated the same boilerplate in every script, and had no notion of on-demand services. Tools such as **Upstart**, used in older Ubuntu releases, improved on event-driven startup. Lightweight or embedded platforms sometimes use **runit**, **Android's custom `init`**, or **BSD-style `init`** (*How Linux Works* Section 6.1). On all current releases of major Linux distributions, however, the standard implementation is **`systemd`**.

To find out what your own machine runs, check `ps -p 1 -o comm=` or `readlink -f /sbin/init`. You can also look for `/usr/lib/systemd` and `/etc/systemd`. If neither directory exists, check `/etc/init` for Upstart or `/etc/inittab` for System V `init`. Section 15 covers those older systems.

Here is the idea that makes the rest of systemd click: it is **goal-oriented**. You define goals, called units, and each goal depends on other units. To reach a goal, systemd starts its dependencies first, then the unit itself, and it activates whatever is ready in parallel. After boot it keeps reacting to events. A device appears through udev, a socket receives a connection, a timer fires, or a file changes, and systemd activates more units in response.

So when a service seems stuck, first ask which goal, or unit, it is waiting for.

### 2. Units

Suppose you want systemd to do something: run a daemon, mount a disk, watch a file. Everything systemd manages is a **unit**. Each unit is described by a **unit file**, written in an INI-like syntax derived from the XDG desktop-entry format. Sections are marked in `[Brackets]`, settings are `Key=value` lines, and `#` or `;` starts a comment. Once you know the unit types in the table below, most of the rest of this chapter becomes easier to follow. You will meet these names in almost every unit file you write.

| Unit type | Suffix | Purpose |
|---|---|---|
| Service | `.service` | A daemon or one-off command: the most common type |
| Target | `.target` | A named group/synchronisation point of units (replaces runlevels) |
| Socket | `.socket` | A listening socket or FIFO that triggers a service on first connection |
| Mount / Automount | `.mount` / `.automount` | A filesystem mount (generated from `/etc/fstab`) / mount on first access |
| Swap | `.swap` | A swap device or file |
| Device | `.device` | A udev-tagged device node as a dependency |
| Path | `.path` | Watches a file or directory and activates a service on change |
| Timer | `.timer` | Time-based activation of a service (cron replacement) |
| Slice | `.slice` | A node in the cgroup hierarchy for resource control (`system.slice`, `user.slice`) |
| Scope | `.scope` | A group of externally created processes (login sessions, containers) |
| Snapshot/others | | Obsolete or rarely used |

The full list and options live in `systemd.unit(5)` and the per-type manual pages (`systemd.service(5)`, `systemd.exec(5)`, `systemd.socket(5)`, `systemd.timer(5)`, `systemd.mount(5)`, `systemd.slice(5)`, `systemd.resource-control(5)`, `systemd.kill(5)`, `systemd.special(7)`). Read the table first, then open the manual page for the type you are working with. And if you edit a unit, you should know which file systemd will read.

#### Where unit files live (and the precedence rule)

Now for the question that catches everyone at least once. When two files share a name, which one does systemd read? The command `systemctl -p UnitPath show` prints the search path. The important directories are listed below, from highest to lowest priority:

| Directory | Purpose |
|---|---|
| `/etc/systemd/system.control`, `/run/systemd/system.control` | Dynamic changes made by `systemctl set-property` |
| `/run/systemd/transient` | Transient units from `systemd-run` |
| **`/etc/systemd/system`** | **Your** units and overrides (administrator) |
| `/run/systemd/system` | Runtime/generated units |
| `/run/systemd/generator` | Units generated at boot (for example from `/etc/fstab` by `systemd-fstab-generator`) |
| **`/usr/lib/systemd/system`** (or `/lib/systemd/system`) | Units shipped by packages; **do not edit** |

**Rule: never modify files in `/usr/lib/systemd/system`.** Package upgrades overwrite them, so your edits would be lost on the next upgrade. Put new units in `/etc/systemd/system`, and customise vendor units with **drop-ins** (section 5). The same rule holds across the whole system: prefer `/etc` over `/usr`. A file in `/etc` with the same name as one in `/usr/lib` **replaces** it entirely.

User services are the per-user instances that belong to ordinary users. They read `~/.config/systemd/user/` and `/etc/systemd/user/`, and you manage them with `systemctl --user`. If you want them to run without a login session, enable lingering with `loginctl enable-linger USER`.

#### Anatomy of a service unit

Say you need to run a small GPU metrics exporter as a service. It must start after the network and after the persistence daemon, and it must come back on its own if it crashes. The unit file below does all of that.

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

Read the file as three conversations with systemd. The `[Unit]` section holds the unit's identity and its relationships. That means `Description=`, `Documentation=`, the dependencies and ordering from section 4, and conditions such as `ConditionPathExists=`, `ConditionHost=` and `ConditionVirtualization=`. The `[Service]` section describes how this unit behaves, and a different unit type uses a different section, such as `[Socket]`, `[Timer]`, `[Mount]` or `[Slice]`. The `[Install]` section tells `systemctl enable` which targets should want this unit, and the runtime ignores it.

The `Exec*=` lines have a rule of their own, and it surprises people. Inside them, `$VAR` and `${VAR}` expand variables set by `Environment=` or `EnvironmentFile=`. No shell is involved, so pipes, redirects, globbing and `&&` do not work. To use shell features, call `/bin/sh -c '...'`. One variable is special: `$MAINPID` holds the tracked main PID, as in `ExecReload=/bin/kill -HUP $MAINPID`.

**Specifiers** are systemd's own little shorthand, and they start with `%`. `%n` is the full unit name, `%N` the unescaped name, `%p` the prefix, `%i` and `%I` the instance (section 7), `%H` the hostname, `%u` the user, `%t` the runtime directory, and `%%` a literal percent sign. To pass a literal `$` to a command, write `$$`. Prefixes on `Exec*=` commands change how the command runs. A `-` ignores failure, a `+` runs with full privileges, ignoring `User=` and sandboxing, a `!` runs partly privileged, an `@` sets `argv[0]`, and a `:` turns off variable expansion. `|` is not valid. An `EnvironmentFile` holds `KEY=value` lines, and a `-` before its path makes a missing file non-fatal.

A service does not get a copy of your shell environment, and that single fact explains a classic complaint. By default, `PATH` is reset to the standard system directories. `HOME`, `USER`, `LOGNAME` and `SHELL` are set from `User=`. `LANG` comes from `locale.conf`, each run gets a unique `INVOCATION_ID`, and `Type=notify` services get a `NOTIFY_SOCKET`. When you hit "works in my shell, fails as a service", compare the environment with chapter 1.9. Check it with `systemctl show -p Environment NAME` and `systemd-run --pty env`.

#### Service types: how systemd knows a service is "started"

When one unit depends on another, you need to know when the first one is really ready, not merely launched. `Type=` answers that question. It tells systemd what the main process does at start-up, and when to consider the unit started. Units ordered `After=` a service wait for exactly that moment.

| `Type=` | Behaviour | Typical use |
|---|---|---|
| **`simple`** (default with `ExecStart=`) | The `ExecStart` process **is** the service and stays in the foreground; considered started immediately after fork | Modern foreground daemons, scripts |
| **`exec`** | Like simple, but started only after the `exec()` succeeded (catches missing binaries) | Preferable to `simple` where available |
| **`forking`** | The process forks and the parent exits; systemd treats the exit as "ready" and tracks the child (use `PIDFile=` if it writes one) | Traditional daemons that daemonise themselves |
| **`oneshot`** | The process runs to completion; the unit is "started" when it exits. Multiple `ExecStart=` allowed; usually with `RemainAfterExit=yes` so the unit counts as active afterwards | Setup tasks, `modprobe`, mount helpers, health gates |
| **`notify`** | The service tells systemd it is ready by calling `sd_notify("READY=1")` (also `notify-reload`) | Daemons with explicit readiness (systemd-aware software) |
| **`dbus`** | Ready when the service acquires a D-Bus name (`BusName=`) | Desktop-style services |
| **`idle`** | Like simple but delayed until other jobs are done (cosmetic ordering of console output) | Rare |

Because systemd tracks processes with **cgroups**, it knows every process of the service however many times they fork. That is why one line, `Type=`, is all you need to describe the start-up: you only have to say whether the main process forks.

#### Common [Service] options

Most units set only a handful of these options, and the table below holds the ones you will meet most often. One default deserves a warning of its own: `Restart=` defaults to `no`, so a daemon that must stay up needs `on-failure` or `always`.

| Option | Meaning |
|---|---|
| `ExecStart=`, `ExecStartPre=`, `ExecStartPost=` | Main command; commands before/after it (a failing `Pre` fails the start) |
| `ExecReload=`, `ExecStop=`, `ExecStopPost=` | Reload command; custom stop (otherwise `SIGTERM`); cleanup after stop regardless of result |
| `Restart=` | `no` (default), `on-success`, `on-failure`, `on-abnormal`, `on-abort`, `on-watchdog`, `always`. For daemons that must stay up use `on-failure` or `always` |
| `RestartSec=` | Delay between restarts (default 100 ms) |
| `StartLimitIntervalSec=`, `StartLimitBurst=` (in `[Unit]`) | Rate limit: more than N starts within the interval puts the unit into `failed (start-limit-hit)`; clear with `systemctl reset-failed` |
| `TimeoutStartSec=`, `TimeoutStopSec=`, `TimeoutSec=` | Wait for start/stop; at stop timeout systemd sends `SIGTERM` then, after `TimeoutStopSec`, `SIGKILL` |
| `KillMode=` (`control-group` default, `process`, `mixed`, `none`), `KillSignal=`, `SendSIGKILL=`, `FinalKillSignal=` | What gets signalled at stop; default kills **every process in the cgroup**. `mixed` sends `SIGTERM` to the main process and `SIGKILL` to the rest |
| `User=`, `Group=`, `SupplementaryGroups=`, `DynamicUser=yes` | Identity; `DynamicUser` allocates a transient UID |
| `WorkingDirectory=`, `RootDirectory=`, `Umask=`, `Nice=`, `CPUSchedulingPolicy=`, `IOSchedulingClass=` | Execution context |
| `Environment=`, `EnvironmentFile=`, `PassEnvironment=`, `UnsetEnvironment=` | Environment |
| `StandardInput=` (`null` default to `/dev/null`, `tty` to the console specified in `TTYPath=`, `tty-force` to disconnect any occupying process first, `tty-fail` to fail if the terminal is occupied, `socket` for socket-activated units, `file:`), `StandardOutput=`/`StandardError=` (`journal` default on most systems, `inherit` to the same place as standard input, `null`, `tty`, `syslog`, `kmsg`, `journal+console`, `file:/path`, `append:/path`, `socket`) | I/O stream redirection (*Supercomputers for Linux Sysadmins* Chapter 30); output goes to the journal by default |
| `LimitCPU=`, `LimitFSIZE=`, `LimitDATA=`, `LimitSTACK=`, `LimitCORE=`, `LimitRSS=`, `LimitNOFILE=`, `LimitAS=`, `LimitNPROC=`, `LimitMEMLOCK=`, `LimitLOCKS=`, `LimitSIGPENDING=`, `LimitMSGQUEUE=`, `LimitNICE=`, `LimitRTPRIO=`, `LimitRTTIME=` | Per-unit `rlimit` resource ceilings (**systemd services ignore `/etc/security/limits.conf`**; chapter 1.8) |
| `RuntimeDirectory=`, `StateDirectory=`, `CacheDirectory=`, `LogsDirectory=`, `ConfigurationDirectory=` | Directories created and owned by the service user under `/run`, `/var/lib`, `/var/cache`, `/var/log`, `/etc` |
| `RemainAfterExit=yes` | Keep the unit "active" after the process exits (for `oneshot`) |
| `WatchdogSec=` | Service must ping the watchdog (`sd_notify WATCHDOG=1`) or it is restarted (with `Restart=on-watchdog/always`) |

So before you write a service, pick its `Type=` and its `Restart=` policy. Those two choices decide most of its behaviour at boot.

### 3. Operating systemd: `systemctl`

![systemd unit types, systemctl, dependencies, ordering and drop-in overrides](/img/linux-prelims/31a-systemctl-deps-dropins.jpg)

*Figure: unit types, systemctl essentials, Wants/Requires vs After/Before, and drop-in overrides.*

Picture a node that came up wrong: one unit is failed, one service will not stay up, and you do not yet know which file is involved. Most of your day-to-day work with systemd happens through one command, `systemctl`. The commands below cover the tasks you will repeat most often, from listing failed units to changing a unit's enablement, so keep them somewhere you can find them.

```bash
systemctl                              # list loaded active units (same as list-units)
systemctl list-units --type=service --state=failed
systemctl list-units --all             # include inactive
systemctl list-unit-files              # installed units and their enablement state
systemctl status sshd                  # state, cgroup tree, recent log lines
systemctl is-active sshd; systemctl is-enabled sshd; systemctl is-failed sshd
sudo systemctl start|stop|restart|reload|try-restart NAME
sudo systemctl reload-or-restart NAME  # reload if supported, else restart
sudo systemctl enable NAME             # start at boot (creates symlinks per [Install]); does NOT start now
sudo systemctl enable --now NAME       # enable and start
sudo systemctl disable NAME            # remove boot-time links
sudo systemctl mask NAME               # link to /dev/null: cannot be started, even by dependency
sudo systemctl unmask NAME
sudo systemctl daemon-reload           # re-read unit files after you edit them (does NOT restart units)
sudo systemctl reset-failed [NAME]     # clear failed state / start-limit
systemctl cat NAME                     # unit file(s) plus drop-ins as systemd sees them
systemctl show NAME -p ActiveState,SubState,MainPID,ExecStart,Restart,CPUQuota   # properties
systemctl list-dependencies NAME       # what it needs (add --reverse: what needs it)
systemctl list-sockets; systemctl list-timers --all
systemctl list-jobs                    # queued start/stop jobs (spot the slow one at boot)
systemctl --failed                     # failed units
systemctl get-default; sudo systemctl set-default multi-user.target
sudo systemctl isolate rescue.target   # switch to a target, stopping units not part of it
sudo systemctl poweroff|reboot|halt|suspend; shutdown -h +10
systemctl --user ...                   # per-user manager; --machine=host for containers
```

Enabling and starting are two different steps, and the difference trips people up for years. Enabling a unit creates symbolic links in a `.wants/` or `.requires/` directory of the target named in its `[Install]` section, so the unit is pulled in at boot. It does not start the unit now. A unit with no `[Install]` section is called "static". You can start it by hand or through a dependency, but it cannot be enabled. `disable` removes those links, but it does not stop the unit.

`mask` is stronger than `disable`, and the name is accurate. Nothing can start a masked unit, either by hand or through a dependency. That makes it useful for `ctrl-alt-del.target` and for services you never want to run.

Three similar commands, three different jobs. `reload` asks the service to re-read its own configuration through `ExecReload=`. `restart` stops the service and starts it again. `daemon-reload` makes systemd itself re-read the unit files. After you edit a unit, run `daemon-reload` and then `restart`. If you skip the first step, systemd warns that the unit file changed on disk.

Every start request becomes a **job** in a queue, and `list-jobs` shows you that queue. A job that waits on a slow dependency holds up the units queued behind it. During boot, a job stuck in "running" is the first unit to investigate.

Read `systemctl status` as a summary of a unit's state, and it repays a slow read. Here is what it looks like for `sshd`:

```text
● sshd.service - OpenBSD Secure Shell server
     Loaded: loaded (/lib/systemd/system/ssh.service; enabled; vendor preset: enabled)
     Active: active (running) since Fri 2025-04-16 08:15:41 UTC; 1 month 1 day ago
       Docs: man:sshd(8)
   Main PID: 1110 (sshd)
      Tasks: 1 (limit: 4915)
     Memory: 5.1M
        CPU: 2.103s
     CGroup: /system.slice/ssh.service
             └─1110 "sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups"
Apr 16 08:15:41 node1 systemd[1]: Started OpenBSD Secure Shell server.
```

`Loaded:` shows the file path, the enablement state and the vendor preset. `Active:` shows the state, such as `active (running)`, `active (exited)` for oneshots, `inactive (dead)`, `activating` or `failed`. When a unit fails, a `Result` such as `exit-code`, `signal`, `timeout` or `start-limit-hit` follows. `Main PID` is the tracked process. The `CGroup` tree lists every process of the service, and the newest log lines sit at the bottom. For the full log, run `journalctl -u NAME`.

Notice that the `status` output shows only the newest log messages for a unit. To read every message the unit has logged, run `journalctl --unit=NAME`. Depending on your system and user settings, you may need superuser rights for `journalctl`. Section 12 explains `journalctl` in more depth.

### 4. Dependencies and ordering

You add `Wants=B` to a unit, reboot, and A still starts before B every time. Two ideas control how systemd starts units, and they are easy to confuse, so let us pin both down early. **Requirement dependencies** say what else must also start. **Ordering dependencies** say in which order units start, once both of them are going to start.

This is the sentence worth memorising. By themselves, `Requires=` and `Wants=` do not order anything. Both units start in parallel. To start A after B and also pull B in, you need two settings. One is `Wants=B`, or `Requires=B`. The other is `After=B`.

| Directive | Meaning |
|---|---|
| `Wants=B` | Start B when this unit starts, **but do not care whether B succeeds**. Soft; the recommended default, because failures do not cascade |
| `Requires=B` | Start B; **if B fails to start or is later stopped, this unit is stopped too**. Hard dependency |
| `Requisite=B` | B must **already** be active, or this unit fails immediately (no attempt to start B) |
| `BindsTo=B` | Like `Requires=`, and additionally this unit stops when B enters *inactive* for any reason (even a clean exit). Used for devices and mounts |
| `PartOf=B` | Stop/restart of B propagates to this unit; B's start does not start this |
| `Conflicts=B` | Starting this unit stops B (and vice versa); both cannot be active together |
| `Upholds=B` (newer) | Keep B running while this unit is active |
| `After=B` / `Before=B` | Ordering: this unit starts after / before B (stops in the reverse order). Only has effect if both are in the same transaction |
| `OnFailure=B` | Start B when this unit fails (alerts, remediation) |
| `Condition*=` / `Assert*=` | If a condition is false the unit is **skipped silently** (`Condition`) or **fails** (`Assert`); examples `ConditionPathExists=`, `ConditionFileNotEmpty=`, `ConditionVirtualization=`, `ConditionHost=`, `ConditionKernelCommandLine=`, `ConditionACPower=`; does not affect dependencies of other units |
| `StopWhenUnneeded=yes` | Stop this unit when nothing needs it any more |
| `PropagatesReloadTo=` / `ReloadPropagatedFrom=` | Forward reloads |

Ordering is a separate setting from requirements, and it uses two modifiers. `Before=B` means this unit activates before unit B. `After=B` means this unit activates after unit B. Suppose `foo.target` contains `Before=bar.target`. Then systemd starts `foo.target` first and `bar.target` after it. Ordering only matters once both units are going to start, so check it whenever a unit must wait for another.

The soft and hard forms matter for a practical reason, and one picture makes it obvious. Imagine a login prompt that hard-requires a database server. If that server fails, you cannot log in to fix the database. `Wants` keeps a failure local, much as a traditional boot tolerated failing scripts. A missing data disk may stop an application, but it should not stop `sshd`. Use `Requires` or `BindsTo` only when a unit is genuinely useless or dangerous without the other.

systemd also adds some dependencies itself, so you do not have to write the boilerplate and you avoid a class of common mistakes. A service gets `Requires=` and `After=` `sysinit.target` and `basic.target`, and `Conflicts=` and `Before=` `shutdown.target`. Any unit listed in a target's `Wants=` is ordered `After=` that target's ... (the target is started after its members, so that reaching the target means they are up). Mounts depend on their devices and parents, and units that use sockets depend on the socket units. Turn these defaults off for early-boot units with `DefaultDependencies=no`. The defaults for each unit type are listed in the DEFAULT DEPENDENCIES section of its manual page. See what systemd computed with `systemctl list-dependencies --all NAME` and `systemctl show -p After,Requires NAME`.

The `[Install]` section works in the reverse direction. `WantedBy=multi-user.target` means "when this unit is enabled, add it to that target's wants."

A worked example from *How Linux Works* Section 6.3.7 shows the mechanism on disk. There, a `test1.target` with `[Install] WantedBy=test2.target` produces a symlink when you run `systemctl enable test1.target`: `/etc/systemd/system/test2.target.wants/test1.target -> /etc/systemd/system/test1.target`. Starting `test2.target` then pulls in `test1.target`.

Some units work the other way round. `dbus-daemon.service` specifies `Requires=dbus.socket` and `RefuseManualStart=yes`, so it starts only through socket or dependency activation, not through `systemctl start`.

The other `[Install]` keys are `RequiredBy=`, `Alias=` for alternate names such as `display-manager.service`, `Also=` to enable these units too, and `DefaultInstance=` for templates. When you run `systemctl enable`, look in the `.wants/` directory it links into. Because of this, you can change when a unit starts without editing a vendor file. Add it to a target's wants with an `[Install]` section in your own unit, or through a drop-in.

Here is the same idea on a GPU node, which is where it earns its keep. You want `containerd` to start after the Fabric Manager, and `kubelet` to start after `containerd`, all without editing a vendor unit. Each `systemctl edit` call below creates a drop-in.

```ini
# sudo systemctl edit containerd.service      -> creates /etc/systemd/system/containerd.service.d/override.conf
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

When you review a node's unit files, check this ordering first, and add ordering only where readiness really matters. For `Type=forking` or `simple` services, "started" may not mean "ready". The Fabric Manager forks, and it may need seconds to finish NVSwitch initialisation after systemd considers it started.

If readiness is the problem, add a **health gate**. That is a `Type=oneshot` unit with `RemainAfterExit=yes`, whose `ExecStart=` script polls the hardware. The script can check with `nvidia-smi nvlink -s`, query the status of `nv-fabricmanager`, or compare `nvidia-smi -L | wc -l` against the expected GPU count. The gate fails if the node is not ready within a timeout. Then order `kubelet` after that gate unit. Chapter 1.9 covers the script pattern. Verify package-shipped unit names and options against your driver version, including `nvidia-fabricmanager.service` and the paths it ships.

Before you add an ordering rule, ask whether the second service really fails without the first one being ready.

### 5. Overriding units: drop-ins

Sooner or later you will need to change one line in a unit that a package owns. Vendor units change whenever packages update, which is why you should never edit them. A drop-in is the way out: it lets you change one setting and leave the rest of the unit alone.

A drop-in is a `*.conf` file in `/etc/systemd/system/NAME.service.d/`. The directory name is simply the unit name plus `.d`. For a type-wide override, use `service.d/` under the type. For names with dashes, `foo-.service.d` applies to the prefix `foo-`. A drop-in holds only the sections and keys you want to add or change, and everything else still comes from the original. systemd applies drop-ins in lexical file order, so prefix them with numbers, such as `10-limits.conf` and `50-gpu.conf`. `systemctl edit NAME` creates and opens `override.conf` for you, and it runs `daemon-reload` when you save. `systemctl edit --full NAME` copies the whole unit into `/etc` for a full replacement, but that copy no longer receives vendor updates.

For list-valued keys, each assignment adds to the list rather than replacing it. That is true for `ExecStartPre=`, `Environment=` and `After=`. An empty assignment resets the list. To replace `ExecStart=`, you must clear it first:

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/containerd --config /etc/containerd/gpu-config.toml
```

Verify the result with `systemctl cat NAME`, which shows the file and every drop-in. You can also run `systemctl show NAME -p ExecStart`, or `systemd-analyze cat-config systemd/logind.conf` for daemon config files that support `.d` directories, such as `journald.conf.d`, `logind.conf.d` and `system.conf.d`. Before you reload, check the syntax with `systemd-analyze verify /etc/systemd/system/NAME.service`.

**Transient units** are created on the fly by `systemd-run`, and they leave nothing behind. One form makes a one-off timer: `sudo systemd-run --unit=backup --on-active=10m /usr/local/bin/backup.sh`. Another runs a command in a resource-limited scope: `systemd-run --scope -p MemoryMax=2G ./job`. A third lets you test a sandbox interactively: `systemd-run --pty --wait -p ProtectSystem=strict /bin/bash`. These are useful in labs and for ad hoc limits.

**Changing properties at runtime** works with `systemctl set-property NAME MemoryMax=4G CPUQuota=200%`. The change applies immediately and persists as a drop-in under `/etc/systemd/system.control/`. Add `--runtime` to make it temporary.

Before you touch a vendor unit, check whether a drop-in can make the same change.

### 6. Targets

![systemd targets and timers](/img/linux-prelims/50a-targets-timers.jpg)

*Figure: targets, isolate, default target, timer units and OnCalendar.*

A boot that stalls at one point is hard to read unless you know what each target means. Targets are the named milestones systemd reaches on the way up. A **target** is a unit with no process of its own. Think of it as a flag on a hill: it is a named synchronisation point and a grouping of other units, and it is raised once its dependencies are up. Unlike SysV runlevels, several targets can be active at the same time, and you can request each one on its own.

| Target | Meaning |
|---|---|
| `default.target` | A link to the target the system boots to (`multi-user.target` or `graphical.target`) |
| `sysinit.target` | Early system initialisation (mounts of `/proc`..., swap, local fs, udev, random seed) |
| `basic.target` | Basic system ready: sockets, timers, paths, slices activated |
| `local-fs.target`, `remote-fs.target`, `swap.target` | Local filesystems, network filesystems, swap are mounted |
| `network.target` | Network *stack* configured (weak meaning: interfaces may not be up) |
| **`network-online.target`** | The network is actually usable; units that need an address (`NFS`, `kubelet`, `slurmd` registering) order `After=` and `Wants=` it. It waits for a "wait-online" service (`systemd-networkd-wait-online`, `NetworkManager-wait-online`) which can stall boot if an interface never comes up; configure which interfaces count |
| `multi-user.target` | Non-graphical multi-user system (runlevel 3 equivalent) |
| `graphical.target` | Multi-user plus graphical login (5) |
| `rescue.target` | Single-user shell with basic filesystems (1) |
| `emergency.target` | Minimal shell, root filesystem read-only |
| `shutdown.target`, `poweroff.target`, `reboot.target`, `halt.target`, `kexec.target` | Shutdown paths |
| `timers.target`, `sockets.target`, `paths.target`, `slices.target` | Groups of those unit types |
| `time-sync.target`, `nss-lookup.target`, `remote-fs-pre.target`, `getty.target` | Semantic markers other units order against |

The old names still work, which helps when you inherit an old script. `runlevel0.target` through `runlevel6.target` are aliases, so `runlevel3.target` maps to `multi-user.target`. `systemctl isolate runlevel3.target` works, and `who -r` still reports a runlevel.

Use these commands to inspect and switch targets. `systemctl get-default` shows the current default, and `systemctl set-default multi-user.target` changes it. Servers should not run `graphical.target`. The command `systemctl isolate rescue.target` starts the target and stops everything outside its dependency set. Isolation does not work on targets without `AllowIsolate=yes`. Two more useful commands are `systemctl list-dependencies default.target` and `systemd-analyze critical-chain`.

Dependencies form a **graph**, not a tree, and the diagram below shows why that distinction matters. It traces the path from the early targets to the GPU services, which is a good way to picture the graph.

You can render the whole graph as an image with `systemd-analyze dot 'multi-user.target' | dot -Tsvg > g.svg`. Filter the patterns to keep the picture readable.

Boot-time **jobs** can be watched while the system comes up, with `systemctl list-jobs`. A unit that takes minutes, such as an NFS mount, `network-online` or an unreachable LDAP server, delays everything ordered after it. To find the culprit, use `systemd-analyze blame` and `critical-chain`.

If a boot is slow, check the critical chain before you change any service.

### 9. Timers: the cron replacement

Suppose a weekly trim of a data disk is due on Sunday morning, but the machine was off at that time. A cron job would simply be missed. A timer handles that case, and it gives you more than cron does. Its logs go to the journal with the unit's context. The job runs in a controlled cgroup, with limits and sandboxing. You can order it after other units, such as `After=network-online.target`. With `Persistent=true`, it catches up on missed runs. A randomised delay avoids a thundering herd, and `systemctl list-timers` shows the next and last run.

A **timer** unit (`X.timer`) activates a service (`X.service`) at a set time. Here is a weekly trim of `/data`:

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

Enable the **timer**, not the service: `sudo systemctl enable --now fstrim-data.timer`. Timers support two families of triggers, and it is worth knowing both.

**Realtime (calendar)** triggers use `OnCalendar=`, in the format `DayOfWeek Year-Month-Day Hour:Minute:Second`. The format accepts `*` wildcards, lists (`Mon,Fri`), ranges (`Mon..Fri`), steps (`*:0/15` for every 15 minutes), and the shorthands `hourly`, `daily`, `weekly`, `monthly` and `yearly`. Always test an expression with `systemd-analyze calendar 'Mon..Fri 02:30'`. It prints the normalised form and the next elapse times, and `--iterations=5` shows more of them. Remember time zones. Add `UTC` or a zone name to the expression when the zone matters.

**Monotonic** triggers count from an event instead of a wall-clock time. `OnBootSec=` fires after boot, and `OnUnitActiveSec=` fires after the unit last activated, which gives you "every N minutes since the last run". The other monotonic keys are `OnStartupSec=`, `OnUnitInactiveSec=` and `OnActiveSec=`.

`Persistent=true` stores the last run time on disk, and it runs a missed job at the next start, which covers a machine that was off. `RandomizedDelaySec=` spreads the load across machines. `AccuracySec=` defaults to one minute, which lets systemd combine wake-ups. Set it to `1s` when you need precision. A timer's service cannot overlap itself. If a `Type=oneshot` service is still active at the next trigger, that trigger is skipped, so you rarely need `flock`.

Chapter 1.16 compares timers with the cron equivalents. `crontab` jobs still run, and systemd even generates timers from some `anacron` setups. If you cannot find a cron job, it may be a timer. List them with `systemctl list-timers --all`, or check `ls /etc/systemd/system/*.timer /usr/lib/systemd/system/*.timer`.

For recurring node jobs, prefer a timer when you need logs, limits and a schedule you can check.

### 10. Resource control, slices and host protection

![systemd resource control, slices, host protection and debugging with systemd-analyze](/img/linux-prelims/30a-systemd-resource-debug.jpg)

*Figure: systemd slices, CPU/memory limits, host protection, debugging workflow and boot analysis.*

A runaway training job can consume every byte of memory on a shared node. Without limits, the same pressure reaches `sshd` and `kubelet` too, and then the node stops answering. Resource control sets ceilings and priorities for each cgroup, so one workload cannot take the node down with it.

systemd places every service, scope and session into a **cgroup**. Slices decide where that cgroup sits in the hierarchy, and the resource properties on a unit apply to its cgroup. Chapter 1.8 section 9 covers cgroups at an introductory level, and chapter 1.18 explains the controllers. On cgroup v2, the hierarchy looks like this:

| Property | Meaning |
|---|---|
| `CPUAccounting=`, `MemoryAccounting=`, `IOAccounting=`, `TasksAccounting=`, `IPAccounting=` | Turn on statistics (shown by `systemctl status`, `systemd-cgtop`); most are on by default in current releases |
| `CPUWeight=` (1-10000, default 100) | Relative share under contention (replaces `CPUShares`). Raising `system.slice` favours daemons over siblings |
| `CPUQuota=` (e.g. `200%`) | Hard cap: percent of one CPU (100% = one core, 200% = two) |
| `AllowedCPUs=`, `AllowedMemoryNodes=` | cpuset: restrict to cores and NUMA nodes (cgroup v2) |
| `CPUAffinity=`, `NUMAPolicy=`, `NUMAMask=` | Process-level affinity and memory policy (not cgroup) |
| `MemoryLow=` | Best-effort protection: the kernel avoids reclaiming this much |
| `MemoryHigh=` | Throttle threshold: above it the unit is slowed and reclaimed before any kill |
| `MemoryMax=` | Hard limit: exceeding it triggers the cgroup's OOM kill |
| `MemorySwapMax=` | Limit swap use |
| `TasksMax=` | Limit processes + threads (anti fork-bomb) |
| `IOWeight=`, `IOReadBandwidthMax=`, `IOWriteBandwidthMax=`, `IOReadIOPSMax=`, `IOWriteIOPSMax=` (e.g. `IOReadBandwidthMax=/dev/nvme0n1 500M`) | Block I/O control |
| `IPAddressAllow=`, `IPAddressDeny=`, `RestrictNetworkInterfaces=` | eBPF-based network filtering per unit |
| `DeviceAllow=`, `DevicePolicy=` | Which device nodes (e.g. `/dev/nvidia0 rw`) the unit may access |
| `Delegate=yes` | Hand the cgroup subtree to the service so it manages sub-cgroups (container runtimes, kubelet, Slurm's cgroup plugin) |
| `Slice=` | Put the unit in a named slice |
| `OOMScoreAdjust=`, `OOMPolicy=` | OOM killer preference; what to do when a process is OOM-killed |

Use these commands to inspect and set the limits yourself: `systemd-cgls`, `systemd-cgtop` (live per-cgroup CPU, memory, I/O and tasks), `systemctl status NAME`, `systemctl set-property NAME MemoryMax=8G`, `systemd-run --scope -p ... cmd`, and `systemctl show NAME -p MemoryCurrent,CPUUsageNSec,TasksCurrent`.

**Per-user limits.** Each login runs under `user-UID.slice`, and all of a user's sessions sit below it. A template drop-in, `/etc/systemd/system/user-.slice.d/10-defaults.conf`, sets defaults for every user. The trailing `-` in the file name makes it apply to all user slices:

```ini
[Slice]
TasksAccounting=yes
CPUAccounting=yes
MemoryAccounting=yes
TasksMax=1250
CPUQuota=800%
MemoryMax=64G
```

To set limits for one user, use their **UID**, not their name, as in `/etc/systemd/system/user-1007.slice.d/20-limits.conf`. On a shared login node, this is one of the best tools you have. It caps CPU, memory and tasks per user, however many shells that user opens. Remember the difference from the alternatives: `nice` does not limit memory, and `ulimit` applies per process.

Session behaviour lives in `/etc/systemd/logind.conf`, or in `logind.conf.d/`. Set `KillUserProcesses=` to `no`. The value `yes` kills `tmux`, `screen` and `nohup` jobs at logout. `SessionsMax=`, `RemoveIPC=`, `RuntimeDirectorySize=` and `IdleAction=` also live here. `RemoveIPC=` frees shared memory and semaphores at the last logout, which can surprise MPI users, so set it to `no` on compute hosts if needed. Useful commands for sessions are `loginctl list-sessions`, `loginctl show-user NAME` and `loginctl enable-linger NAME`.

**Protecting the host from GPU workloads.** If you have watched a node go `NotReady` during a large job, you know how fast this happens. The usual failure pattern is short and brutal. A job exhausts memory or saturates I/O. The kernel's OOM killer and reclaim storms then stall `sshd`, `journald` and `kubelet`, which share the pressure. The node goes `NotReady` and cannot even be reached over SSH. A leaked process that holds `/dev/nvidiactl` can also block a GPU reset. Use these defences:

- Keep workloads and system daemons in **separate top-level slices**, and give the system daemons priority. Add a drop-in for `system.slice` with `CPUWeight=200`, a relative weight, and `MemoryLow=2G`, to protect resident memory. **Do not** put `MemoryHigh` or `MemoryMax` on `system.slice` itself. It contains `sshd`, `kubelet` and `containerd`, and a cap there makes the kernel throttle or kill the very daemons you want to protect.
- In Kubernetes, use the kubelet's `systemReserved`, `kubeReserved` and `enforceNodeAllocatable` settings. They keep `kubepods.slice` capped below node capacity (see the Kubernetes chapters).
- Set `OOMScoreAdjust=-900` (or `-1000`) for `sshd`, `journald`, `kubelet` and `slurmd`, so the OOM killer prefers job processes. Set `OOMPolicy=continue` on services that should survive a child being killed.
- Give job slices a `MemoryMax=`, so a runaway job is killed inside its own cgroup and does not push the whole node into memory pressure. Slurm does this with its cgroup plugin and `--mem` (Part 6).
- Handle `SIGTERM`, and set `TimeoutStopSec=` long enough for GPU jobs and daemons to checkpoint and release their devices. A `SIGKILL` sent to a process in the middle of a DMA transfer can leave the device needing a reset.

Here is a drop-in that gives the system daemons priority. It applies to `system.slice` only:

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

**CPU and NUMA pinning for node daemons.** A daemon that serves a particular NIC or GPU can be pinned with `CPUAffinity=0-7`, `NUMAPolicy=bind` and `NUMAMask=0` in `[Service]`. If you pin a daemon, choose its cores with chapters 1.17 and 1.28 in mind.

Before you cap anything, decide which slice holds the host and which slice holds the work. You do not need to set every knob. Start with the slices and the OOM settings, and keep those two kinds of work apart.

### 12. Journald and `journalctl`

![journald and logging, time synchronisation and cron versus systemd timers](/img/linux-prelims/27-journald-time-cron.jpg)

*Figure: journalctl filters, persistent journal, rsyslog and logrotate, chrony and timedatectl, cron syntax versus systemd timers.*

When a GPU node drops out during the night, the first clue is usually in its logs. `systemd-journald` keeps those logs, and you can search them by unit, by priority and by time. It collects the standard output and error of every service, `syslog()` messages, kernel messages and audit records. It stores them in a **structured, indexed binary journal**, which is a plain way of saying that every line keeps its labels and can be found again quickly. Each entry carries fields such as `_SYSTEMD_UNIT`, `_PID`, `_UID`, `_HOSTNAME`, `PRIORITY`, `SYSLOG_IDENTIFIER`, `_BOOT_ID` and `_TRANSPORT`. For containers, it also carries `CONTAINER_ID`. Because systemd captures service output, the old problem of start-up scripts writing to a console that has since disappeared goes away.

The commands below cover the queries you will use most. Each one filters the journal in a different way.

```bash
journalctl                          # everything (oldest first); -r newest first
journalctl -b                       # this boot; -b -1 previous boot; --list-boots
journalctl -u sshd -u containerd    # by unit (repeatable; globs ok: -u 'nvidia-*')
journalctl -u kubelet -f            # follow
journalctl -k                       # kernel messages (dmesg)
journalctl -p err                   # priority err and worse; -p warning..err ranges; names emerg alert crit err warning notice info debug
journalctl --since "2025-06-01 10:00" --until "1 hour ago"; journalctl --since yesterday
journalctl -n 100 --no-pager; journalctl -e          # last lines; jump to end
journalctl -x                       # add explanatory catalog text
journalctl -o json-pretty -n 1; journalctl -o short-iso; journalctl -o cat   # output formats; cat = message only
journalctl _SYSTEMD_UNIT=slurmd.service _PID=1234    # match fields (AND); use + for OR
journalctl CONTAINER_NAME=trainer --since -10min
journalctl /usr/sbin/sshd           # by executable path
journalctl --disk-usage; journalctl --verify
sudo journalctl --vacuum-size=2G; sudo journalctl --vacuum-time=14d; sudo journalctl --rotate
journalctl --field _SYSTEMD_UNIT    # list values seen for a field
```

You can read a journal from another machine's disk with `journalctl -D /mnt/var/log/journal` or `--root=/mnt`. Normal users see only their own messages, unless they belong to the group `systemd-journal` or `adm`.

**Persistence and limits.** The default is `Storage=auto`. With that setting, the journal is written to `/var/log/journal` only if that directory exists. Otherwise it lives in `/run/log/journal`, which is in memory, and it is lost at reboot. In that case `journalctl -b -1` fails after a crash. On nodes where post-mortem analysis matters, set persistence explicitly:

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

Apply the change with `sudo systemctl restart systemd-journald`. Create `/var/log/journal` first if it is missing, with `sudo systemd-tmpfiles --create --prefix /var/log/journal`.

**Rate limiting** drops messages from a service that logs faster than the burst allows. The journal then reports "Suppressed N messages from X". That can hide the very errors you need. Raise the limits for chatty GPU and kubelet logs, either globally or per unit, with `LogRateLimitIntervalSec=` and `LogRateLimitBurst=` in the service.

On large GPU nodes, size the journal explicitly and ship logs off the node. Good options include rsyslog `imjournal`, `systemd-journal-remote`, Fluent Bit, Vector, Promtail with Loki, and an OpenTelemetry collector. Treat the on-node journal as a short buffer. Forwarding to classic syslog with `ForwardToSyslog=yes` keeps `/var/log/messages`-style files in parallel when you need them. Chapter 1.16 covers syslog, rsyslog, time and log rotation.

Before you rely on a node's logs after a reboot, confirm that `Storage` is set to `persistent`.

### 14. Debugging and analysing

A unit that fails gives you a short message and a status code, and not much else. The table below lists the tools that turn that message into a cause, starting with the first look.

| Tool | Use |
|---|---|
| `systemctl status`, `journalctl -u NAME -b` | First look: state, `Result`, last messages |
| `systemctl cat`, `show`, `list-dependencies [--reverse]` | The effective unit, properties, relationships |
| `systemd-analyze verify FILE` | Static check: syntax, missing referenced files and units, ordering cycles |
| `systemd-analyze`, `blame`, `critical-chain [UNIT]`, `plot > boot.svg` | Boot time, slow units, the chain that actually delays a target |
| `systemd-analyze calendar EXPR` | Validate `OnCalendar` |
| `systemd-analyze security [UNIT]` | Sandboxing exposure score |
| `systemd-analyze cat-config systemd/journald.conf` | Merged configuration including `.d` files |
| `systemd-analyze dot`, `dump`, `unit-paths`, `log-level debug` | Graph, internal state, search path, runtime verbosity |
| `systemd-cgls`, `systemd-cgtop`, `systemd-run` | Cgroup tree, live usage, transient experiments |
| `SYSTEMD_LOG_LEVEL=debug systemctl ...`, boot parameters `systemd.log_level=debug systemd.log_target=kmsg` | Debug systemd itself |
| `systemctl list-jobs` | What is the boot waiting for? |
| `systemctl daemon-reload` warnings | A changed unit file not yet re-read |

Take the messages one at a time, because each one points at a different cause. `Failed to start X: Unit X not found` usually means a wrong name, path or alias, and `daemon-reload` may fix it. `Job for X failed because the control process exited with error code` means you should read `journalctl -xeu X`. `start request repeated too quickly` means the start limit was hit, so run `reset-failed`, fix the cause, and lengthen `RestartSec`. `Dependency failed for X` points to a `Requires` dependency, and `Unit is masked` means the unit cannot be started at all.

The status codes point at a different layer. `status=203/EXEC` means the `ExecStart` binary cannot run, because of its path, permissions, a `noexec` mount, the wrong architecture or a bad shebang. `status=200/CHDIR` and `217/USER` mean a bad `WorkingDirectory=` or a bad `User=`. `226/NAMESPACE` is a sandbox mount problem. `status=1/FAILURE` is the program's own exit. `signal=KILL` or `code=killed` means the process was killed by the OOM killer or a timeout, and `Result: timeout` means the unit ran past its time limit.

When you see one of these strings, start with the status code, then read the journal for that unit.

### How it fails

Most failures in this chapter come from a few habits, and the twenty items below are the ones that come up most often. Each one gives the symptom and the first thing to check. If you hit one of these, start with the first check listed. Read each item as a question you can ask about your own node.

1. **The unit was edited but still behaves the old way.** Either `daemon-reload` was skipped, the file sits in the wrong directory, or a drop-in overrides it. Check with `systemctl cat`, then run `daemon-reload` and `restart`.
2. **You assumed ordering from `Requires=` or `Wants=`.** Both start in parallel, so add `After=`.
3. **A hard dependency cascades a failure.** A login or the whole node becomes unavailable because an optional service failed. Prefer `Wants=`.
4. **The service works in a shell but not as a unit.** The environment, user, working directory, limits, sandbox (`PrivateTmp`, `ProtectSystem`), SELinux context or `PATH` differ. Reproduce it with `systemd-run --pty -p User=...`, and read `journalctl -xeu`.
5. **`Type=simple` is used for a program that daemonises.** systemd thinks the service died when the parent exits. The service goes inactive even though the daemon runs, and it gets restarted or killed. Use `forking` with `PIDFile=`, or run the program in the foreground.
6. **`Type=forking` is used for a foreground program.** The start hangs until the timeout.
7. **`Restart=always` causes a crash loop.** The loop floods the logs and hits the start limit. Fix the cause, add `RestartSec`, and rely on `OnFailure=`.
8. **The start limit is hit, shown as `start-limit-hit`.** Run `systemctl reset-failed NAME` after you fix the cause, and adjust `StartLimitBurst`.
9. **Shell syntax appears in `ExecStart`.** Pipes, `&&` and redirects fail or behave oddly. Wrap the command in `/bin/sh -c`.
10. **`limits.conf` is ignored.** Set `Limit*=` in the unit, or use `DefaultLimitNOFILE=` in `system.conf`.
11. **`network-online.target` stalls the boot.** The wait-online service is waiting for an unused NIC. Configure it to wait for specific links, or mark those links optional.
12. **An `fstab` mount for an absent device hangs the boot for 90 s.** Use `nofail` and `x-systemd.device-timeout=`.
13. **A timer never fires.** Either the timer was never enabled (only the service was), the `OnCalendar` is invalid (check with `systemd-analyze calendar`), the time zone does not match, or the machine was off without `Persistent=true`.
14. **The journal is lost after a reboot or crash.** This happens with `Storage=auto` when `/var/log/journal` does not exist. Make the journal persistent.
15. **Journal rate limiting hides the key message.** Raise the limits for that unit, or globally.
16. **`KillUserProcesses=yes` kills `tmux` sessions at logout.** Set it to `no`.
17. **The cgroup version or driver does not match.** The runtime uses `cgroupfs` while systemd manages cgroups. You see odd limits and "unknown cgroup" errors. Align both on the systemd driver.
18. **Memory limits on `system.slice` make the OOM killer or reclaim hit `sshd` and `kubelet`.** Use `MemoryLow`, `OOMScoreAdjust`, and cap the workloads instead.
19. **A masked or disabled unit still starts.** A socket or timer started it. Check with `systemctl list-sockets` and `list-timers`, and disable the trigger as well.
20. **`systemctl isolate` disconnects your SSH session.** It stops every unit outside the target, including `sshd` if it is not part of that target.

### Checkpoint questions (20)

<details>
<summary>1. What limitations of System V `init` did `systemd` solve, and how do you identify which `init` system is running as `PID 1`?</summary>

SysV `init` ran shell scripts one after another, and it tracked daemons through fragile PID files and `ps` grepping. It had no dependency-based parallelism, no built-in process supervision and no resource control. `systemd` starts units in parallel across a dependency graph. It tracks every process of a service in its own `cgroup`, activates services on demand from sockets, timers, paths and devices, and captures stdout and stderr in `journald`. To check which init runs as `PID 1`, use `ps -p 1 -o comm=` or `readlink -f /sbin/init`.
</details>

<details>
<summary>2. Name ten `systemd` unit types and the role of each.</summary>

`.service` runs daemons and one-shot commands. `.target` groups units into synchronisation milestones. `.socket` handles network and IPC socket activation. `.mount` and `.automount` manage filesystem mounts. `.timer` covers calendar and monotonic schedules. `.path` watches files and directories with `inotify`. `.slice` is a node in the `cgroup` hierarchy for resource control. `.scope` groups processes created outside systemd, such as user sessions and containers. `.device` represents hardware nodes exposed by `udev`. `.swap` represents swap space.
</details>

<details>
<summary>3. In what order does `systemd` search unit directories, and why must you never edit files in `/usr/lib/systemd/system`?</summary>

From highest to lowest priority, the order is `/etc/systemd/system.control` (`systemctl set-property`), `/run/systemd/transient` (`systemd-run`), `/etc/systemd/system` (administrator units and drop-ins), then `/run/systemd/system` and `/run/systemd/generator`, and finally `/usr/lib/systemd/system` (vendor defaults). Package upgrades overwrite `/usr/lib/systemd/system` without warning. If you write custom units, put them and their `.d/*.conf` drop-ins in `/etc/systemd/system` instead.
</details>

<details>
<summary>4. Contrast `Type=simple`, `Type=exec`, `Type=forking`, `Type=oneshot`, and `Type=notify`.</summary>

`simple` counts as started as soon as systemd forks. `exec` waits until the `execve()` call succeeds. `forking` waits for the initial parent process to exit after it daemonises into the background. `oneshot` waits for the command to finish before dependent units proceed, and it is often paired with `RemainAfterExit=yes`. `notify` waits for the daemon to send `READY=1` over `$NOTIFY_SOCKET` through `sd_notify`.
</details>

<details>
<summary>5. Distinguish `Wants=`, `Requires=`, `Requisite=`, `BindsTo=`, `PartOf=`, and `Conflicts=`.</summary>

`Wants=` pulls in the target unit when this unit starts, but it ignores that unit's failure. This is the recommended default, because failures do not cascade. `Requires=` stops this unit if the dependency fails. `Requisite=` fails at once unless the dependency is already active. `BindsTo=` works like `Requires=`, and it also stops this unit if the dependency disappears at runtime. `PartOf=` passes stops and restarts from the parent unit. `Conflicts=` stops the other unit when this unit starts.
</details>

<details>
<summary>6. Why is `Requires=B.service` alone insufficient to make `A.service` start after `B.service`?</summary>

`Wants=` and `Requires=` only say what must start. Ordering comes from `After=` and `Before=`, which are separate. Without `After=`, systemd starts `A.service` and `B.service` at the same time. You need both `Wants=B.service` (or `Requires=B.service`) and `After=B.service`.
</details>

<details>
<summary>7. What does `systemctl enable` actually do on disk, and how do `enable`, `start`, and `mask` differ?</summary>

`systemctl enable` reads the `[Install]` section, such as `WantedBy=multi-user.target`, and creates a symlink in `/etc/systemd/system/multi-user.target.wants/`, so the unit starts at boot. It does not start the service now unless you pass `--now`. `start` runs the service immediately and does not enable it for boot. `mask` links the unit name in `/etc/systemd/system/` to `/dev/null`, so nothing can start it by hand or through a dependency.
</details>

<details>
<summary>8. What is the difference between `systemctl reload`, `systemctl restart`, and `systemctl daemon-reload`?</summary>

`reload` runs `ExecReload=`, such as `kill -HUP $MAINPID`, so the daemon re-reads its own configuration without dropping connections. `restart` stops the service process and starts it again. `daemon-reload` tells `PID 1` (systemd) to parse the unit files and `/etc/fstab` again from disk, without restarting running services. If you change a running unit, you still need a `restart` to apply it.
</details>

<details>
<summary>9. How do you safely override a vendor unit's `ExecStart=` using a drop-in file?</summary>

Run `sudo systemctl edit NAME`, which creates `/etc/systemd/system/NAME.service.d/override.conf`. Write an empty `ExecStart=` line before the new one, so the list is cleared first:
`[Service]`
`ExecStart=`
`ExecStart=/usr/bin/my-daemon --new-flag`
</details>

<details>
<summary>10. Why do pipes (`|`), redirects (`>`), and `&&` fail inside `ExecStart=`, and how do specifiers `%i`, `%I`, `%n`, and `%H` work?</summary>

`systemd` runs `ExecStart=` directly through `execve()`, not through a shell. Shell operators are therefore passed as literal arguments, unless you wrap the command in `/bin/sh -c '...'`. In a template unit (`name@.service`), `%i` is the escaped instance string, `%I` is the unescaped string, `%n` is the full unit name, and `%H` is the hostname. Use `$$` to pass a literal `$`.
</details>

<details>
<summary>11. How do `systemd` targets differ from SysV runlevels, and what is the difference between `network.target` and `network-online.target`?</summary>

Several `systemd` targets can be active at once, and they form a dependency graph, for example `multi-user.target`, `graphical.target` and `timers.target`. `network.target` only means the low-level network stack has started, so interfaces may not have addresses yet. `network-online.target` waits until `systemd-networkd-wait-online` or `NetworkManager-wait-online` confirms that interfaces are configured and routable.
</details>

<details>
<summary>12. What are the three advantages of socket activation (`.socket`), and how does `Accept=true` differ from `Accept=false`?</summary>

Socket activation gives you three things. It starts rarely used daemons on demand. It allows a parallel boot without explicit `After=` ordering, because PID 1 opens the listening socket at once and queues client connections while the daemon starts. It also allows restarts without dropping the listening socket. `Accept=true` starts a separate `name@<conn>.service` instance for each connection, like `inetd`. `Accept=false` passes the listening socket (`$LISTEN_FDS`) to one persistent daemon.
</details>

<details>
<summary>13. How do `OnCalendar=` and monotonic timers (`OnBootSec=`, `OnUnitActiveSec=`) work, and what do `Persistent=true` and `RandomizedDelaySec=` do?</summary>

`OnCalendar=` fires on wall-clock schedules, such as `Mon..Fri *-*-* 02:30:00`, which you can validate with `systemd-analyze calendar`. Monotonic timers fire relative to boot (`OnBootSec=`) or to the last run (`OnUnitActiveSec=`). `Persistent=true` saves the last trigger time on disk, so a missed run executes at once when a powered-off machine boots. `RandomizedDelaySec=` adds random jitter, which prevents a thundering herd across a fleet.
</details>

<details>
<summary>14. Contrast `CPUWeight=`, `CPUQuota=`, `MemoryLow=`, `MemoryHigh=`, `MemoryMax=`, and `TasksMax=`.</summary>

`CPUWeight=` (`1` to `10000`, default `100`) sets a proportional share of CPU under contention. `CPUQuota=` (for example `200%`, which means two cores) sets a hard CPU ceiling. `MemoryLow=` protects memory from reclamation on a best-effort basis. `MemoryHigh=` throttles the cgroup and forces aggressive reclamation when it is exceeded. `MemoryMax=` triggers the cgroup OOM killer when it is exceeded. `TasksMax=` caps the total number of processes and threads.
</details>

<details>
<summary>15. Why must you never set `MemoryMax=` on `system.slice`, and how do you protect `sshd` and `kubelet` from GPU job OOM storms?</summary>

`system.slice` holds critical host services such as `sshd`, `kubelet`, `containerd`, `slurmd` and `journald`. A `MemoryMax=` there makes the kernel throttle or OOM-kill those daemons. Set `CPUWeight=200` and `MemoryLow=2G` on `system.slice` instead. Set `OOMScoreAdjust=-900` on `sshd` and `kubelet`. Suppose a GPU job exhausts memory without these settings: the OOM killer can then reach the host daemons. Enforce `MemoryMax=` on workload slices, such as `kubepods.slice`, `user-.slice` or Slurm job cgroups.
</details>

<details>
<summary>16. How do you enforce aggregate CPU, memory, and process limits per login user on a shared cluster login node, and why set `KillUserProcesses=no`?</summary>

Create `/etc/systemd/system/user-.slice.d/10-defaults.conf` with `[Slice]` settings `TasksMax=1250`, `CPUQuota=800%` and `MemoryMax=64G`. These apply to every user's `user-UID.slice`, across all of that user's SSH sessions. To override a single user, use `user-1007.slice.d/`. Set `KillUserProcesses=no` in `/etc/systemd/logind.conf`, so that logging out of SSH does not kill a user's detached `tmux`, `screen` or `nohup` processes.
</details>

<details>
<summary>17. What does `Delegate=yes` do in a service unit, and which AI infrastructure daemons require it?</summary>

`Delegate=yes` gives the service ownership of its own `cgroup v2` subtree. The daemon can then create and manage child cgroups without conflicting with `PID 1`'s single-writer rule. `containerd`, `dockerd`, `kubelet` and `slurmd` require it.
</details>

<details>
<summary>18. How do you make `systemd-journald` persistent across reboots, and what is the danger of default rate limiting on GPU nodes?</summary>

Either create `/var/log/journal`, so that `Storage=auto` keeps the journal on disk, or set `Storage=persistent` in `/etc/systemd/journald.conf.d/50-persistent.conf`, together with `SystemMaxUse=10G` and `SystemKeepFree=2G`. Then restart `systemd-journald`. Default rate limiting (`RateLimitIntervalSec=30s`, `RateLimitBurst=10000`) drops lines during a burst and writes "Suppressed N messages". That can discard critical Xid or NCCL crash tracebacks unless you raise the limits.
</details>

<details>
<summary>19. What do `systemd-analyze blame`, `systemd-analyze critical-chain`, `systemd-analyze verify`, and `systemd-analyze security` do?</summary>

`blame` lists units sorted by how long each took to initialise. `critical-chain` prints the tree of time-critical dependencies that delayed the target. `verify` checks unit files for syntax errors, missing executables and dependency cycles. `security` audits a service's sandboxing, such as `ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges=yes` and `DeviceAllow=`, and scores its exposure from `0` to `10`.
</details>

<details>
<summary>20. What do the `systemd` exit status codes `203/EXEC`, `200/CHDIR`, `217/USER`, and `226/NAMESPACE` mean?</summary>

`203/EXEC` means the `ExecStart=` binary could not run. The file may be missing, lack execute permission, sit on a `noexec` mount, lack its `#!` interpreter, or have the wrong CPU architecture. `200/CHDIR` means the `WorkingDirectory=` does not exist. `217/USER` means the `User=` or `Group=` account does not exist. `226/NAMESPACE` means a sandboxing mount-namespace directive, such as `ReadWritePaths=` or `PrivateTmp=`, failed. Suppose the binary is missing: systemd then reports `203/EXEC`.
</details>

## 1.16 Logging, time synchronisation, cron and batch jobs

### 1. System logging

![System logging, searching logs and log rotation](/img/linux-prelims/52a-logging.jpg)

*Figure: syslog/rsyslog, /var/log, searching logs and logrotate.*

It is three in the morning and a node has started misbehaving. The first thing you want to know is what it logged. Most programs report what they are doing to a system logger, and on Linux that has traditionally been the syslog service. A program calls `syslog()`, or it writes to `/dev/log`, which is a Unix datagram socket. The syslog daemon then sorts each message and sends it to files, the console, logged-in users, a database or another machine.

On a systemd system, journald receives these messages. It also collects the standard output and standard error of every service, along with kernel messages, and stores all of it in a structured binary journal. A traditional daemon such as rsyslog may run alongside it. On some Fedora and RHEL-family defaults, journald is the only logger. Applications may also skip the whole arrangement and write their own files, as databases, web servers, Slurm, Kubernetes components and vendor daemons do.

The traditional daemon is `syslogd`. On most contemporary systems journald does most of the work, so this section concentrates on the journal while still covering the older syslog tools.

A syslog line looks like this:

```text
Aug 19 17:59:48 duplex sshd[484]: Server listening on 0.0.0.0 port 22.
```

Each line holds four things: a timestamp, the host, the program with its PID, and the message. Behind the visible text, every message also carries a facility, which names the category of the sender, and a severity, which gives its urgency. The two together form the priority.

Severity tells you how urgent a message is. Read the table from top to bottom and notice the direction: 0 is the most urgent level, and 7 is the least urgent. A smaller number therefore means a message that matters more.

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

The facility list is fixed. It holds `kern`, `user`, `mail`, `daemon`, `auth`/`authpriv`, `syslog`, `lpr`, `news`, `uucp`, `cron` and `ftp`, plus `local0` to `local7`, which are free for your own applications. The list is hard-wired, it cannot be extended, and parts of it are obsolete, such as `uucp`. That is one reason many applications now log structured JSON through other channels.

One naming habit causes endless confusion. In the journal, severity is called priority, which you will see as the field `PRIORITY=` and the filter `journalctl -p`. The syslog protocol itself is described in RFC 3164, the original, and RFC 5424, the current version with optional structured data. Real senders vary, though.

#### Checking what your machine runs

Before you change a single setting, find out which logger is running and where its files go. The commands below answer both questions.

```bash
ps -p 1 -o comm=                         # systemd?
systemctl is-active systemd-journald rsyslog syslog-ng 2>/dev/null
ls /etc/rsyslog.conf /etc/rsyslog.d /etc/syslog-ng 2>/dev/null
ls -l /var/log | head -30                # classic files: syslog/messages, auth.log/secure, kern.log, cron, dmesg, wtmp, btmp, lastlog
ls -ld /var/log/journal                  # does the journal persist?
journalctl --disk-usage
```

The usual files tell you a lot by their names. `syslog` or `messages` holds general messages, and `auth.log` or `secure` holds logins and `sudo`. You will also meet `kern.log`, `cron`, `dmesg`, `boot.log`, `apt/`, `dnf.log`, and `audit/audit.log` from auditd. Service subdirectories such as `nginx/` and `slurm/` hold their own logs.

Three login records are binary, so do not read them with `cat`. `wtmp` is the record behind `last`, `btmp` is the record behind `lastb`, which shows failed logins, and `lastlog` is the record behind `lastlog`. Dedicated tools read them. The journal itself lives in `/var/log/journal/`.

#### Journal versus syslog

The journal and syslog store messages in very different ways, so compare them before you pick a design. The table sets them side by side.

| | journald | rsyslog / syslog-ng |
|---|---|---|
| Storage | Binary, indexed, structured fields, per-boot | Plain text files |
| Scope | One machine, rich queries (`journalctl`) | Strong at **aggregation across machines** and many output formats (files, databases, Kafka, Elasticsearch) |
| Captures | Service stdout/stderr, syslog, kernel, audit | Syslog protocol sources (plus journal via `imjournal`) |
| Rotation | Self-managed by size/age | `logrotate` |

Most hosts run journald as the collector, and there are two common ways to build on it. You can keep journald alone, query it with `journalctl`, and ship logs with an agent. Or you can forward to rsyslog when you need text files and network forwarding, using `ForwardToSyslog=yes` or rsyslog's `imjournal`. Pick one forwarding path only, or every message will appear twice.

Beyond a single host there is no single standard. Aggregation, storage, sender authentication and structured data all vary from site to site. The model has changed too. It used to be an administrator reading a file; now it is an analytics pipeline that searches and alerts on structured data.

Before you forward anything, pick one collector path for each host.

### 2. Searching and monitoring logs

A job slows down, or a node drops out of the cluster, and you need the right slice of the journal quickly. The full set of options is in chapter 1.15, section 12, so this section sticks to the questions you ask most often. The table pairs each question with the filter that answers it.

| Question | Command |
|---|---|
| Last four hours | `journalctl -S -4h` (or `--since`); `-U`/`--until` for the end |
| Since a date/time | `journalctl -S 06:00:00`, `-S 2025-06-01`, `-S '2025-06-01 14:30:00'` |
| One unit | `journalctl -u slurmd`, `journalctl -u 'nvidia-*'`; list known units `journalctl -F _SYSTEMD_UNIT` |
| This/previous boot | `journalctl -b`, `-b -1`, `--list-boots`; did the last shutdown finish cleanly? `journalctl -r -b -1` and check for "Journal stopped" |
| Kernel messages | `journalctl -k [-b -1]` |
| Severity | `journalctl -p err`, `-p warning..err` (0 most severe to 7) |
| Text | `journalctl -g 'kernel.*memory'` (regular expression; needs a build with PCRE; shows only matching lines: then take the timestamp and use `-S` to see the surrounding messages) |
| By field | `journalctl _PID=8792`, `_UID=1000`, `_COMM=python`, `_SYSTEMD_UNIT=x.service`, `SYSLOG_IDENTIFIER=gpu-health`; list field names `journalctl -N`; values `journalctl -F FIELD` |
| Follow live | `journalctl -f` (`-fu UNIT`) |
| Machine-readable | `journalctl -o json` / `json-pretty`; `-o cat` message only |

One detail is easy to miss. `-S` accepts a relative time such as `-4h`, or an absolute one such as a date. Use `-p` to filter by severity, where 0 is the most severe and 7 the least.

Boot filters deserve a habit of their own, because they answer a different question. `journalctl -b` shows the current boot, from its start until now. Add an offset such as `-1` to step back to the previous boot, and run `journalctl --list-boots` to see the boot IDs with their time ranges. The `-k` option then shows kernel messages, with or without a particular boot selected.

```bash
$ journalctl --list-boots
-1 e598bd09e5c046838012ba61075dccbb Fri 2019-03-22 17:20:01 EDT—Fri 2019-04-12 08:13:52 EDT
0 5696e69b1c0b42d58b9c57c31d8c89cc Fri 2019-04-12 08:15:39 EDT—Fri 2019-08-02 19:17:01 EDT
```

Trusted fields begin with an underscore, such as `_SYSTEMD_UNIT`, `_PID`, `_UID` and `_HOSTNAME`. The client cannot forge them, because journald adds them from kernel-verified credentials. Fields without an underscore, such as `MESSAGE`, `SYSLOG_IDENTIFIER` and `PRIORITY`, come from the sender, so treat them as the sender's claim rather than as fact.

Reading the full journal needs root, or membership in `adm` or `systemd-journal`. For text logs, the classic tools still apply. Use `grep`, `less +F` and `tail -F`, which follows the file through rotation, plus `zgrep` for rotated `.gz` files. `awk` helps with fields, and `sort | uniq -c | sort -rn` counts messages by type.

`tail -f` is fine for watching one service while you debug, but it is not monitoring. A person watching a stream will miss things.

On a GPU node, a few reading habits repay the effort. Filter kernel messages for hardware and driver faults with `journalctl -k | grep -iE 'xid|nvrm|nvidia|mce|edac|nvme|pcie|aer|oom|segfault|tainted|call trace'`. Check the errors of the last boot with `journalctl -b -p err`. Look at the scheduler and its Munge daemon with `journalctl -u slurmd -u munge --since -2h`. Search for memory kills with `grep -E 'Out of memory|oom-kill' /var/log/kern.log`. Check login history with `last -x`, and failed attempts with `lastb | head`. Finally, find failed SSH logins with `journalctl _COMM=sshd -g 'Failed'`.

Before you go hunting, pick the unit and the time window first, then add the severity.

### 3. Rotating logs

Text logs grow without limit, so something has to trim them, and that job falls to log rotation. Rotation splits a log into a series of chunks. On a typical host you might find `auth.log` as the current file, with `auth.log.1`, `.2.gz` and `.3.gz` behind it. Deleting the oldest lines from the front of a file is impractical, so rotation renames files instead. It deletes the oldest file, shifts each number up, renames the current file to `.1`, and creates a fresh empty file.

Distributions run `logrotate` once a day, either from a cron job or from a systemd timer called `logrotate.timer`. The global settings live in `/etc/logrotate.conf`, and each package adds its own file in `/etc/logrotate.d/`. Here is an example for Slurm logs:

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

A handful of options come up again and again. `daily`, `weekly` and `monthly` set the schedule. `size 500M` or `maxsize` rotates by size, `rotate N` keeps N old copies, and `maxage N` limits how old a kept file may be.

Two options matter most for daemons. `copytruncate` copies the log and then truncates the original in place, which suits programs that cannot reopen their log, though it may lose lines in the copy window. `postrotate` ... `endscript` runs a command after rotation, and that command typically tells the daemon to reopen its log.

The rest are simpler. `compress` and `delaycompress` control gzip, `dateext` swaps the numbers for a date suffix, `create mode user group` sets the new file's permissions and owner, and `su user group` rotates as that user.

Test a config before you trust it. `sudo logrotate -d /etc/logrotate.d/slurm` runs a dry run in debug mode, and `sudo logrotate -f /etc/logrotate.conf` forces a rotation now. The state is kept in `/var/lib/logrotate/status`.

The subtle part is how rotation interacts with open files. A process that holds a log open keeps writing to the same inode, even after the file has been renamed, because Linux tracks the open file rather than its name. Messages written after the rename therefore land in `auth.log.1` until the process reopens its log.

If the daemon is told to reopen, with SIGHUP or `copytruncate`, writing continues into the new file. If the file is renamed before the program next opens it, `open()` simply creates a fresh file. A process that never reopens after the log is deleted leaves a large deleted-but-open file that still uses disk space. Find it with `lsof +L1`, covered in chapter 1.12. This is the standard "disk full, though the logs were rotated" bug.

The journal needs no logrotate at all. journald trims itself with limits on size, free space and age: `SystemMaxUse=`, `SystemKeepFree=` and `MaxRetentionSec=`. You can also run `journalctl --vacuum-size=2G` or `--vacuum-time=14d` by hand, as chapter 1.15 explains.

Container runtimes have their own rotation. Docker uses `max-size` and `max-file`, while containerd and the kubelet use `containerLogMaxSize` and `containerLogMaxFiles`. Unrotated container JSON logs are a classic reason a node's `/var` fills up.

Before you ship a new daemon, check whether it can reopen its log, because that decides which rotation method you need.

### 5. Final notes on logging

A log line is only useful if someone, or something, can read it later without asking you what it means. Treat logging as a pipeline, not as a file on a disk. Standardise formats where you can, using JSON lines with a consistent schema. Keep time in UTC, and put a request or job ID in every message. Avoid multi-line stack traces, because they break line-based shippers, and use the shipper's multiline parser if you must log them. Never rely on a human tailing a file. Finally, remember the trust model: the sender's claim about who it is can be false unless the transport authenticates it.

Trust is the last piece, and the oldest version of it was no trust at all. The original syslog had no authentication to speak of. A server simply believed the machine or program it heard from. Logs also travelled without encryption, which left them open to snooping on networks with strict security needs.

Contemporary syslog servers offer encryption for each message and authentication for the machine where it originates. Individual applications are less clear. How can you be sure that the program calling itself your web server really is the web server? Ask that question before you trust a log line.

Before you ship a log, check that a machine can parse each line without help from a person.

### 6. Time

![Time on Linux, NTP/chrony and cron](/img/linux-prelims/51a-time-cron.jpg)

*Figure: system vs hardware clock, chrony, timedatectl, cron syntax and cron vs timers.*

Two nodes disagree about the time by a few minutes, and jobs that land on the wrong one are rejected by authentication. Nothing looks broken on either machine, and nothing points at the clock. This section is about why that happens and how to stop it.

A Unix machine needs accurate time, and more of the system depends on it than most people expect. Authentication tokens from Munge, Kerberos, JWT and TLS compare timestamps. So do file timestamps used by `make`, `rsync` and backups. Logs, distributed databases and schedulers depend on time as well. When two machines disagree about the time, any of these can fail.

#### The clocks

The system clock is kept by the kernel. It counts seconds, plus nanoseconds, since 1970-01-01 00:00:00 UTC, a moment called the epoch. Run `date +%s` to see the count. Programs turn that number into local time. The kernel clock has no time zones and no daylight saving, which is why servers should run in UTC.

The hardware clock, or real-time clock, shortened to RTC, is a battery-backed chip that keeps time while the machine is off. The kernel reads it at boot to set the system clock. `hwclock` reads and writes it: `hwclock --systohc` copies system time to the RTC, and `hwclock --hctosys` does the reverse. Keep the RTC in UTC with `timedatectl set-local-rtc 0`, which avoids zone and daylight-saving confusion. Dual-boot systems with Windows expect local time, and that is one reason to change the Windows setting instead.

Both clocks drift. The kernel clock can drift by seconds per day on bad hardware, so a machine that runs for months must be disciplined by a time protocol. Do not keep fixing drift by hand with `date -s` or `hwclock`, because a clock that jumps backward can lose or mangle time-based events.

You could run `adjtimex` to update the system clock smoothly from the RTC, as *How Linux Works* Section 7.5.1 describes. In practice, a network time daemon is the better choice. It slews the clock for small errors, which means speeding it up or slowing it down slightly, and it steps the clock only for large ones.

Three clocks matter to a programmer. `CLOCK_REALTIME` is wall time, and it jumps when someone sets it. `CLOCK_MONOTONIC` never jumps back, so use it to measure durations. `CLOCK_TAI` is the third. Software that measures elapsed time must use the monotonic clock. Leap seconds are handled either by smearing, as Google and many cloud providers do, or by stepping. Fleets should not mix servers that smear with servers that do not.

#### Time zones

The zone comes from `/etc/localtime`, which is a link to, or a copy of, a binary file under `/usr/share/zoneinfo/`. That directory holds the IANA tz database, with names such as `UTC`, `America/New_York` and `Asia/Kolkata`. Set the zone with `timedatectl set-timezone UTC`, or with `ln -sf /usr/share/zoneinfo/UTC /etc/localtime`, and list the available names with `timedatectl list-timezones`.

For a single shell or command, set the `TZ` variable instead, as in `TZ=Asia/Kolkata date` or `export TZ=UTC`. Cron and systemd timers read their schedules in the zone they run in, and timers accept an explicit zone in `OnCalendar`. Daylight-saving changes can make cron jobs run twice, or not at all, in some regions. That is one more reason to run servers in UTC.

The kernel stores a single count, and user-space programs convert it into a readable time. They apply the local zone and handle daylight saving, along with any other odd local rules. The zone comes from `/etc/localtime`, which is a binary file, so do not try to read it.

Zone files live in `/usr/share/zoneinfo`, which holds many zones and aliases. Copy one of those files to `/etc/localtime`, link to one, or use your distribution's tool. The `tzselect` command can help you find the right name. To try a zone in one shell, set the `TZ` variable. To use it for a single command, put `TZ` in front of that command.

```bash
$ export TZ=US/Central
$ date
$ TZ=US/Central date
```

These commands show and set the clock, the zone and the RTC.

```bash
date; date -u; date +%s; date -d @1700000000
timedatectl                       # local time, UTC, RTC time, zone, "System clock synchronized: yes", "NTP service: active"
timedatectl set-timezone UTC; timedatectl set-ntp true
sudo hwclock --show; sudo hwclock --systohc --utc
```

Read the `timedatectl` output first, because it answers most of the questions in one screen. It shows local time, UTC, the RTC time, the zone, and whether the system clock is synchronised and NTP is active.

#### Network time: NTP

NTP, the Network Time Protocol, synchronises a machine to a hierarchy of time servers. Servers are ranked by stratum, which is their distance from a trusted clock. Stratum 0 holds the reference clocks, such as GPS or atomic clocks. Stratum 1 servers connect to those clocks, stratum 2 servers synchronise to stratum 1, and so on. An NTP client measures several servers, filters out the bad ones, and steers the local clock. On Linux, you can choose from several implementations.

| Implementation | Notes |
|---|---|
| **`chrony`** (`chronyd`, `chronyc`) | The current recommended full NTP client/server; default on RHEL-family; handles intermittent connectivity, VMs (and hypervisor clocks), fast convergence, hardware timestamping, leap-second smearing, acts as a server for a cluster |
| **`systemd-timesyncd`** | A small SNTP client in systemd, default on Ubuntu desktops/servers (cloud images often use chrony); fine for a single host that just needs roughly correct time; not a server; limited diagnostics |
| **`ntpd`** (reference NTP daemon) | The classic; being replaced by chrony/ntpsec in distributions |
| **PTP** (`linuxptp`: `ptp4l`, `phc2sys`) | Precision Time Protocol, sub-microsecond with hardware timestamping NICs and PTP-aware switches; used for trading, telecom, some HPC/AI fabrics needing tight synchronisation and by clouds that expose PTP hardware clocks to VMs (`/dev/ptp*`) |

Use exactly one time service on each host, and disable the others. Before you install chrony, for example, run `systemctl disable --now systemd-timesyncd`.

The chrony configuration file is `/etc/chrony/chrony.conf` on Debian and Ubuntu, and `/etc/chrony.conf` on RHEL. Here is a configuration with comments:

```text
# upstream sources: a pool or specific servers; 'iburst' speeds up the first sync
pool 2.pool.ntp.org iburst maxsources 4
server time.internal.example.com iburst prefer
# allow a big step at startup (first 3 updates if offset > 1 s) instead of slewing for hours
makestep 1.0 3
# keep the RTC in sync
rtcsync
# remember drift
driftfile /var/lib/chrony/drift
# serve time to the cluster (on the head/management node)
allow 10.0.0.0/16
# act as a time server even if upstream is lost (isolated cluster): stratum 10 local reference
local stratum 10 orphan
# logging
logdir /var/log/chrony
```

The `makestep` line allows a large step only in the first three updates after startup. After that, every correction slews, which means the clock is nudged rather than jumped.

On a cluster, the standard layout has two tiers. Management, or head, nodes synchronise with the site's NTP servers or with the internet. Compute nodes point only at the head nodes, so a cluster with no outside connectivity still has consistent time. When upstream is lost, the head node uses `local stratum` or an `orphan` setting to keep serving time. Compute nodes then need only one directive, `server head iburst`.

For diskless boot, put the NTP address in DHCP option 42, as chapter 1.14 explains. In clouds, prefer the provider's internal time source, such as `169.254.169.123` on AWS or `metadata.google.internal` on GCP. These work without Internet access, and they smear leap seconds consistently.

These commands check whether chrony is working.

```bash
chronyc tracking                  # offset from true time, frequency error, stratum, last update, leap status
chronyc sources -v                # servers: '^*' = current best, '^+' = acceptable, '^-' excluded, '^?' unreachable; Reach octal (377 = last 8 polls ok)
chronyc sourcestats; chronyc activity
chronyc makestep                  # force an immediate step now (use sparingly)
chronyc clients                   # on a server: who is asking
timedatectl timesync-status       # for systemd-timesyncd
journalctl -u chrony -u chronyd --since -1h
```

Read `chronyc tracking` first. Its `System time` line gives the current offset, in the form `System time : 0.000012345 seconds fast of NTP time`. On a LAN, an offset of microseconds to low milliseconds is good. Watch `Last offset`, `RMS offset` and `Frequency`, which shows the drift in ppm, and confirm that `Leap status: Normal`. A `Stratum` of 16, or the words "Not synchronised", means no usable source exists.

Time problems show up in clusters in a few recurring ways.

- Munge credentials have a short lifetime, five minutes by default. A node whose clock differs by more than that TTL rejects them. Slurm daemons then report "Invalid credential" or "Credential expired", which look like network or key problems. Check `date` and `chronyc tracking` on both ends before you touch either.
- Kerberos tolerates five minutes of skew by default. TLS certificates show as "not yet valid" or "expired" when the clock is wrong. `kubeadm` joins, etcd and leases fail once the skew grows large.
- Correlating logs across nodes needs sub-second agreement. You can trace a hung training job through the logs of 64 nodes only if their clocks agree. When clocks differ by seconds, the logs cannot be lined up at all.
- On a VM, the guest clock may jump after a live migration, a suspend and resume, or a paused instance. Chrony with `makestep` handles this, together with the hypervisor's paravirtual clock, `kvm-clock` or `ptp_kvm`. Check the clock source with `cat /sys/devices/system/clocksource/clocksource0/current_clocksource`.
- Running `makestep` during a job steps time under software that is still running. Set `makestep 1.0 3` instead, which acts only early at boot, so later corrections slew.
- A firewall that blocks UDP 123 shows `Reach 0` in `chronyc sources`.
- GPU timestamps from `nvprof` or Nsight come from their own clocks. To align GPU traces across nodes, you still need synchronised host clocks. For microsecond alignment, use PTP.

Before you debug a Slurm or authentication failure, check the clock on both ends.

### 7. Scheduling recurring tasks: cron

You inherit a node that runs a dozen unattended jobs, and the only documentation is the crontab itself. cron is the classic periodic scheduler, and it is old enough to be present on almost every Unix system you will meet. The `crond` daemon wakes every minute and runs jobs from crontab files. Each job is a command with five time fields in front of it:

```text
# minute  hour  day-of-month  month  day-of-week   command
  15      09    *             *      *             /home/juser/bin/spmake
```

Read the five fields from left to right, because each one accepts a narrow range of values. The table lists them.

| Field | Range |
|---|---|
| minute | 0-59 |
| hour | 0-23 |
| day of month | 1-31 |
| month | 1-12 (or `jan`..`dec`) |
| day of week | 0-7 (0 and 7 are Sunday; or `sun`..`sat`) |

A `*` matches every value. A list such as `5,14` matches both values, `1-5` is a range, and `*/15` is a step, meaning every 15. The shortcuts save typing: `@reboot`, `@hourly`, `@daily`, `@weekly`, `@monthly` and `@yearly`.

One trap catches almost everyone. If both day-of-month and day-of-week are restricted, meaning neither is `*`, the job runs when either field matches. That is a logical OR, so the schedule fires more often than people expect. A few examples show how this works. `*/10 * * * *` runs every ten minutes. `0 3 * * 1-5` runs at 03:00 on weekdays. `30 2 1 * *` runs at 02:30 on the first of each month. `@reboot /usr/local/bin/start-agent` runs at boot.

#### Where crontabs live

- User crontabs live in `/var/spool/cron/crontabs/` on Debian and in `/var/spool/cron/` on RHEL. Edit them only with `crontab -e`, which checks the syntax, and list them with `crontab -l`. Be careful with `crontab -r`, which removes the crontab with no confirmation. It sits right next to `-e` on the keyboard, which makes it a famous trap. Root can use `-u user`. These files have no user field.
- System crontabs are `/etc/crontab` and the files in `/etc/cron.d/`. They carry an extra sixth field, the user, as in `42 6 * * * root /usr/local/bin/cleansystem >/dev/null 2>&1`. Packages drop their own files into `/etc/cron.d/`. Scripts in `/etc/cron.hourly`, `/etc/cron.daily`, `/etc/cron.weekly` and `/etc/cron.monthly` are run by `run-parts` at those intervals. On Debian, the names must not contain dots or tildes, and the scripts must be executable. `anacron` runs these jobs on machines that are not always on, and it catches up on any job missed while the machine was off.
- Access control uses `/etc/cron.allow` and `/etc/cron.deny`.

#### Cron's environment (the cause of most "works in my shell" failures)

Cron runs commands with a minimal environment, and this is the single biggest cause of a job that works in your terminal but fails on schedule. It sets only `HOME`, `LOGNAME`, `SHELL=/bin/sh` and `PATH=/usr/bin:/bin`. It does not run login startup files, and it gives the job no terminal. The working directory is the user's home.

Work around this in your crontab and in your scripts. Use absolute paths for commands and files. Set `PATH=` and `SHELL=/bin/bash` at the top of the crontab when you need them. Source the environment you need explicitly in your script, such as with `. /etc/profile.d/...`. Avoid `~` and aliases. Remember that `%` is special in the command field, so escape it as `\%`, as in `date +\%F`.

Output goes to the owner by mail if a mailer exists. Otherwise it is discarded. Redirect it yourself with `>> /var/log/job.log 2>&1`, or send it to the journal with `| logger -t myjob`. Set `MAILTO=` to send mail elsewhere or to turn it off. Cron logs each job's start and failure to syslog or the journal, so `journalctl -u cron`, `grep CRON /var/log/syslog`, or `/var/log/cron` on RHEL will show you what happened.

#### Making cron jobs safe

This file shows a safe pattern you can copy. It sets the shell and the path, turns off mail, and wraps the job in two guards.

```bash
# /etc/cron.d/gpu-health
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
MAILTO=""
*/5 * * * * root flock -n /run/lock/gpu-health.lock timeout 120 /usr/local/bin/gpu-health.sh 2>&1 | logger -t gpu-health
```

- `flock -n` prevents overlapping runs. Without it, a slow run and the next trigger would simply pile up.
- `timeout` kills a hang. A script stuck on a dead NFS mount keeps accumulating processes until the node falls over.
- Randomise the start on a fleet. Use `sleep $((RANDOM % 300)); cmd`, or `RandomizedDelaySec` in timers, so hundreds of nodes do not all hit the same API or filesystem at `:00`.
- Log to the journal or a file, and alert on failure. Cron hides exit codes unless you capture them. A heartbeat, or dead-man's-switch check, such as `curl -fsS https://healthcheck/ping` at the end of a successful run, catches jobs that silently stopped.
- Make jobs idempotent, as chapter 1.9 describes, so they tolerate re-runs and missed runs.

When a cron job does not run, work through a short checklist, in order. First, is `crond` running? Check `systemctl status cron` or `crond`. Next, did the crontab install without a syntax error? Check `crontab -l`. A missing trailing newline in an `/etc/cron.d` file breaks it, and so do wrong permissions or ownership. System files must be owned by root, and they must not be writable by group or world. On Debian, a file name with a dot in `/etc/cron.d` is ignored. Then check the time and zone with `date`, and read what cron logged with `journalctl -u cron --since -1h`.

Next, run the command exactly as cron does: `env -i HOME=$HOME SHELL=/bin/sh PATH=/usr/bin:/bin sh -c 'command'`. Ask yourself whether the command needs a terminal or an environment variable. Finally, check whether the user's account is locked, through PAM `pam_nologin`, an expired password, or `/etc/cron.deny`.

Before you schedule a job, make sure it is safe to run twice.

### 9. cron versus systemd timers (*How Linux Works* Section 7.6.4)

Your node image ships a nightly trim job, and someone on the team asks why it is a systemd timer and not a cron line. The `cron` utility is one of the oldest parts of a Unix or Linux system. It predates Linux itself, and its configuration format has barely changed in decades. A tool that familiar stays everywhere.

Still, systemd timer units, covered in chapter 1.15, section 9, solve several old cron headaches. Both schedule recurring jobs, and each has clear strengths. Compare them in the table before you pick one.

| | cron | systemd timers |
|---|---|---|
| Configuration | One line; universal, simple, familiar | Two unit files (timer + service) |
| Tracking | Child of `crond`; output by mail/redirect | Own cgroup; status, `journalctl -u`; resource limits and sandboxing; start/finish records |
| Dependencies | None | Full systemd ordering (`After=network-online`, mount checks) |
| Missed runs | `anacron` for daily/weekly/monthly | `Persistent=true` |
| Spreading load | Manual `sleep` | `RandomizedDelaySec=`, `AccuracySec=` |
| Overlap | Manual `flock` | A running `oneshot` service is not started twice |
| Times | 5-field cron syntax | `OnCalendar` plus monotonic (`OnBootSec`, `OnUnitActiveSec`) |
| User self-service | Easy `crontab -e` | `systemctl --user` (needs lingering) |
| Portability | Everywhere | systemd systems only |

A practical rule covers most cases. Use timers for fleet maintenance that you ship in an image or with configuration management: trimming, health snapshots, cleaning and certificates. Use cron for quick user jobs, third-party jobs and compatibility cases. Whichever you choose, know where the jobs live: `crontab -l -u root`, `/etc/cron*`, `systemctl list-timers --all`, and `ls /etc/systemd/system/*.timer`.

Before you add a recurring job, pick the mechanism that matches where the job will run.

### How it fails

Most of these failures show up as a symptom long before anyone suspects the cause. Each item below names a failure and its fix.

1. Disk fills up from logs. Unrotated application or container logs, a missing `copytruncate`, a deleted but open log, or an unbounded journal can each cause it. Set limits and rotation everywhere, and consider a separate `/var/log` filesystem or a quota.
2. Logs are lost on reboot when the journal lives only in memory. Use persistent storage, and ship logs off the node.
3. Messages go missing when journald or rsyslog rate limits drop a burst, when UDP syslog drops packets, or when a forwarder dies. Use reliable transport and queues, and raise the limits.
4. Messages appear twice when journald forwards to rsyslog, which also reads the journal. Pick one path.
5. Timestamps look wrong, or logs arrive out of order, after clock skew or mixed time zones. Use UTC and NTP.
6. The clock is wrong after boot, which can follow a dead RTC battery or a VM resume. Use `makestep`, `hwclock --systohc`, and `chrony-wait`.
7. Two time daemons fight each other, such as `timesyncd` with `chronyd` or `ntpd`. Disable all but one.
8. Slurm, Munge or Kerberos authentication fails, then recovers when the time is corrected. Check the time first.
9. A cron job never runs, runs but fails, or runs twice, or never, at a daylight-saving change. The causes include syntax, permissions, a name with a dot in `cron.d`, a stopped daemon, a wrong user or zone, and the environment. Relative paths, an unescaped `%`, and the lack of a terminal cause failures too.
10. Overlapping cron runs pile up when there is no lock and a dependency hangs. Use `flock` and `timeout`.
11. A thousand nodes hit the same service at `:00`. Randomise the start times.
12. `crontab -r` instead of `-e` wipes a crontab. Keep crontabs in version control, or use `/etc/cron.d`.
13. `at` jobs fail silently, because the environment is captured at submission and the output is mailed. Redirect the output.
14. Logs contain secrets or personal data and are widely readable. Scrub them, restrict access and keep retention minimal.
15. A log rotation signal kills the daemon when `SIGHUP` is not handled. Use `copytruncate` or the daemon's own reopen command.

Before you go live, check each of these failures against your own cluster.

### Checkpoint questions (20)

<details>
<summary>1. What are syslog facility and severity, and what are the eight severity levels from `0` to `7`?</summary>

The facility names the subsystem that produced the message, such as `kern`, `user`, `mail`, `daemon`, `auth`/`authpriv`, `cron`, or `local0`–`local7`. The severity shows how urgent the message is, from `0` for the highest to `7` for the lowest. The eight levels are `0` `emerg`, `1` `alert`, `2` `crit`, `3` `err`, `4` `warning`, `5` `notice`, `6` `info` and `7` `debug`.
</details>

<details>
<summary>2. How do processes submit messages to the local system logger, and how do you test logging from a shell script?</summary>

A program calls the C library's `syslog()` function, which writes datagrams to the Unix domain socket `/dev/log`. `systemd-journald` listens on that socket, and rsyslog can pick the messages up through `imuxsock` or `imjournal`. From a shell script or the command line, run `logger -p local3.warning -t gpu-health "XID 79 on GPU 3"`.
</details>

<details>
<summary>3. In `/etc/rsyslog.conf`, what do `mail.err`, `*.*;auth,authpriv.none`, `-/var/log/syslog`, and `@@logs.example.com:514` mean?</summary>

`mail.err` matches `mail` messages at `err` (`3`) and at the more severe levels `crit`, `alert` and `emerg`. `*.*;auth,authpriv.none` matches every facility except `auth` and `authpriv`. The leading `-` in `-/var/log/syslog` turns off the synchronous `fsync()` after every line. `@@` forwards over TCP to port `514`, while a single `@` uses UDP, which can lose messages.
</details>

<details>
<summary>4. What is the difference between trusted (`_PID`, `_UID`, `_SYSTEMD_UNIT`) and untrusted (`MESSAGE`, `SYSLOG_IDENTIFIER`) fields in `systemd-journald`?</summary>

Trusted fields begin with an underscore, such as `_PID`, `_UID`, `_GID`, `_COMM`, `_EXE` and `_SYSTEMD_UNIT`. `journald` attaches them from kernel-verified socket credentials, read with `SO_PEERCRED`, so the logging process cannot forge them. Untrusted fields have no underscore, such as `MESSAGE` and `SYSLOG_IDENTIFIER`, and the client supplies them.
</details>

<details>
<summary>5. Give `journalctl` commands for: (a) the last 4 hours of `slurmd`, (b) errors from the previous boot, (c) kernel messages matching `xid|nvrm`, and (d) binary login records (`wtmp`, `btmp`, `lastlog`).</summary>

(a) `journalctl -u slurmd -S -4h`. (b) `journalctl -b -1 -p err`. (c) `journalctl -k -g 'xid|nvrm'`. (d) The files `/var/log/wtmp`, `/var/log/btmp` and `/var/log/lastlog` are binary login databases. You read them with `last`, with `lastb` for failed logins, and with `lastlog`, not with `journalctl` or `cat`.
</details>

<details>
<summary>6. How does `logrotate` rotate a log file, and why does a daemon keep writing into `app.log.1` unless signaled or configured with `copytruncate`?</summary>

`logrotate` shifts the old numbered files up, renames `app.log` to `app.log.1`, and creates a fresh `app.log` with a new inode. Linux open file descriptors point to the inode, not the filename. So a running daemon keeps writing to `app.log.1` until `postrotate` sends `SIGHUP`. The other option is `copytruncate`, which copies `app.log` and truncates the original inode in place.
</details>

<details>
<summary>7. What do `delaycompress`, `missingok`, `notifempty`, and `sharedscripts` do in a `/etc/logrotate.d/` config?</summary>

`delaycompress` waits to compress `.1` until the next rotation, which gives processes time to close the old file. `missingok` ignores a missing log without raising an error. `notifempty` skips rotation when the file is empty, at 0 bytes. `sharedscripts` runs the `postrotate` script once for the whole wildcard match, such as `*.log`, rather than once per file.
</details>

<details>
<summary>8. What happens if `logrotate` deletes an old log file that a process still holds open without ever reopening?</summary>

The directory entry is removed, but the kernel cannot free the data blocks until the open file descriptor is closed. So `df -h` shows the disk full while `du -sh /var/log` shows little space used. Find the process with `sudo lsof +L1`, then restart it or signal it.
</details>

<details>
<summary>9. What five categories of logs must be shipped off-node to a central store on a production GPU cluster?</summary>

There are five categories. First, kernel ring buffer hardware and driver events, such as `Xid`, `NVRM`, PCIe `AER`, `MCE` and `EDAC` ECC errors, `OOM` kills and NVMe resets. Second, NVIDIA infrastructure daemons, such as `nvidia-fabricmanager`, `nvidia-persistenced` and `dcgm`. Third, scheduler and container runtime daemons, such as `slurmd`, `munge`, `containerd` and `kubelet`. Fourth, authentication and audit logs from `sshd`, `sudo` and `auditd`. Fifth, the out-of-band BMC System Event Logs, `SEL`.
</details>

<details>
<summary>10. What is the difference between the Linux kernel's system clock (`CLOCK_REALTIME` vs `CLOCK_MONOTONIC`) and the hardware RTC (`hwclock`)?</summary>

The kernel system clock counts seconds and nanoseconds in UTC since `1970-01-01 00:00:00 UTC`. `CLOCK_REALTIME` is wall-clock time, and it can step or slew. `CLOCK_MONOTONIC` counts forward from boot and never jumps back, so it measures elapsed intervals. The hardware Real-Time Clock, `RTC`, is a battery-backed chip on the motherboard. The kernel reads it at boot, and you can inspect or update it with `sudo hwclock --show` and `sudo hwclock --systohc --utc`.
</details>

<details>
<summary>11. Why should all cluster servers keep both `/etc/localtime` and the RTC in `UTC`?</summary>

Running in UTC removes daylight-saving-time (`DST`) jumps, which can make cron jobs run twice or be skipped. It also means log timestamps across clusters and containers line up without time zone conversion errors. Set the zone with `timedatectl set-timezone UTC`, and set the RTC with `timedatectl set-local-rtc 0`.
</details>

<details>
<summary>12. Why do NTP daemons slew the clock rather than stepping it during normal operation, and what does `makestep 1.0 3` in `chrony.conf` do?</summary>

Stepping the clock backward breaks timers, distributed locks, database transactions and `make` builds. Normally `chronyd` slews the clock by adjusting the kernel tick frequency through `adjtimex`. `makestep 1.0 3` lets `chronyd` step the clock at once, but only during the first `3` clock updates after startup, and only when the offset exceeds `1.0` second.
</details>

<details>
<summary>13. How should NTP be architected on an internal HPC/AI cluster so compute nodes stay synchronized even if the internet link goes down?</summary>

Configure the head nodes to sync with external upstream NTP servers. Have them serve time to the internal subnet with `allow 10.0.0.0/16`, and enable `local stratum 10 orphan` so they keep serving when upstream is lost. Point every compute node only at the head nodes, with `server head.cluster iburst`. The whole cluster then shares one coherent clock, even when it is cut off from the internet.
</details>

<details>
<summary>14. In `chronyc sources -v` and `chronyc tracking`, what do `^*`, `^+`, `^?`, octal `Reach 377` vs `0`, and `Stratum 16` indicate?</summary>

`^*` marks the source currently selected as primary. `^+` marks an acceptable source that is combined in. `^?` marks an unreachable source. `Reach` is an 8-bit shift register printed in octal. `377`, which is `11111111` in binary, means all eight recent polls succeeded. `0` means none did, as when UDP port `123` is blocked. `Stratum 16` means the node is unsynchronised.
</details>

<details>
<summary>15. Why does a 6-minute clock skew on a single compute node break Slurm job launch, and what else fails under clock skew?</summary>

The `munge` credentials used by `slurmctld` and `slurmd`, and Kerberos tickets, have a default five-minute window, which is `300 s`. A node skewed by six minutes rejects credentials as expired or not yet valid. Clock skew also breaks X.509 and TLS certificate checks, Kubernetes `kubelet` lease renewals and cross-node log correlation.
</details>

<details>
<summary>16. State the five time fields of a `crontab` entry and explain the POSIX `cron` trap when both day-of-month and day-of-week are specified.</summary>

The five fields are the minute (`0-59`), the hour (`0-23`), the day of month (`1-31`), the month (`1-12`), and the day of week (`0-7`, where `0` and `7` both mean Sunday). If both the day of month and the day of week are restricted, meaning not `*`, `cron` runs the job when either field matches. That is a logical OR, not an AND.
</details>

<details>
<summary>17. How do `/etc/crontab` and `/etc/cron.d/*` differ from `crontab -e`, and why can a file dropped into `/etc/cron.d/` be silently ignored on Debian/Ubuntu?</summary>

System crontabs, `/etc/crontab` and `/etc/cron.d/*`, have a sixth field that names the user, such as `root`, before the command. Per-user crontabs, which you edit with `crontab -e` and which are stored in `/var/spool/cron/`, leave out the user field. On Debian and Ubuntu, `cron` silently ignores a file in `/etc/cron.d/` if its name contains a dot, if it lacks a trailing newline, or if it is not owned by `root` with mode `0644`.
</details>

<details>
<summary>18. Give five reasons a script that runs fine in your interactive `bash` session fails inside `cron`.</summary>

There are five differences. First, `cron` sets a minimal `PATH=/usr/bin:/bin`, which lacks `/usr/local/bin` and `/usr/sbin`. Second, it runs `SHELL=/bin/sh`, which is `dash` on Ubuntu, not `bash`. Third, it does not source `~/.bashrc` or `~/.bash_profile`. Fourth, it starts in `$HOME` with no controlling terminal. Fifth, it turns unescaped `%` characters in the command line into newlines.
</details>

<details>
<summary>19. What is the difference between `at`, `batch`, `anacron`, and `systemd-run --on-active=`?</summary>

`at` schedules a one-time command at a set time, and it inherits your current environment. `batch` runs a one-time job only when the load average drops below `1.5`. `anacron` runs daily, weekly and monthly jobs on machines that are not powered on 24/7. `systemd-run --on-active=30m` creates a transient timer and service, with full cgroup and `journalctl` tracking.
</details>

<details>
<summary>20. How do you prevent a periodic health-check cron job across 500 GPU nodes from overlapping with itself, hanging on a dead mount, or causing a thundering herd?</summary>

Wrap the command in `flock -n /run/lock/health.lock`, which skips a run while the previous one is still active. Add `timeout 120` to kill hung probes on dead NFS or GPU calls. Add a random jitter delay, such as `sleep $((RANDOM % 300))`, or `RandomizedDelaySec=` in a systemd timer, so the nodes do not all hit the service at once.
</details>
