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
| Service is down | `systemctl status NAME --no-pager`, then `journalctl -u NAME -n 50 --no-pager` | Bad config, a missing file, a crash at start, or a failed dependency | 1, 13, 14 |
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
| System feels frozen, swap is busy | `free -m`, `vmstat 1 5`, `cat /proc/pressure/memory` | Swap thrash, so the node is paging all the time | 26 |
| Disk is slow | `iostat -xz 1 3`, `dmesg -T`, `smartctl -a` or `nvme smart-log` | A failing device, or a saturated queue | table only, see the notes below |
| Permission denied on a file | `id`, `ls -l`, `namei -l PATH` | A parent directory without x, a wrong owner, an ACL, or a label | 6, 7, 8, 39 |
| Permission denied on a socket | `ls -l SOCKET`, then `ps -o user,pid,comm -C NAME` | The socket owner or mode blocks the service user | 6 |
| SELinux denial | `getenforce`, `ausearch -m avc -ts recent` | A file label or a port label is wrong | 7 |
| AppArmor denial | `aa-status`, `journalctl -k -b` and look for apparmor DENIED | The profile does not allow the path or the action | 8 |
| Cron job does nothing | `crontab -l`, `journalctl -u cron -n 30 --no-pager` | Missing PATH, a percent sign, or a missing log | 12, 27 |
| Zombie processes | `ps -eo stat,pid,ppid,comm`, look for Z | The parent never reads the exit status of its children | 24 |
| Too many open files | `cat /proc/PID/limits`, then count the entries in `/proc/PID/fd` | The nofile soft limit is reached | 23 |
| Mount fails | `findmnt`, `mount -v`, `dmesg -T`, `blkid` | A wrong device name, a wrong type, or a missing helper | 17 |
| Boot stops at emergency mode | `systemctl --failed`, `journalctl -b -p err`, `findmnt --verify` | A bad fstab line, usually a missing device | 16 |
| NFS hangs | `timeout 5 ls /mnt/share`, `nfsstat -m`, `dmesg -T` | The server is gone, or the handle is stale | 18 |
| SSH key rejected | `ssh -v user@host`, then `ls -ld ~/.ssh ~/.ssh/authorized_keys` on the server | Wrong modes or owner, or the key is not installed | 21 |
| sudo is broken | `visudo -c`, then `sudo -v` from an open root shell | A syntax error in a sudoers file | 22 |
| Package manager is broken | `dpkg --audit`, `sudo dpkg --configure -a`, `apt-mark showhold` | An interrupted install, or a lock held by another process | 30 |
| Kernel module is missing | `lsmod`, `modprobe NAME`, `uname -r` | The module was not built or installed for this kernel | 33 |
| DKMS module was not rebuilt | `dkms status`, `uname -r` | A driver built for the old kernel only | 31 |
| GPU is not visible | `nvidia-smi`, `ls -l /dev/nvidia*`, `lspci -nnk -d 10de:` | Driver missing, device lost, or runtime not wired | 31, 32 |
| Container will not start | `docker logs NAME`, `docker inspect NAME`, `journalctl -u containerd` | A bad entrypoint, a missing file, or a wrong runtime | 34 |
| Container exits with 137 | `docker inspect -f '{{.State.OOMKilled}}' NAME` | The memory limit or a forced kill | 35 |
| DNS fails inside a container | `docker run --rm alpine cat /etc/resolv.conf`, then the host resolv.conf | The host resolver points at loopback | 36 |
| DNS is slow or fails on the host | `cat /etc/resolv.conf`, `resolvectl status`, `getent hosts NAME` | A dead or wrong nameserver | 20 |
| Hostname causes slow sudo | `hostname`, `grep $(hostname) /etc/hosts` | The machine name is missing from hosts | table only, see the notes below |
| Default route is wrong | `ip route`, `ip route get 1.1.1.1`, `ip -br addr` | A second default route, or a wrong gateway | 20 |
| Certificate has expired | `openssl x509 -in FILE -noout -enddate` | The certificate was not renewed | 29 |
| TLS fails and dates look wrong | `timedatectl`, `chronyc tracking` | The clock is far from real time | 28 |
| Cron or a job runs twice | `pgrep -af NAME`, `ps -ef --forest` | No lock, so runs pile up | 27 |
| A sysctl setting is lost | `sysctl NAME`, `systemd-analyze cat-config sysctl.d` | Setting was never saved to a file that loads at boot | 38 |
| Logs fill the disk | `journalctl --disk-usage`, `du -sh /var/log/*` | No size limit, or no rotation | 9 |
| Container or root cannot write to a shared mount | `docker exec NAME id`, `ls -ln PATH`, `showmount -e SERVER` | The UID inside does not match the owner outside | 39 |
| Runaway process uses the CPU | `top -b -n 1`, `ps -eo pid,ni,pcpu,comm --sort=-pcpu` | One process takes most of the CPU, often a batch job | 27, and `renice` in part 1 |
| Node reports DiskPressure | `df -h /var/lib/containerd`, `crictl imagefsinfo` | Images or container writes fill the containerd disk | 37 |
| Service lacks network at start | `systemctl list-dependencies NAME`, `systemctl status systemd-networkd-wait-online` | The unit does not order after network-online | 15 |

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

### Scenario 1: nginx config typo after an edit

#### Task statement

The site on port 80 is down after an edit to the nginx config. Make the site serve again without changing the backend address.

#### Hints you would try first

```bash
systemctl status nginx --no-pager
nginx -t
journalctl -u nginx -n 20 --no-pager
```

#### What the output shows

Example output:

```text
nginx: [emerg] unknown directive "proxy_passs" in /etc/nginx/conf.d/app.conf:14
nginx: configuration file /etc/nginx/nginx.conf test failed
```

