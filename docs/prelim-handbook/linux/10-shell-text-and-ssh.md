---
id: "ph-linux-10"
title: "The command line, text tools and SSH"
sidebar_label: "10. Shell, text tools, SSH"
sidebar_position: 10
description: "Shell basics, redirection and pipes, grep, sed, awk, find and xargs, and working remotely with SSH."
---

# The command line, text tools and SSH

## 1.2 The command line: shells, commands, pipes and redirection

### 1. Terminal, shell, command: three different things

Most people blur three things together when they type a line. Keep them apart and half the confusion goes away.

- A **terminal** (terminal emulator) is the window where text appears and where your keystrokes go: Terminal, iTerm, GNOME Terminal, or the SSH client in your window. Historically it was a physical keyboard-and-screen device, which is why the kernel still has "TTY" (teletype) devices.
- A **shell** is a program that runs *inside* the terminal. It prints a **prompt**, reads a line, interprets it, and runs the programs you ask for. It is an ordinary user-space program, not part of the kernel. Common shells: `sh` (the original Bourne shell and small modern relatives such as dash), **bash** (the default on most Linux distributions), zsh (the default on macOS), tcsh/csh and fish. Scripts and cluster tooling are overwhelmingly written for bash or plain `sh`.
- A **command** is whatever you ask the shell to run: a *program on disk* (`ls`, `python3`), a *shell builtin* handled inside the shell (`cd`, `export`), an *alias* (a shorthand), or a *shell function*.

To find your shell, run `echo $0` or `ps -p $$`. `/etc/shells` lists installed shells, your **login shell** is recorded in `/etc/passwd`, and `chsh` changes it. Do not change root's shell or the shell used by system scripts. A script's interpreter is chosen by its first line (`#!/bin/bash`, chapter 1.9), not by your login shell.

Three more facts are worth knowing early:

- **The shell is also a small programming environment.** Startup scripts, installers, package hooks and the glue in Slurm and Kubernetes tooling are all shell scripts. Chapter 1.9 covers writing them well.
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

**The program never sees your wildcards, variables or quotes. It only sees the final result.** When you type `ls *.txt`, the *shell* replaces `*.txt` with the matching names before `ls` starts. `echo *.txt` prints what the shell produced, so use `echo` or `printf '%s\n'` as a free preview whenever you are unsure what a line will expand to.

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

![Shell basics: terminal, command anatomy, survival kit and help](/img/linux-prelims/58a-shell-basics.jpg)

*Figure: Terminal, shell and command, how a command line is built, and how to get help.*

About a dozen commands, learned well, are enough for your first week on a cluster. Paths, inodes and links are in chapter 1.3, and text-processing tools are in chapter 1.4.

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

- **`cp`**: `cp file1 file2` copies to a new name, and `cp file dir` copies into a directory keeping the name. With several sources (`cp f1 f2 f3 dir`) the **last argument is the destination** and must be a directory. `cp -r` copies a tree, `cp -p` keeps permissions and timestamps (otherwise the copy gets your defaults and the current time), and `cp -i` asks before overwriting. `mkdir -p a/b/c` creates parents and stays quiet if they exist, and `mkdir -m 750 dir` sets the mode at creation. `cat > notes.txt` creates a file from the keyboard (end with Ctrl-D), and `cat a b c > all` merges files (use `>>` to append).
- **`mv`**: what it does depends on the arguments. `mv file1 file2` renames and **silently replaces** an existing `file2` (`-i` asks, `-n` refuses). `mv dir1 dir2` renames the directory if `dir2` does not exist, but moves `dir1` *into* `dir2` if it does. `mv file dir` moves it in under the same name, and `mv file1 dir/file2` moves and renames at once. Inside one filesystem a move is only a rename of a directory entry, so it is instant (chapter 1.3).
- **`touch`**: creates an empty file, or **updates the modification time** of an existing one (handy for testing build tools that recompile on change).
- **`rm`**: refuses directories unless you pass `-r`. **`rmdir`** removes only *empty* directories. `rm -r dir` removes everything inside, and few commands do more damage, especially as root. Never combine `-r` with a bare `*`, and check the line twice.
- **`ls`**: `ls -F` marks types (`/` directory, `*` executable, `@` symlink). `ls -l` columns: type and permissions, hard links, owner, group, byte size, modification time, name. Learn to read them once and every later chapter gets easier.
- **`cd`** is a **builtin** because every process has its own working directory and a child cannot change its parent's. An external `cd` would change its own directory and exit, leaving your shell where it was. The same applies to `export`, `alias`, `source`, `ulimit` and `umask`. A normal script runs in a child shell, so its directory and variable changes vanish when it exits. `cd` alone goes home and `cd -` toggles to the previous directory.
- **Paths:** `..` is the parent, `.` is the current directory (`./prog` runs `prog` from here). A path starting with `/` is absolute, anchored at the single root. Anything else is relative to the working directory, so `bin` inside `/home/admin` means `/home/admin/bin`, while `/bin` is the system directory.

**`cat` as a window onto standard input.** Run `cat` with no arguments and it seems to hang. It is waiting on standard input, which the kernel connects to your terminal. Type lines and it echoes them. **Ctrl-D** on an empty line sends end-of-file and `cat` exits, while Ctrl-C kills it with an interrupt signal. A filter command given no file arguments reads standard input (section 6).

A first session to type line by line on a Linux VM. Everything stays inside the scratch directory, and these lines were not run on live hardware, so check the output yourself.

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

(Sections 4 and 6, devices and games, are rarely useful.) When a name exists in several sections, pass the number: `man 5 passwd` is the file format, `man 1 passwd` the command.

Man pages are **reference material, not tutorials**: they list options alphabetically, so scan rather than read. As an administrator you will use sections 1, 5, 7 and 8 most. When you know what a tool should do but not its name, `man -k sort` (or `apropos sort`) searches names and one-line descriptions. Inside `man`, `/word` searches forward, `n` jumps to the next match and `q` quits. `command --help` gives a fast option check, and some packages ship only README files under `/usr/share/doc`. On a cluster, **the manual of the exact version installed on the machine is authoritative**. Trust `man slurm.conf` on your login node over any blog post.

### 5. Expansion and quoting: the rules that explain "weird" behaviour

![Shell expansion, quoting and exit status](/img/linux-prelims/58b-expansion-exit-status.jpg)

*Figure: How the shell expands and quotes a command, and how exit status chains commands.*

`cp $src /backup` works on your laptop and fails on the cluster because the file name has a space in it. Before running a command, the shell expands several kinds of text.

| Kind | Example | Becomes |
|---|---|---|
| Tilde | `~`, `~alice` | home directory of you, or of alice |
| Variable | `$HOME`, `${USER}` | the variable's value |
| Command substitution | `$(date +%F)` | the command's output, for example `2026-10-23` |
| Arithmetic | `$((3 * 7))` | `21` |
| Brace expansion (bash and zsh) | `file{1..3}.txt`, `{a,b}` | `file1.txt file2.txt file3.txt`, `a b` |
| Globbing (wildcards) | `*.log`, `data?`, `[abc]*` | the matching file names |

