---
id: "ph-linux-10"
title: "The command line, text tools and SSH"
sidebar_label: "10. Shell, text tools, SSH"
sidebar_position: 10
description: "Shell basics, redirection and pipes, grep, sed, awk, find and xargs, and working remotely with SSH."
---
# The command line, text tools and SSH

> **Purpose:** Be able to use the shell safely, inspect and transform operational data, automate repeatable tasks, and connect to remote systems. This is the interview-level overview; keep advanced scripting and command references in the full chapter.

## Interview quick pass

**Shell execution (30 sec).** The shell parses a command, performs expansions and redirections, then executes a builtin or searches `PATH` for a program. Quoting controls whether word splitting and globbing occur. Exit status is the contract for automation; pipelines need `pipefail` when an earlier command's failure must propagate.

**Text and remote operations:** use small composable tools, but preserve field boundaries and handle filenames safely (NUL delimiters with `find -print0` and `xargs -0`). SSH authenticates the server and user, then encrypts the session; verify host keys rather than disabling checking. Use `ProxyJump` instead of exposing your agent to a bastion, and `tmux` for reconnectable interactive sessions.

**Safe defaults:** quote variables, use absolute paths in automation, enable `set -o pipefail` where appropriate, dry-run destructive `rsync --delete`, and never disable SSH host-key verification to suppress an error.

## 1.2 The command line: shells, commands, pipes and redirection

### 1. Terminal, shell, command: three different things

Here is a confusion you can watch on any team. Someone says "the terminal is broken" when the remote machine is fine, then spends an hour in the wrong place. Most people blur three things together when they type a line. Keep them apart, and half of the confusion goes away.
- A **terminal** (terminal emulator) is the window where text appears and where your keystrokes go. Today it is a program such as Terminal, iTerm, GNOME Terminal, or the SSH client in your window. Historically it was a physical keyboard-and-screen device. That is why the Linux kernel still has "TTY" devices, short for teletype.

### 5. Expansion and quoting: the rules that explain "weird" behaviour

![Shell expansion, quoting and exit status](/img/linux-prelims/58b-expansion-exit-status.jpg)
*Figure: How the shell expands and quotes a command, and how exit status chains commands.*
Here is a line that looks harmless and does something strange: `cp $src /backup`. It works on your laptop and fails on the cluster, because the file name has a space in it. Before it runs a command, the shell expands several kinds of text, and this section is about those expansions. These are the ones you will use every day.
```bash
file="my report.txt"
printf '<%s>\n' $file          # unquoted: two words
printf '<%s>\n' "$file"        # quoted: one word
echo *.conf                    # see what the glob becomes
echo "$(date +%F)-run"         # command substitution inside quotes
```

### 6. Standard streams, redirection and pipes

![Standard streams, redirection, pipes, exit status and text tools grep sed awk](/img/linux-prelims/35-shell-text-pipelines.jpg)
*Figure: streams and redirection, pipes, exit status, quoting, and grep, sed, awk, cut, sort, uniq, xargs in a log pipeline.*
Picture a command whose output you are logging to a file. The file fills with results, the errors still flash past on your screen, and you wonder why the log is incomplete. The reason is that the shell gives every program three separate channels, and most people only watch one of them.

### 7. Exit status and combining commands

Suppose a job script runs three steps, the middle one fails, and the script still reports success. The culprit is not the script's logic but the way it reads exit statuses. When a process ends, it hands a small integer back to its parent. That number is the **exit status**, also called the exit code. By convention, **0 means success**, and any other value means failure. The shell stores the status of the last command in `$?`.
You can chain commands based on that status, which is how a well-written script stops at the first problem instead of pushing on through it.

### How it fails

Each of the eight entries below starts from a symptom you can see, so match your own screen against them. Find the one that matches, then run the diagnose step before you change anything. Changing the first thing that looks wrong is how a small failure becomes a long afternoon.
#### 1. A space in a filename, an unquoted variable
**Symptom:** `cp: cannot stat 'my': No such file or directory`, or a loop acts on half-names. **Cause:** the shell splits an unquoted expansion on spaces. **Diagnose:** `printf '<%s>\n' $var` shows the pieces. **Fix:** quote every expansion, as in `"$var"` or `"$@"`. For file lists, consider NUL separators, such as `find -print0 | xargs -0` (chapter 1.4).

## 1.4 Text-processing essentials: grep, sed, awk, find, xargs, sort

### 1. The model: lines of text flowing through small tools

Suppose a training log has gone wrong, and you want to know which error message appears most often. No single tool does that on its own, not even a very clever one. Yet the answer is one short line of shell, because these tools were designed to be joined.
Most Unix text tools share one design. Each one reads **lines** from files or from standard input. It does one small thing to each line, and then writes its lines to standard output. Because every tool takes lines and gives back lines, the output of one tool becomes the input of the next, through the pipes you met in chapter 1.2. A pipeline is just that arrangement, and it can do something no single tool in the chain can do by itself.

### 2. Regular expressions from scratch

![Regular expressions, grep and text tools: cut, sort, uniq, sed, awk, find, xargs](/img/linux-prelims/37a-text-tools.jpg)
*Figure: regex basics, grep, cut/sort/uniq, sed, awk, find and xargs pipelines.*
Suppose you want every line that begins with a date, or every line that mentions `ERROR` or `FATAL`. A plain word search cannot describe a request like that. You need a way to describe the *shape* of the text rather than one exact piece of text.

