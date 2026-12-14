---
id: "tr-linux-13"
title: "Linux troubleshooting playbook"
sidebar_label: "13. Troubleshooting playbook"
sidebar_position: 13
description: "A playbook for timed Linux console tasks: the first two minutes, a symptom-to-command table, worked scenarios, practice drills and a cheat sheet."
---

# Linux troubleshooting playbook

A timed console task is a broken machine, a short sentence that says what is wrong, and a clock. Someone asks you to fix one thing. You have a shell, and the timer keeps running. When you say you are done, a checker tests the final state of the machine. This chapter gives you a routine you can repeat under pressure, a table that maps symptoms to first commands, many worked examples, ten drills to do alone, and a cheat sheet to keep at hand.

The chapters before this one taught the parts: boot, memory, files, devices, systemd, users, containers, performance, modules, shell and packages. This chapter puts those parts together in the order you need them when the clock is running.

## 1. How a timed console task works

### Basics before you start

A shell is the text window where you type commands to a Linux machine. Your commands run as a user. If that user is root, or has `sudo`, you can change almost anything. A service is a program that runs in the background, often started by systemd. A port is a number, such as 22 for SSH or 443 for HTTPS, that a service uses to receive connections. A socket is a file or a port that two programs use to talk. An inode is the record that describes one file, and each filesystem has a fixed count of them. A process has a process ID, called a PID. A zombie is a process that has ended but whose parent has not yet read its exit status.

Timed console formats, such as the ones on SadServers, give you a machine that is already broken. The task is one or two lines. Your job is to reach the state the task describes. The checker does not care how you got there, only what the machine looks like at the end.

Start with the three questions that matter most. What is the symptom, in one sentence? What should working look like? What would the checker test? Write those down, even if only in your head, before you type a command.

### What interviewers look for

Interviewers watch how you think, not only whether you finish. They look for five things.

They want evidence before change. A good candidate runs a few read-only commands, reads the output, and only then edits a file. A weak candidate edits the first file they find.

They want the smallest fix that meets the task. If a service has a typo in one line, fix that line. Do not rewrite the whole unit file, and do not reinstall the package.

They want you to talk while you work. Say what you think is wrong, what you will check, and what the output means. A short running commentary shows the interviewer your reasoning, and it also helps you catch your own mistakes.

They want the fix to survive. If the task says the service must come back after a reboot, then a running process is not enough. The unit must be enabled, the config must be saved, and the module must be listed to load at boot.

They want you to leave the machine clean and safe. Do not open a firewall to everyone when the task needed one port. Do not set `chmod 777` to get past a permission error. Do not turn off SELinux or AppArmor to make a denial go away. These moves may pass the check, but they break the security that the next person depends on.

### How to read the task statement

Read every word of the task twice before you touch the machine. Look for four things.

The target. Which port, file, user, service, or mount is named? Use the exact name. If the task says `app on port 8080`, do not switch to 8000 because it is easier.

The constraints. Phrases such as `without changing the port`, `keep the data`, `do not restart the database`, or `use the existing user` limit what you can do. A constraint is part of the task even when the checker does not test it, because breaking it is a real failure.

The done condition. What exactly will be tested? A service must be `active`, and it must answer. A file must exist, with a given owner and mode. A mount must be present and writable. Write the check in one line, such as `curl -sf localhost:8080 returns 200`.

The current state you are not sure of. Note the parts of the task that describe a state you have not seen yet. You will confirm each one with a command.

After you read the task, say it back in one sentence. That sentence is your symptom. For example: `The app on port 8080 does not answer on localhost, and the fix must keep the current port and user.`

### The first two minutes

![First two minutes](/img/tr/linux-13/01-first-two-minutes.jpg)

*Figure 1.10.1. Ten triage commands, what each answers and what bad output looks like.*

Most timed tasks give you a broken machine with at least one clear clue. The first two minutes are for a wide look at the whole box. You do not fix anything yet. You are finding out which layer is failing, and you are doing it with read-only commands.

Run these in order. Read each output before you type the next command.

```bash
whoami
hostname
uptime
df -h
df -i
free -m
systemctl --failed --no-pager
journalctl -p err -b --no-pager | tail -n 30
ss -tlnp
dmesg -T | tail -n 20
```

`whoami` tells you which user you are. If it says `root`, then `sudo` is not needed. If it says a normal user, then some commands will say `Permission denied` until you use `sudo`.

`hostname` tells you which machine you are on. This matters when more than one box is open in the task. A wrong host is a common cause of wasted time.

`uptime` shows how long the machine has been up, how many users are logged in, and three load averages. A very recent start time means a reboot happened, so the cause may be in the boot. A high load average needs a look at the CPU count and at the state of the processes, which you do in part 2.

`df -h` shows the space used on each filesystem. Anything at 100 percent, or above 95 percent, is a likely cause of many failures. A full `/` or `/var` breaks logging, package managers, databases and containers.

`df -i` shows the inode use. A filesystem can say `No space left on device` while `df -h` still shows free bytes. That happens when every inode is used.

`free -m` shows memory and swap in mebibytes. Look at the `available` column, not the `free` column. A small `available` value with a busy swap line points at memory pressure.

`systemctl --failed --no-pager` lists every unit that is in the failed state. This is often the quickest route to the broken service. If it shows nothing, the failure may be in a process that systemd does not manage, or in the network.

`journalctl -p err -b --no-pager | tail -n 30` shows the last errors from the current boot. The `-p err` filter keeps messages of severity error and above. Read the timestamps. The earliest error after a change often names the cause.

`ss -tlnp` lists the TCP sockets that are listening, with the port, the address they listen on, and the process that owns each one. A service that you expect on port 8080 must appear here with the right address. If the address is `127.0.0.1:8080`, only local clients can connect.

`dmesg -T | tail -n 20` shows the kernel ring buffer with readable timestamps. It is the place for out-of-memory kills, disk errors, filesystem problems, and driver messages. On some systems you need `sudo` to read it.

You may add three more quick looks when the first ten lines point nowhere. Run `ps -eo stat,pid,ppid,comm --no-headers | awk '$1 ~ /^[DZ]/'` to list processes that are stuck or zombies. Run `ip -br addr` and `ip route` to see the addresses and the default route. Run `cat /etc/resolv.conf` to see which DNS server the machine uses.

### Narrating your steps

Narration is a short running record of your thinking. Use the same four-line pattern each time you find something.

`Symptom: the app on 8080 refuses connections from localhost.`
`Hypothesis: the service is down, or it listens on another address.`
`Check: ss -tlnp shows 127.0.0.1:8080 owned by python3.`
`Result: the app binds to loopback, so the fix is in its config or its unit.`

Narration helps in two ways. It makes the interviewer follow your reasoning, and it stops you from jumping ahead. If you cannot say the hypothesis in one sentence, you need one more read-only command before you edit anything.

Keep narration short. Do not stop to explain Linux theory in detail while the clock runs. Say what you see and what you will do next. Save the longer explanation for the end, when you tell the interviewer what caused the problem and how you would prevent it.

### Make a small fix, then verify it

Change one thing at a time. If you change three things and the symptom goes away, you do not know which one fixed it, and you may have broken something else.

Before you edit a config file, copy it with a date in the name. For example, `sudo cp -a /etc/nginx/sites-enabled/app.conf /etc/nginx/sites-enabled/app.conf.bak-1200`. If the new file is worse, you can put back the old one in one command.

Test the config before you reload. Use `nginx -t` for nginx, `sshd -t` for SSH, `visudo -c` for sudoers, `findmnt --verify` for fstab, and `systemd-analyze verify` for a unit file. A test that passes before the reload prevents a second outage.

Verify from the same view as the checker. If the task says the app must answer on port 8080, run `curl -sv http://localhost:8080/` on the box. If the checker might run from outside, test from another host when you can. Check the unit with `systemctl is-active` and `systemctl is-enabled`, not only with the status line you saw once.

If the task says the fix must survive a reboot, check that the setting is saved in a file, and that the unit or the sysctl or the fstab line will load it at boot. Rebooting may be the only full test. Use a reboot only when the task allows it and you are sure the machine will come back, because a broken fstab can stop a box at boot with no way to log in except the console.

### Do not break more

Most timed tasks end in a worse state when the candidate panics. These habits protect you.

Keep one spare shell open. When you change SSH settings, sudoers, firewall rules, or the default route, keep a second session that still works. If you lock yourself out, the timer is still running and you cannot recover.

Do not use `kill -9` first. Send `SIGTERM` with `kill <pid>`, wait a few seconds, and only then use `SIGKILL` if the process still runs. A process in the `D` state ignores all signals, so `kill -9` does not help there.

Do not run `rm -rf` on a path that you have not listed and read. Use `ls` and `du` to check first. Delete a log through its descriptor or rotate it, not by deleting the directory that the service needs.

Do not change permissions with `chmod -R 777`. Find the owner or group that the service really uses, and change that. Use `ls -ln` to see numeric IDs, because names may not match inside a container.

Do not reboot the box unless the task says so, or unless you have no other way to recover the service. A reboot can hide the evidence, and it can turn a small problem into a boot failure.

Do not edit a file that a package manager owns without checking the path. If you must, record the change, because the package update may replace it.

Do not change the system clock on a box with running TLS traffic without a plan. A large step can break every connection that is open, and the checker may be one of them.

## 2. Symptom-to-first-commands decision table

![Symptom map](/img/tr/linux-13/02-symptom-map.jpg)