The status line says `failed`, and the journal repeats the same error. `nginx -t` gives the file name and the line number.

#### Root cause

A directive name has an extra letter, so nginx refuses to load the file. The running master process stays on the old config only if it was never restarted. After a restart, nothing listens on port 80.

#### Fix

Open the file, correct `proxy_passs` to `proxy_pass`, and keep the address the same. Test the file, then start the service, because it is down.

```bash
sudo cp -a /etc/nginx/conf.d/app.conf /etc/nginx/conf.d/app.conf.bak
sudo sed -i 's/proxy_passs/proxy_pass/' /etc/nginx/conf.d/app.conf
sudo nginx -t && sudo systemctl start nginx
```

#### How you verify

```bash
systemctl is-active nginx
curl -sI http://localhost/ | head -n 1
```

The service must report `active`, and the site must return an HTTP status line such as `HTTP/1.1 200 OK`. If the backend is down, you may see `502 Bad Gateway`. That is a different problem, and the fix is in the backend, not in nginx.

#### Prevention

Run `nginx -t` in the deploy script before any reload. Keep the config under version control, so that the diff shows the typo before it ships.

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

### Scenario 7: SELinux denial after data moved to /srv

#### Task statement

The static model card site returns 403 after the files were moved from a home directory to `/srv/modelcards`. Make the site serve the files, and keep SELinux enforcing.

#### Hints you would try first

```bash
getenforce
sudo tail -n 5 /var/log/nginx/error.log
ls -Zd /srv/modelcards /srv/modelcards/index.html
sudo ausearch -m avc -ts recent | tail -n 3
```

#### What the output shows

Example output:

```text
Enforcing
open() "/srv/modelcards/index.html" failed (13: Permission denied)
unconfined_u:object_r:user_home_t:s0 /srv/modelcards/index.html
type=AVC msg=audit(...): avc:  denied  { read } for  pid=2841 comm="nginx" name="index.html" scontext=system_u:system_r:httpd_t:s0 tcontext=unconfined_u:object_r:user_home_t:s0 tclass=file permissive=0
```

The file mode is fine. The label is `user_home_t`, and the web server domain `httpd_t` is not allowed to read that type.

#### Root cause

`mv` keeps the SELinux label of the file. The files still carry the home directory label, so the policy blocks nginx from reading them. The mode bits are not the problem.

#### Fix

Set the correct file context for the new path, then apply it to the files.

```bash
sudo semanage fcontext -a -t httpd_sys_content_t '/srv/modelcards(/.*)?'
sudo restorecon -Rv /srv/modelcards
```

The `semanage` command is in the `policycoreutils-python-utils` package on RHEL-family systems. Do not set permissive mode or disable SELinux to get past the error.

#### How you verify

```bash
ls -Z /srv/modelcards/index.html
curl -sI http://localhost/modelcards/ | head -n 1
sudo ausearch -m avc -ts recent | tail -n 2
```

The label must now show `httpd_sys_content_t`. The site must return 200, and no new denial should appear in the audit log.

#### Prevention

After moving data between directories, run `restorecon` on the new path. Copy with `cp -a` or `rsync -a` when you want fresh labels from the target policy, because a move keeps the old label.

### Scenario 8: AppArmor denial after a path change

#### Task statement

The `reportd` service fails to write its state file since the data directory moved from `/var/lib/reportd` to `/data/reportd`. Make the service write to the new path, and keep the AppArmor profile in enforce mode.

#### Hints you would try first

```bash
sudo aa-status | head -n 20
journalctl -k -b --no-pager | grep -i apparmor | tail -n 3
journalctl -u reportd -n 20 --no-pager
ls -l /etc/apparmor.d/ | grep reportd
```

#### What the output shows

Example output:

```text
kernel: audit: type=1400 audit(...): apparmor="DENIED" operation="open" profile="/usr/sbin/reportd" name="/data/reportd/state.db" pid=2110 comm="reportd" requested_mask="wc" denied_mask="wc" fsuid=998 ouid=998
reportd[2110]: sqlite3.OperationalError: unable to open database file
```

The denial names the profile and the path. The profile was written for the old directory.

#### Root cause

The AppArmor profile `/etc/apparmor.d/usr.sbin.reportd` lists `/var/lib/reportd/** rw,` and nothing for `/data`. AppArmor blocks the open at the kernel level, and the application only sees a database error.

#### Fix

Add the new path to the profile, reload the profile, and restart the service. Do not remove the profile.

```bash
sudo cp -a /etc/apparmor.d/usr.sbin.reportd /root/usr.sbin.reportd.bak
echo '  /data/reportd/** rwk,' | sudo tee -a /etc/apparmor.d/usr.sbin.reportd
sudo apparmor_parser -r /etc/apparmor.d/usr.sbin.reportd
sudo systemctl restart reportd
```

The line goes inside the profile block. Check the file once after the edit. If the task is urgent and you must see the rest of the behaviour first, `sudo aa-complain /usr/sbin/reportd` logs the denials without blocking them. Set enforce mode again after the fix.

#### How you verify

```bash
sudo aa-status | grep reportd
systemctl is-active reportd
journalctl -u reportd -n 5 --no-pager
```

The profile must show in enforce mode. The service must be active, and the journal must show no new `DENIED` lines for the new path.

#### Prevention

Change the AppArmor profile in the same change as any path move. Test the service with the profile in complain mode in staging, and read the logs for denials before enforcing.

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

### Scenario 12: a cron job does nothing

#### Task statement

The nightly backup does not run from cron, but it works when you run it by hand as the same user. Make cron run it every night at 02:00.

#### Hints you would try first

```bash
crontab -l
journalctl -u cron -n 30 --no-pager
grep -n '%' <(crontab -l)
cat /home/backup/backup.log | tail -n 5
```

