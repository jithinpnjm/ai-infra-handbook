---
id: "tr-linux-10"
title: "Shell, text processing and SSH"
sidebar_label: "10. Shell, text and SSH"
sidebar_position: 10
description: "Shell basics, redirection and pipes, grep, sed, awk, find and xargs, log one-liners, and working remotely with SSH, tmux and network file sharing."
---

# Shell, text processing and SSH

It is 03:10 and an alert says a training node is out of disk. You log in, type a few commands, and get an answer in under a minute. You find the largest log, you count its error lines, and you see which process still holds a file that was deleted last week. None of this needs special tools. It needs the command line, a few text tools that snap together, and a secure way to reach the machine.

This chapter covers those three skills. The first part explains how the shell reads a line and runs programs. The second part shows how small text tools combine into pipelines that answer real questions about logs. The third part covers SSH, copying and sharing files between machines, keeping sessions alive, and reaching machines when SSH itself fails. Each part starts with plain basics, then goes into theory, then into interview depth. At the end, four practice cases walk through real troubleshooting from start to finish.

## 10.1 The command line: shells, commands, pipes and redirection

### Basics before you start

In simple words, the command line is a text box where you type instructions for the computer, and the computer runs them one by one.

Five words come up again and again in this part.

- **Terminal.** The window that shows text and takes your keystrokes. Terminal, iTerm, and the window your SSH client opens are all terminals.
- **Shell.** The program inside the terminal that reads your line and runs it. Bash and zsh are the two shells you will meet most. A shell is a normal program, not part of the kernel.
- **Command.** Anything you ask the shell to run. It can be a program on disk (such as `ls`), a builtin that the shell handles itself (such as `cd`), or a shortcut you defined.
- **Argument.** A word after the command that tells it what to act on, such as the file name in `cat notes.txt`.
- **Option.** A word that starts with a dash and changes how the command works, such as `-l` in `ls -l`.

One tiny example. In `ls -l /var/log`, the command is `ls`, the option is `-l`, and the argument is `/var/log`. The shell splits the line into these three words before `ls` ever starts.

### Why the shell matters

In simple words, the shell is the tool you use to ask the machine questions and to change it. Most servers have no desktop, so the shell is the only door you have. Scripts, installers and cluster tools are written as shell programs too.

### 1. Terminal, shell, command: three different things

Most people blur three things together when they type a line. Keep them apart and half the confusion goes away.

- A **terminal** (terminal emulator) is the window where text appears and where your keystrokes go: Terminal, iTerm, GNOME Terminal, or the SSH client in your window. Historically it was a physical keyboard-and-screen device, which is why the kernel still has "TTY" (teletype) devices.
- A **shell** is a program that runs inside the terminal. It prints a **prompt**, reads a line, interprets it, and runs the programs you ask for. It is an ordinary user-space program, not part of the kernel. Common shells: `sh` (the original Bourne shell and small modern relatives such as dash), **bash** (the default on most Linux distributions), zsh (the default on macOS), tcsh/csh and fish. Scripts and cluster tooling are overwhelmingly written for bash or plain `sh`.
- A **command** is whatever you ask the shell to run: a *program on disk* (`ls`, `python3`), a *shell builtin* handled inside the shell (`cd`, `export`), an *alias* (a shorthand), or a *shell function*.

To find your shell, run `echo $0` or `ps -p $$`. `/etc/shells` lists installed shells, your **login shell** is recorded in `/etc/passwd`, and `chsh` changes it. Do not change root's shell or the shell used by system scripts. A script's interpreter is chosen by its first line (`#!/bin/bash`), not by your login shell.

Three more facts are worth knowing early:

- **The shell is also a small programming environment.** Startup scripts, installers, package hooks and the glue in Slurm and Kubernetes tooling are all shell scripts.
- **Every Unix system needs a Bourne-compatible shell at `/bin/sh`.** On some distributions it is a link to bash. On **Debian and Ubuntu it is dash**, a smaller POSIX shell without bash extensions such as arrays and `[[ ]]`. A script that starts with `#!/bin/sh` but uses bash features works on one distribution and fails on another. Check with `ls -l /bin/sh`.
- **The prompt tells you where you are.** On Ubuntu and Debian it looks like `alice@gpu01:~/lab$` (user, host, working directory, where `~` is your home). Red Hat, Fedora and Amazon Linux use `[alice@gpu01 lab]$`. The prompt ends with `$` for a normal user and `#` for `root`.

In documentation, a leading `$` marks a command to type as a normal user, and a leading `#` marks one that needs root (run it with `sudo` so the action is logged). Not every line has the "program, options, arguments" shape. **Builtins** and **assignments before a command** (`NCCL_DEBUG=INFO python3 train.py`) are the exceptions you will meet most.

### 2. Anatomy of a command line

The shell first splits your line into **words** at spaces. The first word is the **command** and the rest are **arguments**. An argument that starts with `-` is usually an **option** (flag or switch) that changes what the program does.

```bash
ls -l -a /var/log
#  ^  ^  ^   ^
#  |  |  |   argument (what to act on)
#  |  |  option
#  |  option
#  command
```

Conventions you can rely on:

- Short options are one dash and one letter (`-l`), and can be combined (`-la` equals `-l -a`).
- Long options are two dashes and a word (`--all`) and read better in scripts.
- Some options take a value: `-n 20`, `--lines=20`, `-n20`.
- `--` means "end of options; everything after is an argument". It saves you when a filename begins with a dash: `rm -- -weird-file`.
- Almost every command accepts `--help`, and many accept `--version`.

#### What the shell does with a line

Between pressing Enter and a program starting, the shell reads, splits, expands, rewires, and only then starts anything. Knowing this order lets you predict what a line will do before you run it.

The program never sees your wildcards, variables or quotes. It only sees the final result. When you type `ls *.txt`, the shell replaces `*.txt` with the matching names before `ls` starts. `echo *.txt` prints what the shell produced, so use `echo` or `printf '%s\n'` as a free preview whenever you are unsure what a line will expand to.

#### How the shell finds a program: `PATH`

For a bare word such as `python3`, the shell first checks for an alias, a function or a builtin, in that order. If none matches, it searches the directories in the environment variable **`PATH`** from left to right and takes the first match.

```bash
echo "$PATH" | tr ':' '\n'      # show the search directories one per line
type -a python3                  # every way "python3" could resolve, in order
command -v python3               # the one that will run
which -a python3                 # similar, searches PATH only
```

If the wrong version of a tool runs, look at `PATH` order or an alias first. Section 8 goes deeper.

### 3. A survival kit of commands

About a dozen commands, learned well, are enough for your first week on a cluster. Paths, inodes and links are covered in chapter 3 of this book, and text-processing tools are in part 10.2 below.