*Figure 1.10.2. From symptom to the first commands to run.*

### Basics before you start

A symptom is what you see or what a user reports, such as `connection refused` or `disk full`. A cause is what is wrong underneath, such as a process that exited or a log that nobody rotates. A decision table joins the two. You start from the symptom, run the first commands, and let their output choose the next step. The table does not give the answer. It gives the first question to ask.

This table is the core of the playbook. Find the symptom in the left column. The middle column has the first commands to run, in order. The right column says what the output usually means, and which scenario in part 3 shows the full case. Treat the table as a starting point. The output of your first command decides the next one.

In simple words, each row has one symptom. The commands are read-only except where a row says otherwise. The scenario numbers point to the worked examples in part 3.

| Symptom | First commands | Usually means | Scenario |
|---|---|---|---|
| Service is down | `systemctl status NAME --no-pager`, then `journalctl -u NAME -n 50 --no-pager` | Bad config, a missing file, a crash at start, or a failed dependency | 13, 14 |
| Service starts, then stops again | `systemctl show NAME -p NRestarts,Result,ExecMainStatus`, then the journal | A crash loop, with the start limit reached if the Result says start-limit-hit | 14 |
| Port is not listening | `ss -tlnp`, then `systemctl status NAME` | Service stopped, or it listens on another port or address | 2, 3 |
| Port is in use and the new service cannot start | `ss -tlnp 'sport = :8080'`, then `journalctl -u NAME -n 20` | An old process or another service holds the port | 3 |
| Connection refused | `curl -v http://HOST:PORT/`, then `ss -tlnp` on the server | Nothing listens on that port, because the process exited | 5 |
| Connection times out | `curl -v --max-time 5 http://HOST:PORT/`, then `nft list ruleset` or `iptables -S` | A firewall drops the packets, or a route is missing | 4, 19 |
| Disk is full | `df -h`, then `sudo du -xh --max-depth=1 /var` | Logs, images, or a deleted file still open | 9, 11, 37 |
| Inodes are full | `df -i`, then find the directory with the most files | Millions of tiny files, such as caches or sessions | 10 |
| Space is missing after a delete | `sudo lsof +L1` | A process still holds a deleted file open | 11 |
| High load with idle CPU | `uptime`, `vmstat 1 5`, `ps -eo stat,pid,comm` and look for D | Processes stuck waiting on I/O, often a hung NFS mount | 19 |
| Process is OOM-killed | `dmesg -T`, then `journalctl -k -b` for the oom-kill lines | The kernel killed a process to free memory | 25, 35 |
| System feels frozen, swap is busy | `free -m`, `vmstat 1 5`, `cat /proc/pressure/memory` | Swap thrash, so the node is paging all the time | table only, see the notes below |
| Disk is slow | `iostat -xz 1 3`, `dmesg -T`, `smartctl -a` or `nvme smart-log` | A failing device, or a saturated queue | table only, see the notes below |
| Permission denied on a file | `id`, `ls -l`, `namei -l PATH` | A parent directory without x, a wrong owner, an ACL, or a label | 6 |
| Permission denied on a socket | `ls -l SOCKET`, then `ps -o user,pid,comm -C NAME` | The socket owner or mode blocks the service user | 6 |
| SELinux denial | `getenforce`, `ausearch -m avc -ts recent` | A file label or a port label is wrong | table only, see the notes below |
| AppArmor denial | `aa-status`, `journalctl -k -b` and look for apparmor DENIED | The profile does not allow the path or the action | table only, see the notes below |
| Cron job does nothing | `crontab -l`, `journalctl -u cron -n 30 --no-pager` | Missing PATH, a percent sign, or a missing log | table only, see the notes below |
| Zombie processes | `ps -eo stat,pid,ppid,comm`, look for Z | The parent never reads the exit status of its children | table only, see the notes below |
| Too many open files | `cat /proc/PID/limits`, then count the entries in `/proc/PID/fd` | The nofile soft limit is reached | 23 |
| Mount fails | `findmnt`, `mount -v`, `dmesg -T`, `blkid` | A wrong device name, a wrong type, or a missing helper | table only, see the notes below |
| Boot stops at emergency mode | `systemctl --failed`, `journalctl -b -p err`, `findmnt --verify` | A bad fstab line, usually a missing device | 16 |
| NFS hangs | `timeout 5 ls /mnt/share`, `nfsstat -m`, `dmesg -T` | The server is gone, or the handle is stale | 18 |
| SSH key rejected | `ssh -v user@host`, then `ls -ld ~/.ssh ~/.ssh/authorized_keys` on the server | Wrong modes or owner, or the key is not installed | table only, see the notes below |
| sudo is broken | `visudo -c`, then `sudo -v` from an open root shell | A syntax error in a sudoers file | table only, see the notes below |
| Package manager is broken | `dpkg --audit`, `sudo dpkg --configure -a`, `apt-mark showhold` | An interrupted install, or a lock held by another process | table only, see the notes below |
| Kernel module is missing | `lsmod`, `modprobe NAME`, `uname -r` | The module was not built or installed for this kernel | table only, see the notes below |
| DKMS module was not rebuilt | `dkms status`, `uname -r` | A driver built for the old kernel only | 31 |
| GPU is not visible | `nvidia-smi`, `ls -l /dev/nvidia*`, `lspci -nnk -d 10de:` | Driver missing, device lost, or runtime not wired | 31, 32 |
| Container will not start | `docker logs NAME`, `docker inspect NAME`, `journalctl -u containerd` | A bad entrypoint, a missing file, or a wrong runtime | table only, see the notes below |
| Container exits with 137 | `docker inspect -f '{{.State.OOMKilled}}' NAME` | The memory limit or a forced kill | 35 |
| DNS fails inside a container | `docker run --rm alpine cat /etc/resolv.conf`, then the host resolv.conf | The host resolver points at loopback | table only, see the notes below |
| DNS is slow or fails on the host | `cat /etc/resolv.conf`, `resolvectl status`, `getent hosts NAME` | A dead or wrong nameserver | 20 |
| Hostname causes slow sudo | `hostname`, `grep $(hostname) /etc/hosts` | The machine name is missing from hosts | table only, see the notes below |
| Default route is wrong | `ip route`, `ip route get 1.1.1.1`, `ip -br addr` | A second default route, or a wrong gateway | 20 |
| Certificate has expired | `openssl x509 -in FILE -noout -enddate` | The certificate was not renewed | table only, see the notes below |
| TLS fails and dates look wrong | `timedatectl`, `chronyc tracking` | The clock is far from real time | table only, see the notes below |
| Cron or a job runs twice | `pgrep -af NAME`, `ps -ef --forest` | No lock, so runs pile up | table only, see the notes below |
| A sysctl setting is lost | `sysctl NAME`, `systemd-analyze cat-config sysctl.d` | Setting was never saved to a file that loads at boot | table only, see the notes below |
| Logs fill the disk | `journalctl --disk-usage`, `du -sh /var/log/*` | No size limit, or no rotation | 9 |
| Container or root cannot write to a shared mount | `docker exec NAME id`, `ls -ln PATH`, `showmount -e SERVER` | The UID inside does not match the owner outside | table only, see the notes below |
| Runaway process uses the CPU | `top -b -n 1`, `ps -eo pid,ni,pcpu,comm --sort=-pcpu` | One process takes most of the CPU, often a batch job | `renice` in part 1 |
| Node reports DiskPressure | `df -h /var/lib/containerd`, `crictl imagefsinfo` | Images or container writes fill the containerd disk | 37 |
| Service lacks network at start | `systemctl list-dependencies NAME`, `systemctl status systemd-networkd-wait-online` | The unit does not order after network-online | table only, see the notes below |

For a slow disk, run `iostat -xz 1 3` and read the `await` and `%util` columns for each disk. A high `await` on one device, with a busy `%util`, points at that disk. Check `dmesg -T | tail -n 40` for timeouts and I/O errors. For NVMe, run `sudo nvme smart-log /dev/nvme0` and look at `critical_warning` and `media_errors`. For SATA, run `sudo smartctl -a /dev/sda`. A failing disk is replaced, not tuned.

For a hostname problem, run `hostname` and then `getent hosts $(hostname)`. If the lookup returns nothing, the name is not in `/etc/hosts` and not in DNS. Sudo prints `unable to resolve host` and may wait for a timeout first. Add a line such as `127.0.1.1 web01` to `/etc/hosts`, with the name you got from `hostname`.

### How to choose the first branch

Use the first wide look to choose one branch. If `systemctl --failed` names a unit, start with that unit. If `df -h` shows a full filesystem, start with the disk rows. If `ss -tlnp` shows nothing on the port, start with the service. If the journal shows a clear error with a file name in it, go to that file.

Do not jump between branches. Finish one branch, reach a clear result, and then decide whether the first branch was the cause. A common failure is to change a DNS setting, then a firewall rule, then a unit, and then find that the first change was the fix but nobody can say which change did it.

## 3. Worked mini-scenarios

### Basics before you start

A scenario is a small broken system with a fixed story. It has a task, a set of clues, a cause, and a fix. Working through many scenarios teaches you the common causes, so that a new fault looks familiar. A real fault is rarely the same as a scenario, but the reading habit transfers: read the output, name the layer, make the smallest change, and test it.

Each scenario below follows the same shape. The task statement is the sentence you would be given. The hints are the first commands you would run, in order. The output lines are example output, so your own machine will show different numbers and names, but the meaning is the same. Then you read the root cause, the fix, how you verify it, and how to prevent it next time.