### 3. `grep`: filter lines

Say a training run has failed, and its log holds hundreds of thousands of lines. You do not want all of them. You want the few lines that matter, and that is the job of `grep`.
`grep PATTERN [file...]` prints every line that matches the pattern. Give it a file name and it reads that file. Leave the file name out and it reads standard input, which is why it fits so naturally into pipelines. The options below are the ones you will use constantly.
```bash
grep -n "ERROR" train.log                        # errors with line numbers
grep -c "ERROR" train.log                        # how many
grep -iE "nccl|timeout" train.log | head         # case-insensitive, either word
grep -C 3 "Xid" <(dmesg -T)                      # three lines around each GPU fault
grep -rn --include='*.yaml' "nvidia.com/gpu" .   # which manifests request GPUs
grep -v '^#' /etc/slurm/slurm.conf | grep -v '^$'   # a config without comments and blank lines
if grep -q "OOM" job.out; then echo "ran out of memory"; fi
```

### 8. Comparing files and handling structured text

#### `diff`, `comm`, `cmp`
Suppose two config files look almost the same, and one of them broke a service. You need to see the exact difference between them, not a vague impression that they look alike. These commands show it.

### How it fails

Most text-pipeline failures look like the tools are lying to you. They are not. Each failure below has a common cause, and each has a fix you can apply in a minute.
#### 1. Different sort order or "wrong" results on two machines: locale

## 1.5 Working remotely: SSH keys, file transfer, tmux and editors

### 1. How SSH works

![SSH: handshake, keys, agent, config, tunnels, file transfer and tmux](/img/linux-prelims/35b-ssh-tmux.jpg)
*Figure: SSH handshake and trust, keys, agent, config, tunnels, scp/rsync and tmux sessions.*
Picture your first connection to a GPU server. You type the hostname and press Enter, and instead of a login prompt your terminal stops to ask you a question about a fingerprint. Many newcomers click through it without reading a word. That question is there to protect you, so this section explains what it is really asking.

### 3. Using SSH day to day

#### Running commands, with or without a terminal
Often you want one answer from a server, not a full session. You want the kernel version, or the number of GPUs, and then you want to be back at your own prompt. The commands below show the common forms.
```bash
ssh gpu01                               # interactive shell
ssh gpu01 uptime                        # run one command and return
ssh gpu01 'nvidia-smi -L | wc -l'       # quote it so YOUR shell does not pipe locally
ssh -t gpu01 htop                       # -t forces a terminal, needed for interactive full-screen tools
ssh gpu01 'bash -s' < local_script.sh   # run a local script on the remote host
```

### 4. Copying files: `scp`, `sftp`, `rsync` and cloud tools

You have a directory to move, and a choice to make. Do you want one copy, or two trees kept in step? The answer decides the tool. SSH includes two built-in file transfer protocols, `scp` and `sftp`. They pair with `rsync`, and with ad-hoc HTTP or FUSE tools. Brian Ward's *How Linux Works* summarizes when to pick each tool.
Read the table by matching your goal to a row. A one-off copy suits `scp`, while a directory you keep in step suits `rsync`. Notice why `scp -r` falls short for directories, too.

### 5. Sessions that survive: `tmux`

You start a long build over SSH, close the laptop lid, and walk away. When you come back, the connection is gone and so is the build. This happens because every program started in that terminal receives a hangup signal when the connection drops. Laptop sleep, Wi-Fi trouble and a firewall idle timeout can all cause it.
For anything interactive and long, such as a build, a debugging session or a data conversion, run it inside a terminal multiplexer. tmux, or `screen` in older setups, keeps the session alive on the server, independent of your connection. You reconnect and reattach, and the work is still there.

### How it fails

The failures below are the ones you will meet most often. Read each one as a short pattern: what you see, why it happens, and what to check first.
#### 1. `Permission denied (publickey)`
The server refuses your key, and the message tells you very little. Check the likely causes in this order. First, the username may be wrong, or the public key is not in the target account's authorized_keys. Next, the permissions on `~/.ssh`, authorized_keys or the home directory may be wrong. The client may also offer the wrong key when many keys are loaded and `IdentitiesOnly` is missing. Finally, the server may disable public-key authentication. A cloud-metadata or OS Login service may overwrite authorized_keys. On Red Hat family systems, the SELinux context on `~/.ssh` may be wrong, and `restorecon -R ~/.ssh` fixes that. To diagnose, run `ssh -vvv user@host`, read the server's auth log, and inspect the modes with `ls -ld ~ ~/.ssh ~/.ssh/authorized_keys`. Then check the server settings with `sshd -T | grep -i -E "authorizedkeys|pubkey|password|permitroot"`. Fix the actual cause. Do not hide it by turning passwords on.

## What to be able to explain
- Explain the difference between shell parsing, command execution, standard streams and exit status.
- Write a safe pipeline that handles spaces, errors and structured output.
- Explain how SSH authentication, host verification and tunnelling work.
- Describe how you would make an operational script reliable and safe to rerun.