The last command uses process substitution. If you prefer, copy the crontab to a file first.

#### What the output shows

Example output:

```text
0 2 * * * /home/backup/backup.sh >> /home/backup/backup.log
```

```text
CRON[4411]: (backup) CMD (/home/backup/backup.sh >> /home/backup/backup.log)
```

```text
/home/backup/backup.sh: line 6: aws: command not found
```

The job starts, but the script cannot find `aws`. The job runs with a short `PATH`.

#### Root cause

Cron runs jobs with a minimal `PATH`, usually `/usr/bin:/bin`. The AWS CLI is installed in `/usr/local/bin`, which cron does not search. Cron also does not read your login profile, so the path you have in your terminal does not apply.

#### Fix

Use the full path inside the script, or set `PATH` in the crontab. The safer fix is both: set `PATH` in the crontab, and use an absolute path for the critical tool.

```bash
crontab -e
```

Add this line above the job:

```text
PATH=/usr/local/bin:/usr/bin:/bin
```

The job line stays as it was. Inside the script, `/usr/local/bin/aws` is the explicit form.

#### How you verify

Run the script with the cron environment, and read the result.

```bash
sudo -u backup env -i HOME=/home/backup PATH=/usr/bin:/bin /home/backup/backup.sh
echo "exit=$?"
```

The exit code must be 0. Then wait for the next 02:00 run, or check the log file for a new run line with a timestamp.

#### Prevention

Use absolute paths in every cron script. Redirect output to a log, so the next failure is visible. Escape percent signs as `\%` in crontab lines. For work that must be reliable, consider a systemd timer, because its logs are clearer.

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

### Scenario 15: a unit starts before the network is up

#### Task statement

After a reboot, the `metrics-push` service fails because it cannot reach the metrics server. Make the service wait for the network to be ready, and make the fix survive a reboot.

#### Hints you would try first

```bash
systemctl status metrics-push --no-pager
systemctl cat metrics-push.service
systemctl list-dependencies metrics-push.service
systemctl status systemd-networkd-wait-online.service --no-pager
systemctl is-enabled systemd-networkd-wait-online.service
```

#### What the output shows

Example output:

```text
metrics-push[812]: dial tcp 10.0.9.14:9100: connect: network is unreachable
[Unit]
Description=Push metrics
After=network.target
[Service]
ExecStart=/usr/local/bin/metrics-push --target 10.0.9.14:9100
disabled
```

The unit orders itself after `network.target`, and the wait service is disabled.

#### Root cause

`network.target` only means that the network setup has started, not that an address has been set up. `network-online.target` is the one that waits for a working network, and it does nothing unless a wait service is enabled and something asks for that target. Here nothing does, so the service starts while the interface has no route yet.

#### Fix

Ask for the target, and order after it. Then enable the wait service that matches the network stack. Use `systemd-networkd-wait-online.service` when networkd manages the interfaces, and `NetworkManager-wait-online.service` when NetworkManager does.

```bash
sudo systemctl edit metrics-push.service
```

Add these lines in the drop-in:

```text
[Unit]
Wants=network-online.target
After=network-online.target
```

Then enable the wait service and reload.

```bash
sudo systemctl enable systemd-networkd-wait-online.service
sudo systemctl daemon-reload
```

#### How you verify

```bash
systemctl is-active network-online.target
systemd-analyze critical-chain metrics-push.service
```

The critical chain must show `network-online.target` before the service. A reboot is the real test, if the task allows it. After the reboot, the service must be active on its own.

#### Prevention

Use `After=network-online.target` together with `Wants=` for any unit that uses the network at start. Test with a reboot in the staging image. Do not rely on `network.target` for network clients.

### Scenario 16: a fstab typo sends the node to emergency mode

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

### Scenario 17: a mount fails because the disk changed its name

#### Task statement

After a reboot, `/data` is not mounted, and the job that writes there fails. The disk is still attached. Mount `/data` again, and make the mount survive the next reboot.

#### Hints you would try first

```bash
sudo mount /data
lsblk -f
sudo blkid
sudo file -s /dev/sdb
grep data /etc/fstab
```

#### What the output shows

Example output:

```text
mount: /data: wrong fs type, bad option, bad superblock on /dev/sdb, missing codepage or helper program, or other error.
NAME   FSTYPE  FSVER LABEL UUID                                 MOUNTPOINTS
sdb
sdc    xfs           6a1f0c2e-5d7b-4e8a-93c1-0f2b8d7e4a10
/dev/sdb: data
/dev/sdb /data xfs defaults 0 0
```

The data filesystem is now on `/dev/sdc`. `/dev/sdb` is an empty disk with no filesystem, so `mount` fails with a message about the wrong type.

#### Root cause

The fstab line uses the device name `/dev/sdb`. Linux names disks in the order it finds them, and after a reboot the order changed. The data disk became `sdc`, and the empty disk took the old name.

#### Fix

Use the UUID from `blkid` in fstab, and mount the disk by that UUID. Do not format `/dev/sdb`, because it may be a disk that someone needs.

```bash
sudo cp -a /etc/fstab /etc/fstab.bak
sudo sed -i 's#^/dev/sdb /data#UUID=6a1f0c2e-5d7b-4e8a-93c1-0f2b8d7e4a10 /data#' /etc/fstab
sudo findmnt --verify
sudo mount -a
```

#### How you verify

```bash
findmnt /data
df -h /data
```

The mount must show `xfs`, and the fstab line must use the UUID. A reboot is the final test when the task allows it.

#### Prevention

Always write fstab lines with UUIDs or with filesystem labels, and add `nofail` for data disks. Never format a disk to fix a mount error until you have identified its owner and contents.

### Scenario 18: a stale NFS mount hangs the job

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

### Scenario 21: ssh key login is refused

#### Task statement