Read each scenario in two passes. On the first pass, cover the output and the root cause, and decide what you would check next. On the second pass, compare your choice with the example. The point is to build the habit of reading an output before you act on it.

### Scenario 2: the app answers only on localhost

#### Task statement

The API on port 8080 answers when you run `curl` on the server, but other hosts time out. Make it reachable on the server's address, and keep the port.

#### Hints you would try first

```bash
ss -tlnp
ip -br addr
curl -sv --max-time 3 http://localhost:8080/ -o /dev/null
systemctl cat api.service
```

#### What the output shows

Example output from `ss -tlnp`:

```text
State   Recv-Q  Send-Q  Local Address:Port  Peer Address:Port  Process
LISTEN  0       128     127.0.0.1:8080      0.0.0.0:*          users:(("gunicorn",pid=2231,fd=5))
```

The listener is `127.0.0.1:8080`. The `curl` to localhost works, and the address `10.0.1.5` is not listening at all.

#### Root cause

The app was started with `--bind 127.0.0.1:8080`, which makes it accept connections from the same machine only. A bind address of `0.0.0.0` means all IPv4 addresses on the machine, and that is what remote clients need.

#### Fix

Find the bind option in the unit file and change the address. Reload systemd, then restart the service.

```bash
sudo cp -a /etc/systemd/system/api.service /root/api.service.bak
sudo sed -i 's/127.0.0.1:8080/0.0.0.0:8080/' /etc/systemd/system/api.service
sudo systemctl daemon-reload
sudo systemctl restart api.service
```

If the task forbids changing the unit, look for an environment file that sets the bind address, and change that instead. Check `systemctl show api.service -p EnvironmentFiles`.

#### How you verify

```bash
ss -tlnp | grep 8080
curl -s --max-time 3 http://10.0.1.5:8080/health
```

The listener must now show `0.0.0.0:8080`, or `*:8080`. Then a request to the server's real address must return a response. If the firewall is on, test from a second host, because a local test does not cross the firewall.

#### Prevention

Put the bind address in a variable in the environment file, with a sensible default. Add a health check that runs from another host in the deploy pipeline. Do not hard-code loopback in a unit that serves traffic.

### Scenario 3: port already in use

#### Task statement

The `payments` service will not start, and the journal says the port is in use. Start the service on port 9000 and keep it managed by systemd.

#### Hints you would try first

```bash
systemctl status payments --no-pager
journalctl -u payments -n 20 --no-pager
ss -tlnp 'sport = :9000'
ps -o pid,ppid,user,etime,args -p 1877
```

#### What the output shows

Example output:

```text
payments[3320]: OSError: [Errno 98] Address already in use
LISTEN 0 128 0.0.0.0:9000 0.0.0.0:* users:(("python3",pid=1877,fd=3))
  PID  PPID USER      ELAPSED COMMAND
 1877  1765 deploy    02:14:09 python3 /home/deploy/payments_test.py
```

The process holding port 9000 is not the systemd unit. It is a test script started by hand from a shell, and its parent is an old terminal session.

#### Root cause

A manual copy of the service was started earlier, and it keeps the port. systemd cannot bind the port, so its own process exits, and systemd restarts it in a loop until the start limit is reached.

#### Fix

Confirm the owner first, because the process may belong to a colleague. If it is a test copy with no value, stop it with `SIGTERM`, then start the managed unit.

```bash
kill 1877
sleep 3
ss -tlnp 'sport = :9000'
sudo systemctl reset-failed payments
sudo systemctl start payments
```

If the process does not stop after a few seconds, look again before you send `kill -9`. A process in the `D` state needs a different fix.

#### How you verify

```bash
systemctl is-active payments
ss -tlnp 'sport = :9000'
```

The listener must now show the PID of the systemd main process. Check `systemctl status payments` and confirm that `Main PID` matches.

#### Prevention

Stop manual copies on a managed port. Add a check in the deploy step that fails when the port is already in use. Put the service in a unit with `KillMode=control-group`, so that stopping the unit stops every child.

### Scenario 4: connections time out because a firewall drops the port

#### Task statement

Clients cannot reach the web service on port 443 from the office network. The service is up on the server. Open the port for the office network only, and keep SSH working.

#### Hints you would try first

```bash
curl -v --max-time 5 https://10.0.1.5/ -k -o /dev/null
ss -tlnp | grep 443
sudo ufw status verbose
sudo nft list ruleset | grep -n 443
```

#### What the output shows

Example output:

```text
* Trying 10.0.1.5:443...
* Connection timed out after 5001 milliseconds
LISTEN 0 511 0.0.0.0:443 0.0.0.0:* users:(("nginx",pid=1490,fd=6))
Status: active
Default: deny (incoming), allow (outgoing), disabled (routed)
To                         Action      From
22/tcp                     ALLOW IN    Anywhere
```

The service is listening, and the connection hangs rather than failing at once. The firewall has no rule for 443.

#### Root cause

The default policy drops incoming packets, and no rule allows port 443. A drop gives the client no answer, so the client waits until its own timeout. A refused connection, by contrast, comes back at once with a reset, and that means nothing is listening.

#### Fix

Allow the port only from the office range, and keep SSH as it is. Replace `10.20.0.0/16` with the real office range from the task.

```bash
sudo ufw allow from 10.20.0.0/16 to any port 443 proto tcp
sudo ufw status numbered
```

#### How you verify

```bash
curl -sI --max-time 5 https://10.0.1.5/ -k | head -n 1
sudo ufw status verbose | grep 443
```

The request from an allowed host must return an HTTP status line. The rule must show the source range, not `Anywhere`. Confirm that SSH still answers from your second session.

#### Prevention

Write firewall rules as code, and review them with the change. Every new service port needs a rule in the same change that opens the service. Record the office range in one variable, so it is not typed twice.

### Scenario 5: connection refused because the process exited

![Refused or timeout](/img/tr/linux-13/06-refused-timeout.jpg)

*Figure 1.10.6. Refused, timeout, no route and DNS failure told apart.*

#### Task statement

The model server on port 9000 refuses connections after a deploy. Make it serve requests on port 9000 again, using the same virtual environment.

#### Hints you would try first

```bash
curl -v --max-time 3 http://localhost:9000/health
ss -tlnp | grep 9000
systemctl status modelsrv --no-pager
journalctl -u modelsrv -n 25 --no-pager
```

#### What the output shows

Example output:

```text
curl: (7) Failed to connect to localhost port 9000: Connection refused
(no output from ss)
Active: failed (Result: exit-code) since Sat 2026-12-12 14:02:11 UTC
modelsrv[7710]: ModuleNotFoundError: No module named 'uvicorn_extras'
```

The reset is quick, and nothing listens. The journal shows an import error at start.

#### Root cause

The deploy updated the requirements file, and the new virtual environment is missing one package. The server starts, fails at import, and exits. Refused means no process holds the port, which is a different case from a firewall drop.

#### Fix

Install the missing requirements into the same environment, then start the unit.

```bash
sudo /opt/modelsrv/venv/bin/pip install -r /opt/modelsrv/requirements.txt
sudo systemctl restart modelsrv
```

#### How you verify

```bash
systemctl is-active modelsrv
curl -s --max-time 3 http://localhost:9000/health
```

The health endpoint must return the success response from the task. Check the journal once more for a clean start line.

#### Prevention

Pin the requirements with exact versions, and build the environment in the deploy pipeline. Add a health check that fails the deploy when the service does not answer. Use `Restart=on-failure` with a sensible `RestartSec`, so a short fault heals on its own.

### Scenario 6: socket permission denied

![Permission denied flow](/img/tr/linux-13/05-permission-denied.jpg)

*Figure 1.10.5. Seven checks for permission denied, in order.*

#### Task statement

The reverse proxy returns 502 for the app. The app runs as user `app` and creates a unix socket in `/run/app`. Make the proxy talk to the app again, without making the socket public to every user.

#### Hints you would try first

```bash
sudo tail -n 5 /var/log/nginx/error.log
ls -l /run/app/
ps -o user,pid,comm -C nginx
id www-data
sudo -u www-data test -w /run/app/app.sock && echo writable || echo not-writable
```

#### What the output shows

Example output:

```text
connect() to unix:/run/app/app.sock failed (13: Permission denied) while connecting to upstream
srwxr-x--- 1 app app 0 Dec 13 09:10 /run/app/app.sock
USER     PID COMMAND
www-data 2102 nginx
uid=33(www-data) gid=33(www-data) groups=33(www-data)
not-writable
```

#### Root cause

Connecting to a unix socket needs write permission on the socket file. The socket is owned by `app` with group `app`, and its mode gives the group read and execute only, not write. The nginx worker runs as `www-data`, which is not in group `app`, so it has no access.

#### Fix

Make the group match, and give the group write permission on the socket. The clean fix is in the app's unit, so the setting survives a restart.

```bash
sudo systemctl cat app.service | grep -E 'User|Group|UMask|RuntimeDirectory'
```

Add `Group=www-data`, `RuntimeDirectory=app`, and `UMask=0007` to the `[Service]` section, then restart the unit. This gives the socket group `www-data` and mode `srwxrwx---`. For a quick test without a unit change, run `sudo usermod -aG app www-data` and restart nginx, because group changes apply to new processes only.

#### How you verify