**Globbing.** `*` matches any run of characters including none, `?` exactly one character, `[abc]` one of the listed characters, `[0-9]` one in a range, and `[!c1-c2]` one *not* in the range. The shell matches names in the filesystem before the program runs. Globs never cross a `/`, and `*` does not match hidden files (names starting with a dot).

When nothing matches, bash passes the pattern through unchanged, so `ls *.xyz` looks for a file literally named `*.xyz`. zsh stops with "no matches found", which trips up people moving scripts between a Mac and a Linux server.

**A trap for anyone coming from Windows:** `*.*` does *not* mean "all files". It matches only names containing a dot. Use `*`. To pass a literal `*` to a program (as with `grep` and `find` patterns), single-quote it. **If a `*` reaches a program unexpanded, the program, not the shell, decides what it means.**

For hidden files, `.*` is a trap because it also matches `.` and `..`, and `rm -r .*` has damaged real systems. Use `.[!.]*` or `.??*`, and for anything destructive prefer `find` (chapter 1.3).

Braces differ from globs because they generate words without looking at real file names: `ls *.{cxx,h,la}` becomes `ls *.cxx *.h *.la`, and `cp config{,.bak}` becomes `cp config config.bak` even though the second file does not exist yet.

**Hostile or accidental file names.** A name that begins with a dash can be read as an option, so a file called `-rf` can turn `rm *` into trouble. The remedy is `--`: `rm -- -f` removes a file named `-f`.

**Quoting** decides which expansions happen, and it is the most useful skill in this section.