The `deploy` user cannot log in with its key on `10.0.1.5`. Make key login work again. Password login must stay off.

#### Hints you would try first

From your laptop:

```bash
ssh -v deploy@10.0.1.5 true 2>&1 | grep -iE 'offering|denied|authentications'
```

On the server, as root:

```bash
ls -ld /home/deploy /home/deploy/.ssh /home/deploy/.ssh/authorized_keys
tail -n 5 /var/log/auth.log
sshd -T | grep -iE 'pubkeyauthentication|strictmodes|allowusers'
```

On a RHEL-family host, read `/var/log/secure` instead of `/var/log/auth.log`.

#### What the output shows

Example output:

```text
debug1: Authentications that can continue: publickey
deploy@10.0.1.5: Permission denied (publickey).
drwxrwxr-x 4 deploy deploy 4096 Dec 11 16:40 /home/deploy
drwx------ 2 deploy deploy 4096 Dec 11 16:40 /home/deploy/.ssh
-rw------- 1 deploy deploy  412 Dec 11 16:40 /home/deploy/.ssh/authorized_keys
sshd[3341]: Authentication refused: bad ownership or modes for directory /home/deploy
pubkeyauthentication yes
strictmodes yes
```

The `.ssh` directory and the key file are correct. The home directory is writable by its group, and `sshd` refuses that when `StrictModes` is on.

#### Root cause

Someone ran a recursive `chmod` on the home directory and gave the group write permission. `sshd` checks every directory on the path to the key file, and it refuses keys when the home directory is group-writable or world-writable.

#### Fix

Remove group and world write from the home directory. The other modes are already correct, so leave them alone unless a check says otherwise. Use a second session while you change the server.

```bash
sudo chmod go-w /home/deploy
sudo chmod 700 /home/deploy/.ssh
sudo chmod 600 /home/deploy/.ssh/authorized_keys
sudo chown -R deploy:deploy /home/deploy/.ssh
```

Do not turn on password login to get past this.

#### How you verify

```bash
ssh -v deploy@10.0.1.5 true
```

The command must exit with code 0, and the verbose output must show `Authenticated to` with the key.

#### Prevention

Do not run a recursive `chmod` on a home directory. Manage `authorized_keys` through the configuration tool, so the modes are set on every run. Keep `StrictModes yes`.

### Scenario 22: sudo is broken by a sudoers typo

#### Task statement

Nobody can use `sudo` on the GPU admin node. The file `/etc/sudoers.d/gpuops` was edited an hour ago. Make `sudo` work again for the `gpuops` group, with the same rights as before.

#### Hints you would try first

From the root shell that is still open, or from the console:

```bash
visudo -c
ls -l /etc/sudoers.d/
sed -n '1,5p' /etc/sudoers.d/gpuops
```

From a normal shell, the first command fails with a message that names the file. Read it, because it tells you where the error is.

#### What the output shows

Example output:

```text
sudo: parse error in /etc/sudoers.d/gpuops near line 3
sudo: no valid sudoers sources found, quitting
-rw-r----- 1 root root  112 Dec 13 08:40 gpuops
%gpuops ALL=(ALL NOPASSWD: ALL
```

The third line has an open parenthesis that is never closed. `sudo` stops reading everything when it sees a syntax error in any file, so no user gets sudo.

#### Root cause

A manual edit left a typo in a sudoers drop-in. Sudo parses every file in `/etc/sudoers.d` before it runs anything, so one bad line blocks all users, including root's own `sudo` calls.

#### Fix

Use a root shell, not `sudo`. Correct the line with `visudo`, which checks the syntax before it saves. The rule must read `%gpuops ALL=(ALL) NOPASSWD: ALL` if the group had full rights before. Check the old rule in your change record first.

```bash
visudo -f /etc/sudoers.d/gpuops
visudo -c
```

If the file cannot be fixed quickly, move it out of the directory and restore it later. Do not leave the broken file in place.

```bash
mv /etc/sudoers.d/gpuops /root/gpuops.broken
visudo -c
```

If you have no root shell and no console, boot the node from the GRUB menu, add `init=/bin/bash` to the kernel line for one boot, and run the same commands. Remount the root filesystem read-write first, because it starts read-only in that mode.

#### How you verify

```bash
visudo -c
sudo -l -U alice
```

`visudo -c` must print `parsed OK` for each file. The `sudo -l` output for an admin account must list the rights the group had before.

#### Prevention

Edit sudoers only with `visudo`. Keep a root shell open during any change. Do not put a dot in a sudoers drop-in name, because `sudo` ignores names with a dot. Manage the files through configuration management.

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

### Scenario 24: zombie processes pile up under a parent

#### Task statement

The `ingest` service has hundreds of `defunct` processes. New jobs begin to fail with `Resource temporarily unavailable`. Clear the zombies, and stop them from building up again.

#### Hints you would try first

```bash
ps -eo stat,pid,ppid,comm | awk '$1 ~ /^Z/' | head -n 5
ps -eo stat | grep -c '^Z'
ps -ef --forest | grep -A3 ingest | head -n 12
ps -o pid,ppid,stat,args -p 3190
```

#### What the output shows

Example output:

```text
Z     4131  3190 ingest-worker <defunct>
Z     4132  3190 ingest-worker <defunct>
412
3190 ingest python3 /opt/ingest/main.py
```

The zombies all have the same parent, `3190`, which is the ingest service. The count is 412.

#### Root cause

The parent starts child processes and never waits for them. When a child exits, the kernel keeps a small record for the parent to read, and that record is the zombie. Zombies use no memory, but each takes a process ID. Enough of them exhaust the PID space, and `fork` starts to fail.

#### Fix

A zombie cannot be killed, because it is already dead. The only fix is for the parent to read its children's exit status, or for the parent to exit, so that init takes over and reaps them. Restarting the parent is the fastest safe step.