```bash
sudo -u www-data test -w /run/app/app.sock && echo writable
curl -sI http://localhost/app/ | head -n 1
```

The test must print `writable`, and the proxy must return a status line from the app, not 502.

#### Prevention

Let systemd create runtime directories with `RuntimeDirectory=`, and set the group and umask in the unit. Never make a socket world-writable to get past a 502.

### Scenario 9: /var is full from application logs

![Disk full flow](/img/tr/linux-13/03-disk-full-flow.jpg)

*Figure 1.10.3. Decision flow for a full disk.*

#### Task statement

The `/var` filesystem is at 100 percent, and package installs fail. Free enough space for the node to work, and make sure the logs cannot fill the disk again.

#### Hints you would try first

```bash
df -h /var
sudo du -xh --max-depth=1 /var | sort -h | tail -n 5
sudo du -xh --max-depth=1 /var/log | sort -h | tail -n 5
ls -lh /var/log/nginx/
sudo journalctl --disk-usage
ls /etc/logrotate.d/
```

#### What the output shows

Example output:

```text
/dev/sda3   40G   40G   0 100% /var
38G  /var/log
36G  /var/log/nginx
-rw-r----- 1 www-data adm 36G Dec 13 09:12 /var/log/nginx/access.log
Archived and active journals take up 1.2G in the file system.
(no nginx file in /etc/logrotate.d/)
```

The access log is 36 GiB, and it has no rotation rule.

#### Root cause

The nginx logrotate file is missing, so the log is never rotated or compressed. The file keeps growing, and nothing removes old data.

#### Fix

Free space first. Truncate the active log without deleting it, because nginx keeps writing to the same open file. Then add the rotation rule.

```bash
sudo sh -c ': > /var/log/nginx/access.log'
df -h /var
sudo tee /etc/logrotate.d/nginx >/dev/null <<'CONF'
/var/log/nginx/*.log {
    daily
    rotate 14
    compress
    missingok
    notifempty
    sharedscripts
    postrotate
        [ -s /run/nginx.pid ] && kill -USR1 "$(cat /run/nginx.pid)"
    endscript
}
CONF
sudo logrotate -d /etc/logrotate.d/nginx
```

Do not run `rm` on the file while nginx has it open. The space comes back only when the process closes the file, and that is the case in scenario 11.

#### How you verify

```bash
df -h /var
sudo logrotate -d /etc/logrotate.d/nginx 2>&1 | tail -n 5
```

The filesystem must drop below about 85 percent. The dry run must show no error.

#### Prevention

Every service that writes a log needs a rotation rule with a size or time limit. Set a `SystemMaxUse` value in `/etc/systemd/journald.conf` as well, and alert when a filesystem passes 85 percent.

### Scenario 10: inodes full from tiny cache files

![Disk full but du disagrees](/img/tr/linux-13/10-disk-du-disagrees.jpg)

*Figure 1.30.4. Inode exhaustion versus a deleted file still held open: two causes of a full disk.*

#### Task statement

The thumbnail service fails with `No space left on device`, but `/var` has free space. Make the service write new thumbnails again, and do not delete any original images.

#### Hints you would try first

```bash
df -h /var/cache/thumbs
df -i /var/cache/thumbs
sudo find /var/cache/thumbs -xdev -type f | wc -l
sudo find /var/cache -xdev -printf '%h\n' | sort | uniq -c | sort -rn | head -n 3
```

#### What the output shows

Example output:

```text
Filesystem     Size  Used Avail Use% Mounted on
/dev/sdb1       50G   18G   32G  37% /var/cache/thumbs
Filesystem     Inodes  IUsed  IFree IUse% Mounted on
/dev/sdb1     3276800  3276800      0  100% /var/cache/thumbs
6400231
  6400231 /var/cache/thumbs/v2
```

Bytes are only 37 percent used, and every inode is taken. The directory holds about 6.4 million small files.

#### Root cause

The cache writes one file per thumbnail and never expires old ones. Each file uses an inode even when it is a few kilobytes. The filesystem was made with a fixed inode count, so bytes do not help.

#### Fix

Stop the writer first, so the count stops rising. Delete only cache files that are older than the retention you choose, and do it in batches, so the command does not run out of memory.

```bash
sudo systemctl stop thumbsd
sudo find /var/cache/thumbs/v2 -xdev -type f -mtime +7 -print0 | xargs -0 -n 5000 sudo rm -f
sudo systemctl start thumbsd
```

If the cache must hold all files, the filesystem needs more inodes. That means a new filesystem with a smaller bytes-per-inode value, or XFS, which allocates inodes on demand.

#### How you verify

```bash
df -i /var/cache/thumbs
sudo -u thumbsd touch /var/cache/thumbs/v2/write-test && sudo rm -f /var/cache/thumbs/v2/write-test
```

The inode use must fall under 90 percent, and the write test must succeed.

#### Prevention

Put a retention rule on every cache, and cap the number of files per directory. Shard files into subdirectories, for example by the first two characters of the hash. Alert on `df -i` as well as `df -h`.

### Scenario 11: a deleted log is still held open

#### Task statement

The `/var` filesystem is at 98 percent. Someone deleted a large log an hour ago, but the space did not come back. Recover the space without losing the sync agent's state.

#### Hints you would try first

```bash
df -h /var
sudo du -xsh /var
sudo lsof +L1
ls -l /proc/1188/fd | grep deleted
```

#### What the output shows

Example output:

```text
Filesystem  Size  Used Avail Use% Mounted on
/dev/sda3    40G   39G  1.0G  98% /var
(du shows 8.1G under /var)
COMMAND     PID USER FD   TYPE DEVICE     SIZE/OFF NLINK    NODE NAME
sync-agent 1188 root 5w   REG    8,3 12884901888      0 1048891 /var/log/sync/agent.log (deleted)
l-wx------ 1 root root 64 Dec 13 10:02 5 -> /var/log/sync/agent.log (deleted)
```

The size column shows about 12 GiB held by one open file, and `NLINK` is 0. That is the signature of a deleted file that is still open.

#### Root cause

The agent still has the old log open, so its blocks stay allocated. Deleting the name removed the directory entry, but not the data. Only the process closing the file frees the space.

#### Fix

First ask whether a restart is safe. If the agent can restart without losing state, restart it, and the space returns when the process exits. If it must keep running, truncate the file through its descriptor, which keeps the process working.

```bash
sudo sh -c ': > /proc/1188/fd/5'
df -h /var
```

Then fix the cause. Add a rotation rule with `copytruncate`, or check whether the agent can reopen its log on `SIGHUP`.

#### How you verify

```bash
df -h /var
sudo lsof +L1 | grep sync-agent
systemctl is-active sync-agent
```

The disk must drop by about the size shown in `lsof`. The agent must still be active. The deleted entry may still show, but with a size near zero.

#### Prevention

Never delete a log that a service has open. Rotate it with logrotate, using `copytruncate` for programs that cannot reopen their logs. Check for `(deleted)` in `lsof +L1` as part of the disk alert.

### Scenario 13: a unit fails with status 203/EXEC

![Service will not start](/img/tr/linux-13/04-service-wont-start.jpg)

*Figure 1.10.4. Reading a failed unit by exit code.*

#### Task statement

The `report` service fails at each run with exit status 203. Make the service run its daily report script, using the same script file.

#### Hints you would try first

```bash
systemctl status report --no-pager
systemctl cat report.service
ls -l /opt/report/bin/report.py
head -n 1 /opt/report/bin/report.py
```

#### What the output shows

Example output:

```text
● report.service - Daily report
     Loaded: loaded (/etc/systemd/system/report.service; enabled)
     Active: failed (Result: exit-code) since Sat 2026-12-12 06:00:01 UTC
    Process: 4412 ExecStart=/opt/report/bin/report.py --daily (code=exited, status=203/EXEC)
-rw-r--r-- 1 root root 2140 Dec 11 18:20 /opt/report/bin/report.py
#!/usr/bin/env python3
```

Status 203 with `EXEC` means systemd could not run the program. The file exists, and its first line looks right.

#### Root cause

The script has no execute bit. The file mode is `644`, which lets root read and write it, and nobody run it. Someone copied it from a Windows share, where the bit did not survive the copy.

#### Fix

Set the execute bit for the owner and the group, then reload and restart the unit.

```bash
sudo chmod 755 /opt/report/bin/report.py
sudo systemctl daemon-reload
sudo systemctl restart report.service
```

If the task says the file must not change, change the unit instead to call an interpreter explicitly: `ExecStart=/usr/bin/python3 /opt/report/bin/report.py --daily`. Both forms are valid. The unit path must still be absolute.

#### How you verify

```bash
systemctl is-active report.service
systemctl show report.service -p ExecMainStatus,Result
```

For a unit that runs once and exits, the `Result` must show `success` and `ExecMainStatus` must show `0`. For a long-running service, the state must be `active`.

#### Prevention

Store the executable bit in git with `git update-index --chmod=+x`. Add a check in CI that lists the scripts that are not executable. Use `systemd-analyze verify` on the unit before you enable it.

### Scenario 14: a restart loop ends in start-limit-hit

#### Task statement

The `inference-api` service restarts every second, then stops with a failed state. Make it run stably, and keep systemd restarting it after a real crash.

#### Hints you would try first

```bash
systemctl status inference-api --no-pager
systemctl show inference-api -p NRestarts,Result,Restart,RestartUSec,StartLimitBurst,StartLimitIntervalUSec
journalctl -u inference-api -n 30 --no-pager
```