| Form | Effect | Example |
|---|---|---|
| `'single quotes'` | everything is literal, nothing expands | `echo '$HOME and *'` prints `$HOME and *` |
| `"double quotes"` | variables, `$(...)` and backslash escapes still work; wildcards and word splitting are suppressed | `echo "home is $HOME"` |
| `\` backslash | escapes the next single character | `echo \$HOME`, `touch my\ file` |

The most important rule in shell scripting: **double-quote your variable expansions** (`"$var"`, `"$@"`, `"$(cmd)"`). An unquoted `$var` is split on whitespace and then glob-expanded. With `file="my report.txt"`, `cp $file /backup` becomes `cp my report.txt /backup`, three arguments. `cp "$file" /backup` is correct.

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

Predict-then-check: guess each output before you press Enter, then compare.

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

If you log a command's output to a file and the errors still flash on screen, the reason is that every program has three separate channels and most people watch only one.

Every process starts with three open **file descriptors**, small integers the kernel uses to refer to an open file, pipe, terminal or socket:

| FD | Name | Default is | Used for |
|---|---|---|---|
| 0 | standard input (stdin) | the keyboard | data the program reads |
| 1 | standard output (stdout) | the terminal | normal results |
| 2 | standard error (stderr) | the terminal | error and diagnostic messages |

Errors travel in a *separate* stream on purpose: you can capture results without mixing in warnings, and still see errors when output is redirected. The shell rewires these descriptors before it starts the program, which neither knows nor cares where they lead ("everything is a file", chapter 1.1).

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

**`>` destroys the target's previous contents the moment the command starts**, even if the command then fails. `sort data.txt > data.txt` empties the file before `sort` reads it. In bash, `set -o noclobber` makes `>` refuse to overwrite (force with `>|`), a worthwhile interactive safety net. Most commands accept file names directly, so `<` is rarely needed, but a few programs only read standard input.

**Order matters.** The shell processes redirections left to right. In `cmd > out.txt 2>&1`, stdout goes to the file, then stderr follows it, so both land in the file. In `cmd 2>&1 > out.txt`, stderr is pointed at the terminal first (where stdout is at that moment), and only then does stdout move to the file, so errors still appear on screen. Memorise the first form.

**Pipes.** `|` connects one command's stdout directly to the next command's stdin, with no temporary file. `ps -ef | grep slurmd | wc -l` is a complete example. The kernel keeps a small in-memory buffer between the processes, and both run *at the same time*. A pipe carries only stdout, so stderr still reaches the terminal unless you redirect it (`cmd1 2>&1 | cmd2`).

Tools that pair with redirection and pipes:

- `tee file` copies stdin to both stdout and a file. `make 2>&1 | tee build.log` shows the output and keeps a log (`tee -a` appends).
- `xargs` builds a command line from stdin (chapter 1.4).
- **Here-documents** write multi-line input inline, handy for creating config files from scripts.

```bash
cat > /tmp/job.sbatch <<'EOF'
#!/bin/bash
#SBATCH --nodes=2
echo "hello from $(hostname)"
EOF
```

Quoting the delimiter (`'EOF'`) stops the shell expanding `$` and backticks inside the text, so the file is written exactly as typed. Without quotes, `$(hostname)` would be replaced *when the file is created*, baking in a value instead of recording a command.

### 7. Exit status and combining commands

When a process ends it hands a small integer, the **exit status**, back to its parent. **0 means success** and anything else means failure. The shell keeps the last status in `$?`.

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

The `128 + N` rule explains many incidents. **A Kubernetes container that exits with 137 was killed with SIGKILL, most often by the kernel's out-of-memory killer ("OOMKilled").** A Slurm job ending `0:9` was killed the same way, by a cgroup memory limit or an administrator's `scancel`. Exit 143 is a polite SIGTERM, such as Kubernetes asking a pod to stop. When you see 137 in a pod, check its memory limit first. You can reproduce it with `bash -c 'kill -9 $$'; echo $?`.

**In a pipeline, the exit status comes from the *last* command only.** `false | cat; echo $?` prints `0`, hiding the failure of `false`. In scripts use `set -o pipefail` (chapter 1.9) so the pipeline fails if any stage fails.

### 8. Environment variables, `PATH` and startup files

![Environment, PATH, history and understanding errors](/img/linux-prelims/58c-env-history-errors.jpg)

*Figure: Environment variables, PATH and startup files, shell shortcuts, and reading error messages.*

A command that works when you type it but fails inside the job usually differs in the environment. A shell keeps named **variables**, and the ones marked with `export` go into the **environment**, a block of `NAME=value` strings that every child inherits because the kernel copies it on `execve` (chapter 1.1).

```bash
name="alice"                    # shell variable: visible only to this shell
export CUDA_VISIBLE_DEVICES=0,1 # environment variable: inherited by children
env | sort | head               # list the environment (printenv is similar)
echo "$name $CUDA_VISIBLE_DEVICES"
bash -c 'echo "[$name] [$CUDA_VISIBLE_DEVICES]"'   # child sees only the exported one
NCCL_DEBUG=INFO python3 train.py     # set a variable for ONE command only
```

The child prints `[$name] [$CUDA_VISIBLE_DEVICES]` with the first pair empty, because a plain assignment never leaves the shell that made it.

Variables that matter throughout: `PATH` (command lookup), `HOME`, `USER`, `PWD`, `LANG` and `LC_ALL` (locale and sort order), `EDITOR`, and the AI-specific ones you will set again and again: `CUDA_VISIBLE_DEVICES`, `NCCL_DEBUG`, `NCCL_SOCKET_IFNAME`, `OMP_NUM_THREADS`, `LD_LIBRARY_PATH`. **A variable set in your terminal does not exist inside a Slurm job, a systemd service or a container unless it is passed along explicitly.** Many "works interactively, fails in the job" mysteries come down to this.

#### Modifying `PATH` safely

```bash
export PATH="$HOME/bin:$PATH"      # prepend: your tools win
export PATH="$PATH:/opt/tool/bin"  # append: system tools win
```

Order is priority: the first matching directory wins. Never add an empty element or `.` to `PATH`, or any file in any directory you visit can shadow a real command.

Write the assignment with **no spaces around `=`** (`PATH=dir:$PATH`), or the shell tries to run a command called `PATH`. A typo such as `PATH=dir:$PAHT` leaves a nearly empty path and even `ls` reports "not found". The damage stays inside that shell, so close the window or run `exec bash` or `bash -l`. Permanent damage needs the same typo in a startup file, and even then you can fix it with full paths (`/usr/bin/vim ~/.bashrc`).

A plain assignment such as `STUFF=blah` creates a **shell variable**. `export STUFF` turns it into an **environment variable**. Programs read configuration from the environment (`LESS` holds your preferred `less` options), and many man pages end with an ENVIRONMENT section listing the variables they honour.

### 9. Working faster: history, completion and editing

The built-in *readline* keystrokes make you much faster once they are in your fingers.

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

- **Tab completion** finishes command names, file names and options when `bash-completion` is installed. Press Tab twice to list candidates.
- **History shortcuts:** `history | tail` lists recent commands, `!!` repeats the previous one (`sudo !!` re-runs it as root), and `!$` is the last argument of the previous command.
- **Terminal control keys:** `Ctrl-C` sends `SIGINT`, `Ctrl-D` sends end-of-input, `Ctrl-Z` suspends the foreground program with `SIGTSTP` (resume with `fg` or `bg`, chapter 1.8), and `Ctrl-S` / `Ctrl-Q` pause and resume terminal output.
- **Aliases:** `alias ll='ls -lah'` creates a shorthand. Prefix a backslash (`\ls`) to bypass an alias once.

#### Shell tricks that save hours on clusters

These work in bash and mostly in zsh, but several do not work in plain `sh`, so check before putting one in a script.

- **Brace expansion generates lists and variants.** `cp config{,.bak}` expands to `cp config config.bak`, and `for n in gpu-{1,2}-{a,b}; do echo $n; done` visits four combinations. Brace ranges (`{1..15}`) do not keep leading zeros, so for `node-001` to `node-100` use `seq -w`: `for i in $(seq -w 1 100); do ssh node-$i true; done`. The remote `true` prints nothing, so only the nodes that fail to answer show an error, a fast way to find the dead node in a rack.
- **Reuse earlier commands.** After "Permission denied", `sudo !!` repeats it as root. After `chown alice data.txt`, `chmod 600 !$` reuses the last argument. `!123` re-runs history entry 123. Inspect a line before running it, because history expansion repeats the exact line typed.
- **Quick arithmetic.** `echo $((123*55+18))` computes with integers (variables need no `$` inside `$(())`). For fractions use `bc`.
- **More separators.** In `job_a & job_b & wait`, both jobs start in the background and `wait` pauses until they finish. In `[ -f testfile ] && cat testfile`, `[` is **a command** (a synonym for `test`), which is why it needs spaces around its arguments and the closing `]`.
- **Process only the error stream.** A pipe carries stdout only. To pipe stderr instead, swap the streams through a spare descriptor: `my_command 3>&1 1>&2 2>&3 | grep -i warning`.
- **Keep the raw output and still analyse it.** `my_command | tee out.log | grep warning` writes everything to `out.log` and passes only matching lines on.
- **Copy a tree to another host with no temporary file.** `tar cf - mydata/ | ssh remotehost 'cd /place/to/go && tar xf -'` (chapters 1.3 and 1.5).
- **Built-in variables in scripts.** `$?` is the last status, `$$` the current shell's PID, `$!` the PID of the last background job (chapter 1.9).

### 10. Understanding error messages

An error message has a fixed shape:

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
| Operation not permitted | `EPERM` | you may not do this *operation* regardless of the file's mode (changing ownership, loading a module) | need root or a capability |
| File exists | `EEXIST` | creating something that is already there | `ls`, use `-p` or remove it |
| Not a directory / Is a directory | `ENOTDIR` / `EISDIR` | wrong kind of object for this operation | `file path` |
| No space left on device | `ENOSPC` | the filesystem is full of data **or** out of inodes | `df -h` **and** `df -i` |
| Too many open files | `EMFILE` / `ENFILE` | the per-process or system limit on open file descriptors | `ulimit -n`, `lsof -p` |
| Argument list too long | `E2BIG` | a glob expanded into too many names for one command | `find ... -exec`, `xargs` |
| Command not found | (exit 127) | the shell found nothing in `PATH` | `type`, `echo $PATH`, install the package |
| Segmentation fault | signal `SIGSEGV` | the program touched memory it may not; the kernel killed it | bug or bad library; `dmesg`, core dump |
| Bus error | signal `SIGBUS` | invalid memory access, e.g. a truncated memory-mapped file | file or hardware problem |

Details behind the table:

- **ENOENT** is the commonest. It covers files *and* directories, and appears when you read a missing file, `cd` into a missing directory, or write into a directory that does not exist.
- "Not a directory" applies to one path component. After `touch a`, `touch a/b` fails with `a/b: Not a directory`, and the message is about `a`. When a long path fails, inspect each component.
- "Permission denied" also appears when you *run* a file without the execute bit. "Operation not permitted" most often means you tried to signal or change something you do not own, such as another user's process.
- A **segmentation fault** almost always means a bug in the program or unexpected input. A **bus error** is a related fault and rarely points at faulty memory hardware. Error codes come straight from system calls, and `man 2 open` (ERRORS section) lists what each can mean.
- A *warning* means something is wrong but the program keeps going, while an error means it gave up on the operation. Do not ignore warnings, since an unreadable file or stale lock may explain the error that follows.

**Read the first error first.** Programs often report one root problem and then dozens of consequences. If a daemon prints `cannot access /etc/scumd/config: No such file or directory` followed by pages of complaints, fix the missing file and read the output again. If a message is still unclear, run the command under `strace -f -e trace=file` (chapter 1.1) to see *which path or call* returned the error.

### How it fails

Each entry starts from a symptom you can see. Run the diagnose step before you change anything.

#### 1. A space in a filename, an unquoted variable
**Symptom:** `cp: cannot stat 'my': No such file or directory`, or a loop acts on half-names. **Cause:** the shell splits an unquoted expansion on spaces. **Diagnose:** `printf '<%s>\n' $var` shows the pieces. **Fix:** quote every expansion (`"$var"`, `"$@"`). For file lists, use NUL separators: `find -print0 | xargs -0` (chapter 1.4).

#### 2. `rm -rf "$DIR"/*` with an empty `DIR`
**Symptom:** `/` or the home directory starts disappearing. **Cause:** if `DIR` is unset or empty, `"$DIR"/*` becomes `/*`. **Fix:** use `${DIR:?}`, which aborts when the variable is empty. Validate with `[ -n "$DIR" ]` and an absolute-path check, use `set -u` in scripts (chapter 1.9), and `echo` the value before `rm -rf -- "$DIR"`. Do not rely on `--preserve-root`, which protects `/` only.

#### 3. Errors vanish or appear in the wrong place: redirection order
**Symptom:** a log file is empty while errors flash on the terminal. **Cause:** wrong redirection order (`cmd 2>&1 > file`), or forgetting that pipes carry only stdout. **Diagnose:** `cmd > out 2> err`, then inspect both files. **Fix:** `cmd > file 2>&1`, or `cmd 2>&1 | tee file`.

#### 4. The wrong program runs: `PATH` or alias shadowing
**Symptom:** `python3 --version` shows an unexpected version, or a script uses the system Python instead of the conda one. **Diagnose:** `type -a python3`, `echo $PATH | tr ':' '\n'`, `alias`. **Fix:** order `PATH` on purpose, avoid aliasing standard command names in scripts, and call tools by absolute path in automation.

#### 5. "Argument list too long"
**Symptom:** `rm *.tmp` or `cp *` fails in a directory with a huge number of files. **Cause:** the kernel limits the total size of arguments for one command (`getconf ARG_MAX`) and the glob expanded past it. **Fix:** let a tool loop: `find . -name '*.tmp' -delete`, or `find ... -print0 | xargs -0 rm`.

#### 6. `bad interpreter: No such file or directory` on a script that exists
**Symptom:** `./run.sh: /bin/bash^M: bad interpreter`. **Cause:** the script has Windows (CRLF) line endings, so the shebang names `/bin/bash\r`. Common when scripts are edited on a laptop and copied to a node. **Diagnose:** `file run.sh` mentions CRLF, and `cat -A run.sh | head -2` shows `^M$`. **Fix:** `sed -i 's/\r$//' run.sh` or `dos2unix`, then configure the editor and Git to use LF.

#### 7. A failing pipeline stage hidden by a later one
**Symptom:** a job reports success even though its data step failed. **Cause:** the pipeline's exit status belongs to its last command. **Diagnose:** in bash, `echo ${PIPESTATUS[@]}` right after the pipeline shows each stage's status. **Fix:** `set -o pipefail` in scripts, and check critical stages.

#### 8. A "bash script" that fails on another distribution: `/bin/sh` is not bash
**Symptom:** a `#!/bin/sh` script works on one machine and reports `[[: not found` or `Syntax error: "(" unexpected` on another. **Cause:** `/bin/sh` is dash on Debian and Ubuntu but bash elsewhere, and bash-only features (`[[ ]]`, arrays, `<<<`, `${var//x/y}`) are not POSIX. **Diagnose:** `ls -l /bin/sh`, `readlink -f /bin/sh`, `bash -n script`, `shellcheck script`. **Fix:** use `#!/usr/bin/env bash` when you need bash features, otherwise strict POSIX `sh`. Never run a bash script with `sh script`.

### Checkpoint questions (20)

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

## 1.4 Text-processing essentials: grep, sed, awk, find, xargs, sort

### 1. The model: lines of text flowing through small tools

To find which error message appears most often in a training log, no single tool does the job, yet the answer is one short line of shell, because these tools were designed to be joined.

Most Unix text tools share one design: read **lines** from files or standard input, do one small thing to each, and write lines to standard output. Because every tool takes lines and gives back lines, one tool's output becomes the next one's input through the pipes of chapter 1.2. Each tool is easy to understand alone, and the power lives in the combination.

| Task | Tool | Mnemonic |
|---|---|---|
| Keep only lines that match (or do not match) a pattern | `grep` | **filter** lines |
| Select columns / fields | `cut`, `awk` | **slice** columns |
| Replace or delete text, edit streams | `sed`, `tr` | **rewrite** text |
| Compute: sums, averages, counts, reformat, conditions on fields | `awk` | **calculate** |
| Order lines | `sort` | **order** |
| Collapse and count duplicate adjacent lines | `uniq` | **group** |
| First or last lines, count lines | `head`, `tail`, `wc` | **sample** |
| Glue files or columns | `paste`, `join`, `column` | **combine** |
| Compare two files or lists | `diff`, `comm`, `cmp` | **compare** |
| Run a command once per item or batch | `xargs`, `find -exec` | **fan out** |
| Query structured JSON | `jq` | **JSON-aware** |

Build pipelines one stage at a time. Run the first command alone, look at what it prints, add the next stage and look again. A six-stage pipeline written blind is where small mistakes hide.

### 2. Regular expressions from scratch

![Regular expressions, grep and text tools: cut, sort, uniq, sed, awk, find, xargs](/img/linux-prelims/37a-text-tools.jpg)

*Figure: regex basics, grep, cut/sort/uniq, sed, awk, find and xargs pipelines.*

A plain word search cannot find "every line that begins with a date" or "every line with `ERROR` or `FATAL`". A **regular expression** (regex) describes the *shape* of text instead: a compact pattern standing for a whole set of strings. `grep`, `sed`, `awk`, `less`, `vim`, Prometheus and Python all understand some dialect, so learn the core once.

Most characters match themselves. A small set of **metacharacters** carries special meaning:

| Pattern | Matches |
|---|---|
| `.` | any single character |
| `*` | zero or more of the preceding item |
| `+` | one or more of the preceding item (extended regex) |
| `?` | zero or one of the preceding item (extended regex) |
| `^` | the start of the line |
| `$` | the end of the line |
| `[abc]`, `[a-z]`, `[0-9]` | any one character from the set or range |
| `[^abc]` | any one character **not** in the set |
| alternation (`error\|fail`; written with a leading backslash in basic regex and plain in extended) | this or that |
| `()` | grouping and capture |
| `{n,m}` | between n and m repetitions |
| `\.` | a literal dot (a backslash removes a special meaning) |
| `[[:digit:]]`, `[[:space:]]`, `[[:alpha:]]` | named character classes (locale-aware) |

Two dialects matter. In **basic regular expressions (BRE)**, the default in `grep` and `sed`, the characters `+ ? | () { }` are literal unless preceded by a backslash. In **extended regular expressions (ERE)** they are operators straight away. Turn ERE on with `grep -E` or `sed -E` (`awk` already uses it), which makes patterns easier to read. GNU `grep -P` enables Perl-compatible expressions (lookaheads, `\d`), but macOS `grep` lacks it.

Five patterns, in words and then written out:

- A line starting with a timestamp like `2026-10-23`: `^[0-9]{4}-[0-9]{2}-[0-9]{2}`.
- The word `ERROR` or `FATAL`: `ERROR|FATAL`.
- A rough IPv4 address (also accepts 999): `([0-9]{1,3}\.){3}[0-9]{1,3}`.
- A line that is empty or only spaces: `^[[:space:]]*$`.
- `step=` followed by digits: `step=[0-9]+`.

Two habits prevent most regex bugs. **Quote the regex in single quotes** so the shell does not interpret `*`, `$`, `|` or `(` first. And remember `.` matches exactly one arbitrary character, so for a literal dot write `\.` or use `grep -F` (fixed string). Quantifiers are also **greedy**: `.*` takes as much as it can.

Try `echo "step=120 loss=0.43" | grep -oE 'loss=[0-9.]+'`, which prints just the match. The references are `man 1 grep` and `man 7 regex`. Test a pattern on a sample line before you trust it.

### 3. `grep`: filter lines

`grep PATTERN [file...]` prints every matching line. With a file name it reads that file, and without one it reads standard input, which is why it fits pipelines.

| Option | Meaning |
|---|---|
| `-i` | ignore case |
| `-v` | invert: lines that do **not** match |
| `-n` | show line numbers |
| `-c` | count matching lines |
| `-l` / `-L` | list names of files that do / do not match |
| `-o` | print only the matched part |
| `-w` | match whole words |
| `-x` | match whole lines |
| `-A n`, `-B n`, `-C n` | n lines of context After, Before, or around each match |
| `-r`, `-R` | recurse into directories (`--include='*.py'`, `--exclude-dir=.git`) |
| `-E` | extended regex |
| `-F` | fixed string (no regex; fast, safe for literals) |
| `-q` | quiet: only set the exit status (0 match, 1 none, 2 error), great in `if` tests |
| `-s` | suppress errors about unreadable files |

```bash
grep -n "ERROR" train.log                        # errors with line numbers
grep -c "ERROR" train.log                        # how many
grep -iE "nccl|timeout" train.log | head         # case-insensitive, either word
grep -C 3 "Xid" <(dmesg -T)                      # three lines around each GPU fault
grep -rn --include='*.yaml' "nvidia.com/gpu" .   # which manifests request GPUs
grep -v '^#' /etc/slurm/slurm.conf | grep -v '^$'   # a config without comments and blank lines
if grep -q "OOM" job.out; then echo "ran out of memory"; fi
```

The comments-and-blanks filter is worth memorising: the real settings stand out from the noise.

### 4. Slicing, ordering and counting: `cut`, `tr`, `sort`, `uniq`, `wc`, `head`, `tail`

To learn which host logs the most lines, you pull out the host column, bring identical names together, then count each group. Each tool here handles one of those jobs.

**`cut`** extracts fields by position or by a one-character delimiter:

```bash
cut -d: -f1,3 /etc/passwd          # username and UID (fields 1 and 3, colon-separated)
cut -c1-10 file                    # first ten characters of each line
```

`cut` uses a *single* delimiter character, never a run of them, so it fails on text aligned with runs of spaces. Use `awk` for that (section 6).

**`tr`** translates or deletes single characters from standard input:

```bash
tr 'a-z' 'A-Z' < file              # upper-case
tr -d '\r' < crlf.txt > lf.txt     # delete carriage returns (Windows line endings)
tr -s ' ' < table.txt              # squeeze runs of spaces to one
tr ':' '\n' <<< "$PATH"            # one PATH entry per line
```

**`sort`** orders lines as text under the current locale (failure 1 below explains why that matters). For numbers, sizes or versions, plain text order gives the wrong answer:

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

**`uniq`** collapses *adjacent* identical lines, which is why it almost always follows a `sort`. `uniq -c` prefixes counts, `-d` shows only duplicated lines, and `-u` only lines that occur once.

**`wc -l`** counts lines (`-w` words, `-c` bytes). **`head -n N`** and **`tail -n N`** show the first or last N lines. `tail -f` follows a growing file, and **`tail -F`** also follows across log rotation, so it is the right choice for logs.

#### The two pipelines you will write a thousand times

```bash
# 1. Count by key, most frequent first
cat file | cut -d' ' -f1 | sort | uniq -c | sort -rn | head -10

# 2. The biggest things first (sizes in human form)
du -sh * | sort -rh | head -10
```

The first extracts the key, sorts so equal keys sit together, counts adjacent duplicates, sorts by that count, and shows the top ten. Knowing why `uniq` needs the first `sort` is the whole skill.

#### Reading long output: `less`, and a few one-line improvements

`less` is a pager: it shows a file or stream one screen at a time and moves both ways without loading everything, which matters for logs larger than memory. Space or `f` goes forward a screen and `b` back. `/word` searches forward, `?word` backward, `n` / `N` jump between matches, and `g` / `G` go to the first or last line. `F` follows a growing file like `tail -f` (Ctrl-C stops following, `q` quits).

Useful options: `-S` stops line wrapping (wide `ps` and `nvidia-smi` tables), `-R` passes ANSI colours through, `-F` quits at once if the input fits one screen, `-N` shows line numbers. Keep favourites in `LESS`, such as `export LESS='-FRSX'`.

Three small improvements to adopt right away:

- `sort -u file` does what `sort file | uniq` does in one step.
- `grep -E` lets you write `a+bc|xy?z(qwe){1,4}` instead of the backslash-heavy `a\+bc\|xy\?z\(qwe\)\{1,4\}`.
- `tail -n +N file` prints from line N to the end, so `tail -n +2 data.csv` skips a header.

Also, `diff -u` (unified format) is what `patch` and code-review systems understand.

#### Combining: `paste`, `join`, `column`, `tee`

`paste a b` puts files side by side. `join` merges two sorted files on a common field, like a small database join. `column -t` aligns text into a table (`mount | column -t`). `tee` (chapter 1.2) copies a stream to a file and passes it on. Test each stage on a small file before running on real data.

### 5. `sed`: edit a stream

`sed`, the stream editor, applies editing commands to each line as it passes through, and its most used command is substitute.

```bash
sed 's/old/new/' file        # replace the first match on each line
sed 's/old/new/g' file       # replace all matches on each line
sed -E 's/step=([0-9]+)/STEP:\1/' file     # \1 refers to the first capture group
sed 's|/usr/local|/opt|g' file             # use another delimiter when the text contains /
```

Other commands: `d` deletes lines, `p` prints, `i` and `a` insert and append, `y` transliterates characters. An **address** limits where a command applies:

```bash
sed -n '10,20p' file          # print only lines 10 to 20 (-n turns off automatic printing)
sed '1d' file                 # delete the first line (header)
sed '/^#/d' file              # delete comment lines
sed '/\[main\]/,/^\[/ s/debug=1/debug=0/' file    # change inside a section only
```

By default `sed` writes to standard output and leaves the file alone. `-i` edits in place, and that is the portability trap: GNU/Linux uses `sed -i 's/a/b/' file`, while macOS needs `sed -i '' 's/a/b/' file` because BSD `sed` insists on a backup suffix even when empty. `sed -i.bak` works on both and keeps a backup. Test a substitution without `-i` first and `diff` the result.

Use `sed` for quick, simple edits. When the change has several steps or real logic, switch to `awk` or a script, and for JSON and YAML never use regex (section 8).

### 6. `awk`: the Swiss army knife for columns

A `ps` or `nvidia-smi` table has columns lined up with runs of spaces. `awk` is a small language built for lines and fields, and it reads such tables correctly.

The form is `awk 'PATTERN { ACTION }' file`. For each line awk splits on runs of whitespace by default: `$1` is field one, `$2` field two, `$0` the whole line, `NF` the number of fields, `NR` the line number. When the PATTERN is true, the ACTION runs.

```bash
awk '{ print $1, $3 }' file                  # fields 1 and 3
awk -F: '{ print $1 }' /etc/passwd           # use ':' as the field separator
awk '$3 > 90' file                           # lines whose third field is greater than 90
awk '/ERROR/ { n++ } END { print n+0 }' f    # count ERROR lines (END runs after the last line)
awk 'NR==1 || /ERROR/' file                  # header plus error lines
awk 'BEGIN { OFS="," } { print $1, $2 }' f   # BEGIN runs first; OFS is the output separator
```

The real power is variables and **associative arrays** (lookup tables keyed by text, such as a host or user), which aggregate values without `sort | uniq`:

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

Because awk splits on runs of whitespace, it parses `ps`, `df`, `nvidia-smi` and `squeue` output where `cut -d' '` fails. It treats a field as a number when it looks like one, so if a field carries units such as `120MiB`, strip them first with `sub(/MiB/,"",$3)` or ask the tool for machine-readable output (section 8).

### 7. Fan-out: `find`, `xargs`, and parallelism

For "do X to each of these N things" (compress old logs, change owners, check every node), `find` (chapter 1.3) produces the list and **`xargs`** turns each line on its stdin into an argument for another command. This is also where the sharpest shell edges live, because a file name is not always one tidy word.

```bash
find /data -name '*.tmp' -print0 | xargs -0 rm -f        # safe with spaces and newlines in names
find . -name '*.log' -print0 | xargs -0 -n 50 gzip        # at most 50 files per gzip call
printf '%s\n' gpu01 gpu02 gpu03 | xargs -I{} ssh {} nvidia-smi -L   # one call per host, {} is the item
find . -name '*.png' -print0 | xargs -0 -P 8 -n 20 ./resize.sh      # 8 parallel workers
```

- **`-0`** pairs with `find -print0`, separating items with the NUL byte, the only byte that cannot appear in a file name.
- **`-n N`** batches N items into each invocation.
- **`-I{}`** runs the command once per item, replacing `{}` with it.
- **`-P N`** runs up to N invocations in parallel. Use it for I/O or network fan-out, not blindly for CPU-heavy work on a shared login node.
- **`-r`** (GNU) skips the command when the input is empty. Without it, `xargs rm` with no input runs `rm` with no arguments.

`find ... -exec cmd {} +` batches arguments without a pipe (chapter 1.3), and GNU `parallel` is a more featureful relative of `xargs -P`. For any fan-out job, start with `-print0` and `-0`.

### 8. Comparing files and handling structured text

#### `diff`, `comm`, `cmp`

When two configs look almost the same and one broke a service, you need the exact difference.

```bash
diff -u old.conf new.conf          # unified diff: the format used by patches and code review
diff -r dirA dirB                  # recurse through two directory trees
diff <(sort a.txt) <(sort b.txt)   # compare the sorted output of two commands (process substitution)
comm -12 <(sort a) <(sort b)       # lines present in BOTH sorted files (-1/-2/-3 hide columns)
cmp -l file1 file2 | head          # first differing bytes (for binary files)
sha256sum model.bin                # compare by checksum when files are huge
```

`diff -u` marks removed lines with `-` and added lines with `+`, and `patch -p1 < change.diff` applies it to a source tree. Before editing any production config, copy it and run `diff -u` afterwards: the cheapest change review there is.

#### JSON and friends: use a parser, not regex

Parsing JSON with `grep` and `sed` works for a while, then breaks. `jq` is "`sed` for JSON": it reads the nested structure instead of raw characters.

```bash
echo '{"gpu":[{"id":0,"mem":1200},{"id":1,"mem":81000}]}' | jq '.gpu[] | select(.mem>80000) | .id'
kubectl get pods -A -o json | jq -r '.items[] | select(.status.phase!="Running") | [.metadata.namespace,.metadata.name,.status.phase] | @tsv'
curl -s http://prometheus:9090/api/v1/query?query=up | jq -r '.data.result[] | [.metric.instance,.value[1]] | @tsv'
```

A handful of pieces covers most jobs: `.field` reads a field, `.[]` iterates an array, `select(condition)` filters, `map(...)` transforms, `length` counts, `-r` prints raw strings without quotes, `@tsv` / `@csv` produce tables, and `-e` sets the exit status from the result. `yq` plays the same role for YAML, and for simple Kubernetes questions `kubectl` has built-in extractors:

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

### How it fails

Most text-pipeline failures look like the tools are lying to you. Each has a common cause and a one-minute fix.

#### 1. Different sort order or "wrong" results on two machines: locale

The same pipeline gives a different order or different matches on two hosts, and ranges like `[a-z]` behave oddly. The cause is a different `LANG` or `LC_ALL`. Diagnose with `locale` and `echo $LC_ALL`. Fix with `LC_ALL=C` for byte order in scripts, or the same explicit UTF-8 locale everywhere.

#### 2. `uniq -c` shows duplicates: input was not sorted

The same key appears several times with small counts. `uniq` only collapses adjacent lines. Add `sort` before `uniq -c`, or count with `awk '{c[$1]++}'`.

#### 3. The `sed -i` that works on the laptop and fails on the server (or the reverse)

On macOS you see `sed: 1: "file": extra characters at the end of d command`, and on Linux you find a stray backup file named `file''`. The cause is GNU versus BSD `-i` syntax. Use `sed -i.bak` (works on both) and delete the backup, install GNU sed, or avoid in-place editing in portable scripts by writing to a temporary file and running `mv`.

#### 4. Files with spaces or newlines in names break an `xargs` pipeline

`xargs rm` complains about non-existent half-names. Plain `xargs` splits on whitespace. Fix with `find ... -print0 | xargs -0 ...`.

#### 5. A regex that matches too much: unescaped dots, greedy stars

`grep 10.0.0.1` also matches `10.0.0.100` and `10x0y0z1`, because the dot matches any character and there is no word boundary. Use `grep -F`, escape the dots (`10\.0\.0\.1`), or anchor with `-w`: `grep -wF 10.0.0.1`.

#### 6. Parsing a pretty table with `cut -d' '`

Columns come out empty or shifted. Aligned tables use runs of spaces and `cut` takes a single space as the delimiter. Use `awk '{print $2}'`, or better, ask the tool for CSV or JSON.

#### 7. Parsing JSON or YAML with regex

It works for a month, then a change in field order or a value containing a quote breaks it silently. Regex does not understand nesting or escaping. Use `jq` or `yq`.

When a pipeline misbehaves, check the locale, sort order and tool options before changing the logic.

### Checkpoint questions (20)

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

## 1.5 Working remotely: SSH keys, file transfer, tmux and editors

### 1. How SSH works

![SSH: handshake, keys, agent, config, tunnels, file transfer and tmux](/img/linux-prelims/35b-ssh-tmux.jpg)

*Figure: SSH handshake and trust, keys, agent, config, tunnels, scp/rsync and tmux sessions.*

On your first connection to a GPU server, the terminal stops to ask about a fingerprint instead of showing a login prompt. Many newcomers click through it unread. That question protects you, so know what it asks.

**SSH (Secure Shell)** is a protocol and a pair of programs. The **client**, `ssh`, runs on your machine. The **server**, `sshd`, is the daemon on the remote machine, listening on TCP port 22 by default. SSH replaced `telnet` and `rsh`, which sent everything, passwords included, as plain text.

It gives three guarantees: the traffic is **encrypted**, the server is **authenticated** to you (you reached the right machine), and you are **authenticated** to the server (it knows who you are).

Two separate key pairs take part, one belonging to the machine and one to you:

- **The server's host key.** Each server has a long-lived key pair under `/etc/ssh/` (for example `ssh_host_ed25519_key`). On first connection your client shows the server's fingerprint (a short hash of its public key) and asks whether to trust it. If you agree, it saves the key in `~/.ssh/known_hosts` and checks every later connection against it. That check protects you from a man-in-the-middle impostor.
- **Your user key.** You generate a pair. The private key stays secret on your machine and the public key goes into `~/.ssh/authorized_keys` for the account you log in to. Your client proves it holds the private key by signing a challenge, and the server checks the signature against the stored public key. No secret crosses the network, and there is nothing to guess or brute-force the way there is with a password.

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

- **Algorithm.** Ed25519 is the modern default (small, fast, strong). RSA with at least 3072 bits is acceptable where Ed25519 is unsupported. Avoid DSA and short RSA keys.
- **Passphrase.** Protect the private key with one, so a stolen laptop or copied file is not an instant breach. Use an agent to avoid retyping it.
- **Permissions are enforced.** `~/.ssh` should be `700`, and private keys and `authorized_keys` `600`. Your home directory must not be writable by group or others (`StrictModes`, on by default, checks this). A large share of `Permission denied (publickey)` tickets are simply wrong modes.
- **One key per device or role** (laptop, CI), so you can revoke one without breaking the others. Never copy a private key casually or commit one to Git.

**The agent**, `ssh-agent`, is a background process that holds decrypted keys in memory so you type the passphrase once: `eval "$(ssh-agent -s)"`, then `ssh-add ~/.ssh/id_ed25519` (`ssh-add -t 3600` expires the key after an hour). **Agent forwarding** (`ssh -A` or `ForwardAgent yes`) lets a remote host use your local agent, handy for hopping onward or pulling from Git, but anyone with root on that host can use your identity while you are connected. Forward only to hosts you trust, or use a jump host instead.

Server-side policy is in chapter 1.21: in production set `PasswordAuthentication no` and `PermitRootLogin no`, and restrict who may log in. Large fleets use SSH certificates signed by a central CA instead of distributing public keys, so access can be time-limited and revoked centrally.

### 3. Using SSH day to day

#### Running commands, with or without a terminal

```bash
ssh gpu01                               # interactive shell
ssh gpu01 uptime                        # run one command and return
ssh gpu01 'nvidia-smi -L | wc -l'       # quote it so YOUR shell does not pipe locally
ssh -t gpu01 htop                       # -t forces a terminal, needed for interactive full-screen tools
ssh gpu01 'bash -s' < local_script.sh   # run a local script on the remote host
```

Two details trip people up. **Quoting:** your local shell expands the line first, then the remote shell parses it again, so single-quote the remote command. **Environment:** `ssh host command` starts a non-interactive shell, which does not read `~/.bashrc` (chapter 1.2), so a command that works interactively may say "not found". Use full paths, or set `PATH` where non-interactive shells read it.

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

`ProxyJump` (or `ssh -J bastion gpu01`) is the clean way through a bastion. The connection stays end-to-end encrypted through it and your agent is not exposed there. `ControlMaster` and `ControlPersist` share one TCP connection across many ssh, scp and rsync runs, making repeated commands and tools such as Ansible much faster. The first matching value wins, so put specific hosts before the catch-all `Host *`. When a setting seems ignored, `ssh -G hostname` prints the effective configuration.

#### Port forwarding (tunnels)

An SSH connection can carry other TCP connections, so you can reach a service not exposed to the network (a Jupyter server on a compute node) without opening a firewall.

| Form | Meaning | Example |
|---|---|---|
| **Local forward** `-L` | listen on a port on **your** machine; traffic is delivered via the server to a destination | `ssh -L 6006:localhost:6006 gpu01` then open `http://localhost:6006` to reach TensorBoard on gpu01 |
| **Remote forward** `-R` | listen on a port on the **server**; traffic comes back to your side | `ssh -R 9000:localhost:8000 server` |
| **Dynamic forward** `-D` | your side runs a SOCKS proxy through the server | `ssh -D 1080 bastion`, then point a browser at the proxy |
| Flags `-N -f` | do not run a remote command; go to background | `ssh -N -f -L 8888:localhost:8888 gpu01` |

Ask two questions of each row: which side listens, and where does the traffic go? `-L` listens on your machine and `-R` on the server. With `ProxyJump` configured, the bastion is used automatically. By default `-L` binds only to localhost, the safe setting, and `-L 0.0.0.0:...` is rarely what you want. Kubernetes has its own equivalent, `kubectl port-forward`.

For X11 forwarding (`ssh -X` or `-Y`), `xauth` must be installed on both computers, and remote `sudo` inside such a session needs your `XAUTHORITY` variable passed through so the privileged process can read your X11 cookie.

#### Debugging a connection

When a login fails, do not change settings at random. `ssh -v host` (up to `-vvv`) prints the negotiation step by step: which keys were offered, which methods the server allows, and where it stopped. On the server, the auth log says why it refused you: `/var/log/auth.log` on Debian and Ubuntu, `/var/log/secure` on the Red Hat family, or `journalctl -u ssh` / `journalctl -u sshd`. Read the client negotiation first, then the server log.

### 4. Copying files: `scp`, `sftp`, `rsync` and cloud tools

Do you want one copy, or two trees kept in step? That decides the tool. SSH includes `scp` and `sftp`, which pair with `rsync` and ad-hoc HTTP or FUSE tools.

| Goal / Scenario | Tool | Notes |
|---|---|---|
| Make a file or directory temporarily available on a trusted LAN | `python3 -m http.server` | Serves current directory over HTTP on port `8000`; zero setup |
| Quick one-off copy of a file or two over SSH | `scp src user@remote_host:dest` | Simple; recent OpenSSH runs `scp` over SFTP; not resumable |
| Interactive file browsing and transfer over SSH | `sftp host` | Supports `get`, `put`, `ls`, `cd` |
| **Distribute or synchronise directory trees regularly** | **`rsync`** | Transfers only differences; preserves permissions; resumable |
| Stream a directory tree with no temporary archive file | `tar \| ssh` | `tar -cf - dir \| ssh host 'tar -xf - -C /dest'` (chapter 1.3) |
| Mount a remote directory over SSH with near-zero setup | `sshfs host:/path mnt` | FUSE user-space mount; convenient for editing, slow for heavy I/O |
| Regularly share files among Linux/Unix machines | **NFS** | Kernel network filesystem (`/etc/exports`, `mount -t nfs4`) |
| Share files with Windows machines on a local subnet | **Samba** (`smbd` / `nmbd`) | SMB/CIFS protocol (chapter 1.30) |
| Move large datasets and checkpoints to/from cloud object stores | `rclone`, `gcloud storage`, `aws s3` | Parallel multipart transfers to S3/GCS |

`scp -r` does a first-time copy, but if `directory` already exists on the remote host it places a *second* nested copy at `dest_dir/directory/directory` instead of updating in place, and it copies every byte even when nothing changed.

```bash
scp -r directory user@remote_host:dest_dir
```

#### `rsync` properly

`rsync` compares source and destination, transfers only what changed, and uses SSH as its default transport.

```bash
rsync -avh --progress data/ gpu01:/scratch/data/      # archive mode, verbose, human sizes, progress
rsync -avhn --delete data/ gpu01:/scratch/data/       # DRY RUN (-n): show what would happen, change nothing
rsync -avhP --partial big.tar gpu01:/scratch/         # resume interrupted large transfers (-P = --partial --progress)
rsync -av --exclude '*.pyc' --exclude '.git/' src/ gpu01:/opt/src/
rsync -az --bwlimit=10000 ckpt/ gpu01:/ckpt/          # limit bandwidth to 10,000 KB/s (~10 MB/s), or --bwlimit=50m
rsync -aHAX / /mnt/newroot --exclude=/proc --exclude=/sys --exclude=/dev # system-style copy: hard links, ACLs, xattrs
```

`-a` (archive) copies recursively, keeps symlinks as symlinks, and preserves permissions, times, owner, group and device nodes where allowed. `-v` is verbose and `-h` prints human-readable sizes. The two options needing most caution are **`-n`** (`--dry-run`, shows what would happen) and **`--delete`** (removes destination files not in the source, making an exact mirror). Others: `-z` compresses in transit, `-P` resumes and shows progress, `--exclude` / `--include` filter, `-c` compares by checksum, and `-e "ssh -p 2222"` runs a custom SSH command.

**Limit bandwidth on shared links.** An unthrottled upload of a large dataset or checkpoint can clog the uplink, and a saturated uplink delays outgoing TCP `ACK` packets so the whole connection feels stalled, even when the downlink is idle. `--bwlimit=10000` caps `rsync` at about `10 MB/s` (newer versions accept suffixes such as `--bwlimit=50m`), leaving headroom for interactive traffic.

**The trailing slash is the most important `rsync` detail:**

- `rsync -a src/ dest/` copies the contents of `src` into `dest`.
- `rsync -a src dest/` copies the directory itself, producing `dest/src/`.

Get it wrong and you nest a duplicate level or, with `--delete`, remove things you meant to keep. Always run with `-n` first, read the list, and only then run for real. To verify, a repeated `rsync -avhn` should show nothing to do, and large files can be checked with `sha256sum`.

### 5. Sessions that survive: `tmux`

Start a long build over SSH, close the laptop, and the connection drops and takes the build with it, because every program in that terminal receives a hangup signal. Laptop sleep, Wi-Fi trouble and firewall idle timeouts all cause it.

For anything long and interactive (a build, debugging, a data conversion), use a terminal multiplexer. tmux (or `screen`) keeps the session alive on the server, independent of your connection, so you reconnect and reattach.

```bash
tmux new -s train           # start a named session
#   ... run your commands ...
#   press Ctrl-b, then d    # DETACH: the session keeps running; you can close the terminal
tmux ls                     # list sessions
tmux attach -t train        # reattach later, possibly from a different laptop
tmux kill-session -t train  # end it
```

Inside tmux every command follows the prefix `Ctrl-b`: `c` new window, `n` / `p` next or previous window, `%` split left/right, `"` split top/bottom, arrow keys move between panes, `[` scroll mode (`q` leaves), `d` detach, `?` lists all keys. A common debugging layout runs the job in one pane, `watch -n1 nvidia-smi` in a second, and a shell in a third.

Two cautions. tmux protects you from a dropped connection, not from a reboot or preemption. For production batch work, submit a job with `sbatch` (chapter 6.11) rather than leaving something in tmux on a shared login node, where long CPU-heavy processes are usually forbidden. And `nohup cmd &` or `disown` (chapter 1.8) are lighter fire-and-forget options but give no way to reattach.

### How it fails

Each failure is a short pattern: what you see, why, and what to check first.

#### 1. `Permission denied (publickey)`
The server refuses your key and says little. Check in this order: wrong username or the public key missing from the target account's `authorized_keys`; wrong permissions on `~/.ssh`, `authorized_keys` or the home directory; the client offering the wrong key when many are loaded and `IdentitiesOnly` is missing; the server disabling public-key authentication; a cloud-metadata or OS Login service overwriting `authorized_keys`; or, on Red Hat family systems, a wrong SELinux context (`restorecon -R ~/.ssh`). Diagnose with `ssh -vvv user@host`, the server's auth log, `ls -ld ~ ~/.ssh ~/.ssh/authorized_keys`, and `sshd -T | grep -i -E "authorizedkeys|pubkey|password|permitroot"`. Fix the actual cause, and do not hide it by turning passwords on.

#### 2. `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED`
The host key differs from the `known_hosts` entry: the node was reinstalled, the VM recreated, an IP reused, or (dangerously) someone is intercepting traffic. Confirm the change through a trusted channel, then `ssh-keygen -R host`, reconnect and verify the new fingerprint. For fleets, manage host keys deliberately (the same key in the image, SSH certificates, or DNS) so the warning stays meaningful.

#### 3. Hangs, timeouts and "Connection refused"
A **timeout** usually means packets are dropped (firewall, security group, wrong IP, bad route, host down). **Connection refused** means the host answered but nothing listens on that port (sshd stopped or on a different port). Diagnose with `ping`, `nc -vz host 22`, `traceroute`, security groups and the host firewall, and the BMC console if the OS is unreachable.

#### 4. Sessions drop and kill your work
"Broken pipe", or a foreground job dies with the connection, usually from a NAT or firewall idle timeout, laptop sleep or a Wi-Fi change. Set `ServerAliveInterval`, run long jobs in tmux or under `nohup`, and for real work use a scheduler job.

#### 5. rsync mirrors the wrong thing: the trailing slash and --delete
A nested duplicate directory, or files disappearing from the destination, comes from `src` versus `src/` combined with `--delete`. Dry-run with `-n` first, keep `--delete` out of habit, and for valuable data use `--backup --backup-dir` or snapshots. If the source is accidentally empty (an unmounted filesystem), `--delete` empties the destination.

#### 6. Agent forwarding exposes you, and keys leak
Unexplained logins using your identity, or a key in a Git history, come from `ForwardAgent` to a compromised or shared host, or from private keys copied around or committed. Prefer ProxyJump, keep agent lifetimes short (`ssh-add -t`), and use one key per device. If you suspect a leak, rotate and revoke at once (remove the key from `authorized_keys` or revoke the certificate) and scan your repositories for secrets.

#### 7. Works in the terminal, fails over `ssh host command` or in automation
`command not found` or different behaviour: non-interactive shells skip `~/.bashrc`, some tools need a terminal (`-t`), and host key prompts block unattended runs. Use full paths, set the environment explicitly, add `-t` when needed, and pre-populate `known_hosts` with `ssh-keyscan -H host >> ~/.ssh/known_hosts` after verifying the key out of band. Do not disable host key checking.

### Checkpoint questions (20)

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