```bash
sudo systemctl restart ingest
```

Sending a signal to the parent rarely helps, because most programs do not handle that signal. Use it only as a first try, and check the count after a few seconds. The durable fix is in the parent's code. Call `wait()` on each child, or use a call that waits for the child, such as `subprocess.run` in Python.

#### How you verify

```bash
ps -eo stat | grep -c '^Z'
ps -ef --forest | grep -c defunct
```

The count must drop to zero after the restart, and it must stay near zero over the next hour.

#### Prevention

Use a wait for every child process. In containers, run an init that reaps zombies, such as `docker run --init` or `tini`, so that orphaned children have a parent that reaps them. Watch the zombie count in the monitoring, and alert on it.

### Scenario 25: the host killed the data loader for memory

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

### Scenario 26: swap thrash makes the node nearly frozen

#### Task statement

SSH to a GPU node takes twenty seconds to answer, and the jobs are slow. Bring the node back to normal speed, and make sure one process cannot fill memory and swap again.

#### Hints you would try first

```bash
free -m
vmstat 1 5
cat /proc/pressure/memory
ps -eo pid,user,rss,comm --sort=-rss | head -n 5
dmesg -T | grep -i 'killed process' | tail -n 3
```

#### What the output shows

Example output:

```text
              total        used        free      shared  buff/cache   available
Mem:           503Gi       497Gi       1.2Gi       2.0Gi        4.1Gi       1.9Gi
Swap:           32Gi        31Gi       1.0Gi
procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----
 r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st
 1  9  31G     1G    4G    2G   8410 9120  9001  9120  812 1210  2 3 4 91 0
some avg10=94.21 avg60=88.10 avg300=61.02 total=...
full avg10=81.55 avg60=70.12 avg300=44.31 total=...
```

Swap in (`si`) and swap out (`so`) are both large and steady. The `wa` column is 91 percent, so the CPUs wait for the disk. PSI `full` shows that every task is stalled for memory.

#### Root cause

One process has grown to fill almost all of RAM. The kernel now pages constantly between memory and swap, which sits on a disk. The disk is slow, so the node spends its time moving pages rather than running work.

#### Fix

Stop or reduce the largest consumer first, so that RAM is free. Do this before anything else, because `swapoff` pulls the pages back into RAM and needs free memory.

```bash
ps -eo pid,user,rss,comm --sort=-rss | head -n 2
sudo kill <pid>
free -m
```

Use the real PID in place of `<pid>` in the command, which is written as a placeholder here. Once `free` shows more free RAM than the swap in use, you can turn swap off with `sudo swapoff -a`, and remove the swap line from `/etc/fstab`.

#### How you verify

```bash
free -m
vmstat 1 3
cat /proc/pressure/memory
```

The `si` and `so` columns must fall to near zero. The `full` value in PSI must drop. Then check that the job that was slow is running at its normal speed.

#### Prevention

Set a memory limit on each big service with `MemoryMax`. Set kubelet system reservations so that pods are evicted before the host swaps. Keep swap small, or off, on GPU nodes where a swap storm costs more than it saves.

### Scenario 27: a runaway cron job starts copies that never end

#### Task statement

The node is slow, and `ps` shows dozens of copies of the same sync script. Stop the extra copies, and stop the cron job from starting new ones while the previous run is still active.

#### Hints you would try first

```bash
pgrep -af sync-data.sh | head -n 5
pgrep -c -f sync-data.sh
ps -ef --forest | grep -A2 sync-data | head -n 8
crontab -l
```

#### What the output shows

Example output:

```text
4411 /bin/sh -c /opt/sync/sync-data.sh
4412 /bin/sh /opt/sync/sync-data.sh
4520 /bin/sh /opt/sync/sync-data.sh
(count: 38)
*/5 * * * * /opt/sync/sync-data.sh >> /var/log/sync.log 2>&1
```

The cron job runs every five minutes. Thirty-eight copies are running, which means each new run starts while the last one still runs, and the last one is slow because it is waiting on a remote system.

#### Root cause

The cron entry has no lock. When one run takes longer than five minutes, the next run starts on top of it, and the copies pile up. Each copy competes for disk and network, so each run takes even longer.

#### Fix

Stop the newest copies first. Keep the oldest copy only if it is making progress, which you can check with the log. Then add a lock and a timeout to the cron line, so that no second copy can start while one runs.

```bash
sudo pkill -f sync-data.sh
```

Use `pkill` with care, because the pattern matches every process that has the script name in its command line. Check the list first. Then change the cron entry to use `flock` and `timeout`.

```text
*/5 * * * * flock -n /run/sync-data.lock timeout 240 /opt/sync/sync-data.sh >> /var/log/sync.log 2>&1
```

#### How you verify

```bash
pgrep -c -f sync-data.sh
tail -n 3 /var/log/sync.log
```

The count must return to zero, or to one while a single run is active. The log must show a new run without an error.

#### Prevention

Put `flock -n` on every cron job that could overlap, and a `timeout` on every job that talks to a remote system. Log the start and end of each run, so that a slow run is visible before it piles up.

### Scenario 28: clock skew breaks TLS

#### Task statement

After a VM resumed from a pause, image pulls and calls to the internal API fail with certificate errors. The certificates are valid. Make TLS work again, without changing the certificates.

#### Hints you would try first

```bash
date -u
timedatectl
chronyc tracking
chronyc sources -v
openssl s_client -connect api.internal:443 -servername api.internal </dev/null 2>/dev/null | openssl x509 -noout -dates
```

#### What the output shows

Example output:

```text
Sat Dec 13 14:02:09 UTC 2026
System clock synchronized: no
NTP service: active
System time     : 412.6 seconds slow of NTP time
Leap status     : Not synchronised
notBefore=Dec 13 10:00:00 2026 GMT
notAfter=Dec 13 22:00:00 2026 GMT
```