#### What the output shows

Example output:

```text
inference-api.service: Scheduled restart job, restart counter is at 5.
inference-api.service: Start request repeated too quickly.
inference-api.service: Failed with result 'start-limit-hit'.
NRestarts=5
Result=start-limit-hit
Restart=always
RestartUSec=0
StartLimitBurst=5
StartLimitIntervalUSec=10s
inference-api[4120]: FileNotFoundError: [Errno 2] No such file or directory: '/etc/inference/model.yaml'
```

The app dies at once because a config file is missing. `RestartUSec=0` means systemd tries again with no pause, and five failures in ten seconds hit the limit.

#### Root cause

The config file was moved during a cleanup, so every start fails. The unit's restart policy then retried so fast that systemd gave up. The restart policy did its job, but the app's failure was the real cause.

#### Fix

Put the config back in the path the unit expects, or change the path in the unit to the new location. Then clear the failed state and start the service.

```bash
ls -l /srv/inference/config/model.yaml
sudo cp -a /srv/inference/config/model.yaml /etc/inference/model.yaml
sudo systemctl reset-failed inference-api
sudo systemctl start inference-api
```

To keep a future crash from flooding the logs, add a delay between restarts in the unit's `[Unit]` and `[Service]` sections, such as `RestartSec=5`, and `StartLimitIntervalSec=300` with `StartLimitBurst=5` in `[Unit]`. Do not raise the burst value to hide a crash.

#### How you verify

```bash
systemctl is-active inference-api
systemctl show inference-api -p NRestarts
sleep 60; systemctl show inference-api -p NRestarts
```

The service must be `active`. The restart count must stop rising between the two checks.

#### Prevention

Check the config file in `ExecStartPre` with a small validation command, so a bad file fails once with a clear message. Alert on the restart count, not only on the failed state.

### Scenario 16: a fstab typo sends the node to emergency mode

![Emergency mode from a bad fstab](/img/tr/linux-13/08-fstab-emergency.jpg)

*Figure 1.30.2. How a failed required mount stops boot, how to read the failure, and the fix with nofail.*

#### Task statement

The node stopped at boot, and the console shows emergency mode. The new scratch disk is in `/etc/fstab`. Make the node boot to multi-user mode, and keep the scratch disk mounted.

#### Hints you would try first

From the emergency shell on the console:

```bash
systemctl --failed --no-pager
journalctl -b -p err --no-pager | tail -n 5
grep scratch /etc/fstab
blkid
findmnt --verify --verbose
```

#### What the output shows

Example output:

```text
● data.mount   loaded failed failed   /data
systemd[1]: Timed out waiting for device /dev/disk/by-uuid/3f9c1e2a-8b7d-4c10-9e55-2a61f0b8d7c1.
UUID=3f9c1e2a-8b7d-4c10-9e55-2a61f0b8d7c1 /data xfs defaults 0 2
/dev/nvme1n1p1: UUID="3f9c1e2d-8b7d-4c10-9e55-2a61f0b8d7c1" TYPE="xfs"
```

The fstab UUID differs from the real one in one character. The device never appears under the wrong name, so systemd waits for the timeout and then fails the boot.

#### Root cause

A mistyped UUID in `/etc/fstab`, with no `nofail` option. systemd treats a mount without `nofail` as required, so one missing data disk blocks the whole boot. A missing data disk is only a problem when fstab marks it as required. Read the actual `blkid` output, and do not guess the UUID.

#### Fix

If the root filesystem is read-only in the emergency shell, remount it for writing first. Correct the UUID, and add `nofail` with a short device timeout so that a missing disk never blocks the boot again.

```bash
mount -o remount,rw /
cp -a /etc/fstab /etc/fstab.bak
sed -i 's/3f9c1e2a-8b7d-4c10-9e55-2a61f0b8d7c1/3f9c1e2d-8b7d-4c10-9e55-2a61f0b8d7c1/' /etc/fstab
sed -i 's/^\(UUID=3f9c1e2d-8b7d-4c10-9e55-2a61f0b8d7c1 \/data xfs \)defaults/\1defaults,nofail,x-systemd.device-timeout=10s/' /etc/fstab
findmnt --verify --verbose
mount -a
systemctl daemon-reload
```

Then leave emergency mode with `systemctl default`, or reboot if you prefer.

#### How you verify

```bash
systemctl is-system-running
findmnt /data
```

The system must report `running`, or `degraded` only for a unit that is not part of the task. The data disk must be mounted at `/data`.

#### Prevention

Mount data disks by UUID, and put `nofail` on every non-root line. Run `findmnt --verify` and `mount -a` before each reboot. Keep the console session open when you edit fstab on a remote node.

### Scenario 18: a stale NFS mount hangs the job

![Stale NFS mount: hung processes](/img/tr/linux-13/09-stale-nfs.jpg)

*Figure 1.30.3. Why a hard NFS mount leaves D-state processes, how to diagnose it and the safe recovery order.*

#### Task statement

The training job on the GPU node is stuck, and `ls /mnt/models` never returns. The NFS server was restarted this morning. Restore access to `/mnt/models` without rebooting the node, and do not lose the job's checkpoints.

#### Hints you would try first

```bash
timeout 5 ls /mnt/models; echo "exit=$?"
findmnt /mnt/models
nfsstat -m
ps -eo stat,pid,comm | awk '$1 ~ /^D/'
dmesg -T | grep -i nfs | tail -n 3
```

#### What the output shows

Example output:

```text
exit=124
TARGET       SOURCE                  FSTYPE OPTIONS
/mnt/models  10.0.4.20:/export/models nfs4  rw,hard,proto=tcp,timeo=600,retrans=2
D 18831 train.py
[Sat Dec 13 08:12:01 2026] nfs: server 10.0.4.20 not responding, still trying
```

Exit code 124 means `timeout` stopped the `ls`. The mount is `hard`, and the process is in `D` state.

#### Root cause

The NFS server restarted, and the client kept the old state for the mount. With a `hard` mount, the client retries forever instead of returning an error. A process waiting in the kernel for that reply sits in `D` state, and it ignores `SIGKILL` until the wait ends.

#### Fix

First restore the server. Check the export from the node, with `showmount -e 10.0.4.20` and `rpcinfo -p 10.0.4.20`. If the export is back, the hang usually clears on its own within a minute or two.

If the server is still bad, unmount with force, and then with lazy detach as a last step. A forced unmount works on most NFS mounts. A lazy unmount hides the mount from new processes but may leave the stuck processes waiting.

```bash
sudo umount -f /mnt/models
sudo umount -l /mnt/models
sudo mount /mnt/models
```

Do not kill the training job until you know the checkpoint state. If the job must restart, check the last saved checkpoint on the shared storage first.

#### How you verify

```bash
timeout 5 ls /mnt/models; echo "exit=$?"
ps -eo stat,pid,comm | awk '$1 ~ /^D/'
```

The `ls` must return with exit 0. No process should remain in `D` state for this mount.

#### Prevention

Use `x-systemd.automount` with `x-systemd.idle-timeout` in fstab, so that the mount is checked on access and can be dropped when idle. Keep `hard` for checkpoint and model data, because a soft mount can return a partial read as success. Monitor the NFS server, and page on `not responding` in the kernel log.

### Scenario 19: the wrong default route sends internet traffic out the wrong NIC

#### Task statement

The node reaches the internal network, but the internal package mirror times out from the same node. A second NIC was added yesterday. Make all outbound traffic leave through `eth0` again, and keep the setting after a reboot.

#### Hints you would try first

```bash
ip -br addr
ip route
ip route get 1.1.1.1
ping -c 2 10.0.1.1
curl -sI --max-time 5 https://mirror.internal/ | head -n 1
```

#### What the output shows

Example output:

```text
default via 10.0.2.1 dev eth1 proto dhcp src 10.0.2.20 metric 100
default via 10.0.1.1 dev eth0 proto static metric 600
10.0.1.0/24 dev eth0 proto kernel scope link src 10.0.1.5
1.1.1.1 via 10.0.2.1 dev eth1 src 10.0.2.20
```

The route to the internet uses `eth1`, because its default route has the lower metric. The gateway `10.0.2.1` does not forward to the mirror network.

#### Root cause

The new NIC got a default route from DHCP with metric 100. The route on `eth0` has metric 600. Linux picks the lower metric when two default routes exist, so outbound traffic goes to the new NIC, which has no path to the internal mirror.

#### Fix

Remove the bad default route now. Keep the console or a second session open while you change routes on a remote node.

```bash
sudo ip route del default via 10.0.2.1 dev eth1
ip route get 1.1.1.1
```

That change lasts until the next DHCP renewal. For a durable fix, edit the network config. On netplan, set `dhcp4-overrides` with `use-routes: false` for `eth1`, or give `eth0` a lower metric. On NetworkManager, set `ipv4.never-default yes` for the second connection.

#### How you verify

```bash
ip route get 1.1.1.1
curl -sI --max-time 5 https://mirror.internal/ | head -n 1
```

The route must show `dev eth0`. The mirror must return a status line. After a reboot, the same route must still be the default.

#### Prevention

Mark secondary interfaces so they never provide a default route. Check `ip route` after each network change, and test from the node once the change is in place.

### Scenario 20: DNS lookups take five seconds, then fail

![Slow DNS lookups: where the five seconds go](/img/tr/linux-13/07-slow-dns.jpg)

*Figure 1.30.1. Why a stale nameserver causes a five-second pause, how to diagnose it and the durable fix.*