| Command | What it does | The options you will really use |
|---|---|---|
| `pwd` | print the current directory | `-P` resolve symlinks |
| `ls` | list directory contents | `-l` long, `-a` dotfiles, `-h` human sizes, `-t` by time, `-r` reverse, `-R` recursive, `-d` the directory itself |
| `cd` | change directory (a *builtin*, because it must change the shell's own state) | `cd` home, `cd -` previous directory, `cd ..` parent |
| `mkdir` | create a directory | `-p` create parents, no error if exists |
| `rmdir` | remove an *empty* directory | |
| `touch` | create an empty file or update its timestamp | |
| `cp` | copy | `-r` directories, `-a` preserve everything, `-i` ask before overwrite, `-v` verbose |
| `mv` | move or rename | `-i`, `-n` never overwrite, `-v` |
| `rm` | remove files (no trash, no undo) | `-r` directories, `-i` ask, `-f` force |
| `cat` | print files, or join them | `-n` number lines |
| `less` | read a long file one screen at a time (`q` quits, `/` searches, `G` end, `F` follow) | `-S` no wrapping |
| `head`, `tail` | first or last lines | `-n 20`, `tail -f` follow a growing file |
| `echo`, `printf` | print text | `printf` is more predictable in scripts |
| `wc` | count lines, words, bytes | `-l` lines |

#### The forms of the basic commands

The one-line descriptions hide the forms you will use daily, and these are where a copy goes right or quietly goes wrong.

`cp` copies to a new name when the destination is a file name, and it copies into a directory when the destination is a directory. With several sources (`cp f1 f2 f3 dir`) the last argument is the destination and must be a directory. `cp -r` copies a tree, `cp -p` keeps permissions and timestamps (otherwise the copy gets your defaults and the current time), and `cp -i` asks before overwriting. `mkdir -p a/b/c` creates parents and stays quiet if they exist, and `mkdir -m 750 dir` sets the mode at creation. `cat > notes.txt` creates a file from the keyboard (end with Ctrl-D), and `cat a b c > all` merges files (use `>>` to append).

`mv` depends on its arguments. `mv file1 file2` renames and silently replaces an existing `file2` (`-i` asks, `-n` refuses). `mv dir1 dir2` renames the directory if `dir2` does not exist, but moves `dir1` into `dir2` if it does. `mv file dir` moves it in under the same name, and `mv file1 dir/file2` moves and renames at once. Inside one filesystem a move is only a rename of a directory entry, so it is instant.

`touch` creates an empty file, or updates the modification time of an existing one. That is handy for testing build tools that recompile on change.

`rm` refuses directories unless you pass `-r`. `rmdir` removes only empty directories. `rm -r dir` removes everything inside, and few commands do more damage, especially as root. Never combine `-r` with a bare `*`, and check the line twice.

`ls -F` marks types (`/` directory, `*` executable, `@` symlink). The columns of `ls -l` are the type and permissions, the hard link count, the owner, the group, the byte size, the modification time and the name. Learn to read them once and every later chapter gets easier.

`cd` is a builtin because every process has its own working directory, and a child cannot change its parent's. An external `cd` would change its own directory and exit, leaving your shell where it was. The same applies to `export`, `alias`, `source`, `ulimit` and `umask`. A normal script runs in a child shell, so its directory and variable changes vanish when it exits. `cd` alone goes home and `cd -` toggles to the previous directory.

Paths work like this. `..` is the parent, and `.` is the current directory (`./prog` runs `prog` from here). A path that starts with `/` is absolute, anchored at the single root. Any other path is relative to the working directory, so `bin` inside `/home/admin` means `/home/admin/bin`, while `/bin` is the system directory.

`cat` as a window onto standard input. Run `cat` with no arguments and it seems to hang. It is waiting on standard input, which the kernel connects to your terminal. Type lines and it echoes them. Ctrl-D on an empty line sends end-of-file and `cat` exits, while Ctrl-C kills it with an interrupt signal. A filter command given no file arguments reads standard input (section 6).

A first session to type line by line on a Linux VM. Everything stays inside a scratch directory, and these lines were not run on live hardware, so check the output yourself.

```bash
pwd                                  # where am I?
mkdir -p ~/lab/day1/{src,notes}      # make a small tree (brace expansion creates both subdirs)
cd ~/lab/day1
touch notes/todo.txt src/main.py
ls -lR                               # long, recursive listing
echo "install the driver" > notes/todo.txt
cat notes/todo.txt
cp notes/todo.txt notes/todo.bak
mv notes/todo.bak notes/old.txt
ls notes
rm notes/old.txt                     # gone; there is no undo
```

#### The one habit that prevents most disasters

`rm` has no trash, `rm -r` descends into directories, and `rm -f` suppresses warnings. `rm -rf` has destroyed production data many times, usually pointed at the wrong path or at a path built from an empty variable. Build three habits:

1. Run `ls` with the exact same pattern first. If it lists what you expect, replace `ls` with `rm`.
2. Never put an unquoted variable in a destructive command. Use `rm -rf -- "${DIR:?DIR is empty}/build"` so `:?` aborts if `DIR` is empty or unset.
3. Prefer `rm -i` interactively, and keep `-f` out of your muscle memory.

### 4. Getting help without leaving the terminal

Linux ships with a lot of built-in documentation, so what matters is finding the answer fast.

```bash
man ls                         # read the manual page for ls
ls --help | less               # a short usage summary; works for most GNU tools
man -k "copy files"            # search manual names and descriptions (same as apropos)
type cd ; help cd              # for shell builtins use 'help', not 'man'
info coreutils                 # the GNU 'info' manuals, sometimes more detailed
ls /usr/share/doc | head       # package-supplied documentation
```

Manual pages are grouped into numbered **sections** (`ls(1)`, `socket(2)`).

| Section | Contains | Example |
|---|---|---|
| 1 | user commands | `man 1 ls` |
| 2 | system calls | `man 2 execve` |
| 3 | C library functions | `man 3 printf` |
| 5 | file formats and configuration files | `man 5 passwd`, `man 5 slurm.conf` |
| 7 | overviews, conventions and encodings | `man 7 signal`, `man 7 cgroups` |
| 8 | system administration commands | `man 8 mount` |

Sections 4 and 6 (devices and games) are rarely useful. When a name exists in several sections, pass the number: `man 5 passwd` is the file format, `man 1 passwd` the command.

Man pages are reference material, not tutorials. They list options alphabetically, so scan rather than read. As an administrator you will use sections 1, 5, 7 and 8 most. When you know what a tool should do but not its name, `man -k sort` (or `apropos sort`) searches names and one-line descriptions. Inside `man`, `/word` searches forward, `n` jumps to the next match and `q` quits. `command --help` gives a fast option check, and some packages ship only README files under `/usr/share/doc`. On a cluster, the manual of the exact version installed on the machine is authoritative. Trust `man slurm.conf` on your login node over any blog post.

A common first reaction is to type `man ls`, see a wall of text, and give up. The problem is expectation, not difficulty. A manual page is a reference, not a lesson. Scan for the option you need instead of reading from the top. Help output can be noisy too. `ls --help` is a good example, so pipe long output through `less` and search inside it with `/`.

The GNU Project moved much of its documentation to **info** (texinfo). Info pages often go further than a man page, but they are harder to use. Run `info command` to open one. Patience is the real skill. If you are impatient, ask a colleague, and when you know what a tool should do but not its name, search by keyword. Here is what `man -k sort` prints, with lines removed for space:

```
$ man -k sort
--snip--
comm (1) - compare two sorted files line by line
qsort (3) - sorts an array
sort (1) - sort lines of text files
sortm (1) - sort messages
tsort (1) - perform topological sort
--snip--
```

Each line gives the page name, its section number and a short description. Read the section number before you open a page, because the same name can appear in several sections.

### 5. Expansion and quoting: the rules that explain "weird" behaviour

![Expansion and quoting](/img/tr/linux-10/01-expansion-quoting.jpg)

*Figure 10.1.1. The order the shell expands a command line, and what quotes do.*

The shell expands text before a command runs. That is why a command that works on your laptop can fail on a cluster. Take `cp $src /backup`. With a plain file name it works everywhere. With a name that has a space in it, the command breaks in a way that looks random. Before running a command, the shell expands several kinds of text.

| Kind | Example | Becomes |
|---|---|---|
| Tilde | `~`, `~alice` | home directory of you, or of alice |
| Variable | `$HOME`, `${USER}` | the variable's value |
| Command substitution | `$(date +%F)` | the command's output, for example `2026-10-23` |
| Arithmetic | `$((3 * 7))` | `21` |
| Brace expansion (bash and zsh) | `file{1..3}.txt`, `{a,b}` | `file1.txt file2.txt file3.txt`, `a b` |
| Globbing (wildcards) | `*.log`, `data?`, `[abc]*` | the matching file names |

Globbing. `*` matches any run of characters including none, `?` exactly one character, `[abc]` one of the listed characters, `[0-9]` one in a range, and `[!c1-c2]` one not in the range. The shell matches names in the filesystem before the program runs. Globs never cross a `/`, and `*` does not match hidden files (names starting with a dot).

When nothing matches, bash passes the pattern through unchanged, so `ls *.xyz` looks for a file literally named `*.xyz`. zsh stops with "no matches found", which trips up people moving scripts between a Mac and a Linux server. In bash, `shopt -s nullglob` makes an unmatched glob expand to nothing, which is often what a loop wants.

A trap for anyone coming from Windows: `*.*` does not mean "all files". It matches only names containing a dot. Use `*`. To pass a literal `*` to a program (as with `grep` and `find` patterns), single-quote it. If a `*` reaches a program unexpanded, the program, not the shell, decides what it means.

For hidden files, `.*` is a trap because it also matches `.` and `..`, and `rm -r .*` has damaged real systems. Use `.[!.]*` or `.??*`, and for anything destructive prefer `find` (part 10.2).

Braces differ from globs because they generate words without looking at real file names. `ls *.{cxx,h,la}` becomes `ls *.cxx *.h *.la`, and `cp config{,.bak}` becomes `cp config config.bak` even though the second file does not exist yet.

Hostile or accidental file names. A name that begins with a dash can be read as an option, so a file called `-rf` can turn `rm *` into trouble. The remedy is `--`: `rm -- -f` removes a file named `-f`.

Quoting decides which expansions happen, and it is the most useful skill in this section.

| Form | Effect | Example |
|---|---|---|
| `'single quotes'` | everything is literal, nothing expands | `echo '$HOME and *'` prints `$HOME and *` |
| `"double quotes"` | variables, `$(...)` and backslash escapes still work; wildcards and word splitting are suppressed | `echo "home is $HOME"` |
| `\` backslash | escapes the next single character | `echo \$HOME`, `touch my\ file` |

The most important rule in shell scripting is to double-quote your variable expansions (`"$var"`, `"$@"`, `"$(cmd)"`). An unquoted `$var` is split on whitespace and then glob-expanded. With `file="my report.txt"`, `cp $file /backup` becomes `cp my report.txt /backup`, three arguments. `cp "$file" /backup` is correct.

#### Special characters: the names to know

Spoken names help when you talk Linux with others ("pipe", "bang"). Many of these characters mean something to the shell, so quote or escape them when you want them literally.

| Character | Names | Common uses |
|---|---|---|
| `*` | star, asterisk | glob; "zero or more" in regular expressions |
| `.` | dot | current directory; hidden-file prefix; separator in names |
| `!` | bang | negation; history expansion (`!!`) |
| `\|` | pipe | connect commands |
| `/` | slash | directory separator; `/pattern` searches in `less`, `man`, `vim` |
| `\` | backslash | escape the next character; line continuation (never a directory separator) |
| `$` | dollar | variables, command substitution; end of line in regular expressions |
| `'` | single quote | literal string |
| `` ` `` | backtick | old form of command substitution (use `$(...)`) |
| `"` | double quote | string that still expands variables |
| `^` | caret | start of line in regular expressions; negation in `[^...]`; `^C` means Ctrl-C |
| `~` | tilde | home directory |
| `#` | hash | start of a comment; the root prompt |
| `[ ]` | square brackets | character sets in globs and regular expressions; `[ ]` as a test command |
| `{ }` | braces | brace expansion, grouping, `${var}` |

Predict, then check. Guess each output before you press Enter, then compare.

```bash
file="my report.txt"
printf '<%s>\n' $file          # unquoted: two words
printf '<%s>\n' "$file"        # quoted: one word
echo *.conf                    # see what the glob becomes
echo "$(date +%F)-run"         # command substitution inside quotes
```

### 6. Standard streams, redirection and pipes

![Streams and pipes](/img/tr/linux-10/02-streams-pipes.jpg)

*Figure 10.1.2. File descriptors, redirection order, pipes, exit status and chaining.*

If you log a command's output to a file and the errors still flash on screen, the reason is that every program has three separate channels and most people watch only one.

Every process starts with three open **file descriptors**, small integers the kernel uses to refer to an open file, pipe, terminal or socket:

| FD | Name | Default is | Used for |
|---|---|---|---|
| 0 | standard input (stdin) | the keyboard | data the program reads |
| 1 | standard output (stdout) | the terminal | normal results |
| 2 | standard error (stderr) | the terminal | error and diagnostic messages |

Errors travel in a separate stream on purpose. You can capture results without mixing in warnings, and still see errors when output is redirected. The shell rewires these descriptors before it starts the program, which neither knows nor cares where they lead ("everything is a file", as chapter 1 of this book explains).

| Operator | Meaning | Example |
|---|---|---|
| `> file` | send stdout to file, overwriting it | `ls > list.txt` |
| `>> file` | append stdout to file | `echo run >> log.txt` |
| `< file` | read stdin from file | `wc -l < list.txt` |
| `2> file` | send stderr to file | `ls /nope 2> err.txt` |
| `2>&1` | make stderr go where stdout currently goes | `cmd > all.txt 2>&1` |
| `&> file` | (bash) both stdout and stderr to file | `cmd &> all.txt` |
| `> /dev/null` | discard output | `cmd > /dev/null 2>&1` |
| `<<EOF` ... `EOF` | here-document: feed text lines as stdin | see below |

`>` destroys the target's previous contents the moment the command starts, even if the command then fails. `sort data.txt > data.txt` empties the file before `sort` reads it. In bash, `set -o noclobber` makes `>` refuse to overwrite (force with `>|`), a worthwhile interactive safety net. Most commands accept file names directly, so `<` is rarely needed, but a few programs only read standard input.

Order matters. The shell processes redirections left to right. In `cmd > out.txt 2>&1`, stdout goes to the file, then stderr follows it, so both land in the file. In `cmd 2>&1 > out.txt`, stderr is pointed at the terminal first (where stdout is at that moment), and only then does stdout move to the file, so errors still appear on screen. Memorise the first form.

Pipes. `|` connects one command's stdout directly to the next command's stdin, with no temporary file. `ps -ef | grep slurmd | wc -l` is a complete example. The kernel keeps a small in-memory buffer between the processes, and both run at the same time. A pipe carries only stdout, so stderr still reaches the terminal unless you redirect it (`cmd1 2>&1 | cmd2`).

Tools that pair with redirection and pipes:

- `tee file` copies stdin to both stdout and a file. `make 2>&1 | tee build.log` shows the output and keeps a log (`tee -a` appends).
- `xargs` builds a command line from stdin (part 10.2).
- Here-documents write multi-line input inline, handy for creating config files from scripts.

```bash
cat > /tmp/job.sbatch <<'EOF'
#!/bin/bash
#SBATCH --nodes=2
echo "hello from $(hostname)"
EOF
```

Quoting the delimiter (`'EOF'`) stops the shell expanding `$` and backticks inside the text, so the file is written exactly as typed. Without quotes, `$(hostname)` would be replaced when the file is created, baking in a value instead of recording a command.

### 7. Exit status and combining commands

When a process ends it hands a small integer, the **exit status**, back to its parent. 0 means success and anything else means failure. The shell keeps the last status in `$?`.

```bash
ls /tmp ; echo "status=$?"       # 0
ls /nope ; echo "status=$?"      # non-zero (2 for GNU ls)
```

Chaining on status is how a script stops at the first problem instead of pushing on:

| Form | Runs the second command when |
|---|---|
| `a ; b` | always, after `a` ends |
| `a && b` | `a` succeeded (status 0) |
| `a \|\| b` | `a` failed (status non-zero) |
| `a & b` | `a` is started in the background, and `b` runs immediately |
| `(a; b)` | in a subshell (a child shell; variable changes do not leak out) |
| `{ a; b; }` | as a group in the current shell |

`mkdir -p build && cd build && cmake ..` stops at the first failure, and `command || echo "failed" >&2` reports a failure on stderr.

#### Exit codes you will meet in AI infrastructure

| Code | Meaning | Where you see it |
|---|---|---|
| 0 | success | everywhere |
| 1 | generic error | many tools |
| 2 | misuse of a command or syntax error | shells, many CLIs |
| 126 | found but not executable (permissions, wrong format) | scripts without `chmod +x` |
| 127 | command not found | wrong `PATH`, missing package |
| 128 + N | killed by signal N | `130` = Ctrl-C (SIGINT 2); `137` = SIGKILL (9); `143` = SIGTERM (15) |

The `128 + N` rule explains many incidents. A Kubernetes container that exits with 137 was killed with SIGKILL, most often by the kernel's out-of-memory killer ("OOMKilled"). A Slurm job ending `0:9` was killed the same way, by a cgroup memory limit or an administrator's `scancel`. Exit 143 is a polite SIGTERM, such as Kubernetes asking a pod to stop. When you see 137 in a pod, check its memory limit first. You can reproduce it with `bash -c 'kill -9 $$'; echo $?`.

In a pipeline, the exit status comes from the last command only. `false | cat; echo $?` prints `0`, hiding the failure of `false`. In scripts, use `set -o pipefail` so the pipeline fails if any stage fails. The first failure case later in this part shows how a hidden stage causes a silent false success.

#### The strict-mode header for scripts

Three settings make a bash script stop at the first real problem. Most production scripts start with them.

```bash
#!/usr/bin/env bash
set -euo pipefail
```

`-e` exits as soon as a command fails. It does not stop for a failure inside an `if` test, or on the left side of `||`, because those failures are expected. `-u` treats an unset variable as an error, so a typo such as `$DIRR` stops the script instead of becoming an empty string. `pipefail` makes a pipeline fail when any stage fails, not only the last. Together they turn silent failures into loud ones. They do not replace checks, so still test critical results with `if`.

### 8. Environment variables, PATH and startup files

A command that works when you type it but fails inside the job usually differs in the environment. A shell keeps named **variables**, and the ones marked with `export` go into the **environment**, a block of `NAME=value` strings that every child inherits because the kernel copies it on `execve` (chapter 1 of this book covers how programs start).

```bash
name="alice"                    # shell variable: visible only to this shell
export CUDA_VISIBLE_DEVICES=0,1 # environment variable: inherited by children
env | sort | head               # list the environment (printenv is similar)
echo "$name $CUDA_VISIBLE_DEVICES"
bash -c 'echo "[$name] [$CUDA_VISIBLE_DEVICES]"'   # child sees only the exported one
NCCL_DEBUG=INFO python3 train.py     # set a variable for ONE command only
```

The child prints `[$name] [$CUDA_VISIBLE_DEVICES]` with the first pair empty, because a plain assignment never leaves the shell that made it.

Variables that matter throughout: `PATH` (command lookup), `HOME`, `USER`, `PWD`, `LANG` and `LC_ALL` (locale and sort order), `EDITOR`, `PAGER`, and the AI-specific ones you will set again and again: `CUDA_VISIBLE_DEVICES`, `NCCL_DEBUG`, `NCCL_SOCKET_IFNAME`, `OMP_NUM_THREADS`, `LD_LIBRARY_PATH`. A variable set in your terminal does not exist inside a Slurm job, a systemd service or a container unless it is passed along explicitly. Many "works interactively, fails in the job" mysteries come down to this.

Many man pages end with an ENVIRONMENT section that lists the variables the program honours. Use `env -i` to run a command with an empty environment. It is a quick way to find out whether something depends on a variable you forgot about.

#### Modifying `PATH` safely

```bash
export PATH="$HOME/bin:$PATH"      # prepend: your tools win
export PATH="$PATH:/opt/tool/bin"  # append: system tools win
```

Order is priority: the first matching directory wins. Never add an empty element or `.` to `PATH`, or any file in any directory you visit can shadow a real command.

Write the assignment with no spaces around `=` (`PATH=dir:$PATH`), or the shell tries to run a command called `PATH`. A typo such as `PATH=dir:$PAHT` leaves a nearly empty path and even `ls` reports "not found". The damage stays inside that shell, so close the window or run `exec bash` or `bash -l`. Permanent damage needs the same typo in a startup file, and even then you can fix it with full paths (`/usr/bin/vim ~/.bashrc`).

A plain assignment such as `STUFF=blah` creates a **shell variable**. `export STUFF` turns it into an **environment variable**. Programs read configuration from the environment (`LESS` holds your preferred `less` options).

#### Startup files: where the settings live

Startup files set defaults for the shell and other interactive programs. They decide how things behave when a user logs in. Most users never look at them, and they touch them only to add something handy, such as an alias. Over time those files fill up with unnecessary variables and tests. That clutter can cause annoying problems, and sometimes serious ones. Files whose names start with a dot are called **dot files**. The leading dot hides them from the default display of `ls`. Use `ls -a` to see `.bashrc`, `.ssh/` and `.gitconfig`.

When bash starts, the configuration files it reads depend on how the shell was started.

| Kind of bash shell | Reads (in order) | Examples |
|---|---|---|
| login shell (SSH login, `bash -l`) | `/etc/profile`, then only the first file it finds among `~/.bash_profile`, `~/.bash_login`, and `~/.profile` | what you get over SSH or on a text console |
| interactive non-login (a new terminal window on a desktop, or `bash` typed inside a session) | `~/.bashrc` | aliases, prompt, interactive functions |
| non-interactive (scripts, `ssh host command`, cron, Slurm batch steps) | nothing by default (only what `BASH_ENV` names) | automation and batch jobs |

Pay close attention to how bash handles login shells. It first executes `/etc/profile`. Then it looks in your home directory for `.bash_profile`, `.bash_login` and `.profile`, and it runs only the first one it finds. If `.bash_profile` exists, bash ignores `.bash_login` and `.profile` completely. This one rule explains a great many "my alias is missing over SSH" reports. You can force a login-style start with `bash -l -c 'cmd'`.

In bash, put your main configuration in `~/.bashrc`. Then have `~/.bash_profile` source `~/.bashrc`, so login and non-login interactive shells share one setup. One file to edit, one place to look when something is missing.

```bash
# Inside ~/.bash_profile
if [ -f "$HOME/.bashrc" ]; then
    . "$HOME/.bashrc"
fi
```

Inside `~/.bashrc`, check whether the shell is interactive before you run interactive-only commands. Look for `i` in the special `$-` option-flags variable.

```bash
# Inside ~/.bashrc: return early if non-interactive
case $- in
    *i*) ;;
      *) return ;;
esac
```

Other shells follow different rules. tcsh looks for `.tcshrc` and falls back to `.cshrc`. Even so, bash should be the default shell for new users, because it is the shell most scripts and cluster tools assume.

Six rules keep startup files from causing trouble on a server or cluster. Each one comes from an incident, not a theory.

1. Keep graphical settings, the `DISPLAY` variable and the terminal type (`TERM`) out of shell startup files. Not every shell runs in a graphical environment.
2. Do not print anything to standard output in a startup file. Output from `.bashrc` corrupts the wire protocol of file-transfer tools such as `scp`, `sftp` and `rsync`, which are non-interactive.
3. Never set `LD_LIBRARY_PATH` in a shell startup file. Overriding the dynamic linker search path globally breaks system binaries. Set it only inside an environment module or a job wrapper.
4. Comment default startup files well, and test new defaults from scratch with two fresh test user accounts before you distribute them.
5. Keep default editor settings small. A line such as `set showmatch` in `.exrc` is harmless. Anything that changes editor behaviour a lot is not.
6. Remember the non-interactive row of the table. `ssh host 'command'`, cron and Slurm batch scripts do not read `~/.bashrc` by default. So any `PATH` change that a batch job relies on must be set inside the job script.

Before you blame a job failure on the code, check the environment the job actually received.

### 9. Working faster: history, completion and editing

The built-in readline keystrokes make you much faster once they are in your fingers.

| Keystroke | Action |
|---|---|
| `Ctrl-B` / `Ctrl-F` | Move the cursor left / right one character |
| `Alt-B` / `Alt-F` | Move the cursor backward / forward one word |
| `Ctrl-P` / `Ctrl-N` | Previous / next command in history (same as Up / Down) |
| `Ctrl-A` / `Ctrl-E` | Move to the beginning / end of the line |
| `Ctrl-W` | Erase the preceding word |
| `Ctrl-U` / `Ctrl-K` | Erase to the beginning / end of the line |
| `Ctrl-Y` | Yank (paste) the text most recently erased |
| `Ctrl-R` | Search backward incrementally through history |
| `Ctrl-L` | Clear the screen while keeping the current line |

`Ctrl-R` finds a command you ran an hour ago, and `Ctrl-A` / `Ctrl-E` let you fix one word instead of retyping.

Tab completion finishes command names, file names and options when `bash-completion` is installed. Press Tab twice to list candidates.

History shortcuts: `history | tail` lists recent commands, `!!` repeats the previous one (`sudo !!` re-runs it as root), and `!$` is the last argument of the previous command. History is saved in `~/.bash_history`. Set `HISTCONTROL=ignorespace` in bash (zsh uses `HIST_IGNORE_SPACE`) and a command that starts with a space stays out of history. That is the right habit before you type a password-bearing command.

Aliases: `alias ll='ls -lah'` creates a shorthand. Prefix a backslash (`\ls`) to bypass an alias once, and `unalias ll` removes it. An alias is invisible inside scripts that run non-interactively, so do not rely on one there. Use a function or a full path instead.

#### Shell tricks that save hours on clusters

These work in bash and mostly in zsh, but several do not work in plain `sh`, so check before putting one in a script.

Brace expansion generates lists and variants. `cp config{,.bak}` expands to `cp config config.bak`, and `for n in gpu-{1,2}-{a,b}; do echo $n; done` visits four combinations. For numbers with leading zeros, use `seq -w`, which works everywhere: `for i in $(seq -w 1 100); do ssh node-$i true; done` visits `node-001` to `node-100`. Bash 4 and later, and zsh, also accept `{001..100}` directly, but older shells drop the zeros, so `seq -w` is the safer habit. The remote `true` prints nothing, so only the nodes that fail to answer show an error, a fast way to find the dead node in a rack.

Reuse earlier commands. After "Permission denied", `sudo !!` repeats it as root. After `chown alice data.txt`, `chmod 600 !$` reuses the last argument. `!123` re-runs history entry 123. Inspect a line before running it, because history expansion repeats the exact line typed.

Quick arithmetic. `echo $((123*55+18))` computes with integers (variables need no `$` inside `$(())`). For fractions use `bc`.

More separators. In `job_a & job_b & wait`, both jobs start in the background and `wait` pauses until they finish. In `[ -f testfile ] && cat testfile`, `[` is a command (a synonym for `test`), which is why it needs spaces around its arguments and the closing `]`.

Process only the error stream. A pipe carries stdout only. To pipe stderr instead, swap the streams through a spare descriptor: `my_command 3>&1 1>&2 2>&3 | grep -i warning`.

Keep the raw output and still analyse it. `my_command | tee out.log | grep warning` writes everything to `out.log` and passes only matching lines on.

Copy a tree to another host with no temporary file. `tar cf - mydata/ | ssh remotehost 'cd /place/to/go && tar xf -'`.

Built-in variables in scripts. `$?` is the last status, `$$` the current shell's PID, `$!` the PID of the last background job.

### 10. Job control: foreground, background and surviving logout

In simple words, job control lets one shell run several programs and move them between the foreground (where they can read your keyboard) and the background (where they run quietly).

A **job** is a command that the shell is tracking. A **foreground** job owns your terminal. A **background** job runs while you type something else. Two keys and a few builtins control this.

```bash
sleep 300 &           # start in the background; the shell prints a job number such as [1]
jobs                  # list this shell's jobs and their state
fg %1                 # bring job 1 to the foreground
# press Ctrl-Z        # suspend the foreground job (SIGTSTP); it stops and waits
bg %1                 # resume job 1 in the background
kill %1               # send SIGTERM to job 1
wait                  # in a script, pause until all background children finish
```

Ctrl-C sends SIGINT to the foreground job and usually stops it. Ctrl-Z sends SIGTSTP, which pauses it and keeps it in memory. A stopped job does nothing until you use `fg` or `bg`. Signals are covered in chapter 1 of this book.

The terminal control keys work like this. Ctrl-C sends SIGINT, Ctrl-D sends end-of-input, Ctrl-Z suspends the foreground program with SIGTSTP (resume with `fg` or `bg`), and Ctrl-S and Ctrl-Q pause and resume terminal output. A Ctrl-S that seems to freeze your screen is often just a pause, so press Ctrl-Q to continue.

A background job still belongs to the shell. When you close the terminal, the shell normally sends SIGHUP (hangup) to its jobs, and they die with it. Five remedies keep a job alive after logout:

1. Run it in tmux or screen, and reattach later (part 10.3, section 7).
2. Start it with `nohup`, and send its output to a file: `nohup python3 train.py > train.log 2>&1 &`. `nohup` makes the process ignore SIGHUP.
3. Use `disown` after `&` (or `disown -h` for a job that is already running) so the shell forgets the job and does not send it SIGHUP. You lose the ability to use `fg` and `jobs` on it.
4. Run it as a service or a scheduled job, which is the right choice for production work (chapter 5 of this book covers systemd and batch jobs).
5. Use `setsid` to start the process in a new session that has no controlling terminal.

Two details catch people out. `nohup` does not redirect output on its own when stdout is a terminal, it writes `nohup.out` in the current directory, so always give it an explicit `> file 2>&1`. And a job's output still goes to the terminal until you redirect it, so a background job can print into your prompt in the middle of a line. Redirect output for anything you leave running.

### 11. Understanding error messages

An error message has a fixed shape.

```
ls: cannot access '/data/missing': No such file or directory
|   |                              |
|   what the program tried          the system's description of the error code
program name
```

The text after the final colon is not written by the program. It is the standard description of an **errno** code, returned by the kernel when a system call fails (`strerror` turns it into text). The set of codes is small, so learning the common ones lets you diagnose failures in programs you have never seen.

| Message | Code | Meaning in practice | First checks |
|---|---|---|---|
| No such file or directory | `ENOENT` | the path does not exist (or a directory in the path does not); also what you get running a script whose `#!` interpreter is missing | typo, relative versus absolute path, `ls -ld` each component, CRLF in the shebang line |
| Permission denied | `EACCES` | the file exists but your user, group or the path's directories do not allow this access (or SELinux/AppArmor blocks) | `ls -l`, `id`, `namei -l path` |
| Operation not permitted | `EPERM` | you may not do this operation regardless of the file's mode (changing ownership, loading a module) | need root or a capability |
| File exists | `EEXIST` | creating something that is already there | `ls`, use `-p` or remove it |
| Not a directory / Is a directory | `ENOTDIR` / `EISDIR` | wrong kind of object for this operation | `file path` |
| No space left on device | `ENOSPC` | the filesystem is full of data or out of inodes | `df -h` and `df -i` |
| Too many open files | `EMFILE` / `ENFILE` | the per-process or system limit on open file descriptors | `ulimit -n`, `lsof -p` |
| Argument list too long | `E2BIG` | a glob expanded into too many names for one command | `find ... -exec`, `xargs` |
| Command not found | (exit 127) | the shell found nothing in `PATH` | `type`, `echo $PATH`, install the package |
| Segmentation fault | signal `SIGSEGV` | the program touched memory it may not; the kernel killed it | bug or bad library; `dmesg`, core dump |
| Bus error | signal `SIGBUS` | invalid memory access, for example a file truncated while it was memory-mapped | file or hardware problem |

Details behind the table:

ENOENT is the commonest. It covers files and directories, and appears when you read a missing file, `cd` into a missing directory, or write into a directory that does not exist.

"Not a directory" applies to one path component. After `touch a`, `touch a/b` fails with `a/b: Not a directory`, and the message is about `a`. When a long path fails, inspect each component.

"Permission denied" also appears when you run a file without the execute bit. "Operation not permitted" most often means you tried to signal or change something you do not own, such as another user's process.

A segmentation fault almost always means a bug in the program or unexpected input. A bus error is a related fault. Its most common cause is a program reading a file region that was truncated while it was memory-mapped. Hardware memory errors can raise it too, so check `dmesg` when it repeats. Error codes come straight from system calls, and `man 2 open` (ERRORS section) lists what each can mean.

A warning means something is wrong but the program keeps going, while an error means it gave up on the operation. Do not ignore warnings, since an unreadable file or stale lock may explain the error that follows.

Read the first error first. Programs often report one root problem and then dozens of consequences. If a daemon prints `cannot access /etc/scumd/config: No such file or directory` followed by pages of complaints, fix the missing file and read the output again. If a message is still unclear, run the command under `strace -f -e trace=file` (chapter 1 of this book) to see which path or call returned the error.

### 12. Mac or Linux: the differences that bite

Many readers work on a Mac laptop and also on Linux servers. The two feel identical for an hour, and then a script that worked at home fails on the login node. Both are Unix-like, yet small differences can silently break a script.

| Area | Linux (GNU userland) | macOS |
|---|---|---|
| Default shell | bash on most distributions | zsh |
| Core tools | GNU coreutils, GNU sed, GNU grep, GNU find | BSD versions; options differ |
| In-place edit | `sed -i 's/a/b/' file` | `sed -i '' 's/a/b/' file` (needs an empty suffix argument) |
| Dates | `date -d "yesterday"` | BSD `date` does not have `-d`; use `-v-1d` |
| File type of a file | `file -i name` (MIME type) | `file -I name` |
| Unmatched glob | passes the pattern through (bash) | zsh: "no matches found" error |
| Word splitting of unquoted variables | splits on whitespace (bash) | zsh does not split by default |
| Process tools | procfs (`/proc`), `ss`, `ip` | no `/proc`; `lsof`, `netstat`, `ifconfig` |
| Containers | native namespaces and cgroups | run inside a hidden Linux VM |

Practical advice comes first. Do your labs for this book on a Linux machine, such as a cloud VM, a local VM or a container. Then the output matches the text, and you are not debugging your laptop at the same time. Keep scripts POSIX-clean, or name `#!/bin/bash` explicitly, and test them on the target OS. Homebrew can install GNU tools on a Mac (`gsed`, `ggrep`, `gdate`), which helps local development. Never assume those tools exist on the machine that will run your script. Test every script on the system where it will actually run.

### 13. Daily patterns for AI and HPC work

A few idioms appear constantly. Read each one as a small story: what you want, and the line that gets it.

```bash
# keep a log and still see the output; capture errors too
python3 train.py --config cfg.yaml 2>&1 | tee run-$(date +%F-%H%M).log

# watch a GPU or a directory change every second
watch -n 1 nvidia-smi
watch -n 5 'ls -lh /data/ckpt | tail -5'

# run a long job that survives your SSH session closing
nohup python3 train.py > train.log 2>&1 &

# set per-job environment on the command line
NCCL_DEBUG=INFO CUDA_VISIBLE_DEVICES=0,1 torchrun --nproc_per_node=2 train.py

# time a command, and check its status afterward
time ./preprocess.sh && echo ok || echo "failed with $?"

# run a command on a remote machine, with a terminal (for interactive tools like top)
ssh -t gpu01 'nvidia-smi; uptime'
```

Read those lines as a set of habits rather than tricks. You keep a log and still watch it. You set per-job variables on the command line, so the job never depends on what your terminal happened to export. You use `time`, so you learn what a step really costs, and you read the status in the same line, so a failure cannot pass silently.

### How it fails

Each entry starts from a symptom you can see. Run the diagnose step before you change anything.

#### 1. A space in a filename, an unquoted variable
Symptom: `cp: cannot stat 'my': No such file or directory`, or a loop acts on half-names. Cause: the shell splits an unquoted expansion on spaces. Diagnose: `printf '<%s>\n' $var` shows the pieces. Fix: quote every expansion (`"$var"`, `"$@"`). For file lists, use NUL separators: `find -print0 | xargs -0` (part 10.2).

#### 2. `rm -rf "$DIR"/*` with an empty `DIR`
Symptom: `/` or the home directory starts disappearing. Cause: if `DIR` is unset or empty, `"$DIR"/*` becomes `/*`. Fix: use `${DIR:?}`, which aborts when the variable is empty. Validate with `[ -n "$DIR" ]` and an absolute-path check, use `set -u` in scripts (section 7), and `echo` the value before `rm -rf -- "$DIR"`. Do not rely on `--preserve-root`, which protects `/` only.

#### 3. Errors vanish or appear in the wrong place: redirection order
Symptom: a log file is empty while errors flash on the terminal. Cause: wrong redirection order (`cmd 2>&1 > file`), or forgetting that pipes carry only stdout. Diagnose: `cmd > out 2> err`, then inspect both files. Fix: `cmd > file 2>&1`, or `cmd 2>&1 | tee file`.

#### 4. The wrong program runs: `PATH` or alias shadowing
Symptom: `python3 --version` shows an unexpected version, or a script uses the system Python instead of the conda one. Diagnose: `type -a python3`, `echo $PATH | tr ':' '\n'`, `alias`. Fix: order `PATH` on purpose, avoid aliasing standard command names in scripts, and call tools by absolute path in automation.

#### 5. "Argument list too long"
Symptom: `rm *.tmp` or `cp *` fails in a directory with a huge number of files. Cause: the kernel limits the total size of arguments for one command (`getconf ARG_MAX`) and the glob expanded past it. Fix: let a tool loop: `find . -name '*.tmp' -delete`, or `find ... -print0 | xargs -0 rm`.

#### 6. `bad interpreter: No such file or directory` on a script that exists
Symptom: `./run.sh: /bin/bash^M: bad interpreter`. Cause: the script has Windows (CRLF) line endings, so the shebang names `/bin/bash\r`. Common when scripts are edited on a laptop and copied to a node. Diagnose: `file run.sh` mentions CRLF, and `cat -A run.sh | head -2` shows `^M$`. Fix: `sed -i 's/\r$//' run.sh` or `dos2unix`, then configure the editor and Git to use LF.

#### 7. A failing pipeline stage hidden by a later one
Symptom: a job reports success even though its data step failed. Cause: the pipeline's exit status belongs to its last command. Diagnose: in bash, `echo ${PIPESTATUS[@]}` right after the pipeline shows each stage's status. Fix: `set -o pipefail` in scripts (section 7), and check critical stages.

#### 8. A "bash script" that fails on another distribution: `/bin/sh` is not bash
Symptom: a `#!/bin/sh` script works on one machine and reports `[[: not found` or `Syntax error: "(" unexpected` on another. Cause: `/bin/sh` is dash on Debian and Ubuntu but bash elsewhere, and bash-only features (`[[ ]]`, arrays, `<<<`, `${var//x/y}`) are not POSIX. Diagnose: `ls -l /bin/sh`, `readlink -f /bin/sh`, `bash -n script`, `shellcheck script`. Fix: use `#!/usr/bin/env bash` when you need bash features, otherwise strict POSIX `sh`. Never run a bash script with `sh script`.

#### 9. A variable works in your terminal but is empty in a job
Symptom: a job prints an empty path, or fails with "not found", while the same command works when you type it. Cause: the variable was set in your shell, not exported, or set in a startup file that a non-interactive shell never reads. Diagnose: run `env | grep NAME` inside the job and compare with your terminal. Fix: export the variable, or set it inside the job script, and use full paths for tools.

#### 10. The background job dies when the terminal closes
Symptom: a training run started with `&` stops the moment the SSH session ends. Cause: the shell sends SIGHUP to its jobs when the terminal closes. Diagnose: `jobs -l` in the same shell, and the `train.log` tail. Fix: run it in tmux, or start it with `nohup ... > file 2>&1 &`, or use a scheduled job for production work (section 10).

### Checkpoint questions (23)

<details>
<summary>1. What is the difference between a terminal, a shell, and a command?</summary>

A terminal is the window or TTY device that shows text and captures keystrokes. A shell (bash, zsh, dash) is the program inside it that interprets commands. A command is what you ask the shell to run: an alias, function, builtin or external program.
</details>

<details>
<summary>2. List the six steps the shell performs between pressing Enter and a program finishing.</summary>

It splits the line into words (respecting quotes), expands braces, tilde, variables, command substitution, arithmetic and globs, sets up redirections and pipes, finds the command (aliases, functions, builtins, then `PATH`), calls `fork`/`clone` and `execve` with the expanded argument array, and waits with `wait4`, storing the status in `$?`.
</details>

<details>
<summary>3. Why does `ls *.txt` work even though `ls` knows nothing about wildcards?</summary>

The shell expands `*.txt` into matching filenames before launching `ls`, which only receives the final list as ordinary `argv` strings.
</details>

<details>
<summary>4. Why must `cd`, `export`, `alias`, and `umask` be shell builtins rather than external binaries in `/usr/bin`?</summary>

Every process has its own working directory, environment and file-creation mask, and a child cannot change its parent's state. An external `cd` would change only its own directory and exit.
</details>

<details>
<summary>5. How does `cd -` work, and how do `.` and `..` behave in relative paths?</summary>

`cd -` switches back to the previous working directory. `.` is the current directory (`./prog` runs `prog` from here) and `..` is the parent, one level up.
</details>

<details>
<summary>6. Why is `*.*` a trap for matching all files on Linux, and why is `rm -r .*` dangerous?</summary>

Filenames need no extension, so `*.*` matches only names containing a dot. `.*` also matches `.` and `..`. Use `.[!.]*` or `find` for dotfiles.
</details>

<details>
<summary>7. How do you remove or inspect a file whose name starts with a dash, such as `-rf` or `-weird-file`?</summary>

Pass `--` first (`rm -- -weird-file`) or prefix the path with `./` (`rm ./-weird-file`), so the dash is not read as an option.
</details>

<details>
<summary>8. What is the difference between single quotes (`'...'`), double quotes (`"..."`), and a backslash (`\`)?</summary>

Single quotes keep every character literal. Double quotes stop word splitting and globbing but still expand `$VAR`, `$(cmd)` and `\` escapes. A backslash escapes only the next character.
</details>

<details>
<summary>9. What are file descriptors 0, 1, and 2, and why is standard error separate from standard output?</summary>

0 is stdin, 1 is stdout and 2 is stderr. Separating stderr lets you redirect or pipe normal output while errors stay visible and do not corrupt the data.
</details>

<details>
<summary>10. Explain why `cmd > out.txt 2>&1` captures both streams into `out.txt` whereas `cmd 2>&1 > out.txt` leaves errors on the screen.</summary>

Redirections are evaluated left to right. In the first form fd 1 goes to `out.txt`, then fd 2 is pointed where fd 1 is now, the file. In the second, fd 2 is pointed at the terminal (where fd 1 is at that moment) and only afterwards fd 1 moves to the file.
</details>

<details>
<summary>11. How does `my_command 3>&1 1>&2 2>&3 | grep -i warning` pipe only standard error?</summary>

A pipe carries only fd 1. `3>&1` saves stdout as fd 3, `1>&2` points stdout at stderr's destination, and `2>&3` points stderr at the saved original stdout. The streams swap, so errors flow into `grep`.
</details>

<details>
<summary>12. Why does `sort data.txt > data.txt` destroy `data.txt`, and what shell option prevents accidental overwrites?</summary>

The shell truncates `data.txt` for `>` before `sort` starts, so `sort` reads an empty file. `set -o noclobber` (or `set -C`) stops `>` overwriting existing files, and `>|` forces it.
</details>

<details>
<summary>13. What do exit codes `0`, `126`, `127`, `130`, `137`, and `143` mean?</summary>

`0` success, `126` found but not executable, `127` command not found. By the `128 + N` rule, `130` is SIGINT (Ctrl-C), `137` is SIGKILL (often the OOM killer, "OOMKilled") and `143` is SIGTERM.
</details>

<details>
<summary>14. Why does `false | cat` exit with status `0` by default, and how do you fix it in production scripts?</summary>

A pipeline reports its last command's status, here `cat`'s `0`. Use `set -o pipefail` so it returns the status of the rightmost failing command, or inspect `${PIPESTATUS[@]}`.
</details>

<details>
<summary>15. In what order does a bash login shell read startup files, and how does it differ from an interactive non-login shell and a non-interactive shell?</summary>

A login shell reads `/etc/profile`, then the first file found among `~/.bash_profile`, `~/.bash_login` and `~/.profile`. An interactive non-login shell reads `~/.bashrc`. A non-interactive shell (`ssh host cmd`, a batch script) reads none of these unless `BASH_ENV` is set.
</details>

<details>
<summary>16. Why should `~/.bash_profile` source `~/.bashrc`, and why should `~/.bashrc` never print to stdout or set `LD_LIBRARY_PATH`?</summary>

Sourcing keeps `PATH`, `PS1`, `umask` and aliases consistent across login and non-login interactive shells. Printing to stdout in `.bashrc` breaks non-interactive `scp` and `rsync` handshakes, and a global `LD_LIBRARY_PATH` breaks system binaries that rely on the standard libraries.
</details>

<details>
<summary>17. What do the readline keystrokes `Ctrl-A`, `Ctrl-E`, `Ctrl-W`, `Ctrl-U`, `Ctrl-K`, `Ctrl-Y`, and `Ctrl-R` do?</summary>

`Ctrl-A` / `Ctrl-E` jump to the start / end of the line, `Ctrl-W` erases the previous word, `Ctrl-U` / `Ctrl-K` erase to the start / end, `Ctrl-Y` pastes the erased text, and `Ctrl-R` searches history backward.
</details>

<details>
<summary>18. What is the difference between `man 1 passwd` and `man 5 passwd`, and how do you search across manual descriptions?</summary>

Section 1 documents the `passwd` command, section 5 the `/etc/passwd` file format. Search names and descriptions with `man -k <keyword>` or `apropos <keyword>`.
</details>

<details>
<summary>19. Distinguish the kernel errors `ENOENT`, `EACCES`, `EPERM`, `ENOTDIR`, and `ENOSPC`.</summary>

`ENOENT`: a path component or a script's `#!` interpreter is missing. `EACCES`: permission bits or ACLs block access. `EPERM`: the operation itself needs root or a capability. `ENOTDIR`: a regular file was used as a directory component. `ENOSPC`: out of data blocks (`df -h`) or inodes (`df -i`).
</details>

<details>
<summary>20. Why can a script starting with `#!/bin/sh` work on Rocky Linux and fail with `[[: not found` on Ubuntu?</summary>

On Rocky and RHEL `/bin/sh` is bash, so bash extensions still work. On Debian and Ubuntu it is dash, a strict POSIX shell without `[[ ]]`, arrays or `{a,b}` brace expansion.
</details>

<details>
<summary>21. What do `set -e`, `set -u` and `set -o pipefail` each catch, and what does `set -e` not catch?</summary>

`set -e` stops at the first failing command, `set -u` stops on an unset variable, and `pipefail` fails a pipeline when any stage fails. `set -e` does not stop for a failure inside an `if` test or on the left side of `||`.
</details>

<details>
<summary>22. A job started with `&` dies when you close the terminal. Name two ways to keep it running after logout, and say why `nohup` alone can surprise you.</summary>

Run it in tmux or screen, or start it with `nohup` and an explicit `> file 2>&1`. Without a redirect, `nohup` writes `nohup.out` in the current directory when stdout is a terminal, which is easy to miss. `disown` and `setsid` are other options.
</details>

<details>
<summary>23. Why does `HISTCONTROL=ignorespace` matter when you type a command that includes a secret?</summary>

A command typed with a leading space is not saved to the history file, so a password or token passed on that line does not stay in `~/.bash_history` for anyone who reads the file later. Passing secrets on the command line is still risky, because `ps` can show arguments while the command runs.
</details>

## 10.2 Text processing: grep, sed, awk, find, xargs and sort

### Basics before you start

In simple words, a text file is a list of lines, and most log files are text with one event on each line. Text tools read lines, do one small job to each, and print the lines they keep.

Five words come up in this part.

- **Stream.** Data that flows from one program to the next, one line at a time. A stream has no fixed end until the input stops.
- **Pipeline.** Several programs joined with `|`, where each one reads the output of the one before it.
- **Regular expression (regex).** A pattern that describes the shape of text, such as "a date at the start of a line". It is not the same as a glob (`*.log`), although both use `*`.
- **Field.** One column of a line. By default, a field is a word separated by spaces or tabs.
- **Filter.** A program that reads a stream, keeps some lines or changes them, and writes the result. `grep`, `sed`, `awk` and `sort` are all filters.

One tiny example: `grep ERROR app.log | wc -l` reads the log, keeps only the error lines, and counts them. That is a complete question and answer in one line.

### 1. The model: lines of text flowing through small tools

To find which error message appears most often in a training log, no single tool does the job, yet the answer is one short line of shell, because these tools were designed to be joined.

Most Unix text tools share one design: read lines from files or standard input, do one small thing to each, and write lines to standard output. Because every tool takes lines and gives back lines, one tool's output becomes the next one's input through the pipes of part 10.1. Each tool is easy to understand alone, and the power lives in the combination.

| Task | Tool | Mnemonic |
|---|---|---|
| Keep only lines that match (or do not match) a pattern | `grep` | filter lines |
| Select columns or fields | `cut`, `awk` | slice columns |
| Replace or delete text, edit streams | `sed`, `tr` | rewrite text |
| Compute sums, averages, counts, reformat, or test fields | `awk` | calculate |
| Order lines | `sort` | order |
| Collapse and count duplicate adjacent lines | `uniq` | group |
| First or last lines, count lines | `head`, `tail`, `wc` | sample |
| Glue files or columns | `paste`, `join`, `column` | combine |
| Compare two files or lists | `diff`, `comm`, `cmp` | compare |
| Find files by name, age, size or type | `find` | locate |
| Run a command once per item or batch | `xargs`, `find -exec` | fan out |
| Query structured JSON | `jq` | JSON-aware |

Build pipelines one stage at a time. Run the first command alone, look at what it prints, add the next stage and look again. A six-stage pipeline written blind is where small mistakes hide.

### 2. Regular expressions from scratch

![Regex and grep](/img/tr/linux-10/03-regex-grep.jpg)

*Figure 10.2.1. Regex building blocks, grep options and five worked examples.*

A plain word search cannot find "every line that begins with a date" or "every line with `ERROR` or `FATAL`". A regular expression describes the shape of text instead: a compact pattern that stands for a whole set of strings. `grep`, `sed`, `awk`, `less`, `vim`, Prometheus and Python all understand some dialect, so learn the core once.

Most characters match themselves. A small set of metacharacters carries special meaning:

| Pattern | Matches |
|---|---|
| `.` | any single character |
| `*` | zero or more of the preceding item |
| `+` | one or more of the preceding item (extended regex) |
| `?` | zero or one of the preceding item (extended regex) |
| `^` | the start of the line |
| `$` | the end of the line |
| `[abc]`, `[a-z]`, `[0-9]` | any one character from the set or range |
| `[^abc]` | any one character not in the set |
| alternation (`error\|fail`; written with a leading backslash in basic regex and plain in extended) | this or that |
| `()` | grouping and capture |
| `{n,m}` | between n and m repetitions |
| `\.` | a literal dot (a backslash removes a special meaning) |
| `[[:digit:]]`, `[[:space:]]`, `[[:alpha:]]` | named character classes (locale-aware) |

Two dialects matter. In basic regular expressions (BRE), the default in `grep` and `sed`, the characters `+ ? | () { }` are literal unless preceded by a backslash. In extended regular expressions (ERE) they are operators straight away. Turn ERE on with `grep -E` or `sed -E` (`awk` already uses it), which makes patterns easier to read. GNU `grep -P` enables Perl-compatible expressions (lookaheads, `\d`), but macOS `grep` lacks it.

Five patterns, in words and then written out:

- A line starting with a timestamp like `2026-10-23`: `^[0-9]{4}-[0-9]{2}-[0-9]{2}`.
- The word `ERROR` or `FATAL`: `ERROR|FATAL`.
- A rough IPv4 address (it also accepts 999): `([0-9]{1,3}\.){3}[0-9]{1,3}`.
- A line that is empty or only spaces: `^[[:space:]]*$`.
- `step=` followed by digits: `step=[0-9]+`.

Two habits prevent most regex bugs. Quote the regex in single quotes so the shell does not interpret `*`, `$`, `|` or `(` first. And remember that `.` matches exactly one arbitrary character, so for a literal dot write `\.` or use `grep -F` (fixed string). Quantifiers are also greedy: `.*` takes as much as it can.

Try `echo "step=120 loss=0.43" | grep -oE 'loss=[0-9.]+'`, which prints just the match. The references are `man 1 grep` and `man 7 regex`. Test a pattern on a sample line before you trust it.

### 3. grep: filter lines

`grep PATTERN [file...]` prints every matching line. With a file name it reads that file, and without one it reads standard input, which is why it fits pipelines.

| Option | Meaning |
|---|---|
| `-i` | ignore case |
| `-v` | invert: lines that do not match |
| `-n` | show line numbers |
| `-c` | count matching lines |
| `-l` / `-L` | list names of files that do / do not match |
| `-o` | print only the matched part |
| `-w` | match whole words |
| `-x` | match whole lines |
| `-A n`, `-B n`, `-C n` | n lines of context after, before, or around each match |
| `-r`, `-R` | recurse into directories (`--include='*.py'`, `--exclude-dir=.git`) |
| `-E` | extended regex |
| `-F` | fixed string (no regex; fast, safe for literals) |
| `-q` | quiet: only set the exit status (0 match, 1 none, 2 error), great in `if` tests |
| `-s` | suppress errors about unreadable files |
| `-a` | treat binary files as text |
| `-m N` | stop after N matching lines |

```bash
grep -n "ERROR" train.log                        # errors with line numbers
grep -c "ERROR" train.log                        # how many
grep -iE "nccl|timeout" train.log | head         # case-insensitive, either word
grep -C 3 "Xid" <(dmesg -T)                      # three lines around each GPU fault
grep -rn --include='*.yaml' "nvidia.com/gpu" .   # which manifests request GPUs
grep -v '^#' /etc/slurm/slurm.conf | grep -v '^$'   # a config without comments and blank lines
if grep -q "OOM" job.out; then echo "ran out of memory"; fi
```

The comments-and-blanks filter is worth memorising. The real settings stand out from the noise.

### 4. Slicing, ordering and counting: cut, tr, sort, uniq, wc, head, tail, tee

To learn which host logs the most lines, you pull out the host column, bring identical names together, then count each group. Each tool here handles one of those jobs.

cut extracts fields by position or by a one-character delimiter:

```bash
cut -d: -f1,3 /etc/passwd          # username and UID (fields 1 and 3, colon-separated)
cut -c1-10 file                    # first ten characters of each line
```

`cut` uses a single delimiter character, never a run of them, so it fails on text aligned with runs of spaces. Use `awk` for that (section 6).

tr translates or deletes single characters from standard input:

```bash
tr 'a-z' 'A-Z' < file              # upper-case
tr -d '\r' < crlf.txt > lf.txt     # delete carriage returns (Windows line endings)
tr -s ' ' < table.txt              # squeeze runs of spaces to one
tr ':' '\n' <<< "$PATH"            # one PATH entry per line
```

sort orders lines as text under the current locale (the portability section below explains why that matters). For numbers, sizes or versions, plain text order gives the wrong answer:

| Option | Meaning |
|---|---|
| `-n` | numeric order (so 9 sorts before 10) |
| `-h` | human-readable numbers (`2K 1M 3G`) |
| `-r` | reverse |
| `-k N` | sort by field N (`-k2,2` limits the key to exactly field 2) |
| `-t C` | field separator character |
| `-u` | unique: drop duplicates |
| `-V` | version order (`1.9` before `1.10`) |
| `-s` | stable sort |

uniq collapses adjacent identical lines, which is why it almost always follows a sort. `uniq -c` prefixes counts, `-d` shows only duplicated lines, and `-u` only lines that occur once.

wc -l counts lines (`-w` words, `-c` bytes). `head -n N` and `tail -n N` show the first or last N lines. `tail -f` follows a growing file, and `tail -F` also follows across log rotation, so it is the right choice for logs.

tee copies a stream to a file and passes it on. `tee -a` appends instead of overwriting. Put it in the middle of a pipeline when you want to keep the raw data and still filter it: `my_command | tee raw.log | grep -i warning`.

#### The two pipelines you will write a thousand times

```bash
# 1. Count by key, most frequent first
cat file | cut -d' ' -f1 | sort | uniq -c | sort -rn | head -10

# 2. The biggest things first (sizes in human form)
du -sh * | sort -rh | head -10
```

The first extracts the key, sorts so equal keys sit together, counts adjacent duplicates, sorts by that count, and shows the top ten. Knowing why `uniq` needs the first `sort` is the whole skill.

#### Reading long output: less, and a few one-line improvements

less is a pager. It shows a file or stream one screen at a time and moves both ways without loading everything, which matters for logs larger than memory. Space or `f` goes forward a screen and `b` back. `/word` searches forward, `?word` backward, `n` and `N` jump between matches, and `g` and `G` go to the first or last line. `F` follows a growing file like `tail -f` (Ctrl-C stops following, `q` quits). `less +F app.log` starts already in follow mode.

Useful options: `-S` stops line wrapping (wide `ps` and `nvidia-smi` tables), `-R` passes ANSI colours through, `-F` quits at once if the input fits one screen, and `-N` shows line numbers. Keep favourites in `LESS`, such as `export LESS='-FRSX'`.

Three small improvements to adopt right away:

- `sort -u file` does what `sort file | uniq` does in one step.
- `grep -E` lets you write `a+bc|xy?z(qwe){1,4}` instead of the backslash-heavy `a\+bc\|xy\?z\(qwe\)\{1,4\}`.
- `tail -n +N file` prints from line N to the end, so `tail -n +2 data.csv` skips a header.

Also, `diff -u` (unified format) is what `patch` and code-review systems understand.

#### Combining: paste, join, column

`paste a b` puts files side by side. `join` merges two sorted files on a common field, like a small database join. `column -t` aligns text into a table (`mount | column -t`). Test each stage on a small file before running it on real data.

### 5. sed: edit a stream

![sed and awk](/img/tr/linux-10/04-sed-awk.jpg)

*Figure 10.2.2. sed and awk side by side with three worked log examples.*

sed, the stream editor, applies editing commands to each line as it passes through. Its most used command is substitute.

```bash
sed 's/old/new/' file        # replace the first match on each line
sed 's/old/new/g' file       # replace all matches on each line
sed -E 's/step=([0-9]+)/STEP:\1/' file     # \1 refers to the first capture group
sed 's|/usr/local|/opt|g' file             # use another delimiter when the text contains /
```

Other commands: `d` deletes lines, `p` prints, `i` and `a` insert and append, and `y` transliterates characters. An address limits where a command applies:

```bash
sed -n '10,20p' file          # print only lines 10 to 20 (-n turns off automatic printing)
sed '1d' file                 # delete the first line (header)
sed '/^#/d' file              # delete comment lines
sed '/\[main\]/,/^\[/ s/debug=1/debug=0/' file    # change inside a section only
sed -n '/START/,/END/p' app.log                    # print everything between two markers
```

By default sed writes to standard output and leaves the file alone. `-i` edits in place, and that is the portability trap. GNU/Linux uses `sed -i 's/a/b/' file`, while macOS needs `sed -i '' 's/a/b/' file` because BSD sed insists on a backup suffix even when it is empty. `sed -i.bak` works on both and keeps a backup. Test a substitution without `-i` first, and `diff` the result.

Use sed for quick, simple edits. When the change has several steps or real logic, switch to awk or a script. For JSON and YAML never use regex (section 9).

### 6. awk: the Swiss army knife for columns

A `ps` or `nvidia-smi` table has columns lined up with runs of spaces. awk is a small language built for lines and fields, and it reads such tables correctly.

The form is `awk 'PATTERN { ACTION }' file`. For each line, awk splits on runs of whitespace by default. `$1` is field one, `$2` field two, `$0` the whole line, `NF` the number of fields, and `NR` the line number. When the PATTERN is true, the ACTION runs.

```bash
awk '{ print $1, $3 }' file                  # fields 1 and 3
awk -F: '{ print $1 }' /etc/passwd           # use ':' as the field separator
awk '$3 > 90' file                           # lines whose third field is greater than 90
awk '/ERROR/ { n++ } END { print n+0 }' f    # count ERROR lines (END runs after the last line)
awk 'NR==1 || /ERROR/' file                  # header plus error lines
awk 'BEGIN { OFS="," } { print $1, $2 }' f   # BEGIN runs first; OFS is the output separator
awk -v host=gpu01 '$1 == host' file          # pass a shell value into awk with -v
```

The real power is variables and associative arrays (lookup tables keyed by text, such as a host or user). They aggregate values without `sort | uniq`:

```bash
# sum and average of column 3
awk '{ s += $3 } END { print s, s/NR }' file

# count occurrences of each value in column 1 (a "group by")
awk '{ c[$1]++ } END { for (k in c) print c[k], k }' file | sort -rn

# max of column 3 and the line where it occurred
awk 'NR==1 || $3 > m { m=$3; line=$0 } END { print m, line }' file

# average per key
awk '{ s[$1]+=$2; n[$1]++ } END { for (k in s) printf "%s %.2f\n", k, s[k]/n[k] }' file
```

Because awk splits on runs of whitespace, it parses `ps`, `df`, `nvidia-smi` and `squeue` output where `cut -d' '` fails. It treats a field as a number when it looks like one. If a field carries units such as `120MiB`, strip them first with `sub(/MiB/,"",$3)`, or ask the tool for machine-readable output (section 9).

### 7. find: locate files by name, age, size and type

In simple words, `find` walks a directory tree and tests every entry. It answers questions such as "which files are bigger than 10 GiB" or "which logs are older than 30 days".

The form is `find STARTING-POINT TESTS ACTIONS`. With no action, `find` prints each match.

```bash
find /var/log -name '*.log'                   # by name (quote the pattern so the shell leaves it alone)
find /data -type f -size +10G                 # regular files larger than 10 GiB
find /var/log -name '*.gz' -mtime +30         # modified more than 30 days ago
find . -type d -name __pycache__              # directories with a given name
find /home -user alice -print                 # owned by alice
find /srv -perm -o+w -ls                      # world-writable entries, with details (-ls)
find . -maxdepth 1 -type f -newer ref.txt     # newer than a reference file, top level only
find /data -xdev -type f -size +1G            # stay on this filesystem (-xdev)
```

The tests you will use most:

| Test | Meaning |
|---|---|
| `-name PATTERN` | base name matches a glob (quote it); `-iname` ignores case |
| `-path PATTERN` | the whole path matches a glob |
| `-type f`, `-type d`, `-type l` | regular file, directory, symbolic link |
| `-size +N` / `-size -N` | larger / smaller than N; add `c` (bytes), `k`, `M` or `G` as a suffix |
| `-mtime -N`, `-mtime +N` | modified less than / more than N days ago (`-atime` and `-ctime` similar) |
| `-newer FILE` | modified more recently than FILE |
| `-user NAME`, `-group NAME` | owned by the user or group |
| `-perm MODE` | permission bits (`-perm -o+w` means other users can write) |
| `-empty` | empty file or empty directory |
| `-maxdepth N`, `-mindepth N` | how deep to descend; put them before other tests |
| `-xdev` | do not cross into other filesystems |
| `!` or `-not`, `-o`, `\( ... \)` | negation, OR, and grouping |

The actions:

| Action | Effect |
|---|---|
| `-print` | print the path (the default when no action is given) |
| `-print0` | print paths separated by NUL bytes, for `xargs -0` |
| `-exec CMD {} \;` | run CMD once per file; `{}` is the file |
| `-exec CMD {} +` | run CMD with many files at once, like `xargs` |
| `-delete` | remove each match (implies depth-first order) |
| `-ls` | print in `ls -l` form |

Look before you delete. Run the same tests with `-print` first, read the list, and then swap in `-delete`:

```bash
find /scratch -name '*.tmp' -mtime +7 -print | head      # look first
find /scratch -name '*.tmp' -mtime +7 -delete            # then act
```

Two traps. First, `-o` binds more loosely than the implicit AND between tests. `find . -name '*.log' -o -name '*.tmp' -delete` deletes only the `*.tmp` files, and the `*.log` files are kept silently. Use `find . \( -name '*.log' -o -name '*.tmp' \) -delete` to act on both. Second, `-printf` and some size suffixes are GNU features. macOS find may reject them, so check `man find` on the machine you use.

Use `-exec ... {} +` or `-print0 | xargs -0` instead of `-exec ... {} \;` when there are many files. The first form starts far fewer processes.

### 8. Fan-out: find, xargs and parallelism

For "do X to each of these N things" (compress old logs, change owners, check every node), `find` produces the list and `xargs` turns each line on its standard input into an argument for another command. This is also where the sharpest shell edges live, because a file name is not always one tidy word.

```bash
find /data -name '*.tmp' -print0 | xargs -0 rm -f        # safe with spaces and newlines in names
find . -name '*.log' -print0 | xargs -0 -n 50 gzip        # at most 50 files per gzip call
printf '%s\n' gpu01 gpu02 gpu03 | xargs -I{} ssh {} nvidia-smi -L   # one call per host, {} is the item
find . -name '*.png' -print0 | xargs -0 -P 8 -n 20 ./resize.sh      # 8 parallel workers
```

- `-0` pairs with `find -print0`, separating items with the NUL byte, the only byte that cannot appear in a file name.
- `-n N` batches N items into each invocation.
- `-I{}` runs the command once per item, replacing `{}` with it.
- `-P N` runs up to N invocations in parallel. Use it for I/O or network fan-out, not blindly for CPU-heavy work on a shared login node.
- `-r` (GNU) skips the command when the input is empty. Without it, `xargs rm` with no input runs `rm` with no arguments. BSD xargs on macOS behaves differently, so check `man xargs` there.

`find ... -exec cmd {} +` batches arguments without a pipe, and GNU `parallel` is a more featureful relative of `xargs -P`. For any fan-out job, start with `-print0` and `-0`.

### 9. Comparing files and handling structured text

#### diff, comm, cmp

When two configs look almost the same and one broke a service, you need the exact difference.

```bash
diff -u old.conf new.conf          # unified diff: the format used by patches and code review
diff -r dirA dirB                  # recurse through two directory trees
diff <(sort a.txt) <(sort b.txt)   # compare the sorted output of two commands (process substitution)
comm -12 <(sort a) <(sort b)       # lines present in BOTH sorted files (-1/-2/-3 hide columns)
cmp -l file1 file2 | head          # first differing bytes (for binary files)
sha256sum model.bin                # compare by checksum when files are huge
```

`diff -u` marks removed lines with `-` and added lines with `+`, and `patch -p1 < change.diff` applies it to a source tree. Before editing any production config, copy it and run `diff -u` afterwards. That is the cheapest change review there is.

#### JSON and friends: use a parser, not regex

Parsing JSON with grep and sed works for a while, then breaks. `jq` is "sed for JSON": it reads the nested structure instead of raw characters.

```bash
echo '{"gpu":[{"id":0,"mem":1200},{"id":1,"mem":81000}]}' | jq '.gpu[] | select(.mem>80000) | .id'
kubectl get pods -A -o json | jq -r '.items[] | select(.status.phase!="Running") | [.metadata.namespace,.metadata.name,.status.phase] | @tsv'
curl -s http://prometheus:9090/api/v1/query?query=up | jq -r '.data.result[] | [.metric.instance,.value[1]] | @tsv'
```

A handful of pieces covers most jobs. `.field` reads a field, `.[]` iterates an array, `select(condition)` filters, `map(...)` transforms, `length` counts, `-r` prints raw strings without quotes, `@tsv` and `@csv` produce tables, and `-e` sets the exit status from the result. `yq` plays the same role for YAML.

For log files in JSON-lines form (one JSON object per line), a few more patterns cover most questions:

```bash
jq -r 'select(.level=="error") | .msg' app.jsonl | sort | uniq -c | sort -rn | head   # top error messages
jq -R 'fromjson? | select(.level=="error")' app.log    # skip lines that are not JSON
jq -s 'length' app.jsonl                               # count the records in the file
```

`-R` reads each line as plain text, and `fromjson?` parses it only when it is valid JSON, so one broken line does not stop the run.

For simple Kubernetes questions, kubectl has built-in extractors:

```bash
kubectl get nodes -o custom-columns=NAME:.metadata.name,GPUS:.status.allocatable.nvidia\\.com/gpu
kubectl get pod mypod -o jsonpath='{.status.containerStatuses[0].lastState.terminated.exitCode}'
```

#### Ask tools for machine-readable output first

Before parsing a pretty table, check for a parseable mode:

```bash
nvidia-smi --query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu \
           --format=csv,noheader,nounits                      # one clean CSV line per GPU
nvidia-smi --query-compute-apps=pid,used_memory --format=csv  # processes using the GPUs
squeue -h -o "%u %T"                                           # Slurm: user and state, no header
sinfo -N -h -o "%N %T"                                         # Slurm: node and state
lsblk -J                                                       # block devices as JSON
ip -j addr                                                     # network addresses as JSON
df -P                                                          # POSIX layout, one line per filesystem
```

Option names such as `-h` and `-o` vary between tools and versions, so confirm them in the man page.

### 10. Portability, locale and other traps

Your script runs on a Linux server and fails on a Mac. Or two hosts sort the same file in a different order, and nobody touched the file. These surprises come from a small set of well-known traps, and each is easy to recognise once you have met it.

GNU versus BSD. Linux servers carry the GNU versions of these tools, and macOS carries the BSD versions. The differences break scripts. `sed -i` needs an empty suffix argument on macOS. `grep -P` and some `-o` behaviours are absent. `sort`, `date`, `xargs -r`, `readlink -f`, `file -i` and some awk features also differ. For labs, use a Linux machine. When a script must run on both systems, you have two options: stick to POSIX options and test on both, or install the GNU tools on the Mac with `brew install gnu-sed grep coreutils findutils gawk`, which provides `gsed`, `ggrep` and so on.

Locale. A locale is the bundle of language, encoding and sorting rules a program borrows from your environment. The settings `LANG` and `LC_ALL` choose it, and they affect sorting order, character classes such as `[a-z]`, and speed. In a UTF-8 locale, `sort` compares using language rules, so `a` and `B` may interleave. Many scripts set `LC_ALL=C` in front of `sort`, `grep` and `awk`. That gives plain byte order and a large speed-up, as in `LC_ALL=C sort file`. When two machines give different sort orders for the same file, check the locale first.

Line endings and encodings. Files from Windows end each line with `\r\n`, so strip the carriage returns with `tr -d '\r'`. Files can also use encodings other than UTF-8. Check the encoding with `file -i name` on Linux (`file -I` on macOS), and convert with `iconv`. grep may report `Binary file matches` for files that contain NUL bytes. Add `-a` to treat them as text.

Large files. These tools stream their input, so a 50 GB log does not need 50 GB of memory. Two things still need care. `sort` on a huge file spills to temporary disk, which you can control with `TMPDIR` or `-T`. And awk arrays grow with the number of keys. Filter early with grep, and use `head` only after the expensive part. A pipeline stops early when a downstream `head` closes, because the upstream process receives SIGPIPE.

Before you run a pipeline on a large file, filter it with grep first.

### 11. Recipes and log one-liners for SRE work

You are on call, and a user asks which GPU is running hot. Then someone asks which node is down, and someone else asks why their job is still queued. Questions like these come up again and again on a GPU cluster, and the recipes below are short answers. They are patterns you will adapt to your own cluster, not commands to paste blindly. Before you trust any of them, run its first stage alone and look at the data it produces.

```bash
# 1. GPUs above 90 percent utilisation right now
nvidia-smi --query-gpu=index,utilization.gpu --format=csv,noheader,nounits | awk -F', ' '$2>90 {print "GPU", $1, $2"%"}'

# 2. Total GPU memory in use across the node (MiB)
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | awk '{s+=$1} END {print s " MiB"}'

# 3. Who has the most jobs queued in Slurm
squeue -h -t PD -o %u | sort | uniq -c | sort -rn | head

# 4. How many nodes in each Slurm state
sinfo -N -h -o "%T" | sort | uniq -c

# 5. Kernel messages about GPU faults, with timestamps, last 20
dmesg -T | grep -iE "xid|nvrm" | tail -20

# 6. The ten largest files under a directory (human readable; GNU find)
find /data -xdev -type f -printf '%s %p\n' | sort -rn | head -10 | awk '{printf "%.1f GiB %s\n", $1/2^30, $2}'

# 7. Distinct error messages in a log, ranked, with ids and numbers masked
grep -i error train.log | sed -E 's/[0-9]+/N/g' | sort | uniq -c | sort -rn | head

# 8. Mean tokens per second from a training log with lines like "... tokens_per_sec=94211 ..."
grep -oE 'tokens_per_sec=[0-9]+' train.log | cut -d= -f2 | awk '{s+=$1} END {print s/NR}'

# 9. Pods that are not Running, across the cluster
kubectl get pods -A --no-headers | awk '$4!="Running" && $4!="Completed" {print $1, $2, $4}'

# 10. Which hosts differ in kernel version (compare outputs collected into files)
for h in gpu01 gpu02 gpu03; do ssh $h uname -r | sed "s/^/$h /"; done | sort -k2 | uniq -f1 -c
```

Recipe 9 relies on the default column layout of `kubectl get pods -A`: namespace, name, ready, status. Recipe 6 uses GNU `find -printf`, so on macOS use `stat` or run it on the Linux node.

#### Log one-liners

Most log questions are one of five kinds: who is calling, what is failing, how often, when it started, and what changed. The lines below use a standard combined web access log, where field 1 is the client IP, field 4 is the timestamp, field 9 is the status code and the quoted request sits in field 2 of a `"` split.

```bash
# who is calling: the top client IPs
awk '{print $1}' access.log | sort | uniq -c | sort -rn | head -10

# what is answering: HTTP status counts
awk '{print $9}' access.log | sort | uniq -c | sort -rn

# when it fails: 5xx responses per minute (field 4 looks like [13/Dec/2026:10:15:02)
awk '$9 ~ /^5/ {print substr($4,2,17)}' access.log | sort | uniq -c

# what is failing: the request paths that return errors most
awk '$9 ~ /^[45]/' access.log | awk -F'"' '{print $2}' | awk '{print $2}' | sort | uniq -c | sort -rn | head

# how often: error lines per minute in an ISO-timestamped application log
grep -i error app.log | cut -c1-16 | sort | uniq -c

# when it started: the first and last error lines
grep -m1 'ERROR' app.log
grep 'ERROR' app.log | tail -1

# extract one field from a key=value log line
grep -oE 'node=[^ ]+' app.log | cut -d= -f2 | sort | uniq -c | sort -rn
```

Two details decide whether the counts are right. First, a grouping by minute only works when the timestamps sort correctly as text. ISO timestamps (`2026-12-13T10:15`) do, but `13/Dec/2026` does not, because `Dec` sorts before `Nov` alphabetically. Second, `uniq -c` only collapses adjacent lines, so the `sort` in front of it is required.

### How it fails

Most text-pipeline failures look like the tools are lying to you. Each has a common cause and a one-minute fix.

#### 1. Different sort order or "wrong" results on two machines: locale
The same pipeline gives a different order or different matches on two hosts, and ranges like `[a-z]` behave oddly. The cause is a different `LANG` or `LC_ALL`. Diagnose with `locale` and `echo $LC_ALL`. Fix with `LC_ALL=C` for byte order in scripts, or the same explicit UTF-8 locale everywhere.

#### 2. `uniq -c` shows duplicates: input was not sorted
The same key appears several times with small counts. uniq only collapses adjacent lines. Add `sort` before `uniq -c`, or count with `awk '{c[$1]++}'`.

#### 3. The `sed -i` that works on the laptop and fails on the server (or the reverse)
On macOS you see `sed: 1: "file": extra characters at the end of d command`, and on Linux you find a stray backup file named `file''`. The cause is GNU versus BSD `-i` syntax. Use `sed -i.bak` (works on both) and delete the backup, install GNU sed, or avoid in-place editing in portable scripts by writing to a temporary file and running `mv`.

#### 4. Files with spaces or newlines in names break an xargs pipeline
`xargs rm` complains about non-existent half-names. Plain xargs splits on whitespace. Fix with `find ... -print0 | xargs -0 ...`.

#### 5. A regex that matches too much: unescaped dots, greedy stars
`grep 10.0.0.1` also matches `10.0.0.100` and `10x0y0z1`, because the dot matches any character and there is no word boundary. Use `grep -F`, escape the dots (`10\.0\.0\.1`), or anchor with `-w`: `grep -wF 10.0.0.1`.

#### 6. Parsing a pretty table with `cut -d' '`
Columns come out empty or shifted. Aligned tables use runs of spaces and `cut` takes a single space as the delimiter. Use `awk '{print $2}'`, or better, ask the tool for CSV or JSON.

#### 7. Parsing JSON or YAML with regex
It works for a month, then a change in field order or a value containing a quote breaks it silently. Regex does not understand nesting or escaping. Use `jq` or `yq`.

#### 8. `find -delete` removes more than you meant, or less
Symptom: files you expected to delete remain, or a different set disappears. Cause: `-o` binds more loosely than the implicit AND, so `find . -name '*.log' -o -name '*.tmp' -delete` deletes only the `*.tmp` branch. Diagnose: run the same expression with `-print` and read the list. Fix: group with `\( ... \)` and check the `-print` output before adding `-delete`.

#### 9. `xargs` runs a command with no input
Symptom: `rm` or `ssh` runs with no arguments and complains about a missing operand, or worse, acts on the default. Cause: xargs runs once even when stdin is empty. Diagnose: run the producer alone and check whether it prints anything. Fix: on GNU, add `-r`. On any system, test that the list is non-empty before the destructive step.

#### 10. grep prints "Binary file matches" and hides the lines
Symptom: a search of a log finds nothing, or says `Binary file app.log matches`. Cause: the file has NUL bytes or invalid encoding, so grep treats it as binary. Diagnose: `file app.log`, and `tr -d -c '\000' < app.log | wc -c` (counts the NUL bytes). Fix: `grep -a` to treat the file as text, or `strings` to pull out the printable parts.

#### 11. Counts per minute look wrong
Symptom: the minute buckets jump around, or the busiest minute is in the wrong place. Cause: the input was not sorted, the timestamp format sorts wrongly as text, or the log mixes time zones. Diagnose: print the first few extracted keys and look at their order. Fix: sort before `uniq -c`, use ISO timestamps, and check the time zone of the source before comparing two hosts.

### Checkpoint questions (23)

<details>
<summary>1. What shared property of Unix text tools allows them to be chained into pipelines?</summary>

Every tool reads lines of plain text from standard input (`fd 0`) and writes lines to standard output (`fd 1`), with diagnostics on standard error (`fd 2`) so they do not mix into the data.
</details>

<details>
<summary>2. Why must you run `sort` before `uniq -c`, and what happens if you omit `sort`?</summary>

`uniq` collapses only adjacent lines. Without `sort`, identical keys separated by other lines are counted in separate groups.
</details>

<details>
<summary>3. Write a one-line pipeline that prints the five most frequent values in the third whitespace-separated column of `file`.</summary>

`awk '{print $3}' file | sort | uniq -c | sort -rn | head -5`.
</details>

<details>
<summary>4. What is the difference between Basic Regular Expressions (BRE) and Extended Regular Expressions (ERE), and how do you enable ERE in `grep` and `sed`?</summary>

In BRE, `+ ? | ( ) { }` are literal unless backslash-escaped (`\+`, `\|`). In ERE they are operators directly. Enable ERE with `grep -E` or `sed -E`, and `awk` uses it natively.
</details>

<details>
<summary>5. Why does `grep 10.0.0.1 hosts.txt` match `10x0y0z1` and `10.0.0.100`, and how do you fix both problems?</summary>

`.` matches any single character, and an unanchored pattern matches inside a longer string. Use `grep -wF '10.0.0.1' hosts.txt` (fixed string, whole word) or escape the dots (`10\.0\.0\.1`).
</details>

<details>
<summary>6. What does `grep -v '^#' slurm.conf | grep -v '^$'` do?</summary>

The first `grep -v` removes comment lines, the second removes empty lines, leaving only active configuration directives.
</details>

<details>
<summary>7. What is the difference between `grep -c`, `grep -l`, `grep -o`, and `grep -q`?</summary>

`-c` prints the count of matching lines, `-l` the names of files with a match, `-o` only the matching part, and `-q` prints nothing and exits `0` at the first match, ideal for `if grep -q`.
</details>

<details>
<summary>8. In `less`, what do the options `-S`, `-R`, `-F`, and `-N` do, and what key follows a growing log file?</summary>

`-S` stops line wrapping, `-R` shows ANSI colours, `-F` exits if the output fits one screen, `-N` shows line numbers. Press `F` to follow a growing file like `tail -f`.
</details>

<details>
<summary>9. What is the difference between `tail -n 20` and `tail -n +2`, and between `tail -f` and `tail -F`?</summary>

`tail -n 20` prints the last 20 lines, `tail -n +2` prints from line 2 to the end (skipping a header). `tail -f` follows the open file descriptor, while `tail -F` follows by name and reopens the file when `logrotate` replaces it.
</details>

<details>
<summary>10. Why does `awk '{print $2}'` parse `ps` and `squeue` tables accurately when `cut -d' ' -f2` fails?</summary>

`awk` splits on runs of whitespace and ignores leading whitespace. `cut -d' '` treats each single space as a separator, so columns padded with several spaces produce empty fields.
</details>

<details>
<summary>11. In `awk '{ s += $3 } END { print s, s/NR }'`, what do `$3`, `NR`, and `END` represent?</summary>

`$3` is the third field of the current line, `NR` is the number of lines read so far, and `END` is a block that runs once after all input is read.
</details>

<details>
<summary>12. How do you group and count occurrences of column 1 in `awk` without running `sort | uniq -c`?</summary>

Use an associative array: `awk '{ c[$1]++ } END { for (k in c) print c[k], k }' file | sort -rn`.
</details>

<details>
<summary>13. What is the difference between `sed 's/old/new/'` and `sed 's/old/new/g'`, and how do you print only lines 10 through 20 with `sed`?</summary>

Without `g` only the first match on each line is replaced, with `g` every match. Print lines 10 to 20 with `sed -n '10,20p' file`.
</details>

<details>
<summary>14. Why does `sed -i 's/a/b/' file` fail on macOS when copied from a Linux runbook, and what is the portable alternative?</summary>

GNU `sed` treats the backup suffix after `-i` as optional, but BSD `sed` requires it. `sed -i.bak 's/a/b/' file` works on both.
</details>

<details>
<summary>15. Why should you pair `find ... -print0` with `xargs -0`, and what do `xargs -n 50` and `xargs -P 8` control?</summary>

NUL separators keep names with spaces, quotes or newlines intact. `-n 50` passes at most 50 items per invocation, and `-P 8` runs up to 8 processes at once.
</details>

<details>
<summary>16. Why does `diff -u old.conf new.conf` use `-u`, and how does `comm -12 <(sort a) <(sort b)` work?</summary>

`-u` gives a unified diff (context, `-` removed, `+` added) that `patch` and Git understand. `comm` prints three columns (only in first, only in second, in both), and `-12` hides the first two so only lines common to both remain.
</details>

<details>
<summary>17. Why should you parse JSON with `jq` instead of `grep`/`sed`, and what does `jq -r` do?</summary>

JSON allows arbitrary whitespace, line breaks and nesting that break line-oriented regexes. `jq` parses the structure, and `-r` (raw output) prints strings without surrounding quotes for clean shell use.
</details>

<details>
<summary>18. How do you ask `nvidia-smi` for machine-readable GPU utilization and memory usage without headers or units?</summary>

`nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader,nounits` prints one clean comma-separated line per GPU.
</details>

<details>
<summary>19. How can `sort` produce different orderings for the exact same file on two Linux machines, and how do you force identical byte order?</summary>

Different `LANG` or `LC_ALL` settings apply different collation rules (in `en_US.UTF-8`, `a` and `B` may sort together). Prefix the command with `LC_ALL=C` for deterministic, faster byte order.
</details>

<details>
<summary>20. Why does `grep '^ERROR$' file.log` fail on a log file copied from a Windows machine, and how do you fix it?</summary>

Windows lines end in `CRLF`, so the line reads `ERROR\r` and `$` cannot match right after the `R`. Strip carriage returns with `tr -d '\r' < file.log > clean.log` or `dos2unix`.
</details>

<details>
<summary>21. In `find . -name '*.log' -o -name '*.tmp' -delete`, which files are deleted, and how do you write the intent correctly?</summary>

Only the `*.tmp` files are deleted. The implicit AND binds tighter than `-o`, so `-delete` applies only to the second branch, and the `*.log` matches are kept with no output. Write `find . \( -name '*.log' -o -name '*.tmp' \) -delete`, and run the same expression with `-print` first.
</details>

<details>
<summary>22. Why does `jq -R 'fromjson? | select(.level=="error")'` work on a log that mixes JSON and plain text lines?</summary>

`-R` reads each line as a raw string, so a bad line does not stop jq. `fromjson?` parses only lines that are valid JSON, and the trailing `?` turns a parse error into a silent skip, so `select` sees only the JSON records.
</details>

<details>
<summary>23. Why do per-minute error counts from `dd/Mon/yyyy` timestamps come out in the wrong order, and what fixes the grouping?</summary>

Text sorting compares `Dec` and `Nov` alphabetically, not by calendar, so the buckets appear out of time order. Use a sortable format such as ISO 8601 (`2026-12-13T10:15`), or convert the timestamp before sorting.
</details>

## 10.3 Working remotely: SSH, file transfer, tmux and network sharing

### Basics before you start

In simple words, you rarely sit at the machine that runs your work. You reach it over a network. SSH is the secure way to do that.

Six words come up in this part.

- **SSH (Secure Shell).** A protocol for running commands and copying data on a remote machine. Everything it sends is encrypted.
- **Key pair.** Two linked files. The private key stays on your machine and proves who you are. The public key is safe to share and goes on the server.
- **Host key.** The server's own key pair. It proves the server is the machine you think it is.
- **Port.** A number that tells the network which service to reach on a machine. SSH uses port 22 by default.
- **Tunnel (port forward).** A way to send one local port through an SSH connection to a service that is not open to your network.
- **Mount.** Making a remote directory look like a local folder. NFS and Samba do this across a network.

One tiny example: `ssh alice@gpu01 uptime` logs in as `alice` on the machine `gpu01`, runs `uptime`, prints the result and comes back to your own shell.

### 1. How SSH works

![SSH login](/img/tr/linux-10/05-ssh-login.jpg)

*Figure 10.3.1. The six steps of an SSH connection, key setup and permissions.*

On your first connection to a GPU server, the terminal stops to ask about a fingerprint instead of showing a login prompt. Many newcomers click through it unread. That question protects you, so know what it asks.

SSH is a protocol and a pair of programs. The client, `ssh`, runs on your machine. The server, `sshd`, is the daemon on the remote machine, listening on TCP port 22 by default. SSH replaced `telnet` and `rsh`, which sent everything, passwords included, as plain text.

It gives three guarantees. The traffic is encrypted. The server is authenticated to you, so you know you reached the right machine. And you are authenticated to the server, so it knows who you are.

Two separate key pairs take part, one belonging to the machine and one to you.

- The server's host key. Each server has a long-lived key pair under `/etc/ssh/` (for example `ssh_host_ed25519_key`). On first connection your client shows the server's fingerprint (a short hash of its public key) and asks whether to trust it. If you agree, it saves the key in `~/.ssh/known_hosts` and checks every later connection against it. That check protects you from a man-in-the-middle impostor.
- Your user key. You generate a pair. The private key stays secret on your machine, and the public key goes into `~/.ssh/authorized_keys` for the account you log in to. Your client proves it holds the private key by signing a challenge, and the server checks the signature against the stored public key. No secret crosses the network, and there is nothing to guess or brute-force the way there is with a password.

A session starts with a key exchange that makes fresh session keys for that connection. After it, the server checks your identity, then starts your shell or the command you asked for. Each step can fail, which is why `ssh -v` (section 3) shows you the steps one at a time.

`WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED` means the server answering to this name is not the one your client remembered. Often it is harmless: the machine was reimaged with new host keys, or a cloud VM's IP was reassigned. The dangerous cause is an attack. Verify the new key out of band (cloud console serial output, or a fingerprint from your platform team) before running `ssh-keygen -R hostname`. Treat a changed host key as a question to answer, not an error to click past.

### 2. Keys: create, install, protect

A key pair avoids typing passwords and avoids guessable or reused ones. Generate it once, copy the public half to the server, and log in with the private half.

```bash
ssh-keygen -t ed25519 -C "alice@laptop-2026"       # create a key pair; choose a passphrase when asked
ls -l ~/.ssh                                        # id_ed25519 (private), id_ed25519.pub (public)
ssh-copy-id -i ~/.ssh/id_ed25519.pub alice@gpu01     # append the public key to the server's authorized_keys
ssh alice@gpu01                                      # now logs in with the key
ssh-keygen -lf ~/.ssh/id_ed25519.pub                # show the key's fingerprint
```

- Algorithm. Ed25519 is the modern default (small, fast, strong). RSA with at least 3072 bits is acceptable where Ed25519 is unsupported. Avoid DSA and short RSA keys.
- Passphrase. Protect the private key with one, so a stolen laptop or copied file is not an instant breach. Use an agent to avoid retyping it.
- Permissions are enforced. `~/.ssh` should be `700`, and private keys and `authorized_keys` `600`. Your home directory must not be writable by group or others (`StrictModes`, on by default, checks this). A large share of `Permission denied (publickey)` tickets are simply wrong modes.
- One key per device or role (laptop, CI), so you can revoke one without breaking the others. Never copy a private key casually or commit one to Git.

The agent, `ssh-agent`, is a background process that holds decrypted keys in memory, so you type the passphrase once. Start it with `eval "$(ssh-agent -s)"`, add a key with `ssh-add ~/.ssh/id_ed25519` (`ssh-add -t 3600` expires the key after an hour), list the loaded keys with `ssh-add -l`, and clear them with `ssh-add -D`.

Agent forwarding (`ssh -A` or `ForwardAgent yes`) lets a remote host use your local agent. That is handy for hopping onward or pulling from Git, but anyone with root on that host can use your identity while you are connected. Forward only to hosts you trust, or use a jump host instead.

Server-side policy is in section 4. In production, set `PasswordAuthentication no` and `PermitRootLogin no`, and restrict who may log in. Large fleets use SSH certificates signed by a central certificate authority (CA) instead of distributing public keys, so access can be time-limited and revoked centrally.

### 3. Using SSH day to day

![SSH config and tunnels](/img/tr/linux-10/06-ssh-config-tunnels.jpg)

*Figure 10.3.2. The config file, a bastion route, the three port forwards and common errors.*

#### Running commands, with or without a terminal

```bash
ssh gpu01                               # interactive shell
ssh gpu01 uptime                        # run one command and return
ssh gpu01 'nvidia-smi -L | wc -l'       # quote it so YOUR shell does not pipe locally
ssh -t gpu01 htop                       # -t forces a terminal, needed for interactive full-screen tools
ssh gpu01 'bash -s' < local_script.sh   # run a local script on the remote host
```

Two details trip people up. Quoting: your local shell expands the line first, then the remote shell parses it again, so single-quote the remote command. Environment: `ssh host command` starts a non-interactive shell, which does not read `~/.bashrc` (part 10.1), so a command that works interactively may say "not found". Use full paths, or set `PATH` where non-interactive shells read it.

#### The config file: `~/.ssh/config`

A config file turns long command lines into short names and records your access path once.

```
# ~/.ssh/config
Host *
    ServerAliveInterval 30          # keepalive probe every 30 s so idle connections do not die
    ServerAliveCountMax 4
    IdentitiesOnly yes              # offer only the keys named here (avoids "too many authentication failures")

Host bastion
    HostName bastion.example.com
    User alice
    IdentityFile ~/.ssh/id_ed25519

Host gpu* login*
    User alice
    ProxyJump bastion               # reach these hosts through the bastion, transparently
    IdentityFile ~/.ssh/id_ed25519

Host gpu01
    HostName 10.20.0.11

Host *
    ControlMaster auto              # reuse one connection for many sessions (fast, fewer logins)
    ControlPath ~/.ssh/cm-%r@%h:%p
    ControlPersist 10m
```

With this file, `ssh gpu01` connects to the bastion, jumps to `10.20.0.11`, and logs in as `alice` with the right key.

Each `Host` line starts a block, which is simply a group of settings that applies only to matching names. `?` and `*` are wildcards, and a lone `*` matches everything. The name after `Host` is only an alias, so it need not be a real hostname. Inside a block the most useful options are `HostName` (the real address), `User`, `Port`, `IdentityFile`, `ForwardAgent` and `ForwardX11`:

```
Host home
    HostName home.my.provider.com
    User foo
    Port 2222
    IdentityFile ~/.ssh/home_key
```

With that block in place, `ssh home` replaces `ssh -p 2222 -i ~/.ssh/home_key foo@home.my.provider.com`.

The first matching value wins, so put specific hosts before the catch-all `Host *`. That is the most common reason a setting seems ignored. When a setting still seems wrong, `ssh -G gpu01` prints the effective configuration.

Other options you will meet:

| Option | Meaning |
|---|---|
| `ConnectTimeout` | give up connecting after this many seconds |
| `EscapeChar` | change the escape character from `~` |
| `ForwardAgent` | forward the agent |
| `ForwardX11` | forward X11 |
| `IdentityFile` | path of the private key to use |
| `PasswordAuthentication` | allow password authentication |
| `SendEnv` | environment variables to send to the server (it must accept them) |
| `StrictHostKeyChecking` | `yes` (refuse unknown hosts), `ask` (prompt), `no` (add silently) |
| `ControlMaster auto`, `ControlPath ~/.ssh/cm-%r@%h:%p`, `ControlPersist 10m` | reuse one connection for many sessions |

`ProxyJump` (or `ssh -J bastion gpu01`) is the clean way through a bastion. The connection stays end-to-end encrypted through it, and your agent is not exposed there. `ControlMaster` and `ControlPersist` share one TCP connection across many ssh, scp and rsync runs, which makes repeated commands and tools such as Ansible much faster.

Command-line options you will use most:

| Option | Meaning |
|---|---|
| `-A` / `-a` | forward / do not forward the authentication agent |
| `-i path` | use this private key |
| `-l user` | log in as this user (or write `user@host`) |
| `-p port` | connect to this port (if not 22) |
| `-L [bind:]port:host:hostport` | local forward: connections to `port` on your machine are carried to `host:hostport` as seen from the server |
| `-R [bind:]port:host:hostport` | remote forward: connections to `port` on the server are carried to `host:hostport` as seen from your machine |
| `-D port` | dynamic forward: a SOCKS proxy on your machine that sends traffic through the server |
| `-N` | do not run a remote command (for tunnels) |
| `-f` | go to the background before running (combine with `-N` for a tunnel) |
| `-o option` | set any configuration option for this connection (`-o ConnectTimeout=5`) |
| `-q` | quiet: suppress informational messages (good in scripts) |
| `-t` | force a pseudo-terminal; needed by remote commands that expect one, such as `sudo` asking for a password, or `top` |
| `-v` (repeat) | verbose debugging output; `-vvv` is usually enough to diagnose a login problem |
| `-X` / `-Y` | forward the X11 graphics connection (untrusted / trusted variants) |
| `-J host` | connect through a jump host (ProxyJump) |
| `-G` | print the effective configuration for a host, without connecting |

The `-v` flag stacks, which is what makes it useful. One `-v` tells you very little, and `-vvv` is usually enough to diagnose a login problem.

#### Port forwarding (tunnels)

An SSH connection can carry other TCP connections. So you can reach a service that is not exposed to the network (a Jupyter server on a compute node) without opening a firewall.

| Form | Meaning | Example |
|---|---|---|
| Local forward `-L` | listen on a port on your machine; traffic is delivered via the server to a destination | `ssh -L 6006:localhost:6006 gpu01`, then open `http://localhost:6006` to reach TensorBoard on gpu01 |
| Remote forward `-R` | listen on a port on the server; traffic comes back to your side | `ssh -R 9000:localhost:8000 server` |
| Dynamic forward `-D` | your side runs a SOCKS proxy through the server | `ssh -D 1080 bastion`, then point a browser at the proxy |
| Flags `-N -f` | do not run a remote command; go to background | `ssh -N -f -L 8888:localhost:8888 gpu01` |

Ask two questions of each row: which side listens, and where does the traffic go? `-L` listens on your machine and `-R` on the server. With `ProxyJump` configured, the bastion is used automatically.

Think of a local forward as a small proxy for one connection. Suppose an internal web server at `192.168.0.10` is reachable only from the server's network. Run `ssh -L 8080:192.168.0.10:80 your.server.address`, then browse to `http://localhost:8080`. The web server sees the connection as coming from the SSH server.

By default `-L` binds only to localhost, which is the safe setting. A bind to `0.0.0.0` exposes the port to your whole network, and that is rarely what you want. The server can switch off forwarding with `AllowTcpForwarding no`. Kubernetes has its own equivalent, `kubectl port-forward`.

For X11 forwarding (`ssh -X` or `-Y`), `xauth` must be installed on both computers. A graphical program on the remote machine then displays on your local X server. Remote `sudo` inside such a session needs your `XAUTHORITY` variable passed through, so the privileged process can read your X11 cookie.

#### Debugging a connection

When a login fails, do not change settings at random. `ssh -vvv host` prints the negotiation step by step: which keys were offered, which methods the server allows, and where it stopped. On the server, the auth log says why it refused you: `/var/log/auth.log` on Debian and Ubuntu, `/var/log/secure` on the Red Hat family, or `journalctl -u ssh` (Ubuntu) and `journalctl -u sshd` (Red Hat family). Read the client negotiation first, then the server log.

#### The errors you will meet, and what they mean

| Message | What it means | First check |
|---|---|---|
| `Permission denied (publickey)` | the server refused every key you offered | case 1 in the console practice below |
| `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED` | the host key differs from `known_hosts` | verify the new key out of band (section 1) |
| `Host key verification failed.` | no `known_hosts` entry, and no terminal to ask you (common in scripts) | verify the key, then `ssh-keyscan` it into `known_hosts` |
| `Connection timed out` | SYN packets are dropped: firewall, security group, wrong IP, host down | `ping`, `nc -vz host 22`, `traceroute` |
| `Connection refused` | the host answered, but nothing listens on that port | sshd status, the port number, `ss -ltnp` on the server |
| `Too many authentication failures` | the agent offered many keys before the right one | `IdentitiesOnly yes` and `-i` for the right key |
| `bind: Address already in use` | your local port for `-L` is taken | `ss -ltn`, then choose another port |
| `administratively prohibited` | the server has `AllowTcpForwarding no` | the sshd configuration (section 4) |
| `Broken pipe` or `Connection closed` | an idle timeout or a dropped network | `ServerAliveInterval` (section 3) |

#### Keep connections alive

A foreground job dies with its connection. NAT boxes and firewalls drop idle connections, and so does a laptop that goes to sleep. `ServerAliveInterval 30` in `~/.ssh/config` sends a small probe every 30 seconds, which keeps the path open. Long jobs still belong in tmux (section 7) or a scheduler.

### 4. The server side: sshd

A wrong line in the server configuration can lock you out of the machine you are editing. Everyone who has run a cluster for a while has a version of that story: one hardening change, one reload, and then the administrator's own key is refused at the next login.

The server is configured in `/etc/ssh/sshd_config`, and current distributions also read drop-in files in `sshd_config.d/`. A drop-in is a small extra file with the same syntax, so a vendor package or an automation role can add settings without rewriting the main file.

Before you reload, validate the file with `sshd -t`. Then reload with `sudo systemctl reload sshd` (on Ubuntu the unit is called `ssh`). A reload does not affect existing sessions, so a mistake need not lock you out of the session you are already using. Still, keep a second session open until a new login works.

| Option | Meaning |
|---|---|
| `Port` | port to listen on (default 22; several lines allowed) |
| `ListenAddress` | addresses and ports to bind (default all) |
| `PermitRootLogin` | `yes`, `prohibit-password` (formerly `without-password`: keys only), `forced-commands-only` (only keys with a forced command) or `no`. Prefer `no`, or `prohibit-password` where root access is unavoidable |
| `PasswordAuthentication` | allow passwords (set `no` in production) |
| `PubkeyAuthentication` | allow public-key login |
| `PermitEmptyPasswords` | allow accounts with empty passwords (keep `no`) |
| `AllowUsers`, `DenyUsers`, `AllowGroups`, `DenyGroups` | restrict who may log in. `AllowUsers` accepts `user@host` or an address mask (`alice@10.0.0.0/8`) to limit the source. Group names only, not numbers. They are evaluated in the order DenyUsers, AllowUsers, DenyGroups, AllowGroups (check `sshd_config(5)` for your version). A simple allow-list is the clearest policy, and `AllowGroups admins` is handy during maintenance |
| `AllowTcpForwarding`, `AllowAgentForwarding`, `X11Forwarding` | enable or disable forwarding features |
| `AcceptEnv`, `PermitUserEnvironment` | `AcceptEnv` lists the client variables the server will take (such as `LANG LC_*`); `PermitUserEnvironment` controls whether `~/.ssh/environment` is read (leave it off) |
| `ForceCommand` | whatever the client asks, run only this command; `ForceCommand internal-sftp` gives SFTP-only access |
| `Banner` | a file shown before authentication (legal notice) |
| `PrintMotd` | show `/etc/motd` after login |
| `LogLevel` | `QUIET`, `FATAL`, `ERROR`, `INFO` (default), `VERBOSE`, `DEBUG`, `DEBUG1` to `DEBUG3`; raise it when diagnosing login problems |
| `StrictModes` | check ownership and permissions of the user's home and `.ssh` files |
| `UseDNS` | resolve client names (can slow logins when DNS is broken; usually `no`) |
| `AuthorizedKeysFile` | where the server looks for public keys (default `.ssh/authorized_keys`) |

To see the effective settings instead of the file, run `sudo sshd -T | grep -iE 'pubkeyauthentication|passwordauthentication|permitrootlogin|allowusers'`.

`PermitRootLogin` has four choices, and the table recommends `no` first. An old option called `UseLogin` may still appear in legacy files. It told OpenSSH to use the system `login` program, which breaks X forwarding, and modern OpenSSH has removed it.

#### Match blocks: conditional configuration

A `Match` line starts a block. The options inside it apply only when the condition is true:

```
Match User admin,superuser,lab*
    PasswordAuthentication yes
    AllowTcpForwarding yes
Match Address 10.20.30.0/24
    PermitRootLogin prohibit-password
Match Group sftponly
    ForceCommand internal-sftp
    AllowTcpForwarding no
    X11Forwarding no
```

A condition can test `User`, `Group`, `Host`, `Address`, `LocalAddress` and `LocalPort`. Each takes a comma-separated list. `?` and `*` work in names, and addresses can use masks such as `1.2.3.4/8`. A block ends at the next `Match`, or at the end of the file. Only a subset of options is allowed inside a block. Use `Match` when service accounts, administrators or an internal network need rules that differ from everyone else's.

#### Restrict what a key may do

Give your monitoring system a narrow capability instead of a shell. A key that can read one status page is worth far less to an attacker than a key that can do anything. In `authorized_keys`, options placed before the key limit what that key can do:

```
from="10.0.0.0/8",command="/usr/local/bin/status-only",no-port-forwarding,no-pty ssh-ed25519 AAAA... monitor@mgmt
```

This key works only from the management subnet, and it can run only one command. A monitoring system or a web-server front end gets exactly that narrow capability, and nothing more.

#### Host-based authentication

Distributing user keys to hundreds of nodes is painful, so some cluster teams use host-based authentication instead. The server accepts a login when the client host is trusted, the host key matches a saved one, and the user is allowed. It is a much less secure option than user keys, and it suits only a trusted cluster network. The setup has four parts: enable `HostbasedAuthentication` on the server (for a limited set of addresses with `Match`), list the trusted client hosts in `/etc/shosts.equiv` (one address per line, no netmasks, readable only by root), record each client's host key on the server with `ssh-keyscan CLIENT_ADDRESS >> /etc/ssh/ssh_known_hosts`, and on each client record the server's key and set `HostbasedAuthentication yes` and `EnableSSHKeysign yes`.

Anyone who compromises one trusted host can reach all the others, as any user that host is allowed to become. Restrict the method with `Match` so that it applies only to the management network and to specific accounts. Details also vary between OpenSSH versions, so check the manual pages.

### 5. Copying files: scp, sftp, rsync and cloud tools

Do you want one copy, or two trees kept in step? That decides the tool. SSH includes `scp` and `sftp`, which pair with rsync and ad-hoc HTTP or FUSE tools.

| Goal or scenario | Tool | Notes |
|---|---|---|
| Make a file or directory temporarily available on a trusted LAN | `python3 -m http.server` | serves the current directory over HTTP on port 8000; zero setup |
| Quick one-off copy of a file or two over SSH | `scp src user@remote_host:dest` | simple; recent OpenSSH runs `scp` over SFTP; not resumable |
| Interactive file browsing and transfer over SSH | `sftp host` | supports `get`, `put`, `ls`, `cd` |
| Distribute or synchronise directory trees regularly | `rsync` | transfers only differences; preserves permissions; resumable |
| Stream a directory tree with no temporary archive file | `tar \| ssh` | `tar -cf - dir \| ssh host 'tar -xf - -C /dest'` |
| Mount a remote directory over SSH with near-zero setup | `sshfs host:/path mnt` | FUSE user-space mount; convenient for editing, slow for heavy I/O |
| Regularly share files among Linux and Unix machines | NFS | kernel network filesystem (`/etc/exports`, `mount -t nfs4`) |
| Share files with Windows machines on a local subnet | Samba (`smbd` and `nmbd`) | SMB/CIFS protocol (section 6) |
| Move large datasets and checkpoints to or from cloud object stores | `rclone`, `gcloud storage`, `aws s3` | parallel multipart transfers to S3 or GCS |

`scp -r` does a first-time copy. But if `directory` already exists on the remote host, it places a second nested copy at `dest_dir/directory/directory` instead of updating in place. It also copies every byte even when nothing changed.

```bash
scp -r directory user@remote_host:dest_dir
```

#### rsync properly

rsync compares source and destination, transfers only what changed, and uses SSH as its default transport.

```bash
rsync -avh --progress data/ gpu01:/scratch/data/      # archive mode, verbose, human sizes, progress
rsync -avhn --delete data/ gpu01:/scratch/data/       # DRY RUN (-n): show what would happen, change nothing
rsync -avhP --partial big.tar gpu01:/scratch/         # resume interrupted large transfers (-P = --partial --progress)
rsync -av --exclude '*.pyc' --exclude '.git/' src/ gpu01:/opt/src/
rsync -az --bwlimit=10000 ckpt/ gpu01:/ckpt/          # limit bandwidth to 10,000 KB/s (about 10 MB/s), or --bwlimit=50m
rsync -aHAX / /mnt/newroot --exclude=/proc --exclude=/sys --exclude=/dev   # system-style copy: hard links, ACLs, xattrs
```

`-a` (archive) copies recursively, keeps symlinks as symlinks, and preserves permissions, times, owner, group and device nodes where allowed. `-v` is verbose and `-h` prints human-readable sizes. The two options needing most caution are `-n` (`--dry-run`, which shows what would happen) and `--delete` (which removes destination files not in the source, making an exact mirror). Others: `-z` compresses in transit, `-P` resumes and shows progress, `--exclude` and `--include` filter, `-c` compares by checksum, and `-e "ssh -p 2222"` runs a custom SSH command.

Limit bandwidth on shared links. An unthrottled upload of a large dataset or checkpoint can clog the uplink. A saturated uplink delays outgoing TCP ACK packets, so the whole connection feels stalled, even when the downlink is idle. `--bwlimit=10000` caps rsync at about 10 MB/s and leaves headroom for interactive traffic.

The trailing slash is the most important rsync detail.

- `rsync -a src/ dest/` copies the contents of `src` into `dest`.
- `rsync -a src dest/` copies the directory itself, producing `dest/src/`.

Get it wrong and you nest a duplicate level or, with `--delete`, remove things you meant to keep. Always run with `-n` first, read the list, and only then run for real. Shell tab completion adds trailing slashes after directory names automatically, so check the line you actually ran.

#### rsync in depth

Copying a project tree with `scp -r directory user@host:dest` works, but it has two weaknesses. If the destination already holds extra files, they stay behind, so the result is not an exact copy. And it re-sends everything, including files that did not change.

rsync breaks a changed file into blocks and compares them with the copy at the other end. The destination keeps the blocks it already has and receives only the blocks that differ. This is called delta transfer. It is why a small edit to a large checkpoint costs a small transfer rather than a second full copy.

```bash
rsync file1 file2 host:                    # copy files to your home directory on host (same syntax as scp)
rsync -a dir host:dest_dir                 # a directory tree, with symlinks, permissions, times, devices
rsync -nva dir host:dest_dir               # DRY RUN (-n) with verbose (-v): shows what would be sent, sends nothing
rsync -a host:src_dir dest_dir             # pull from the remote side; the colon marks which side is remote
```

Without `-a` (or `-r`), rsync copies only plain files and prints `skipping directory dir`. If the remote shell cannot find rsync, you see `rsync not found ... connection unexpectedly closed (code 12)`, which sounds like a network fault and is not one. Install rsync on the remote machine, or point to it with `--rsync-path=/path/to/rsync`.

By default, rsync ignores what already exists at the destination. Copy `d`, which contains `a` and `b`, to a machine that already has `d/c`, and the destination ends up with `d/a`, `d/b` and `d/c`. When you want an exact replica, tell rsync to delete anything the source does not have: `rsync -a --delete dir host:dest_dir`. This is the most dangerous option in this chapter. Inspect the result first with `-nv`. If the source is accidentally empty (for example, because a filesystem was not mounted), `--delete` empties the destination. A safer variant, `--backup --backup-dir=../old`, keeps replaced and deleted files in a directory, so a mistake becomes a short walk back.

Excludes keep unwanted files out of a transfer:

```bash
rsync -a --exclude=.git src host:               # excludes every file or directory NAMED .git, anywhere
rsync -a --exclude=/src/.git src host:          # a leading / anchors to the transfer root, not the system root
rsync -a --exclude='*.pyc' --exclude='__pycache__/' src host:
rsync -a --exclude-from=excludes.txt src host:  # patterns in a file, one per line
rsync -a --exclude='item/' src host:            # a trailing slash matches directories named item, not files
rsync -a --include='keep.log' --exclude='*.log' src host:   # include an exception to a broader exclude
```

Order matters, because the first match wins. Put an `--include` before the `--exclude` it carves an exception from, or the exception never gets a chance.

rsync decides what changed with a quick check: a file is skipped when its size and modification time match on both sides. The check is cheap and right most of the time. The first transfer of a tree sends everything. A second run with `rsync -av` should list nothing, and that empty list is a good sign. It is not proof, because the quick check trusts two numbers.

| Option | Effect |
|---|---|
| `-c`, `--checksum` | compare content checksums instead of size and time (slower, thorough; use for important data or files that often have identical sizes) |
| `--ignore-existing` | never overwrite files that already exist at the destination |
| `-b`, `--backup` | rename an existing destination file (default suffix `~`) before replacing it; `--suffix=.bak` changes the suffix |
| `-u`, `--update` | skip files that are newer at the destination than at the source |
| `-v`, `-vv` | verbose (the default is silence unless there is a problem); `--stats` prints a summary at the end; `--info=progress2` shows overall progress |
| `-P` | `--partial --progress`: keep partially transferred files so interrupted copies resume |
| `--link-dest=DIR` | hard-link unchanged files to a previous copy, for space-efficient daily backups |

```bash
rsync -a --link-dest=../yesterday src/ dest/today/     # unchanged files become hard links to yesterday
```

The checksum option costs time, so save it for data you cannot rebuild. The backup options keep the old copy of a file, so use them when a run might overwrite something you need.

`-z` compresses data in transit. It helps on slow or high-latency links, where the network is the bottleneck. On a fast LAN, the CPU cost of compressing and decompressing can make the transfer slower, so skip it there. Skip it for data that is already compressed, such as most checkpoint formats, images and archives.

Before you run anything, decide whether `--delete` belongs in the job at all. It changes the destination, and the destination is often where other people's work lives.

### 6. Network file sharing: NFS, Samba and SSHFS

#### Network filesystems: an introduction

Instead of copying files, clusters usually share them. A user's home and project directories then look the same on every node, which saves you from wondering which copy is current.

NFS (Network File System) is the standard Unix way to mount a remote directory as if it were local. A server lists its exports in `/etc/exports`, and clients mount them with `mount -t nfs4 server:/export /mnt`. NFS is simple and nearly everywhere. A single server limits scale, though, and metadata-heavy work, such as millions of small files, performs poorly. Its failure behaviour matters too. If the server stops answering, processes that use it can hang in uninterruptible sleep, which shows as state `D` (chapter 1 of this book explains that state).

Parallel filesystems, such as Lustre, BeeGFS and GPFS, spread data over many servers. That gives the bandwidth that AI and HPC need.

SMB/CIFS, implemented by Samba, is the Windows file-sharing protocol. It matters mostly for desktop integration, not for GPU clusters.

Object storage, such as Google Cloud Storage or S3, is accessed through APIs and tools rather than mounted. It is the usual home of datasets and checkpoints in the cloud.

Security on shared filesystems depends on identities matching across machines. Files record numeric UIDs and GIDs, so the same user must have the same UID on every node. Before you share a filesystem, check that every node maps each user to the same UID (chapter 6 of this book covers users and permissions).

#### NFS basics

On the server, the directory is listed in `/etc/exports`, and the NFS daemons serve it. A typical export line allows one subnet to write:

```
/data 10.20.0.0/24(rw,sync,no_subtree_check)
```

After you edit the file, run `sudo exportfs -ra` to apply it. `showmount -e server` shows what a server offers. Running an NFS server yourself is more work than the client side. Many teams buy a NAS appliance instead, because many NAS devices run Linux with NFS built in and add tools for RAID, snapshots and backup.

On the client, mount an export with `sudo mount -t nfs4 server:/data /mnt/data`. NFSv4 runs over TCP only. The security level is set with the `sec=` option. `sys` trusts the client's user IDs, and it is the default. `krb5`, `krb5i` and `krb5p` use Kerberos for authentication, integrity and encryption. Many administrators on small closed networks rely on host-based access control on the server instead.

Mounts that must survive a reboot go in `/etc/fstab`. Network mounts need `_netdev` so they wait for the network, and `x-systemd.automount` mounts the share only when someone uses it, so boot does not depend on the server being up:

```
server:/data  /mnt/data  nfs4  _netdev,x-systemd.automount,x-systemd.idle-timeout=60  0  0
```

Check the file with `sudo mount -a` before you reboot. A broken line here can stop a node from booting.

#### Samba basics

Suppose your team runs a Linux file server, and the Windows laptops need to open its folders. That is the job SMB does. SMB (Server Message Block) is the standard Windows file and printer sharing protocol, and macOS can speak it too. Samba is the standard suite that implements SMB on Unix. It lets Windows machines use files on your Linux system, and it lets you reach Windows shares from Linux. The client filesystem is called CIFS, and modern systems use SMB 3.

A Samba server needs two things. The first is a configuration file, `smb.conf`, usually at `/etc/samba/smb.conf`. It has a `[global]` section and one section per share. The second is two daemons. `smbd` handles share requests, and `nmbd` is a NetBIOS name server, which is how a machine is found by name on a small network. A distribution package starts both daemons with sensible defaults. The package cannot know which directories you want to share, though. That part is yours.

```ini
[global]
   netbios name = fileserver          # server name (default: the Unix host name)
   server string = My server via Samba
   workgroup = MYNETWORK              # Windows workgroup name
   interfaces = 10.23.2.0/255.255.255.0   # listen only on these networks or interfaces
   bind interfaces only = yes         # make 'interfaces' strict
   security = user
   passdb backend = tdbsam            # Samba's own password database (fine for small networks)
   obey pam restrictions = yes        # password changes obey PAM rules

[projects]
   path = /srv/projects
   valid users = alice, bob
   read only = no
   browseable = yes
```

`valid users` lists the allowed users. `guest ok = yes` allows anonymous access, and you should use it only on a private network. `browseable` decides whether the share appears in the network browser.

Samba keeps its own password database, because Unix and Windows store passwords differently. The user must already exist as a Linux account before you add it, so create the account first:

```bash
sudo smbpasswd -a alice        # add an existing Linux user to Samba (prompts for the SMB password)
sudo smbpasswd -x alice        # delete the user
sudo smbpasswd -d alice        # disable; -e enables again
sudo pdbedit -L                # list the Samba users
```

One setting causes more help-desk calls than any other: `unix password sync = yes` in `smb.conf`. It changes the user's normal Linux password along with the Samba one. That confuses users who set a different Samba password and then cannot log in to Linux. Some distributions turn it on by default, so check it before you blame the user.

Check the configuration with `testparm`, which reports syntax errors and the effective settings. Normally systemd starts the daemons, and you check them with `systemctl status smbd nmbd` (on newer distributions the units are called `smb` and `nmb`). Runtime diagnostics go to `/var/log/samba`. The client tool, `smbclient`, lists shares and accesses them:

```bash
smbclient -L SERVER -U alice                 # list the shares (Disk, Printer; IPC shares are for management)
smbclient //SERVER/projects -U alice         # an FTP-like prompt: get, put, cd, lcd, pwd, ls, help
```

Scope matters. This is a working setup for one subnet and a standalone Linux server. Joining an Active Directory domain or a large multi-team server needs the full Samba reference.

#### SSHFS basics

SSHFS is a user-space filesystem (FUSE). It opens an SSH connection and presents the remote files at a local mount point. It is the easiest way to try sharing between Linux machines, because it needs no server setup beyond SSH and SFTP.

```bash
sshfs alice@host:/data /mnt/data        # mount; omit ':dir' for the remote home directory
fusermount -u /mnt/data                  # unmount as a regular user (fusermount3 on newer systems); root can use umount
```

The trade-off is speed. Every file operation crosses the encrypted connection, so listing large directories and heavy I/O are slow. Mount it as the regular user whose files they are, which keeps ownership and security consistent. For heavy work, use rsync or NFS.

### 7. Sessions that survive: tmux and screen

Start a long build over SSH, close the laptop, and the connection drops and takes the build with it, because every program in that terminal receives a hangup signal. Laptop sleep, Wi-Fi trouble and firewall idle timeouts all cause it.

For anything long and interactive (a build, debugging, a data conversion), use a terminal multiplexer. tmux (or `screen`) keeps the session alive on the server, independent of your connection, so you reconnect and reattach.

```bash
tmux new -s train           # start a named session
#   ... run your commands ...
#   press Ctrl-b, then d    # DETACH: the session keeps running; you can close the terminal
tmux ls                     # list sessions
tmux attach -t train        # reattach later, possibly from a different laptop
tmux kill-session -t train  # end it
tmux new -A -s train        # attach if the session exists, create it otherwise
```

Inside tmux, every command follows the prefix `Ctrl-b`.

| Key (after the prefix) | Action |
|---|---|
| `c` | create a window |
| `d` | detach |
| `x` | kill the pane or window (with confirmation) |
| `n` / `p` | next or previous window |
| `0` to `9` | go to a numbered window |
| `l` | last used window |
| `,` | rename the window |
| `w` | chooser of all windows |
| `%` / `"` | split the window left/right and top/bottom |
| arrow keys | move between panes; `Ctrl` plus an arrow resizes by one cell, `Alt` plus an arrow by five |
| `z` | zoom the current pane to full window (again to restore) |
| `[` | copy mode for scrolling back; arrow keys and PgUp/PgDn move, `q` leaves |
| `?` | list all keys |

Add `set -g mouse on` to `~/.tmux.conf` to select text, resize panes and switch windows with the mouse. Keep the status line free of long-running commands. Run `tmux list-keys` for the full set.

GNU screen does the same job with a different prefix. The default hotkey is `Ctrl-a`, and you can change it in `~/.screenrc`.

| Key | Action |
|---|---|
| `c` / `k` | create / kill a window |
| `n` / `p` / `0`..`9` | next, previous, or numbered window |
| `"` | list windows |
| `d` | detach |
| `a` | send a literal Ctrl-a to the program |
| `Esc` | copy (scroll) mode: move with the cursor, space to start and end a selection, `>` to save it to a file |
| `h` / `H` | write the window's current history to a file / start logging it |
| `t` | show time, host and load average |
| `Ctrl-x` | lock the screen (careful if you use passwordless login) |
| `F` | fit the window to the current terminal size (after reattaching from another computer) |
| `\|` / `S` | split the display vertically / horizontally; `Tab` moves between regions; `Q` closes all but the current region; `X` closes this region |
| `?` | show key bindings |

`screen -xRR` or `screen -DRR` is the common start-or-attach idiom. It attaches if the session is there and creates it if it is not. The `-x` flag joins a session in shared mode, so you and another user can both see and type. Avoid status-line commands that run external programs. If one hangs, your session freezes with it.

A caution applies to both tools. tmux protects you from a dropped connection, not from a reboot or preemption. For production batch work, submit a job with `sbatch` rather than leaving something in tmux on a shared login node, where long CPU-heavy processes are usually forbidden. `nohup` and `disown` (part 10.1) are lighter fire-and-forget options, but they give no way to reattach.

### 8. Running commands on many nodes

Clusters have hundreds of nodes, so logging in to each one to check is not a plan. Suppose you want the GPU count and kernel version on every node. You can ask all of them at once. Here are the main options, from simplest to most capable.

```bash
for h in gpu01 gpu02 gpu03; do echo "== $h"; ssh "$h" 'uname -r; nvidia-smi -L | wc -l'; done   # a plain loop
pdsh -w gpu[01-16] 'nvidia-smi -L | wc -l' | dshbak -c        # pdsh: parallel ssh, dshbak groups identical output
clush -w gpu[01-16] -b 'uptime'                               # ClusterShell: -b gathers identical output together
srun -N16 --ntasks-per-node=1 hostname                        # inside a Slurm allocation, srun runs one task per node
ansible gpu -m shell -a 'uname -r'                            # Ansible ad hoc commands
```

A plain loop has predictable problems, and every one gets worse with scale. The output of different nodes is interleaved. One hanging `ssh` hangs the whole script. And several hundred `ssh` processes at once put real load on the machine you run them from. Dedicated tools fix all of these.

pdsh runs any command on a list of nodes in parallel. It labels each line with the node name and limits how many connections run at once. The list can use node-range notation, such as `gpu[01-16]`. Because the string runs in a shell on the remote node, you can pass pipelines.

| Option | Meaning |
|---|---|
| `-w LIST` | these nodes: comma-separated, or ranges such as `node-[10-20]` |
| `-x LIST` | exclude these nodes |
| `-g GROUP` | a named group, a file of node names in `/etc/dsh/group/` or `~/.dsh/group/` |
| `-f N` | fan-out: at most N parallel connections |
| `-u SEC` | per-command timeout |
| `-l USER` | run as this user |
| `-N` | do not prefix lines with the node name |
| `-b` | batch mode: one Ctrl-C terminates |

`pdcp` copies files in parallel with the same node lists. Check its options on your version before you rely on it.

ClusterShell (`clush`) is a Python package that does the same job and more. Install it with `pip install --user ClusterShell`, or from your distribution's packages. The basic form is `clush -w node-[01-10] uname -a`.

| Option | Meaning |
|---|---|
| `-w NODES`, `-x NODES` | select or exclude nodes |
| `-g GROUP`, `-X GROUP` | select or exclude a group |
| `--hostfile=FILE` | a file of target hosts |
| `-b`, `-B` | gather nodes with identical output (`-B` also gathers stderr); the quickest way to spot the odd node out |
| `--diff` | show differences between the gathered outputs |
| `--outdir=DIR`, `--errdir=DIR` | save each node's stdout and stderr to separate files |
| `-f N` | fan-out: at most N concurrent commands |
| `-t SEC`, `-u SEC` | connection and command timeouts |
| `-l USER`, `-o OPTIONS` | run as a user; pass options to ssh (a jump host, a different port) |
| `-c`, `--copy`, `--dest PATH` | copy local files to the nodes |

ClusterShell can use Slurm as a source of node groups. Once the group file is in place, you can target nodes by scheduler state, for example `clush -w @sp:main uptime` for a partition and `clush -w @st:idle 'lsmod | grep nvidia'` for all idle nodes. Node lists from external groups are cached, so a list can be briefly out of date. Check the cache time on your version. `cluset` manipulates node lists: `cluset -e 'node-[01-03,11-13]'` expands one, and `echo node-01 node-02 node-03 | cluset -f` folds one back.

On a healthy fleet, a grouped command prints one line, and the outlier stands out. Four cautions apply. First, output order is not deterministic. Second, each command is a separate SSH connection, so set up keys and `known_hosts` first. Third, watch your quoting. Fourth, a destructive command run on 500 nodes at once fails 500 times at once. Rehearse on one node, then a few, then all. When the operation must be repeatable and idempotent (safe to run twice with the same result), Ansible is the better tool.

Before you run any fan-out, check the fleet's health with a short timeout. Use `-f` to limit parallel connections, so you do not flood the head node or the network.

### 9. Editors: enough to survive anywhere

You will often need to edit a file on a remote machine where you cannot install your favourite editor. The machine may be a recovery shell with almost nothing on it. So learn one simple editor well, and the basics of a powerful one.

The two long-standing standards are vi, today usually vim, and Emacs. People are fiercely loyal to one or the other. Pick the one that matches how you work. Emacs can do almost anything, and its built-in tutorial opens with `Ctrl-h t`. If speed is what you value, try vi or vim. It is installed on virtually every Unix system, including the minimal servers and emergency shells where you will need it most.

A friendlier editor such as `nano` is fine for occasional edits. It shows its key commands at the bottom of the screen. `^O` writes the file out, `^X` exits and `^W` searches, where `^` means Ctrl. Habits form around the first tool you use, though, so for daily administration invest in vim or Emacs.

vim is modal. Keys mean different things in different modes: normal mode, insert mode, visual mode for selecting text, and command-line mode, entered with `:`. That confuses newcomers, and it is the reason people get stuck in vim the first time.

| Key | Does |
|---|---|
| (start) | you are in normal mode; keys are commands, not text |
| `i` | enter insert mode (type text); press `Esc` to return to normal mode |
| `v` | enter visual mode to select text and apply an action to the selection |
| `x` | delete the single character under the cursor (and copy it to the register) |
| `dd`, `yy`, `p` | delete (cut) a line, copy (yank) a line, paste after cursor |
| `u`, `Ctrl-r` | undo, redo |
| `/word` Enter, `?word` Enter, `n` | search forward (`/`) or backward (`?`), jump to next match (`n`) |
| `gg`, `G` | go to the first, last line |
| `:w` Enter | save |
| `:q` Enter | quit |
| `:wq` Enter | save and quit |
| `:q!` Enter | quit without saving |
| `:set number` | show line numbers |
| `:%s/old/new/g` | replace `old` with `new` across the whole file |

Set your default editor in your shell startup file with `export EDITOR=vim`, or `export EDITOR=nano` if you prefer. Tools such as `git commit`, `crontab -e`, `visudo` and `kubectl edit` open `$EDITOR`.

Safe editing matters most for important files. Copy the file first, with `cp -a file file.bak.$(date +%F)`. Edit it, then review the change with `diff -u file.bak.* file`. Next, validate with the program's own checker when it has one, such as `sshd -t`, `nginx -t`, `visudo -c`, `systemd-analyze verify` or `kubectl apply --dry-run=client`. Only then reload the service.

Use `sudoedit`, or `sudo -e file`, instead of `sudo vim file`. The second form runs your whole editor as root, including any shell escape or plugin it has. `sudoedit` edits a temporary copy as your own user and copies it back. For the sudoers file, always use `visudo`, which locks the file and validates the syntax before it saves, so a typo cannot lock everyone out of sudo.

Modern editors such as VS Code with Remote-SSH and JetBrains Gateway run a small server component on the remote host, over SSH. They depend on the same `~/.ssh/config` as the command line. For notebooks, run Jupyter on the node and tunnel the port rather than exposing it.

### 10. Out-of-band access: when SSH is not available

Sometimes SSH cannot help you. The operating system may have crashed, the network configuration may be broken, or a node may refuse to boot. At that point no login, no tunnel and no key will get you in. Servers ship with a second way in for exactly this moment. It is called out-of-band access, because the path sits outside the normal login path.

Servers have a separate management computer, the BMC (baseboard management controller). It has its own network port and IP address, and it works even when the main system is powered off. Through it you can power-cycle the server, read hardware sensors and logs, update firmware, open a virtual keyboard, video and mouse (called iKVM), and connect to the machine's serial console over the network (serial-over-LAN, or SOL). The classic interface is IPMI. The modern one is Redfish.

```bash
ipmitool -I lanplus -H bmc-gpu01 -U admin -E chassis power status        # -E reads the password from IPMI_PASSWORD
ipmitool -I lanplus -H bmc-gpu01 -U admin -E sol activate                # attach to the serial console (type ~. to leave)
ipmitool -I lanplus -H bmc-gpu01 -U admin -E chassis power cycle         # hard power cycle (be sure!)
```

Large clusters centralise this work with console servers, such as `conman`, and with cluster managers. Two rules govern BMC security. First, the BMC network must be isolated and heavily protected, because a compromised BMC compromises the machine below the operating system. Second, credentials must never appear on command lines where other users can see them in `ps`. Keep the BMC network isolated, and keep its passwords off the command line.

If `ipmitool` works on the node but not from your management host, check that LAN access is enabled on the BMC channel, that you used the right interface (`-I lanplus`), that the user has the privilege it needs, and that the controller is on a reachable VLAN and subnet. `ipmitool lan print` and `ipmitool user list` show most of these settings.

### 11. AI-infrastructure patterns

Most remote work on an AI cluster follows a handful of patterns. Each one comes with a rule you should know before you start.

- Cloud VMs. On GCP, `gcloud compute ssh VM --zone ZONE` manages keys for you. With IAP, it tunnels through Google's proxy when the VM has no public IP, using `--tunnel-through-iap`. Learn what it writes to `~/.ssh`, and use the same host entries in your config.
- The standard HPC path. You go from your laptop to a bastion, then to a Slurm login node, and then to a compute node. You reach the compute node with `srun --pty bash` or `salloc`. Do not SSH into compute nodes uninvited to run work. Processes started outside Slurm are not tracked or limited by it. Many sites configure `pam_slurm_adopt`, so that SSH sessions to a node you hold are adopted into your job's cgroup.
- Data movement. Use rsync for code and small data over SSH. Use `rclone` or the cloud CLI for object storage. For tens of terabytes, use parallel tools.
- Interactive debugging. `ssh -t node 'tmux new -A -s debug'` creates the session if it is absent, or attaches to it if it exists, because of the `-A` flag.
- Secrets. Never put passwords, API keys or private keys on a command line, in shell history or in shared scripts. Use agents, environment values loaded from files with strict permissions, or a secret manager.

Before you log in to a compute node, check whether Slurm should have placed your work there.

### How it fails

Each failure is a short pattern: what you see, why, and what to check first.

#### 1. `Permission denied (publickey)`
The server refuses your key and says little. Check in this order: wrong username or the public key missing from the target account's `authorized_keys`; wrong permissions on `~/.ssh`, `authorized_keys` or the home directory; the client offering the wrong key when many are loaded and `IdentitiesOnly` is missing; the server disabling public-key authentication; a cloud-metadata or OS Login service overwriting `authorized_keys`; or, on Red Hat family systems, a wrong SELinux context (`restorecon -R ~/.ssh`). Diagnose with `ssh -vvv user@host`, the server's auth log, `ls -ld ~ ~/.ssh ~/.ssh/authorized_keys`, and `sudo sshd -T | grep -i -E "authorizedkeys|pubkey|password|permitroot"`. Fix the actual cause, and do not hide it by turning passwords on. Case 1 below walks through it.

#### 2. `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED`
The host key differs from the `known_hosts` entry. The node was reinstalled, the VM was recreated, an IP was reused, or (dangerously) someone is intercepting traffic. Confirm the change through a trusted channel, then `ssh-keygen -R host`, reconnect and verify the new fingerprint. For fleets, manage host keys deliberately (the same key in the image, SSH certificates, or DNS) so the warning stays meaningful.

#### 3. Hangs, timeouts and "Connection refused"
A timeout usually means packets are dropped (firewall, security group, wrong IP, bad route, host down). Connection refused means the host answered but nothing listens on that port (sshd stopped or on a different port). Diagnose with `ping`, `nc -vz host 22`, `traceroute`, security groups and the host firewall, and the BMC console if the OS is unreachable.

#### 4. Sessions drop and kill your work
"Broken pipe", or a foreground job dies with the connection, usually from a NAT or firewall idle timeout, laptop sleep or a Wi-Fi change. Set `ServerAliveInterval`, run long jobs in tmux or under `nohup`, and for real work use a scheduler job.

#### 5. rsync mirrors the wrong thing: the trailing slash and --delete
A nested duplicate directory, or files disappearing from the destination, comes from `src` versus `src/` combined with `--delete`. Dry-run with `-n` first, keep `--delete` out of habit, and for valuable data use `--backup --backup-dir` or snapshots. If the source is accidentally empty (an unmounted filesystem), `--delete` empties the destination.

#### 6. Agent forwarding exposes you, and keys leak
Unexplained logins using your identity, or a key in a Git history, come from `ForwardAgent` to a compromised or shared host, or from private keys copied around or committed. Prefer ProxyJump, keep agent lifetimes short (`ssh-add -t`), and use one key per device. If you suspect a leak, rotate and revoke at once (remove the key from `authorized_keys` or revoke the certificate) and scan your repositories for secrets.

#### 7. Works in the terminal, fails over `ssh host command` or in automation
`command not found` or different behaviour: non-interactive shells skip `~/.bashrc`, some tools need a terminal (`-t`), and host key prompts block unattended runs. Use full paths, set the environment explicitly, add `-t` when needed, and pre-populate `known_hosts` with `ssh-keyscan -H host >> ~/.ssh/known_hosts` after verifying the key out of band. Do not disable host key checking.

#### 8. An sshd change locks you out
Symptom: after a reload, nobody can log in. Cause: a syntax error, a wrong `AllowUsers` or `AllowGroups`, `PermitRootLogin no` set before another admin path existed, or wrong key permissions. Diagnose: from the session you kept open, run `sudo sshd -t` and `sudo sshd -T | grep -i allow`. Fix: correct the line, validate, reload, and test a new session before you close the old one. Your out-of-band path (the BMC console, section 10) is the recovery route when no session is open.

#### 9. A stale ControlMaster socket hangs new sessions
Symptom: `ControlSocket ... already exists, disabling multiplexing`, or a new ssh, scp or rsync hangs with no output. Cause: a previous master connection died and left its socket file behind. Diagnose: `ls ~/.ssh/cm-*` and `ssh -O check host`. Fix: `ssh -O exit host` if the master still answers, or delete the stale socket file and connect again.

#### 10. A port forward listens but other machines cannot reach it
Symptom: `ssh -L 8080:...` works on your laptop, but a colleague's browser cannot reach your forwarded port. Cause: a local forward binds to `localhost` by default. Diagnose: `ss -ltnp | grep 8080` shows the bind address. Fix: bind deliberately (`-L 0.0.0.0:8080:...` with `GatewayPorts yes` in your client config, or an SSH tunnel on the shared host) and accept the exposure it creates, or let each user tunnel for themselves.

#### 11. NFS clients hang
Symptom: commands that touch an NFS path freeze, and the process shows state `D`. A node that boots with a dead NFS server never finishes booting. Cause: a hard mount waits for a server that cannot be reached, or the boot depends on a mount that is not `_netdev`. Diagnose: `mount | grep nfs`, `nfsstat -m`, `ping` and `showmount -e server` from the client. Fix the server or the network first. Then use `x-systemd.automount` so mounts happen on demand. Use `soft` options only where the application can tolerate I/O errors, because they risk data loss.

#### 12. Samba users cannot log in, or the Linux password suddenly changes
Symptom: access is denied from Windows, or the Linux login breaks after an SMB password change. Cause: the user is missing from Samba's database, the `[global]` settings are wrong, a firewall blocks the traffic, or `unix password sync = yes` also changed the Unix password. Diagnose: `testparm`, `sudo pdbedit -L`, the logs in `/var/log/samba`, and `smbclient -L localhost -U user`. Fix: add the user with `smbpasswd -a`, correct the setting, and open the port.

#### 13. Remote X programs fail ("cannot open display")
Symptom: `Error: Can't open display`. Causes: no X server runs locally, forwarding is not enabled (`-X`), `xauth` is missing on the remote host, `DISPLAY` is unset or wrong, `sudo` lost the variable and cookie, the server has `X11Forwarding no`, or a firewall blocks the traffic. Diagnose: `ssh -vX host`, then `echo $DISPLAY` and `xauth list` on the remote host. Fix whichever piece is missing. For slow graphics, use x2go or VNC over a tunnel instead.

#### 14. tmux or screen freezes your session
Symptom: the multiplexer stops responding to keys. Cause: a status-bar command calls a slow or hung service. Diagnose: detach from the frozen session with a second terminal, and check the status command. Fix: remove the external command from the status line, or make it time-limited.

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Use the same method each time: say the symptom, look wide, pick the resource, get evidence, fix the smallest thing, then check it is gone.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: ssh says Permission denied (publickey)

Situation: you run `ssh alice@gpu02` from your laptop. It fails at once with `Permission denied (publickey).` The same key works on `gpu01`, and a colleague says the account is fine.

What you check first:

1. `ssh -vvv alice@gpu02 2>&1 | grep -iE 'offering|authentications|denied'` on your laptop, to see which keys were offered and which methods the server allows.
2. `ssh-add -l` on your laptop, to see which keys the agent holds.
3. On gpu02, as root: `ls -ld ~alice ~alice/.ssh ~alice/.ssh/authorized_keys`, to check the modes and the owner.
4. On gpu02, as root: `tail -n 50 /var/log/auth.log` (Ubuntu) or `tail -n 50 /var/log/secure` (Red Hat family). On systemd hosts, `journalctl -u ssh -n 50` or `journalctl -u sshd -n 50` does the same job.
5. On gpu02, as root: `sshd -T | grep -iE 'pubkeyauthentication|allowusers|permitrootlogin|strictmodes'`, to see the effective server policy.

What the output tells you: in `ssh -vvv`, a line such as `Offering public key: ...` followed by `Server accepts key` means the key is right and the failure is elsewhere. A line that names only your default key, while your intended key is missing, means the agent or `IdentityFile` is the problem. In the auth log, `Authentication refused: bad ownership or modes for directory /home/alice` points at permissions. `Could not open user 'alice' authorized keys` means the key was never installed for that account. `User alice not allowed because ...` points at `AllowUsers` or `AllowGroups`. If `sshd -T` reports `pubkeyauthentication no`, the server has turned keys off.

The fix: correct the actual cause. For wrong modes, run `chmod 700 ~alice/.ssh` and `chmod 600 ~alice/.ssh/authorized_keys`, and remove group or world write from the home directory with `chmod go-w ~alice`. On Red Hat family systems with SELinux, run `restorecon -R ~alice/.ssh`. For a missing key, add the public key with `ssh-copy-id` from a session that still works, or from the console. Keep a second session open while you change the server. Do not turn on password logins to get around it. Finish with `ssh -v alice@gpu02 true` and confirm the login succeeds.

#### Case 2: a pipeline that silently fails

Situation: a nightly export runs as `./export_metrics.sh | jq -r '.items[]' | gzip > metrics.json.gz`. The job reports success every night, but `metrics.json.gz` is only 20 bytes, and the metrics are missing from the backup.

What you check first:

1. `ls -l metrics.json.gz`, to see the size.
2. `gzip -t metrics.json.gz && zcat metrics.json.gz | head -c 200`, to check that the archive is valid and see what it holds.
3. Run the pipeline again by hand, then at once run `echo "${PIPESTATUS[@]}"` in the same shell.
4. `grep -n 'set -' export_metrics.sh` on the script, to see whether `pipefail` is set. Run `bash -x export_metrics.sh` to watch each command.

What the output tells you: a valid but empty gzip stream means the last stage (`gzip`) succeeded on empty input. `PIPESTATUS` showing `3 0 0` means the export failed with exit code 3, and `jq` and `gzip` happily processed nothing. A missing `pipefail` in the script explains why the job reported success, because only the last command's status counted.

The fix: add `set -o pipefail` at the top, or the full `set -euo pipefail` header, so the pipeline fails when any stage fails. Check the critical stage on its own. A safer pattern writes to a temporary file and moves it only when everything succeeded:

```bash
#!/usr/bin/env bash
set -euo pipefail
./export_metrics.sh | jq -r '.items[]' | gzip > metrics.json.gz.tmp
mv metrics.json.gz.tmp metrics.json.gz
```

Then test the failure on purpose. Run `false | cat; echo $?` to see the hidden status, and run the script with a broken export. The job should now fail loudly, and the old backup should stay in place.

#### Case 3: a script works in the terminal but not in cron

Situation: `/home/alice/bin/backup.sh` runs and copies files when you type it. In cron it does nothing. Its log says `rsync: command not found` and `aws: not found`, and on one host `python3` gives a different version than in your terminal.

What you check first:

1. `crontab -l` for the entry, and the cron log: `grep CRON /var/log/syslog` on Debian and Ubuntu, or `journalctl -u cron` (or `crond` on Red Hat family systems).
2. Add one temporary line to the crontab entry: `* * * * * env > $HOME/cron-env.txt`. In your terminal, run `env | sort > ~/terminal-env.txt`. Compare the two files, then delete the temporary line.
3. In your terminal, `which -a rsync aws python3`, and note the full paths.
4. `ls -l /bin/sh`, and `echo $SHELL` in your terminal, to compare the shells.

What the output tells you: cron starts with a minimal `PATH`, often `/usr/bin:/bin`. That path has no `~/bin`, no `~/.local/bin`, and often no `/usr/local/bin`, which is where many tools are installed. Cron also does not run a login or interactive shell, so `~/.bashrc` and `~/.profile` are never read. Cron runs jobs with `/bin/sh`, not your login shell. If `cron-env.txt` lacks the path to your tools, you have found the cause. A `%` character in a crontab line also means newline, which breaks commands that use `date +%F` without escaping.

The fix: use absolute paths in the script (`/usr/bin/rsync`, the full path to `aws`), or set `PATH` in the crontab, for example `PATH=/usr/local/bin:/usr/bin:/bin` on the line above the job. Begin the script with `#!/usr/bin/env bash` and set the variables it needs explicitly. Escape percent signs as `\%` in the crontab. Send output to a log so the next failure is visible: `0 2 * * * /home/alice/bin/backup.sh >> /home/alice/logs/backup.log 2>&1`. To reproduce the cron environment in your terminal, run `env -i HOME=$HOME PATH=/usr/bin:/bin bash /home/alice/bin/backup.sh`. If the script passes that test, cron will run it. For work that must run reliably on a server, a systemd timer (chapter 5 of this book) gives you clearer logs.

#### Case 4: finding the process holding a deleted log file

Situation: `/var` is 97 percent full and the alert keeps firing. Last week you deleted `/var/log/app/app.log` to free space, but the disk usage did not drop. `du -sh /var/log` shows far less space than `df -h /var` reports.

What you check first:

1. `df -h /var` and `du -xsh /var` on the same host. Note the gap between the two numbers.
2. `df -i /var`, to rule out an inode shortage.
3. `sudo lsof +L1`, which lists open files whose link count is below one, meaning they were deleted but are still open.
4. `sudo lsof +L1 | grep -i deleted`, or `ls -l /proc/<pid>/fd | grep deleted` once you have the PID.

What the output tells you: `lsof +L1` shows a line with the command name, PID, user, the file type, the size and the path followed by `(deleted)`. A process that writes to a file keeps the blocks alive until it closes the file, even after the name is removed. The size column in `lsof` is the space still held. When `df` and `du` disagree by roughly that size, the deleted file is the cause.

The fix: first try the clean route. Restart or reload the service that owns the file, such as `sudo systemctl restart app`, and check `df -h /var` again. If the service must keep running, release the space through `/proc` without killing it. Truncate the open file through its file descriptor:

```bash
sudo sh -c ': > /proc/1234/fd/4'     # 1234 is the PID, 4 is the fd number from lsof
```

The space frees at once, and the process keeps running. Then fix the cause so it does not return. Use logrotate with a `copytruncate` option, or make the application reopen its log file after rotation (a reload or `SIGHUP`, depending on the program). Do not use `kill -9` just to free space, because a killed writer can leave damaged state. Check `df -h /var` once more to confirm the space is back.

### Checkpoint questions (23)

<details>
<summary>1. What three security guarantees does SSH provide, and which keys participate in each?</summary>

The server is authenticated with its host key (`/etc/ssh/ssh_host_*_key`, compared against `~/.ssh/known_hosts`). The channel is encrypted with ephemeral session keys negotiated during key exchange. You are authenticated with your user key pair (`~/.ssh/id_ed25519` and the server's `authorized_keys`) or a certificate.
</details>

<details>
<summary>2. What is the difference between the server's host key and your personal user key pair?</summary>

The host key identifies the machine: it stays in `/etc/ssh/` on the server and clients record its public half in `known_hosts`. Your user key pair identifies you: the private key stays encrypted on your laptop and the public key goes into `authorized_keys` on each server you log in to.
</details>

<details>
<summary>3. What does `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!` mean, when is it benign, and how do you handle it safely?</summary>

The host presented a public key that differs from the `known_hosts` entry. It is benign when a node was reimaged or a cloud IP reassigned, and dangerous when a man-in-the-middle intercepts the connection. Verify the new fingerprint out of band (BMC or cloud console) before `ssh-keygen -R hostname`.
</details>

<details>
<summary>4. What permission modes do sshd (`StrictModes`) and ssh require on `~`, `~/.ssh`, `~/.ssh/authorized_keys`, and `~/.ssh/id_ed25519`?</summary>

`~` must not be writable by group or others (0750 or 0755 works), `~/.ssh` must be 0700, `authorized_keys` 0600 with no group or world write, and the private key 0600 or 0400.
</details>

<details>
<summary>5. Why is ProxyJump (`ssh -J bastion gpu01`) safer than ForwardAgent yes (`ssh -A bastion`) for reaching internal cluster nodes?</summary>

With `ForwardAgent yes` the bastion gets a socket to your local agent, so anyone with root there can sign challenges as you. With ProxyJump your client builds an end-to-end encrypted connection through the bastion to `gpu01`, and your agent is never exposed.
</details>

<details>
<summary>6. How does `~/.ssh/config` resolve conflicting settings across multiple matching `Host` blocks, and how do you inspect the result?</summary>

First match wins for each setting, so specific stanzas (`Host gpu01`) must sit above wildcards (`Host gpu*`, `Host *`). `ssh -G gpu01` prints the effective configuration.
</details>

<details>
<summary>7. What do `ControlMaster` auto, `ControlPath`, and ControlPersist 10m do in `~/.ssh/config`?</summary>

They let multiple SSH, scp and rsync sessions to one host share a single authenticated connection. `ControlMaster auto` sets it up, `ControlPath` says where the shared socket lives, and `ControlPersist 10m` keeps it alive 10 minutes in the background, removing repeated TCP and SSH handshakes.
</details>

<details>
<summary>8. Explain `ssh -L 6006:localhost:6006 gpu01` versus `ssh -R 9000:localhost:8000 server` and `ssh -D 1080 bastion`.</summary>

`-L` listens on local port `6006` and forwards through `gpu01` to `localhost:6006` there. `-R` listens on port `9000` on the server and sends traffic back to `localhost:8000` on your client. `-D` runs a local SOCKS proxy on port `1080` that routes traffic dynamically through `bastion`.
</details>

<details>
<summary>9. When using X11 forwarding (`ssh -X`), what utility must be installed, and what happens if you run sudo on the remote host?</summary>

Both hosts need `xauth` to manage the display cookie. With remote `sudo`, pass the `XAUTHORITY` variable that ssh set at login so the root process can read your X11 cookie.
</details>

<details>
<summary>10. Why does `scp -r dir host:/dest` behave differently on the first run versus the second run when `/dest` already exists?</summary>

If `/dest` does not exist it is created with the contents of `dir`. If it exists, `scp -r` nests a copy at `/dest/dir`, and unlike rsync it recopies every file whether or not it changed.
</details>

<details>
<summary>11. Explain the rsync trailing-slash rule (`rsync -a src/ dest/` vs `rsync -a src dest/`) and why -n (`--dry-run`) is mandatory with --delete.</summary>

`src/` copies the contents of `src` into `dest/`, while `src` copies the directory itself to `dest/src/`. `--delete` removes anything in `dest/` not in the source, so a wrong slash or an empty source (an unmounted filesystem) can wipe `dest/`. A `-n` preview catches that first.
</details>

<details>
<summary>12. Why can an unthrottled rsync upload stall your downloads on the same link, and how does `--bwlimit=10000` help?</summary>

A saturated uplink queues the outgoing TCP ACK packets your downloads need, so remote senders stall. `--bwlimit=10000` caps the upload at about `10 MB/s`, keeping uplink queue latency low.
</details>

<details>
<summary>13. What happens to a foreground training script when your SSH session drops, and how does tmux prevent it?</summary>

The kernel sends `SIGHUP` to the session's foreground process group, ending the job. tmux runs a persistent server on the remote machine that owns the pseudo-terminals, so after `Ctrl-b d` or a lost connection the session keeps running and `tmux attach` returns you to it.
</details>

<details>
<summary>14. Why should long multi-hour jobs on a Slurm cluster be submitted with `sbatch` rather than left inside tmux on a login node?</summary>

Login nodes are shared with limited CPU and RAM and have no dedicated GPUs. tmux does not survive a login-node reboot or enforce cgroup isolation, whereas `sbatch` runs on dedicated compute nodes under Slurm accounting and limits.
</details>

<details>
<summary>15. How do `pdsh` (`dshbak -c`) and ClusterShell (`clush -b`) simplify checking 100 GPU nodes at once?</summary>

Both run one SSH command across a host range such as `gpu[01-100]` in parallel and coalesce identical outputs into grouped blocks (`gpu[01-99]: 8`), so the outlier (`gpu100: 7`) stands out immediately.
</details>

<details>
<summary>16. In `vim`, what are the four primary modes, and what do `i`, `Esc`, `x`, `dd`, `yy`, `p`, `u`, `:wq`, and `:q!` do?</summary>

The modes are normal, insert (`i`), visual (`v`) and command-line (`:`). `Esc` returns to normal mode, `x` deletes the character under the cursor, `dd` cuts the line, `yy` copies it, `p` pastes, `u` undoes, `:wq` saves and quits, and `:q!` quits without saving.
</details>

<details>
<summary>17. Why should you use `sudoedit` (`sudo -e`) instead of `sudo vim`, and why `visudo` for `/etc/sudoers`?</summary>

`sudoedit` edits a temporary copy as your unprivileged user, so editor plugins and shell escapes cannot run as root, then copies it back. `visudo` locks `/etc/sudoers` and validates syntax before saving, so a typo cannot lock everyone out of sudo.
</details>

<details>
<summary>18. What is the difference between a TCP connection timeout and Connection refused when running `ssh host`?</summary>

A timeout means SYN packets were silently dropped (firewall, security group, routing black hole, powered-off host). Connection refused means a TCP RST came back: the host is reachable but nothing listens on port 22, usually because sshd is stopped or on another port.
</details>

<details>
<summary>19. What is a BMC, and how does `ipmitool -I lanplus -H bmc-gpu01 -U admin -E sol activate` rescue an unbootable GPU server?</summary>

A Baseboard Management Controller is an independent microcontroller on the server board with its own network interface and standby power. `sol activate` connects over encrypted RMCP+ (`lanplus`), reads the password from `IPMI_PASSWORD` (`-E`), and attaches to the host's serial console, so you can see BIOS, GRUB and kernel panic output even when the OS network stack is dead.
</details>

<details>
<summary>20. List the five checks to run in order when troubleshooting `Permission denied (publickey)`.</summary>

(1) Verify the username in `user@host`. (2) Run `ssh -vvv user@host` to see which keys were offered and whether `IdentitiesOnly` blocked one. (3) Confirm the public key line is in the server's `authorized_keys`. (4) Check `StrictModes` permissions: `~/.ssh` 700, `authorized_keys` 600. (5) Read `/var/log/auth.log` or `/var/log/secure` and check SELinux labels with `restorecon -R ~/.ssh`.
</details>

<details>
<summary>21. Why does `ssh -L 8080:...` work for you but not for a colleague on the same network, and which option changes that?</summary>

A local forward binds to `localhost` by default, so only processes on your machine can connect to it. `GatewayPorts yes` in your client configuration, or an explicit bind address such as `-L 0.0.0.0:8080:...`, allows other machines to connect. That exposes the port to the network, so use it only on a trusted network.
</details>

<details>
<summary>22. Why must the sshd change be tested from a second session before you close the first, and what does `sshd -t` check that a reload does not?</summary>

A bad change can lock out every new login, and an open session is your way back to fix it. `sshd -t` checks the configuration syntax before the reload, while a reload only applies a configuration that already passes. Neither one tests whether your own account is still allowed, so log in again from a new session before you close the old one.
</details>

<details>
<summary>23. Why does `sudo sh -c ': > /proc/1234/fd/4'` free disk space that `rm` of the log file did not free?</summary>

A running process keeps a file open, and the kernel keeps its blocks allocated until the last descriptor closes, even after the name is removed. Truncating through the descriptor empties the file's contents while the process keeps running, so the blocks return to the filesystem at once.
</details>