The local clock is 412 seconds slow, and the certificate's `notBefore` date is ahead of the local time. TLS sees the certificate as not yet valid.

#### Root cause

After the pause, the VM clock fell behind, and chrony has not synced because it cannot reach its sources. The certificate is fine, but the clock is wrong, so the client rejects it.

#### Fix

Check the time source first. If `chronyc sources -v` shows `Reach 0` for each source, the network path to the server is broken. Fix the path, for example by opening UDP 123 to the chosen server, or by using the cloud provider's internal time source.

```bash
chronyc sources -v
sudo chronyc makestep
```

Run `makestep` when the node is idle, because a large step can upset software that runs at the time.

#### How you verify

```bash
chronyc tracking
timedatectl | grep synchronized
openssl s_client -connect api.internal:443 -servername api.internal </dev/null 2>/dev/null | openssl x509 -noout -checkend 0
```

The `Leap status` must read `Normal`. The `timedatectl` line must show `yes`. The `checkend` command returns 0 when the certificate is still valid now.

#### Prevention

Keep chrony running and enabled. Alert on `System clock synchronized: no`. Check the time after each resume from a pause, because a VM that was paused for a long time can jump.

### Scenario 29: an expired certificate

#### Task statement

The internal dashboard shows a certificate warning, and the scraper fails on TLS. Install a valid certificate for the dashboard, and do not turn off certificate checks in the client.

#### Hints you would try first

```bash
openssl s_client -connect dashboard.internal:443 -servername dashboard.internal </dev/null 2>/dev/null | openssl x509 -noout -subject -enddate
sudo ls -l /etc/nginx/ssl/
sudo openssl x509 -in /etc/nginx/ssl/dashboard.crt -noout -enddate
date -u
```

#### What the output shows

Example output:

```text
subject=CN = dashboard.internal
notAfter=Dec 12 23:59:59 2026 GMT
-rw-r--r-- 1 root root 1502 Oct 13 09:20 /etc/nginx/ssl/dashboard.crt
notAfter=Dec 12 23:59:59 2026 GMT
Sat Dec 13 14:05:00 UTC 2026
```

The certificate ended one day ago. The current date is after the end date, so every TLS client rejects it.

#### Root cause

The renewal job did not run, or its output was never put in place. The nginx config still points at the old certificate file, and the file is a year-old copy that was never replaced.

#### Fix

Obtain the new certificate from the issuer, or from the renewal tool the team uses, and place it at the path nginx reads. Keep the private key that matches it. Check the match before you reload.

```bash
sudo cp -a /etc/nginx/ssl/dashboard.crt /root/dashboard.crt.expired
sudo cp /tmp/new/dashboard.crt /etc/nginx/ssl/dashboard.crt
sudo openssl x509 -in /etc/nginx/ssl/dashboard.crt -noout -enddate
sudo nginx -t && sudo systemctl reload nginx
```

The copy from `/tmp` is a placeholder for wherever the new certificate came from. Check the key match with `openssl x509 -noout -modulus` and `openssl rsa -noout -modulus` on the two files, and compare the hashes.

#### How you verify

```bash
openssl s_client -connect dashboard.internal:443 -servername dashboard.internal </dev/null 2>/dev/null | openssl x509 -noout -enddate
curl -sI https://dashboard.internal/ | head -n 1
```

The end date must be in the future, and the response must be a normal status line.

#### Prevention

Alert on certificate expiry thirty days before the end date, not on the day of expiry. Automate the renewal and the reload together, so that a new file is always used. For Kubernetes, check the kubelet client certificate under `/var/lib/kubelet/pki/` the same way.

### Scenario 30: dpkg was interrupted and apt refuses to install

#### Task statement

`apt install` stops with `dpkg was interrupted`. An upgrade on the node was cut off when the SSH session dropped. Finish the interrupted work, and install the `jq` package.

#### Hints you would try first

```bash
df -h /
df -i /
sudo dpkg --audit
dpkg -l | grep -E '^(iU|iF|iH)'
sudo fuser -v /var/lib/dpkg/lock-frontend
```

#### What the output shows

Example output:

```text
Setting up nvidia-utils-550 (550.127.05-0ubuntu1) ...
dpkg: error processing package nvidia-utils-550 (--configure):
iU  nvidia-utils-550  550.127.05-0ubuntu1  amd64  NVIDIA utilities
```

The state `iU` means unpacked but not configured. The disk and inodes are fine, and no process holds the lock.

#### Root cause

The upgrade stopped after the files were unpacked but before the post-install script ran. dpkg records the package as half done, and it refuses new installs until that work is finished.

#### Fix

Finish the configuration first. Read every line the command prints. If the configure step fails again, read its error, and do not force the removal of the package.

```bash
sudo dpkg --configure -a
sudo apt-get -f install
sudo apt-get install jq
```

Do not use `--force-all` or `--nodeps` to get past the error. Do not delete the lock files while a process uses them. If a driver package is in the list, check its build logs before you continue, because a failed driver build can also block the kernel.

#### How you verify

```bash
sudo dpkg --audit
jq --version
```

`dpkg --audit` must print nothing, and `jq` must print its version.

#### Prevention

Run long upgrades in `tmux` or `screen`, or as a scheduled job with its own log, so a dropped session does not cut the upgrade. Use `unattended-upgrades` with a window, and keep the lock and log in view.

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

### Scenario 33: a kernel module is missing after a kernel upgrade

#### Task statement

After the kernel upgrade, the `vfio-pci` module that the device passthrough needs will not load. Make the module load on the current kernel, and keep it loaded at boot.

#### Hints you would try first