#### Task statement

Every package install on the node pauses for about five seconds before it fails to resolve `mirror.internal`. The corporate DNS server is `10.0.0.2`. Make lookups answer quickly, and do not change the corporate DNS server.

#### Hints you would try first

```bash
cat /etc/resolv.conf
ls -l /etc/resolv.conf
resolvectl status
time getent hosts mirror.internal
```

#### What the output shows

Example output:

```text
nameserver 10.9.9.9
search corp.internal
-rw-r--r-- 1 root root 62 Dec 12 22:14 /etc/resolv.conf
Failed to connect to bus: No such file or directory
real 0m10.041s
```

The file is a plain file, not a link to the resolver stub. The server `10.9.9.9` is an old address that no longer answers. The resolver waits for the default timeout, then tries again.

#### Root cause

The resolv.conf file was written by hand, probably when the old DNS server was in use. Nothing manages it now, and it points at a server that no longer exists. The `systemd-resolved` service is not running, so no local resolver can help.

#### Fix

Set the correct server in the network configuration that owns the interface. Editing `/etc/resolv.conf` by hand works for a test, but a network manager may overwrite it at the next renewal. Confirm the right address from the task or from the DHCP lease before you change anything.

```bash
sudo cp -a /etc/resolv.conf /etc/resolv.conf.bak
sudo sed -i 's/10.9.9.9/10.0.0.2/' /etc/resolv.conf
```

For a durable fix on a node that uses systemd-resolved, enable the service, and link the file to the stub file that the service writes.

```bash
sudo systemctl enable --now systemd-resolved
sudo ln -sf ../run/systemd/resolve/stub-resolv.conf /etc/resolv.conf
```

#### How you verify

```bash
time getent hosts mirror.internal
```

The lookup must return an address, and the time must be well under one second.

#### Prevention

Let the network manager own resolv.conf, and set DNS servers in the network config. Keep an alert on DNS lookup time, not only on lookup failure, because slow DNS looks like a slow app.

### Scenario 23: the process hits the nofile limit

#### Task statement

The data loader in the `train-data` service fails with `Too many open files`. The job must keep running while you fix it, and the fix must survive a restart.

#### Hints you would try first

```bash
PID=$(systemctl show train-data -p MainPID --value)
grep 'open files' /proc/$PID/limits
ls /proc/$PID/fd | wc -l
systemctl show train-data -p LimitNOFILE
journalctl -u train-data -n 20 --no-pager | grep -i 'too many'
```

#### What the output shows

Example output:

```text
Max open files            1024                 1048576              files
1019
LimitNOFILE=1024
```

The soft limit is 1024, and the process has 1019 descriptors open. The hard limit is high, so the soft limit can be raised. The count was 980 an hour ago, so it is climbing.

#### Root cause

The loader opens a file for each shard, and it does not close the earlier ones. The count is close to the soft limit, and it keeps rising. The limit is one cause, but the leak is the real problem.

#### Fix

For the running process, raise the soft limit with `prlimit`. This does not restart the job.

```bash
sudo prlimit --pid "$PID" --nofile=65536:65536
```

For a durable change, set `LimitNOFILE=65536` in the unit, then reload and restart. The restart stops the job, so schedule it.

```bash
sudo systemctl edit train-data.service
sudo systemctl daemon-reload
sudo systemctl restart train-data.service
```

Then find the leak in the code, which is the fix that lasts.

#### How you verify

```bash
PID=$(systemctl show train-data -p MainPID --value)
grep 'open files' /proc/$PID/limits
ls /proc/$PID/fd | wc -l
```

The new limit must show 65536. The count must stop rising over ten minutes. A count that keeps climbing means the leak is still there.

#### Prevention

Set `LimitNOFILE` in every data service that opens many shards or sockets. Alert on the open-file count, and close files with a context manager or an explicit close. Note the difference between `Too many open files`, which is per process, and `Too many open files in system`, which means the system-wide `fs.file-max` is reached.

### Scenario 25: the host killed the data loader for memory

![OOM kills: host versus container limit](/img/tr/linux-13/11-oom-kills.jpg)

*Figure 1.30.5. Host-wide OOM versus a container memory-limit kill, exit code 137 and the evidence to read.*

#### Task statement

A training job died in the night. The kernel killed a process to free memory. Find out what was killed and why, and stop the kernel from choosing `sshd` or `kubelet` next time.

#### Hints you would try first

```bash
dmesg -T | grep -iE 'killed process|oom-kill' | tail -n 4
free -m
ps -eo pid,comm,rss --sort=-rss | head -n 5
cat /proc/$(pgrep -o sshd)/oom_score_adj
```

#### What the output shows

Example output:

```text
[Sat Dec 13 03:12:55 2026] oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,mems_allowed=0,global_oom,task_memcg=/system.slice/data-loader.service,task=python3,pid=20411,uid=1000
[Sat Dec 13 03:12:55 2026] Out of memory: Killed process 20411 (python3) total-vm:231882104kB, anon-rss:201113664kB
              total        used        free      shared  buff/cache   available
Mem:           251Gi       248Gi       1.4Gi       2.0Gi        3.1Gi       1.8Gi
0
```

`CONSTRAINT_NONE` means the whole host ran out of memory, not one cgroup. The killed process had 192 GiB resident. The `sshd` main process has an `oom_score_adj` of 0, which means the kernel could choose it.

#### Root cause

The data loader grew past the memory left after the other services. The kernel had no limit on the loader's cgroup, so the global OOM killer picked the largest process. The host had no reserved memory for system daemons.

#### Fix

Put a memory ceiling on the loader's unit, so that it is killed by its own cgroup and the host survives. Protect the system daemons with a lower OOM score.

```bash
sudo systemctl edit data-loader.service
```

Add these lines in the drop-in:

```text
[Service]
MemoryMax=160G
OOMScoreAdjust=500
```

Then add a protective value for `sshd` and `kubelet`, with `OOMScoreAdjust=-900` in their drop-ins. Reload systemd, and restart the loader when the job can stop.

#### How you verify

```bash
systemctl show data-loader.service -p MemoryMax,OOMScoreAdjust
cat /proc/$(pgrep -o sshd)/oom_score_adj
```

The unit must show the new values, and `sshd` must show `-900`. The next OOM event, if one happens, must name the loader's cgroup, not `CONSTRAINT_NONE`.

#### Prevention

Give every big job a memory limit that leaves room for the host, and reserve memory for the system in kubelet or in systemd slices. Alert on `MemAvailable` before it gets low. A limit that is too low for real use is a fix for the job, not a reason to remove the limit.

### Scenario 31: the NVIDIA module was not rebuilt after a kernel update

#### Task statement

The node was patched and rebooted overnight. Jobs fail at start, and `nvidia-smi` cannot reach the driver. Make the GPUs visible again on the current kernel.

#### Hints you would try first

```bash
uname -r
dkms status
lsmod | grep nvidia
modinfo -k "$(uname -r)" nvidia | head -n 3
nvidia-smi
```

#### What the output shows

Example output:

```text
6.8.0-51-generic
nvidia/550.127.05, 6.8.0-45-generic, x86_64: installed
(no output from lsmod)
NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.
```

The node booted into `6.8.0-51`, but the driver was built only for `6.8.0-45`.

#### Root cause

The DKMS build for the new kernel did not run. Either the kernel headers were not installed when the kernel was installed, or the build failed quietly. Without a module for the running kernel, no driver loads, and `nvidia-smi` has nothing to talk to.

#### Fix

Install the headers for the running kernel, then build and install the driver for it.

```bash
sudo apt install linux-headers-$(uname -r)
sudo dkms install -m nvidia -v 550.127.05 -k $(uname -r)
sudo depmod -a
sudo modprobe nvidia
```

If the build fails, read the log at `/var/lib/dkms/nvidia/550.127.05/build/make.log`. It names the missing header or compiler. If the build cannot succeed for the new kernel, boot the previous kernel from the menu, and hold the kernel package until the driver supports the new one.

#### How you verify

```bash
dkms status
nvidia-smi -L
```

`dkms status` must show `installed` for the running kernel. `nvidia-smi -L` must list each GPU.

#### Prevention

Install the headers with the kernel, and check `dkms status` after each kernel update, before you put the node back in service. Upgrade the kernel and the driver together, and test on one canary node first.

### Scenario 32: a GPU fell off the bus

#### Task statement

One GPU on the node is missing. `nvidia-smi` lists seven GPUs instead of eight, and the job that needs eight will not start. Find the cause, and restore the eighth GPU if you can. If it cannot be restored, leave the node in a safe state for the team.

#### Hints you would try first

```bash
nvidia-smi -L
dmesg -T | grep -i xid | tail -n 5
lspci -nnk -d 10de: | head -n 12
nvidia-smi -q | grep -i -A2 'gpu lost\|xid'
```

#### What the output shows

Example output:

```text
GPU 0: NVIDIA H100 80GB HBM3 (UUID: GPU-...)
GPU 1: NVIDIA H100 80GB HBM3 (UUID: GPU-...)
GPU 2: NVIDIA H100 80GB HBM3 (UUID: GPU-...)
... (seven lines in total, GPU 5 is absent)
[Sat Dec 13 11:02:44 2026] NVRM: Xid (PCI:0000:9b:00): 79, pid=0, GPU has fallen off the bus.
[Sat Dec 13 11:02:44 2026] pcieport 0000:98:00.0: AER: Uncorrectable error
```

Xid 79 means the GPU stopped answering on the PCIe bus. The kernel also logged a PCIe error on the port above the GPU.

#### Root cause

This is a hardware or link fault, not a software setting. The GPU or its PCIe link dropped, which can come from a loose riser, a failing slot, a power event, or a failing GPU. No software change on the host brings back a GPU that the bus has lost.

#### Fix

Keep the node out of service first, so no new job lands on it. Cordon the node in Kubernetes, and move the pods away.

```bash
kubectl cordon gpu-node-05
kubectl drain gpu-node-05 --ignore-daemonsets --delete-emptydir-data
```

Then ask the hardware team to check the riser and the slot, and to reseat the GPU during a planned power cycle. Do not run a driver reinstall as a fix for a lost device, because the driver cannot see the device at all.

#### How you verify

After the hardware work, `lspci -nnk -d 10de:` must list the device, and `nvidia-smi -L` must list all eight GPUs. Run a short test job, and check that the Xid errors stop in `dmesg`. Uncordon the node only after the checks pass.

```bash
kubectl uncordon gpu-node-05
```

#### Prevention

Alert on the GPU count per node, and on Xid messages in the kernel log. Keep the hardware team's runbook for reseating and for RMA. Do not put a job on a node with a missing GPU just because the scheduler still sees the others.

### Scenario 35: a container exits with code 137

#### Task statement

The `llm-server` container restarts often, and its exit code is 137. Find out whether the kernel killed it for memory, and raise the limit only if the real use needs it.

#### Hints you would try first

```bash
docker inspect llm-server -f 'oomkilled={{.State.OOMKilled}} exit={{.State.ExitCode}} restarts={{.RestartCount}}'
docker stats --no-stream llm-server
dmesg -T | grep -iE 'oom|killed process' | tail -n 4
cat /sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' llm-server).scope/memory.events   # systemd cgroup driver
```

#### What the output shows

Example output:

```text
oomkilled=true exit=137 restarts=4
CONTAINER    MEM USAGE / LIMIT
llm-server   15.8GiB / 16GiB
[Sat Dec 13 06:41:02 2026] oom-kill:constraint=CONSTRAINT_MEMCG ... task=python3 ...
oom_kill 4
```

The container's own memory limit is 16 GiB. The kernel killed the process because the cgroup hit the limit, which is `CONSTRAINT_MEMCG`.

#### Root cause

Exit code 137 is 128 plus 9, which means `SIGKILL`. Here the kernel sent it because the container's memory went past its limit. Usage climbs with each request, which points to a leak or to a load bigger than the limit was sized for.

#### Fix

Measure first. Watch the usage for an hour under normal load. If it levels off near the limit, raise the limit to the measured peak plus a margin. If it keeps climbing, the code leaks, and raising the limit only delays the next kill.

```bash
docker update --memory 24g --memory-swap 24g llm-server
```

The `docker update` change applies to the running container, but a compose or Kubernetes definition must match it, or the next deploy reverts it.

#### How you verify

```bash
docker inspect llm-server -f 'oomkilled={{.State.OOMKilled}} restarts={{.RestartCount}}'
docker stats --no-stream llm-server
```

The restart count must stop rising. The memory use must stay below the new limit under the same load.

#### Prevention

Size each container from the measured peak, and set requests equal to limits when the workload needs guaranteed memory. Alert on `oom_kill` in `memory.events`. Do not treat exit code 137 alone as proof of an OOM kill, because a `docker stop` that runs past its timeout also sends `SIGKILL`.

### Scenario 37: docker images fill the disk on a GPU node

#### Task statement

The node shows `DiskPressure`, and the root filesystem is at 97 percent. Free enough space that the kubelet stops evicting pods, and do not delete any image that a running container uses.

#### Hints you would try first

```bash
df -h /var/lib/docker
docker system df
docker images --format 'table {{.Repository}}\t{{.Tag}}\t{{.Size}}' | head -n 10
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
```

#### What the output shows

Example output:

```text
/dev/sda3  500G  485G  15G  97% /var/lib/docker
TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE
Images          64        9         212.4GB   188.1GB (88%)
Containers      14        4         2.1GB     0B (0%)
Local Volumes   22        6         41.8GB    12.6GB (30%)
Build Cache     310       0         73.5GB    73.5GB (100%)
```

Most of the space is in old images and in the build cache. Only nine images are active.

#### Root cause

Every build leaves layers and cache. Nobody removed old images or old build cache, so the disk fills. The kubelet's image garbage collection did not run, or its thresholds were set too high.

#### Fix

Remove what nothing uses. Docker keeps active images, so prune of unused images is safe for running containers. Build cache can go too, if no build is running.

```bash
docker image prune -a -f --filter "until=720h"
docker builder prune -f --filter "until=720h"
docker system df
```

The `until` filter keeps the recent images, which helps a rollback. Do not remove volumes unless someone has confirmed the data. Do not delete files under `/var/lib/docker` by hand, because the daemon tracks them.

#### How you verify

```bash
df -h /var/lib/docker
kubectl describe node gpu-node-02 | grep -i diskpressure
```

The disk must drop well below the eviction threshold, and the `DiskPressure` condition must go to `False`.

#### Prevention

Set image garbage collection thresholds in the kubelet, and run a scheduled prune with an age limit. Alert on disk use at 80 percent, and keep the build cache capped.

## 4. Practice drill

### Basics before you start

A drill is a practice task with the answer hidden. The goal is to solve it on your own, in the same order you would in a real round. Set a timer, write your commands down, and compare your path with the answer afterwards, even when you reached the right result.

Each drill gives you only the task statement. Work on it for ten to fifteen minutes on a test machine, using the routine from part 1. Write down your first three commands before you open the answer. The answer is hidden in a details block, so open it only when you have a result of your own, or when you are stuck for more than five minutes.

### Drill 1: the API answers only on the server

The API on port 8000 answers when you run `curl` on the server, but a client on another host gets no reply. Make it reachable on the server's address, and keep the port.

<details>
<summary>1. What is the cause, and what do you change?</summary>

Run `ss -tlnp` first. If the listener shows `127.0.0.1:8000`, the process was told to bind to loopback only. Find the bind address in the unit with `systemctl cat`, change `127.0.0.1` to `0.0.0.0`, then run `sudo systemctl daemon-reload` and `sudo systemctl restart`. Check with `ss -tlnp | grep 8000`, which must show `0.0.0.0:8000`, and then test from another host.
</details>

### Drill 2: a unit that fails with 203

The `backupd` service fails at each run, and its status shows exit status 203 with `EXEC`. Make the service run the backup script, which must stay at the same path.

<details>
<summary>2. Why does systemd report 203, and what do you change?</summary>

Status 203 with `EXEC` means systemd could not start the program. Run `ls -l` on the script path, and `head -n 1` to read the interpreter line. If the file mode lacks the execute bit, set it with `sudo chmod 755` on the script. If the `ExecStart` value is a relative path, change it to an absolute path. Then run `sudo systemctl daemon-reload`, restart the unit, and confirm that `systemctl show backupd -p ExecMainStatus,Result` shows `0` and `success`.
</details>

### Drill 4: a user cannot read a file with a correct mode

The user `ops` runs `cat /srv/data/report.csv` and gets `Permission denied`. The file mode is `644`, and it is owned by `root`. Fix the access without changing the file's mode.

<details>
<summary>4. Which part of the path blocks the user?</summary>

Run `namei -l /srv/data/report.csv`. The output shows the mode of each directory on the path. Usually a parent directory has no execute bit for `others`, for example `drwx------ root root` on `/srv/data`. The kernel needs `x` on every directory on the path before it reads the file. Fix it with `sudo chmod o+x /srv/data`, or with a group: `sudo chgrp ops /srv/data` and `sudo chmod g+x /srv/data`. Check with `sudo -u ops cat /srv/data/report.csv`. Also check with `getfacl` if the mode looks right but the access is still denied, because an ACL can block the user.
</details>

### Drill 5: load is high but the CPUs are idle

A node shows a load average of 30 on a 16-CPU host, and `top` shows the CPUs mostly idle. Find what the tasks wait for, and name the fix.

<details>
<summary>5. How do you show the wait, and what is the likely fix?</summary>

Run `vmstat 1 5`, and look for a high `b` and a high `wa`. Run `ps -eo stat,pid,wchan:32,comm | awk '$1 ~ /^D/'`, to list the tasks in uninterruptible sleep and the kernel function each one waits in. If many tasks wait in one network filesystem function, a hung NFS mount is the likely cause. Check `dmesg -T | tail` for `not responding`. Restore the storage server or the network path first. Do not start with `kill -9`, because `D` tasks ignore signals until the wait ends.
</details>

### Drill 6: key login for the CI user is refused

The `ci` user cannot log in with its key, and the `ssh -v` output says `Permission denied (publickey)`. Make the key login work, and keep password login off.

<details>
<summary>6. What do you check on the server, and what do you change?</summary>

On the server, read the auth log for `Authentication refused` and the reason. Check the modes with `ls -ld /home/ci /home/ci/.ssh` and `ls -l /home/ci/.ssh/authorized_keys`. A home directory that is group-writable makes `sshd` refuse the key when `StrictModes` is on. Fix it with `sudo chmod go-w /home/ci`, `sudo chmod 700 /home/ci/.ssh`, and `sudo chmod 600 /home/ci/.ssh/authorized_keys`, and make sure the owner is `ci`. Test with `ssh -v ci@HOST true` from the client. Keep a second session open while you change the server.
</details>