```bash
uname -r
ls /lib/modules/
sudo modprobe vfio-pci
modinfo vfio-pci | head -n 3
cat /etc/modules-load.d/*.conf
```

#### What the output shows

Example output:

```text
6.8.0-51-generic
6.8.0-45-generic
modprobe: FATAL: Module vfio-pci not found in directory /lib/modules/6.8.0-51-generic
modinfo: ERROR: Module vfio-pci not found.
vfio-pci
```

The directory for the new kernel does not exist under `/lib/modules`, so the modules for it were never installed. The list at boot asks for the module anyway.

#### Root cause

The kernel was installed without its module package. On Ubuntu, the modules for a kernel come from the `linux-modules` package for that version, and a minimal install may skip it. The old kernel still has its directory, so the node boots fine on the old kernel.

#### Fix

Install the module package for the running kernel. Check the package list first, so you install the right version.

```bash
sudo apt install linux-modules-$(uname -r) linux-modules-extra-$(uname -r)
sudo depmod -a
sudo modprobe vfio-pci
```

If the package is not available for this kernel, boot the previous kernel from the menu, and hold the kernel package until the packages are published.

#### How you verify

```bash
lsmod | grep vfio
modinfo -n vfio-pci
```

The module must show in `lsmod`, and `modinfo` must print a path under `/lib/modules/` for the running kernel. Reboot once, if the task allows it, to confirm the module loads at boot.

#### Prevention

Install the full module set with each kernel, and check `/lib/modules/$(uname -r)` after each update. Use a canary node to test a new kernel before the rest of the fleet moves.

### Scenario 34: a container will not start because its script cannot run

#### Task statement

The `worker` container exits as soon as it starts. The image worked on another host. Make the container start, and keep the same image tag.

#### Hints you would try first

```bash
docker ps -a --filter name=worker
docker logs worker
docker inspect worker -f '{{.State.ExitCode}} {{.State.Error}}'
docker run --rm --entrypoint /bin/sh worker -c 'head -c 40 /app/start.sh | od -c | head -n 3'
file /srv/worker/start.sh
```

#### What the output shows

Example output:

```text
exec /app/start.sh: no such file or directory
127 exec /app/start.sh: no such file or directory
/srv/worker/start.sh: Bourne-Again shell script, ASCII text executable, with CRLF line terminators
0000000   #   !   /   b   i   n   /   b   a   s   h  \r  \n
```

The file exists, but its first line ends in a carriage return. The kernel looks for an interpreter named `/bin/bash` plus a carriage return, which does not exist.

#### Root cause

The script was edited on Windows and saved with CRLF line endings. The shebang line now names `/bin/bash\r`, so the kernel cannot run it. The message says `no such file or directory`, which is confusing, because the file is there. The exit code 127 means the command was not found.

#### Fix

Convert the script to Unix line endings, and rebuild the image with the corrected file. Do not change the image tag until the fix is tested.

```bash
sed -i 's/\r$//' /srv/worker/start.sh
file /srv/worker/start.sh
```

Then rebuild, and run the container once locally.

#### How you verify

```bash
docker build -t worker:test /srv/worker
docker run --rm worker:test echo ok
```

The test must print `ok`, and the worker must reach its normal start line when run with its real command.

#### Prevention

Add a `.gitattributes` rule to keep shell scripts as LF, and add a check in CI with `file` that fails on CRLF. Exit code 126 means the file was found but cannot be run, and 127 means the program was not found. Use the code to choose the fix.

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

### Scenario 36: a container cannot resolve names

#### Task statement

The `fetcher` container cannot resolve `mirror.internal`, but the host can. Make name resolution work inside containers, and keep the host's DNS unchanged.

#### Hints you would try first

```bash
docker run --rm alpine cat /etc/resolv.conf
docker run --rm alpine nslookup mirror.internal
cat /etc/resolv.conf
cat /etc/docker/daemon.json 2>/dev/null
journalctl -u docker -n 10 --no-pager
```

#### What the output shows

Example output:

```text
nameserver 8.8.8.8
nameserver 8.8.4.4
nslookup: can't resolve 'mirror.internal'
nameserver 127.0.0.53
search corp.internal
(no daemon.json)
```

The host uses `systemd-resolved`, and its file lists only the loopback stub at `127.0.0.53`. The container gets `8.8.8.8` instead, which cannot see the internal names.

#### Root cause

Docker copies the host resolver list into each container. When that list contains only a loopback address, containers cannot use it, because the loopback address belongs to the host. Docker then falls back to public resolvers, which do not know `corp.internal`.

#### Fix

Point the Docker daemon at the real corporate DNS server, which is `10.0.0.2` in this example, and restart the daemon. Keep the host's file as it is.

```bash
sudo tee /etc/docker/daemon.json >/dev/null <<'JSON'
{
  "dns": ["10.0.0.2"],
  "dns-search": ["corp.internal"]
}
JSON
sudo systemctl restart docker
```

Restarting Docker stops the running containers unless they have a restart policy. Check the list of containers first.

#### How you verify

```bash
docker run --rm alpine nslookup mirror.internal
docker run --rm alpine cat /etc/resolv.conf
```

The lookup must return an address, and the resolv.conf inside the container must show `10.0.0.2`.

#### Prevention

Set the DNS servers for Docker in one place on each host, and test name resolution from a container in the node build check. Avoid a host resolver that lists only loopback unless the daemon has a DNS setting for it.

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

### Scenario 38: a sysctl setting breaks pod egress

#### Task statement

Pods on the node cannot reach the internet, but the node can. Someone recently edited the sysctl files. Restore the forwarding setting that the cluster needs, and make it survive a reboot.

#### Hints you would try first