### Drill 8: the node boots into emergency mode

After you added a new data disk to `/etc/fstab`, the node boots into emergency mode. Restore the boot, and keep the data disk mounted at `/data`.

<details>
<summary>8. What do you check, and what does the fstab line need?</summary>

From the emergency shell, run `systemctl --failed`, and read the journal with `journalctl -b -p err --no-pager`. Run `findmnt --verify --verbose` to find the bad line. Compare the UUID in fstab with the output of `blkid`, and fix any typo. Make the root filesystem writable with `mount -o remount,rw /` if needed. Add `nofail` and a device timeout, such as `x-systemd.device-timeout=10s`, so a missing disk cannot block boot. Run `mount -a` to test, then `systemctl daemon-reload`, and leave emergency mode with `systemctl default`. Check the result with `systemctl is-system-running` and `findmnt /data`.
</details>

### Drill 9: DNS lookups are slow

Each lookup on the node takes about five seconds. `/etc/resolv.conf` lists `nameserver 192.168.50.2`, and that server was decommissioned last month. The corporate DNS server is `10.0.0.2`. Make lookups fast, and keep the setting after a reboot.

<details>
<summary>9. How do you confirm the cause, and how do you make the fix last?</summary>

Run `time getent hosts mirror.internal`. A delay of about five seconds means the first server does not answer, and the resolver waits for its timeout. Run `ls -l /etc/resolv.conf` and `resolvectl status` to see who manages the file. Change the nameserver in the network configuration that owns the interface, for example netplan or NetworkManager, and apply it. Test the fix with the same `time getent` command, and check that the lookup returns in under a second. A hand edit to resolv.conf works for a test, but the next network renewal can overwrite it.
</details>

### Drill 10: the GPU driver is missing after a reboot

After the node rebooted on a new kernel, `nvidia-smi` reports that it cannot communicate with the driver. `lsmod` shows no `nvidia` module, and `dkms status` lists only the old kernel. Make the driver load on the running kernel.

<details>
<summary>10. What do you install, and in what order?</summary>

Run `uname -r` to confirm the running kernel. Install its headers with `sudo apt install linux-headers-$(uname -r)`. Build and install the driver for that kernel with `sudo dkms install -m nvidia -v VERSION -k $(uname -r)`, where `VERSION` is the driver version that `dkms status` shows. Run `sudo depmod -a`, then `sudo modprobe nvidia`. Check with `dkms status`, which must show `installed` for the running kernel, and with `nvidia-smi -L`, which must list every GPU. If the build fails, read the make log that DKMS names in its output.
</details>

## 5. Cheat sheet by area

### Basics before you start

A cheat sheet is a short list of commands that you look up under pressure. It is grouped by question, such as disk, network, or services, so that you can find the right area in a few seconds. Learn the first five lines of each group by heart, and use the rest as a reference.

Keep this section open during a practice run. The commands are grouped by the question they answer. Each one is safe to run as a first look, unless a comment says otherwise.

```bash
# Who and where
whoami; hostname; uptime; cat /etc/os-release | head -n 2

# Load, memory, pressure
free -m
vmstat 1 5
cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
ps -eo stat,pid,ppid,pcpu,pmem,comm --sort=-pcpu | head -n 15
ps -eo stat,pid,wchan:32,comm | awk '$1 ~ /^D/'
ps -eo stat,pid,ppid,comm | awk '$1 ~ /^Z/'

# Disk and inodes
df -h
df -i
sudo du -xh --max-depth=1 /var | sort -h | tail -n 10
sudo lsof +L1
sudo find /path -xdev -printf '%h\n' | sort | uniq -c | sort -rn | head -n 5
iostat -xz 1 3
sudo smartctl -a /dev/sda
sudo nvme smart-log /dev/nvme0

# Mounts and fstab
findmnt
findmnt --verify --verbose
mount -a                      # tests fstab, mounts what is missing
lsblk -f
sudo blkid

# Services and units
systemctl --failed --no-pager
systemctl status UNIT --no-pager
systemctl cat UNIT
systemctl show UNIT -p Result,ExecMainStatus,NRestarts
systemctl list-dependencies UNIT
systemd-analyze verify /etc/systemd/system/UNIT.service
systemd-analyze critical-chain UNIT
sudo systemctl daemon-reload
sudo systemctl reset-failed UNIT

# Logs
journalctl -u UNIT -n 50 --no-pager
journalctl -p err -b --no-pager | tail -n 30
journalctl -k -b --no-pager | tail -n 30      # kernel messages this boot
journalctl --disk-usage
dmesg -T | tail -n 30

# Network
ip -br addr
ip route
ip route get 1.1.1.1
ss -tlnp
ss -tnp state established
sudo lsof -iTCP -sTCP:LISTEN -nP
curl -v --max-time 5 http://HOST:PORT/
timeout 3 bash -c '</dev/tcp/HOST/PORT' && echo open || echo closed
sudo nft list ruleset
sudo ufw status verbose

# DNS
cat /etc/resolv.conf
resolvectl status
time getent hosts NAME

# Time and TLS
timedatectl
chronyc tracking
chronyc sources -v
openssl s_client -connect HOST:443 -servername HOST </dev/null 2>/dev/null | openssl x509 -noout -dates

# Users, permissions, sudo
id USER
namei -l /path/to/file
getfacl /path
ls -ld ~USER ~USER/.ssh
sudo -l -U USER
visudo -c
sudo ausearch -m avc -ts recent
getenforce
sudo aa-status

# Limits and processes
cat /proc/PID/limits
ls /proc/PID/fd | wc -l
sudo prlimit --pid PID --nofile=65536:65536
pgrep -af NAME
ps -ef --forest
sudo renice -n 10 -p PID
sudo strace -p PID -f -e trace=file,network     # attach and watch calls, Ctrl-C to stop

# Packages and kernel modules
sudo dpkg --audit
sudo dpkg --configure -a
apt-mark showhold
uname -r
dkms status
lsmod | grep NAME
sudo modprobe NAME
modinfo -n NAME
sysctl KEY
systemd-analyze cat-config sysctl.d

# GPU and containers
nvidia-smi
nvidia-smi -L
lspci -nnk -d 10de:
dmesg -T | grep -i xid
docker ps -a
docker logs NAME
docker inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' NAME
docker system df
crictl ps -a
kubectl describe pod POD
kubectl logs POD --previous
kubectl get events --sort-by=.lastTimestamp | tail -n 20
```

## 6. How it fails

These are the mistakes that cost the most time and points in a timed console task. Read them once before your practice runs, and read them again after each run.

1. Changing several things before reading one output. A fix that works is then impossible to explain, and a fix that fails leaves three changes to undo. Change one thing, then test it.

2. Reading the first error and stopping. The first line in a log is often a symptom. Read the earliest error after the last change, and the last error before the failure, because they often differ.

3. Editing a file before testing the syntax. Use `nginx -t`, `sshd -t`, `visudo -c`, `findmnt --verify`, `systemd-analyze verify`, and `apachectl configtest` where they apply. A broken file that is reloaded takes the service down with it.

4. Forgetting `daemon-reload` after a unit edit. systemd keeps the old unit in memory until you reload it. The restart then runs the old command, and the change looks like it did nothing.

5. Restarting when a reload is enough, or reloading when a restart is needed. A config that is read at start needs a restart. A service with `ExecReload` can take a reload. Check the unit's `ExecReload=` line if you are not sure.

6. Using `kill -9` as the first step. The process gets no chance to write its state, and a `D` state process ignores the signal anyway. Send `SIGTERM` first, wait, then escalate.

7. Deleting a log that a process holds open. The space does not come back, and the next person sees a full disk with no file to find. Truncate through `/proc/PID/fd`, or rotate the log properly.

8. Running `chmod -R 777` or `chmod -R` on a home or system directory. The mode of every file changes, and `sshd` and other services may refuse to run. Find the real owner, and change only what the task needs.

9. Turning off SELinux, AppArmor, or the firewall to get past one denial. The checker may pass, but the box is now less safe, and you have hidden the cause. Read the denial, and fix its label, profile, or rule.

10. Rebooting without a plan. A reboot can stop a box at the boot screen, for example after an fstab error. Test fstab with `mount -a` and `findmnt --verify` first, and make sure you can reach the console.

11. Forgetting that the fix must survive a reboot. A `sysctl -w`, a `chmod`, or a `setcap` on a running process may vanish at the next boot. Save the change in the file that loads at boot, and check it with a reboot if the task allows one.

12. Lock-file deletion. A lock file is not stale just because it exists. Check with `fuser` or `lsof` that no process holds it. Then remove it, or better, wait for the holder.

13. Working on the wrong host. Run `hostname` before each change, particularly when a task names several machines. In Kubernetes, check the context with `kubectl config current-context`.

14. Skipping the verify step. A service that started is not the same as a service that answers. Test from the same view as the checker, then test once more after a restart.

15. Running long commands without a time limit. A `curl` or an `ls` on a hung mount never returns. Put `timeout 5` in front of commands that touch the network or a mount, so you keep your session.

16. Narration that stops. A silent candidate gives the interviewer nothing to score. Say the symptom, the hypothesis, the check, and the result, even when they are short.

17. Losing the second session. Editing SSH, sudoers, the firewall, or the routing table can cut off your access. Keep the working session open until the new session has been tested.