```bash
sysctl net.ipv4.ip_forward net.bridge.bridge-nf-call-iptables
ls -l /etc/sysctl.d/
grep -r 'ip_forward' /etc/sysctl.conf /etc/sysctl.d /run/sysctl.d /usr/lib/sysctl.d 2>/dev/null
systemd-analyze cat-config sysctl.d | grep -n ip_forward
```

#### What the output shows

Example output:

```text
net.ipv4.ip_forward = 0
net.bridge.bridge-nf-call-iptables = 1
-rw-r--r-- 1 root root 88 Dec 13 07:50 /etc/sysctl.d/99-hardening.conf
net.ipv4.ip_forward = 0
```

Forwarding is off, and a hardening file sets it to zero. The bridge setting is on, which is what Kubernetes needs.

#### Root cause

Forwarding lets the node pass packets between interfaces, and pod traffic leaves the node through this path. A hardening file with `ip_forward = 0` turned it off. Nothing changes the running value except a reload or a reboot, so the change took effect at the last boot.

#### Fix

Remove the line from the hardening file, or change it to `1`, and apply the file. Check the other settings in the same file first, so that you do not undo other hardening.

```bash
sudo cp -a /etc/sysctl.d/99-hardening.conf /root/99-hardening.conf.bak
sudo sed -i 's/^net.ipv4.ip_forward = 0/net.ipv4.ip_forward = 1/' /etc/sysctl.d/99-hardening.conf
sudo sysctl --system
```

#### How you verify

```bash
sysctl net.ipv4.ip_forward
```

The value must be `1`. Then test egress from a pod, for example with `kubectl run -it --rm nettest --image=busybox --restart=Never -- wget -qO- -T 5 https://example.com`, or with a check the team uses.

#### Prevention

Do not set `ip_forward` to zero on a Kubernetes node. Keep sysctl changes in one file that the cluster build owns. When the settings are wrong for a bridge, check the `br_netfilter` module too, because `net.bridge.*` keys exist only when that module is loaded.

### Scenario 39: a container cannot write to an NFS share

#### Task statement

The training container runs as root and writes checkpoints to `/mnt/checkpoints`, which is an NFS export. Every save fails with `Permission denied`. Make the saves work, and keep the export's security setting for other clients.

#### Hints you would try first

```bash
docker exec train id
docker exec train ls -ln /mnt/checkpoints
ls -ln /mnt/checkpoints
findmnt /mnt/checkpoints
showmount -e 10.0.4.20
```

#### What the output shows

Example output:

```text
uid=0(root) gid=0(root) groups=0(root)
drwxr-xr-x 2 65534 65534 4096 Dec 12 18:30 /mnt/checkpoints
/mnt/checkpoints 10.0.4.20:/export/ckpt nfs4 rw,hard,proto=tcp
/export/ckpt   10.0.4.0/24(rw,sync,root_squash,no_subtree_check)
```

The directory is owned by UID 65534, which is `nobody`. The export has `root_squash`, so root from a client is mapped to `nobody` on the server.

#### Root cause

`root_squash` is a security setting. It stops a root user on a client from acting as root on the server. The container's root becomes `nobody` on the server, and the directory allows only its owner to write, so the write fails.

#### Fix

Do not turn off `root_squash` for the whole export. Give the container a user that the server expects, and let that user own the checkpoint directory on the server. Run the container with that UID and GID.

```bash
docker run --user 1000:1000 ... train
```

On the server, make the checkpoint directory owned by UID 1000 with a group the job uses. If the team must keep root in the container, use an export with `no_root_squash` only for this subnet and only for this path, and record the decision.

#### How you verify

```bash
docker exec train id
docker exec train sh -c 'touch /mnt/checkpoints/write-test && rm /mnt/checkpoints/write-test && echo ok'
```

The `touch` must succeed, and the output must show `ok`.

#### Prevention

Run containers with a numeric UID that owns the shared path, and never with root as a default. Treat `no_root_squash` as a security exception with a named owner. Check `ls -ln` during the node check, because names may not match between the client and the server.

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

### Drill 3: the disk is full but du finds little

The `/var` filesystem is at 98 percent. Someone reports that `du` finds only about 9 GB under `/var`, and the writer must keep running. Recover the space without restarting it.

<details>
<summary>3. How do you find the space, and how do you free it safely?</summary>

Run `sudo lsof +L1` and look for a line with `(deleted)` and a large size. Note the PID and the file descriptor number in the `FD` column. Check the process with `ls -l /proc/PID/fd`, which shows the descriptor and the deleted path. Free the space with `sudo sh -c ': > /proc/PID/fd/N'`, using the real PID and descriptor. Then confirm with `df -h /var`. Add a rotation rule with `copytruncate`, so that the next rotation does not repeat the problem.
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

### Drill 7: the cron job cannot find kubectl

The cron job that uploads the metrics runs every ten minutes, but its log says `kubectl: command not found`. Make it run correctly from cron, and keep the schedule.

<details>
<summary>7. What is the cause, and what do the crontab and script need?</summary>

Cron uses a short `PATH`, usually `/usr/bin:/bin`. The `kubectl` binary is likely in `/usr/local/bin`. Check with `which kubectl` in your shell. Add `PATH=/usr/local/bin:/usr/bin:/bin` above the job line, or use the full path in the script. Escape any percent sign in the line as `\%`, because a bare percent sign ends the command. Redirect output to a log with `>> /var/log/metrics.log 2>&1`. Test the cron environment with `env -i HOME=$HOME PATH=/usr/bin:/bin /path/to/script.sh`, and check that the exit code is 0.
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

## How to practise

Practise the routine on a small test machine or a virtual machine that you can rebuild. Two free browser-based sites offer timed Linux troubleshooting scenarios, and they are called SadServers and Killercoda. Use them to run the first two minutes at speed, then go back to the scenarios in part 3 and check your own answers. Write down each symptom, the first three commands, and the root cause, so that your notes grow into your own version of the decision table.
