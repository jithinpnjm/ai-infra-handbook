---
id: "ph-linux-10"
title: "The command line, text tools and SSH"
sidebar_label: "10. Shell, text tools, SSH"
sidebar_position: 10
description: "Shell basics, redirection and pipes, grep, sed, awk, find and xargs, and working remotely with SSH."
---

# The command line, text tools and SSH

## Interview quick pass

**Shell execution (30 sec).** The shell parses a command, performs expansions and redirections, then executes a builtin or searches `PATH` for a program. Quoting controls whether word splitting and globbing occur. Exit status is the contract for automation; pipelines need `pipefail` when an earlier command's failure must propagate.

**Text and remote operations:** use small composable tools, but preserve field boundaries and handle filenames safely (NUL delimiters with `find -print0` and `xargs -0`). SSH authenticates the server and user, then encrypts the session; verify host keys rather than disabling checking. Use `ProxyJump` instead of exposing your agent to a bastion, and `tmux` for reconnectable interactive sessions.

**Safe defaults:** quote variables, use absolute paths in automation, enable `set -o pipefail` where appropriate, dry-run destructive `rsync --delete`, and never disable SSH host-key verification to suppress an error.


## 1.2 The command line: shells, commands, pipes and redirection

### 1. Terminal, shell, command: three different things

Here is a confusion you can watch on any team. Someone says "the terminal is broken" when the remote machine is fine, then spends an hour in the wrong place. Most people blur three things together when they type a line. Keep them apart, and half of the confusion goes away.

- A **terminal** (terminal emulator) is the window where text appears and where your keystrokes go. Today it is a program such as Terminal, iTerm, GNOME Terminal, or the SSH client in your window. Historically it was a physical keyboard-and-screen device. That is why the Linux kernel still has "TTY" devices, short for teletype.
- A **shell** is a program that runs *inside* the terminal. It prints a **prompt**, reads a line you type, interprets it, and runs the programs you ask for. The shell is just a user-space program like any other, and it is not part of the kernel. Common shells include `sh` (the original Bourne shell, and its small modern relatives such as dash), **bash** (the "Bourne-again shell", the default on most Linux distributions), zsh (the default on macOS), tcsh/csh, and fish. Scripts and cluster tooling are overwhelmingly written for bash or plain `sh`. If you want a whole book on bash beyond this chapter and chapter 1.9, Jason Edelman, Scott S. Lowe, and Matt Oswalt recommend *Learning the bash Shell*, 3rd edition, by Cameron Newham and Bill Rosenblatt.
- A **command** is whatever you ask the shell to run. It may be a *program on disk* (`ls`, `python3`), a *shell builtin* handled inside the shell itself (`cd`, `export`), an *alias* (a shorthand you or the system defined), or a *shell function*.

Want to know which shell you are in? Run `echo $0` or `ps -p $$`. The file `/etc/shells` lists the shells installed on the system. Your **login shell**, the one started when you log in, is recorded in `/etc/passwd`, and the command `chsh` changes it. Do not change root's shell or the shell used by system scripts. The interpreter of a script is chosen by its first line (`#!/bin/bash`, chapter 1.9), not by your login shell.

Three more facts about shells are worth knowing early. First, **the shell is also a small programming environment**. Many important parts of a Linux system are themselves shell scripts, meaning text files containing a sequence of shell commands. Startup scripts, installers, package hooks, and the glue in Slurm and Kubernetes tooling all work this way. Chapter 1.9 is devoted to writing them well.

Second, **every Unix system needs a Bourne-compatible shell at `/bin/sh`**, because system scripts assume it is there. On some distributions `/bin/sh` is a link to bash. On **Debian and Ubuntu it is dash**, a smaller, faster POSIX shell that lacks bash extensions such as arrays and `[[ ]]`. That difference bites scripts. A script that starts with `#!/bin/sh` but uses bash features works on one distribution and fails on another. Check with `ls -l /bin/sh`.

Third, **the prompt tells you where you are**. On Ubuntu and Debian it looks like `alice@gpu01:~/lab$` or `admin@ip-172-31-26-181:~$`. It shows the username before `@`, the hostname after `@`, and the current working directory after `:`, where `~` is shorthand for your home directory. On Fedora, Red Hat, and Amazon Linux systems the prompt sits in brackets, such as `[alice@gpu01 lab]$` or `[ec2-user@ip-172-31-5-69 ~]$`. The prompt ends with `$` for a normal user and with `#`, called a hash sign or octothorpe, for `root`. Documentation, including this book, uses the same convention.

A leading `$` marks a command to type as a normal user. A leading `#` marks one that needs root, and you should run it with `sudo` so the action is logged. Not every line you type has the "program, options, arguments" shape. **Shell builtins** and **assignments before a command** (`NCCL_DEBUG=INFO python3 train.py`) are the exceptions you will meet most often.

### 2. Anatomy of a command line

Say you copy a command from a colleague's note and it does something slightly different from what the note described. The answer often sits in the shape of the line itself. When you type a line, the shell first splits it into **words** at the spaces. The first word is the **command**, and the rest are its **arguments**. An argument that starts with `-` is usually an **option**, also called a flag or switch. Options change what the program does.

```bash
ls -l -a /var/log
#  ^  ^  ^   ^
#  |  |  |   argument (what to act on)
#  |  |  option
#  |  option
#  command
```

Most Linux tools follow a few conventions, and you can rely on them once you have seen them once.

- Short options are one dash and one letter (`-l`), and several can be combined (`-la` equals `-l -a`).
- Long options are two dashes and a word (`--all`, `--human-readable`) and are easier to read in scripts.
- Some options take a value, written as `-n 20`, `--lines=20`, or `-n20`.
- `--` means "end of options; everything after is an argument". It saves you when a filename begins with a dash, as in `rm -- -weird-file`.
- Almost every command accepts `--help`, and many accept `--version`.

#### What the shell does with a line

Between the moment you press Enter and the moment a program starts, the shell does a lot of work. It reads, splits, expands, rewires, and only then starts anything. This order is the most useful thing in this chapter, because once you know it you can predict what a line will do before you run it.

The sequence has a consequence that surprises many people. **The program never sees your wildcards, variables, or quotes. It only sees the final result.** When you type `ls *.txt`, the *shell* replaces `*.txt` with the list of matching names before `ls` starts. You can check this yourself. `echo *.txt` prints the names the shell produced, because `echo` receives them as ordinary arguments. Use `echo` or `printf '%s\n'` as a free preview tool whenever you are unsure what a line will expand to.

#### How the shell finds a program: `PATH`

Suppose two versions of `python3` live on the machine and the wrong one keeps starting. That is not a Python problem. When you type a bare word such as `python3`, the shell first checks for an alias, a function, or a builtin, in that order. If none of them matches, it searches the directories in the environment variable **`PATH`** from left to right and takes the first match. These commands let you inspect that lookup.

```bash
echo "$PATH" | tr ':' '\n'      # show the search directories one per line
type -a python3                  # every way "python3" could resolve, in order
command -v python3               # the one that will run
which -a python3                 # similar, searches PATH only
```

If you run the wrong version of a tool, look at `PATH` order or an alias first. Section 8 goes deeper.

### 3. A survival kit of commands

![Shell basics: terminal, command anatomy, survival kit and help](/img/linux-prelims/58a-shell-basics.jpg)

*Figure: Terminal, shell and command, how a command line is built, and how to get help.*

You do not need a hundred commands to survive your first week on a cluster. You need about a dozen, learned well enough that you no longer stop to think about them. Learn these first. Each one in the table comes with its reason, because a command memorised without a reason is a command you will misuse later. The detailed filesystem ideas, such as paths, inodes and links, are in chapter 1.3. The text-processing tools are in chapter 1.4.

| Command | What it does | The options you will really use |
|---|---|---|
| `pwd` | print the current (working) directory | `-P` resolve symlinks |
| `ls` | list directory contents | `-l` long format, `-a` include dotfiles, `-h` human sizes, `-t` by time, `-r` reverse, `-R` recursive, `-d` the directory itself |
| `cd` | change directory (a *builtin*, because it must change the shell's own state) | `cd` home, `cd -` previous directory, `cd ..` parent |
| `mkdir` | create a directory | `-p` create parents, no error if exists |
| `rmdir` | remove an *empty* directory | |
| `touch` | create an empty file or update its timestamp | |
| `cp` | copy | `-r` directories, `-a` preserve everything, `-i` ask before overwrite, `-v` verbose |
| `mv` | move or rename | `-i`, `-n` never overwrite, `-v` |
| `rm` | remove files (no trash, no undo) | `-r` directories, `-i` ask, `-f` force (no questions) |
| `cat` | print files, or join them | `-n` number lines |
| `less` | read a long file one screen at a time (`q` quits, `/` searches, `G` end, `F` follow) | `-S` no wrapping |
| `head`, `tail` | first or last lines | `-n 20`, `tail -f` follow a growing file |
| `echo`, `printf` | print text | `printf` is more predictable in scripts |
| `wc` | count lines, words, bytes | `-l` lines |
| `clear` | clear the screen (or press Ctrl-L) | |

#### The forms of the basic commands

The one-line descriptions in the table hide the forms you will use every day. Read the next few paragraphs slowly, because they are where a copy goes right or quietly goes wrong.

- **`cp`**: `cp file1 file2` copies a file to a new name, and `cp file dir` copies it into a directory and keeps its name. With several sources, as in `cp file1 file2 file3 dir`, the **last argument is the destination**, and it must be a directory. Get that order wrong and the copy lands somewhere you did not expect. Use `cp -r dir1 dir2` to copy an entire directory tree. `cp -p` keeps the original file's attributes, such as permissions and timestamps. Without it, the copy gets the current user's defaults and the current time. Use `cp -i` to ask before overwriting an existing destination. The same thinking shapes `mkdir`. `mkdir -p a/b/c` creates parent directories as needed and stays quiet if they already exist, while `mkdir -m 750 dir` sets the permission mode at creation. Typing `cat > notes.txt` is a quick way to create a file from the keyboard, and you end the text with Ctrl-D. `cat a b c > all` merges three files into one. The originals are kept and the target is overwritten, so use `>>` if you want to append instead. Text-mode file managers such as **Midnight Commander** (`mc`, with its editor `mcedit`) perform many of these operations without a graphical desktop, which makes them a gentle start for newcomers.
- **`mv`**: what it does depends on the arguments, and this is the command that quietly surprises people. `mv file1 file2` renames `file1` to `file2`, and it silently replaces an existing `file2`. Pass `-i` to be asked first, or `-n` to refuse. `mv dir1 dir2` renames the directory if `dir2` does not exist. If `dir2` already exists, the command moves `dir1` *into* `dir2` instead. `mv file dir` moves the file into the directory under the same name. `mv file1 dir/file2` moves and renames in one step, and `mv file* ../dir2` moves a whole list into a directory. In every case the source disappears from its old name or location. Inside one filesystem, a move is only a rename of a directory entry, so it happens instantly, as chapter 1.3 explains. Useful options include `-i` for prompts and `-f` to force the move.
- **`touch`**: creates an empty file if none exists. If the file already exists, `touch` leaves the contents alone and **updates the modification time**. That is how you test build tools that recompile when files change.
- **`rm`**: deletes files, and it refuses to delete directories unless you pass `-r`. **`rmdir`** removes only *empty* directories and refuses otherwise. By contrast, `rm -r dir` removes a directory and everything inside it. Few commands can do more serious damage, especially as root. Never combine `-r` with a bare `*`, and check the line twice before you press Enter.
- **`ls`**: `ls -F` appends a character that marks the file type. A slash means a directory, a star means an executable, and an at sign means a symlink. `ls -l` prints a long listing. Its columns show the file type and permissions, the number of hard links, the owner, the group, the byte size, the modification timestamp, and the filename. Learn to read those columns once, and every later chapter becomes easier.
- **`cd`** is a **builtin**, not a separate program, and the reason is instructive. Every process has its own current working directory, and a child process cannot change its parent's working directory. If `cd` were an external program, it would change *its own* directory and then exit. Your shell would stay right where it started. The same reasoning applies to any command that must change the state of the shell itself, such as `export`, `alias`, `source`, `ulimit`, and `umask`. Those commands cannot simply go in a script and run as a child process. A normal script runs in a child shell, so its directory or variable changes vanish when the child exits. Run `cd` with no argument to return to your home directory. Run `cd -` to toggle between your current directory and your previous one. Say you jump from `/usr/local/bin` to `/media/cdrom`. Typing `cd -` then takes you straight back to `/usr/local/bin`.
- **Paths:** A path component of two dots (`..`) means the parent of a directory. If you are working in `/usr/lib`, the relative path `..` refers to `/usr`, and `../bin` refers to `/usr/bin`. If you are in `/usr/local` and want to move to `/usr/share`, run `cd ../share`. Run `cd ../..` to climb two levels up to `/`. One dot (`.`) refers to the current directory. For example, `./prog` runs an executable file named `prog` in the current working directory. A path that starts with a forward slash (`/`) is absolute, anchored at the single root directory. Any path without a leading slash is relative to your current working directory. Typing `bin` inside `/home/admin` refers to `/home/admin/bin`, whereas `/bin` refers to the system directory at the root. The leading slash is the whole difference, and it decides whether you are working inside your home directory or at the root of the system.

**`cat` as a window onto standard input.** `cat file1 file2` concatenates files to the screen, which is where its name comes from. Run `cat` with **no arguments** and it seems to hang. It is waiting on standard input, which the kernel connects to your terminal. Type some lines and it echoes each one back. Press **Ctrl-D** on an empty line to send end-of-file (`EOF`), and `cat` exits cleanly. Ctrl-C instead kills the program with an interrupt signal. This small experiment shows the whole idea of standard streams, which section 6 covers. A filter command given no file arguments reads from standard input.

Type this first session line by line on a Linux VM. Every line stays inside the scratch directory you create, so nothing outside it changes, and the point is to watch each result appear. These lines were not run on live hardware, so check the output yourself.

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

`rm` does not move anything to a trash folder, so a deleted file is gone. `rm -r` descends into directories, and `rm -f` suppresses all warnings. The combination `rm -rf` has destroyed production data many times. It usually happened when the command was pointed at the wrong path, or at a path built from an empty variable. The person who typed it was not careless; they were moving fast and trusted the line. Build three habits instead.

1. Run `ls` with the exact same pattern first. If it lists what you expect, replace `ls` with `rm`.
2. Never put an unquoted variable in a destructive command. Use `rm -rf -- "${DIR:?DIR is empty}/build"` so the `:?` operator makes the shell abort with an error if `DIR` is empty or unset.
3. Prefer `rm -i` in interactive sessions, and keep `-f` out of your muscle memory.

Make the `ls` check a reflex before any `rm`, the way you look before crossing a road.

### 4. Getting help without leaving the terminal

You cannot memorise every option of every command, and nobody expects you to. Linux ships with a lot of built-in documentation, so what matters is finding the answer fast. For most basic commands, the manual pages, called *man pages*, tell you what you need. To read the manual page for `ls`, run `man` like this.

```bash
man ls                         # read the manual page for ls
ls --help | less               # a short usage summary; works for most GNU tools
man -k "copy files"            # search manual names and descriptions (same as apropos)
type cd ; help cd              # for shell builtins use 'help', not 'man'
info coreutils                 # the GNU 'info' manuals, sometimes more detailed
ls /usr/share/doc | head       # package-supplied documentation
```

Manual pages are grouped into numbered **sections**. You will see names like `ls(1)` or `socket(2)`, and the number tells you which section the page belongs to.

| Section | Contains | Example |
|---|---|---|
| 1 | user commands | `man 1 ls` |
| 2 | system calls | `man 2 execve` |
| 3 | C library functions | `man 3 printf` |
| 4 | device interface and driver information | `man 4 null` (of marginal use) |
| 5 | file formats and configuration files | `man 5 passwd`, `man 5 slurm.conf` |
| 6 | games | `man 6 intro` (rarely useful) |
| 7 | overviews, conventions and encodings | `man 7 signal`, `man 7 cgroups` |
| 8 | system administration commands | `man 8 mount` |

When one name exists in several sections, pass the section number yourself. `man 5 passwd` opens the format of the `/etc/passwd` file. `man 1 passwd` opens the password-changing command. Two pages, one name, and completely different subjects.

Manual pages are **reference material, not tutorials**. They list options systematically, often in alphabetical order, so they do not tell you which options matter first. Expect to scan, and do not read one like a chapter of a book. As an administrator you will use sections 1, 5, 7 and 8 most. Section 3 is for C programmers. Section 2 becomes readable once you understand system calls from chapter 1.1. When you know what a tool should do but not its name, run `man -k sort` or `apropos sort`. These search manual page names and one-line descriptions. The output shows the page name, the section number and a summary, such as `sort (1) - sort lines of text files` next to `qsort (3)` for the C library function.

The GNU project publishes many manuals in **info** format. Run `info coreutils`, navigate it with its own keys, or pipe it through `less`. Info pages often hold more detail than the man page. Some packages also install README files and examples under `/usr/share/doc`, with no man or info page at all. For a fast option check, `command --help` or `command -h` prints a short usage summary. Inside `man`, press `/word` to search forward, `n` to jump to the next match, and `q` to quit. On a cluster, **the manual of the exact version installed on the machine is authoritative**. Trust `man slurm.conf` on your login node over any blog post.

### 5. Expansion and quoting: the rules that explain "weird" behaviour

![Shell expansion, quoting and exit status](/img/linux-prelims/58b-expansion-exit-status.jpg)

*Figure: How the shell expands and quotes a command, and how exit status chains commands.*

Here is a line that looks harmless and does something strange: `cp $src /backup`. It works on your laptop and fails on the cluster, because the file name has a space in it. Before it runs a command, the shell expands several kinds of text, and this section is about those expansions. These are the ones you will use every day.

| Kind | Example | Becomes |
|---|---|---|
| Tilde | `~`, `~alice` | home directory of you, or of alice |
| Variable | `$HOME`, `${USER}` | the variable's value |
| Command substitution | `$(date +%F)` | the command's output, for example `2026-10-23` |
| Arithmetic | `$((3 * 7))` | `21` |
| Brace expansion (bash and zsh) | `file{1..3}.txt`, `{a,b}` | `file1.txt file2.txt file3.txt`, `a b` |
| Globbing (wildcards) | `*.log`, `data?`, `[abc]*` | the matching file names |

**Globbing.** A glob is a wildcard pattern, and it is the expansion that surprises beginners most. `*` matches any run of characters, including none. `?` matches exactly one character. `[abc]` matches one of the listed characters, and `[0-9]` matches one character in a range.

Globs match names in the filesystem, and the shell does the matching before the program runs. Two details follow from that. They never cross a `/`, so a single `*` stays inside one directory level. And a `*` does not match hidden files, which start with a dot.

When nothing matches, bash passes the pattern through unchanged. So `ls *.xyz` tries to list a file literally named `*.xyz`. zsh stops instead with "no matches found". That difference trips up people who move scripts between a Mac and a Linux server.

Practise with a few patterns. `at*` matches names that start with `at`. `*at` matches names that end with `at`. `*at*` matches names that contain `at`. `b?at` matches `boat` and `brat`. **A trap for anyone coming from Windows:** `*.*` does *not* mean "all files". On Linux it matches only names that contain a dot. Use `*` for everything, because Unix names need not have an extension. To pass a literal `*` to a program, as you must with `grep` and `find` patterns, single-quote it: `echo '*'` prints a star. Remember the rule behind all of this. **The shell expands globs before running the command, and only then.** If a `*` reaches a program unexpanded, the program, not the shell, decides what it means.

The last point is hidden files. `*` skips names that begin with a dot, and the obvious fix, `.*`, is a trap. It also matches `.` and `..`, the current and parent directories, and `rm -r .*` has damaged real systems this way. To match hidden files safely, use `.[!.]*` or `.??*`. For anything destructive, prefer `find` (chapter 1.3).

The full set of shell patterns includes `*` for any string, `?` for any one character, `[c1-c2]` for any character in a range, and `[!c1-c2]` for any character *not* in the range. It also includes `{a,b,c}` for an exact comma-separated list and `{10..20}` for a numeric sequence. Braces are the exception, because they generate words without looking at real file names. So `ls *.{cxx,h,la}` becomes `ls *.cxx *.h *.la`, and `cp config{,.bak}` becomes `cp config config.bak`, even though the second file does not exist yet.

**Hostile or accidental file names.** Once a glob expands, a name that begins with a dash can be read as an option. A file called `-rf` can turn `rm *` into trouble. The universal remedy is the argument `--`, which means "no more options, only file names". `rm -- -f` removes a file named `-f`, while `rm -f` would read `-f` as an option. Likewise, `rm -- '-rf *.?'` removes a file whose name is full of special characters, once you quote or backslash-escape each one.

**Quoting** decides which expansions happen, and it is the single most useful skill in this section. Three tools control it.

| Form | Effect | Example |
|---|---|---|
| `'single quotes'` | everything is literal, nothing expands | `echo '$HOME and *'` prints `$HOME and *` |
| `"double quotes"` | variables, `$(...)` and backslash escapes still work; wildcards and word splitting are suppressed | `echo "home is $HOME"` |
| `\` backslash | escapes the next single character | `echo \$HOME`, `touch my\ file` |

The most important rule in shell scripting is this: **double-quote your variable expansions**, such as `"$var"`, `"$@"` and `"$(cmd)"`. An unquoted `$var` is first split on whitespace and then expanded by globs. Say `file="my report.txt"`. Then `cp $file /backup` runs `cp my report.txt /backup`. That is three arguments, so the command fails or copies the wrong thing. `cp "$file" /backup` is correct.

#### Special characters: the names to know

When you talk about Linux with others, the spoken names of special characters help. Say "pipe" out loud on a call and everyone knows which key you mean. Many of these characters mean something to the shell. You must quote or escape them when you want them taken literally. If you enjoy the folklore behind Unix terminology, read the *Jargon File* (`http://www.catb.org/jargon/html/`), or its printed companion, *The New Hacker's Dictionary*, edited by Eric S. Raymond.

| Character | Names | Common uses |
|---|---|---|
| `*` | star, asterisk | glob; "zero or more" in regular expressions |
| `.` | dot | current directory; hidden-file prefix; separator in names |
| `!` | bang | negation; history expansion (`!!`) |
| `\|` | pipe | connect commands |
| `/` | slash | directory separator (never a backslash); `/pattern` searches in `less`, `man`, `vim` |
| `\` | backslash | escape the next character; line continuation (never a directory separator) |
| `$` | dollar | variables, command substitution; end of line in regular expressions |
| `'` | single quote, tick | literal string |
| `` ` `` | backtick | old form of command substitution (use `$(...)`) |
| `"` | double quote | string that still expands variables |
| `^` | caret, hat | start of line in regular expressions; negation in `[^...]`; written before a letter for control keys (`^C` means Ctrl-C) |
| `~` | tilde | home directory |
| `#` | hash, pound, sharp | start of a comment; the root prompt |
| `[ ]` | square brackets | character sets and ranges in globs and regular expressions; `[ ]` as a test command |
| `{ }` | braces, curly brackets | brace expansion, grouping, variable syntax `${var}` |
| `_` | underscore | a space substitute where spaces are not allowed |

Some utilities, such as the Perl programming language, use almost all of these special characters. Keep in mind that the names above are the American names for them. Learn the characters by what they do in a command, and the names will follow.

Try this predict-then-check habit. Guess each output before you press Enter, then compare. The gap between the two is where the learning happens.

```bash
file="my report.txt"
printf '<%s>\n' $file          # unquoted: two words
printf '<%s>\n' "$file"        # quoted: one word
echo *.conf                    # see what the glob becomes
echo "$(date +%F)-run"         # command substitution inside quotes
```

Before you run a line that uses `$` or `*`, predict exactly what the program will receive.

### 6. Standard streams, redirection and pipes

![Standard streams, redirection, pipes, exit status and text tools grep sed awk](/img/linux-prelims/35-shell-text-pipelines.jpg)

*Figure: streams and redirection, pipes, exit status, quoting, and grep, sed, awk, cut, sort, uniq, xargs in a log pipeline.*

Picture a command whose output you are logging to a file. The file fills with results, the errors still flash past on your screen, and you wonder why the log is incomplete. The reason is that the shell gives every program three separate channels, and most people only watch one of them.

Every process starts with three open **file descriptors**. A file descriptor is a small integer the kernel uses to refer to an open file, pipe, terminal or socket. By convention, the first three are these.

| FD | Name | Default is | Used for |
|---|---|---|---|
| 0 | standard input (stdin) | the keyboard | data the program reads |
| 1 | standard output (stdout) | the terminal | normal results |
| 2 | standard error (stderr) | the terminal | error and diagnostic messages |

Keeping errors in a *separate* stream was a deliberate design choice, and it matters a lot. You can capture results without mixing in warnings. You can still see errors when the output is redirected. The shell rewires these descriptors before it starts a program, and the program does not know or care where they lead. This is the "everything is a file" idea from chapter 1.1, applied to standard streams.

These are the redirection operators. Each one tells the shell where a descriptor should point before the program starts.

| Operator | Meaning | Example |
|---|---|---|
| `> file` | send stdout to file, overwriting it | `ls > list.txt` |
| `>> file` | append stdout to file | `echo run >> log.txt` |
| `< file` | read stdin from file | `wc -l < list.txt` |
| `2> file` | send stderr to file | `ls /nope 2> err.txt` |
| `2>&1` | make stderr go where stdout currently goes | `cmd > all.txt 2>&1` |
| `&> file` | (bash) both stdout and stderr to file | `cmd &> all.txt` |
| `> /dev/null` | discard output (`/dev/null` swallows everything) | `cmd > /dev/null 2>&1` |
| `<<EOF` ... `EOF` | here-document: feed text lines as stdin | see below |

The table leaves out two points. First, **`>` destroys the previous contents of the target file the moment the command starts**, even if the command then fails. A typo such as `sort data.txt > data.txt` empties the file before `sort` reads it. In bash, `set -o noclobber` or `set -C` makes `>` refuse to overwrite an existing file. You can force an overwrite with `>|`, and that is a worthwhile safety net in interactive shells. Second, pipes can chain as many commands as you like, one after another. For example, `head /proc/cpuinfo | tr a-z A-Z` upper-cases the first lines of the CPU description. The `<` operator is rarely needed, because most commands accept file names directly. `head < /proc/cpuinfo` and `head /proc/cpuinfo` do the same thing. A few programs only read standard input, though.

**Order matters.** The shell processes redirections from left to right, and this one rule explains a family of confusing bugs. In `cmd > out.txt 2>&1`, stdout goes to the file first. Then stderr is pointed at the same place, so both end up in the file. In `cmd 2>&1 > out.txt`, stderr is pointed at the terminal first, because that is where stdout goes at that moment. Only then does stdout move to the file, so errors still appear on the screen. Memorise the first form. It is the one you want almost every time.

**Pipes.** The `|` character connects the stdout of one command directly to the stdin of the next. No temporary file is needed. `ps -ef | grep slurmd | wc -l` is a complete example. The kernel keeps a small in-memory buffer between the two processes, and both run *at the same time*. This is the heart of the Unix philosophy. Many small tools each do one job, and you join them into pipelines. A pipe carries only stdout. Stderr still goes to the terminal unless you redirect it, as in `cmd1 2>&1 | cmd2`.

Four tools pair naturally with redirection and pipes.

- `tee file` copies stdin to both stdout and a file. For example, `make 2>&1 | tee build.log` lets you see the output *and* keep a log. `tee -a` appends.
- `/dev/null` is the black hole for output you do not want.
- `xargs` builds a command line from stdin (chapter 1.4).
- **Here-documents** write multi-line input inline. They are very handy for creating config files from scripts.

```bash
cat > /tmp/job.sbatch <<'EOF'
#!/bin/bash
#SBATCH --nodes=2
echo "hello from $(hostname)"
EOF
```

Quoting the delimiter (`'EOF'`) stops the shell from expanding `$` and backticks inside the text, so the file is written exactly as typed. Without quotes, `$(hostname)` would be replaced *when the file is created*. That single pair of quotes decides whether the job script records a name for later or bakes in a value forever.

Before you pipe a command, decide which stream you need, and redirect the other one.

### 7. Exit status and combining commands

Suppose a job script runs three steps, the middle one fails, and the script still reports success. The culprit is not the script's logic but the way it reads exit statuses. When a process ends, it hands a small integer back to its parent. That number is the **exit status**, also called the exit code. By convention, **0 means success**, and any other value means failure. The shell stores the status of the last command in `$?`.

```bash
ls /tmp ; echo "status=$?"       # 0
ls /nope ; echo "status=$?"      # non-zero (2 for GNU ls)
```

You can chain commands based on that status, which is how a well-written script stops at the first problem instead of pushing on through it.

| Form | Runs the second command when |
|---|---|
| `a ; b` | always, after `a` ends |
| `a && b` | `a` succeeded (status 0) |
| `a \|\| b` | `a` failed (status non-zero) |
| `a & b` | `a` is started in the background, and `b` runs immediately |
| `(a; b)` | in a subshell (a child shell; variable changes do not leak out) |
| `{ a; b; }` | as a group in the current shell |

A typical use is `mkdir -p build && cd build && cmake ..`. It stops at the first failure. `command || echo "failed" >&2` reports the failure on stderr instead.

#### Exit codes you will meet in AI infrastructure

These are not abstract numbers. Each one will greet you in a cluster log at some point, so it pays to know them before they appear.

| Code | Meaning | Where you see it |
|---|---|---|
| 0 | success | everywhere |
| 1 | generic error | many tools |
| 2 | misuse of a command or syntax error | shells, many CLIs |
| 126 | found but not executable (permissions, wrong format) | scripts without `chmod +x` |
| 127 | command not found | wrong `PATH`, missing package |
| 128 + N | killed by signal N | `130` = Ctrl-C (SIGINT 2); `137` = SIGKILL (9); `143` = SIGTERM (15) |

The `128 + N` rule explains many common incidents. **A Kubernetes container that exits with 137 was killed with SIGKILL, most often by the kernel's out-of-memory killer, which shows up as "OOMKilled".** A Slurm job that ends with exit code `0:9` or reports signal 9 was killed in the same way. The killer might be a cgroup memory limit, or an administrator running `scancel`. Exit 143 is a polite SIGTERM, such as Kubernetes asking a pod to stop. When you see 137 in a pod, check its memory limit before anything else. You can reproduce 137 yourself with `bash -c 'kill -9 $$'; echo $?`.

A related trap is this. **In a pipeline, the exit status comes from the *last* command only.** `false | cat; echo $?` prints `0`, which hides the failure of `false`. In scripts, use `set -o pipefail` (chapter 1.9). Then the pipeline fails if any stage fails.

Check the status of every critical stage, not only the final one.

### 8. Environment variables, `PATH` and startup files

![Environment, PATH, history and understanding errors](/img/linux-prelims/58c-env-history-errors.jpg)

*Figure: Environment variables, PATH and startup files, shell shortcuts, and reading error messages.*

Here is a mystery you will meet in your first month: a command works when you type it, then fails inside the job. The program is the same, the arguments are the same, and the environment is not. A shell keeps named values called **variables**. The ones marked with `export` go into the **environment**, which is a block of `NAME=value` strings. Every child process inherits it, because the kernel copies it on `execve` (chapter 1.1). That is how `PATH`, `HOME`, `LANG` and application settings travel from the shell into programs.

```bash
name="alice"                    # shell variable: visible only to this shell
export CUDA_VISIBLE_DEVICES=0,1 # environment variable: inherited by children
env | sort | head               # list the environment (printenv is similar)
echo "$name $CUDA_VISIBLE_DEVICES"
bash -c 'echo "[$name] [$CUDA_VISIBLE_DEVICES]"'   # child sees only the exported one
NCCL_DEBUG=INFO python3 train.py     # set a variable for ONE command only
```

Notice what the child sees in that block. It prints `[$name] [$CUDA_VISIBLE_DEVICES]` with the first pair empty, because a plain assignment never leaves the shell that made it.

Some variables matter throughout this book. `PATH` drives command lookup. `HOME`, `USER` and `PWD` describe you and your location. `LANG` and `LC_ALL` set the locale and sorting order, and `EDITOR` picks your editor. You will also set AI-specific variables again and again: `CUDA_VISIBLE_DEVICES`, `NCCL_DEBUG`, `NCCL_SOCKET_IFNAME`, `OMP_NUM_THREADS`, and `LD_LIBRARY_PATH`. Remember this rule. An environment variable set in your terminal does not exist inside a Slurm job, a systemd service, or a container, unless it is passed along explicitly. Many "works interactively, fails in the job" mysteries come down to this rule.

#### Modifying `PATH` safely

```bash
export PATH="$HOME/bin:$PATH"      # prepend: your tools win
export PATH="$PATH:/opt/tool/bin"  # append: system tools win
```

Order is priority. The first directory that holds a matching name wins, so a prepend lets your tools speak first. Never add an empty element or `.` (the current directory) to `PATH`. Doing so lets any file in any directory you visit shadow a real command.

Two practical points about editing `PATH`. First, the assignment has **no spaces around `=`**. Write `PATH=dir:$PATH`. With spaces, the shell tries to run a command called `PATH`. Second, a typo such as `PATH=dir:$PAHT` replaces the whole path with a nearly empty one. Then even `ls` reports "not found". Do not panic. The damage stays inside that shell, so close the window or run `exec bash` or `bash -l` for a fresh one. Permanent damage needs the same typo in a startup file. Even then, you can fix it by running commands with full paths, such as `/usr/bin/vim ~/.bashrc`.

The same distinction applies to any variable. A plain assignment such as `STUFF=blah` creates a **shell variable**, visible only to the shell. `export STUFF` turns it into an **environment variable** that every child inherits. Programs read their configuration from the environment. `LESS`, for example, holds your preferred `less` options. Many manual pages end with an ENVIRONMENT section that lists the variables the program honours.

### 9. Working faster: history, completion and editing

You will retype the same long command many times today, and a typo in the middle of it costs you the whole line. The shell has shipped with an editor for decades, and most people never learn to use it. These are the built-in *readline* keystrokes. Once they are in your fingers, you will work much faster.

| Keystroke | Action |
|---|---|
| `Ctrl-B` / `Ctrl-F` | Move the cursor left / right one character |
| `Alt-B` / `Alt-F` | Move the cursor backward / forward one word |
| `Ctrl-P` / `Ctrl-N` | View the previous / next command in history (same as Up / Down arrows) |
| `Ctrl-A` / `Ctrl-E` | Move the cursor to the beginning / end of the line |
| `Ctrl-W` | Erase the preceding word |
| `Ctrl-U` | Erase from the cursor to the beginning of the line |
| `Ctrl-K` | Erase from the cursor to the end of the line |
| `Ctrl-Y` | Yank (paste) the text most recently erased with `Ctrl-W`, `Ctrl-U`, or `Ctrl-K` |
| `Ctrl-R` | Search backward incrementally through command history |
| `Ctrl-L` | Clear the terminal screen while keeping the current line |

Three of these pay for themselves in a single day. `Ctrl-R` finds a command you ran an hour ago. `Ctrl-A` and `Ctrl-E` jump to either end of a long line so you can fix one word instead of retyping it.

- **Tab completion** finishes command names, file names and options when `bash-completion` is installed. Press Tab twice to list every candidate.
- **History shortcuts:** `history | tail` lists recent commands. `!!` repeats the previous command, so `sudo !!` re-runs it as root. `!$` expands to the last argument of the previous command.
- **Terminal control keys:** `Ctrl-C` sends `SIGINT` to interrupt the foreground program. `Ctrl-D` sends end-of-input (`EOF`). `Ctrl-Z` suspends the foreground program with `SIGTSTP`, so you can resume it with `fg` or `bg` (chapter 1.8). `Ctrl-S` and `Ctrl-Q` pause and resume terminal output.
- **Aliases:** `alias ll='ls -lah'` creates a shorthand. To bypass an alias once, prefix the command with a backslash, as in `\ls`.

#### Shell tricks that save hours on clusters

Administering hundreds of nodes means repeating the same operation many times, so small habits add up. The tricks below work in bash and mostly in zsh. A few of them do not work in plain `sh`, so check before you put one in a script.

- **Brace expansion generates lists and variants.** `cp config{,.bak}` expands to `cp config config.bak`. The empty first alternative gives the plain name. `for n in gpu-{1,2}-{a,b}; do echo $n; done` visits four combinations. Ranges work too, as in `echo {1..15}`. Brace ranges do not keep leading zeros, though. For names such as `node-001` to `node-100`, use `seq` instead: `for i in $(seq -w 1 100); do ssh node-$i true; done`. The `-w` option pads each number to equal width. The remote command `true` prints nothing, so only the nodes that fail to answer show an error. That is a fast way to find the dead node in a rack.
- **Reuse earlier commands.** `!!` is the previous command. After a "Permission denied", `sudo !!` repeats it as root. `!$` is the last argument of the previous command. So after `chown alice data.txt`, you can run `chmod 600 !$`. `history | grep sudo` finds older commands. Every history entry has a number, so `!123` re-runs entry 123. Always inspect a line before you run it, because history expansion repeats the exact line that was typed. Ctrl-R searches backwards as you type a substring. Press it again to reach the next older match.
- **Quick arithmetic.** `echo $((123*55+18))` computes with integers. Inside `$(())`, variables need no `$`, as in `$((123*55+offset))`. For fractions, use `bc`.
- **More command separators.** `&` runs a command in the background, and it also separates that command from the next one. In `job_a & job_b & wait`, both jobs start, and `wait` pauses until they finish. `&&` and `||` are conditional. A common test is `[ -f testfile ] && cat testfile`. Here `[` is **a command**, an old synonym for `test`. That is why it needs spaces around its arguments and around the closing `]`.
- **Process only the error stream.** A pipe carries stdout only. To pipe stderr instead, swap the two streams using a spare descriptor: `my_command 3>&1 1>&2 2>&3 | grep -i warning`. First, the command saves stdout as descriptor 3. Then it points stdout where stderr goes. Finally, it points stderr at saved descriptor 3.
- **Keep the raw output and still analyse it.** `my_command | tee out.log | grep warning` writes everything to `out.log`. Only the matching lines continue down the pipe, so you keep both the full log and the filtered view.
- **Copy a tree to another host with no temporary file.** `tar cf - mydata/ | ssh remotehost 'cd /place/to/go && tar xf -'`. See chapter 1.5 and chapter 1.3.
- **Useful built-in variables in scripts.** `$?` holds the status of the last command. `$$` holds the PID of the current shell. `$!` holds the PID of the last background job (chapter 1.9).
- **bash versus `sh`.** Many of these tricks rely on bash features. Do not assume they work in a script that starts with `#!/bin/sh`.

Pick two of these habits and make them automatic, because you will use them every day on a cluster.

### 10. Understanding error messages

An error message looks cryptic until you see its fixed shape. Once you do, every program on the machine speaks the same small language.

```
ls: cannot access '/data/missing': No such file or directory
|   |                              |
|   what the program tried          the system's description of the error code
program name
```

The final text after the colon is not written by the program. It is the standard description of an **errno** code. The kernel returns that code when a system call fails, and `strerror` turns it into the text you read. The set of codes is small. Learn the common ones, and you can diagnose failures in any program, including ones you have never seen. The table lists the ones that matter, with what to check first.

| Message | Code | Meaning in practice | First checks |
|---|---|---|---|
| No such file or directory | `ENOENT` | the path does not exist (or a directory in the path does not); also what you get running a script whose `#!` interpreter is missing | typo, relative versus absolute path, `ls -ld` each component, CRLF in the shebang line |
| Permission denied | `EACCES` | the file exists but your user, group or the path's directories do not allow this access (or an SELinux/AppArmor rule blocks) | `ls -l`, `id`, `namei -l path` |
| Operation not permitted | `EPERM` | you are not allowed to do this *operation* regardless of the file's mode (changing ownership, setting time, loading a module) | need root or a capability |
| File exists | `EEXIST` | creating something that is already there | `ls`, use `-p` or remove it |
| Not a directory / Is a directory | `ENOTDIR` / `EISDIR` | wrong kind of object for this operation | `file path` |
| No space left on device | `ENOSPC` | the filesystem is full of data **or** out of inodes (file slots) | `df -h` **and** `df -i` |
| Too many open files | `EMFILE` / `ENFILE` | the per-process or system limit on open file descriptors | `ulimit -n`, `lsof -p` |
| Argument list too long | `E2BIG` | a glob expanded into too many names for one command | use `find ... -exec`, `xargs` |
| Command not found | (exit 127) | the shell found nothing in `PATH` | `type`, `echo $PATH`, install the package |
| Segmentation fault | signal `SIGSEGV` | the program touched memory it may not (the MMU faulted, the kernel killed it) | bug in the program or a bad library; `dmesg`, core dump |
| Bus error | signal `SIGBUS` | invalid memory access, e.g. a truncated memory-mapped file | file or hardware problem |

A few details sit behind the table. **ENOENT** ("No such file or directory") is the commonest of all. It covers files *and* directories, because the Unix file interface does not distinguish them much. You see it when you read a file that is not there, `cd` into a missing directory, or write into a directory that does not exist. The name comes from "error, no entity". "File exists" (`EEXIST`) usually means you tried to create a directory with the same name as an existing file.

"Not a directory" applies to one component of the path. After `touch a`, the command `touch a/b` fails with `a/b: Not a directory`. The message is about `a`, not `b`, so when a long path fails, inspect each component. That habit turns a five-minute puzzle into a ten-second answer. "Permission denied" also appears when you try to *run* a file that lacks the execute bit, even if you can read it. "Operation not permitted" most often means you tried to signal or change something you do not own. Killing another user's process is one example.

A **segmentation fault** means the program touched memory it was not allowed to touch, and the kernel killed it. That almost always points to a bug in the program or to unexpected input. A **bus error** is a related invalid-access fault. In rare cases it points at faulty memory hardware. Error codes come straight from system calls. For example, `open()` returns `ENOENT`. The system-call manual pages, such as `man 2 open` in its ERRORS section, list what each failure can mean.

**Errors versus warnings.** A message that says *warning* means something is wrong, but the program keeps going. An error means the program gave up on the operation. Do not ignore warnings. A warning about an unreadable file or a stale lock may explain the error that follows.

**Read the first error first.** Some programs report one root problem, then dozens of consequences. Suppose a hypothetical daemon prints `scumd: cannot access /etc/scumd/config: No such file or directory`, followed by pages of other complaints. The later messages are noise caused by the first. Fix the missing file, then read the output again. If a message is still unclear, run the command under `strace -f -e trace=file` (chapter 1.1). That shows *which path or call* returned the error code. Find the first error in any log before you touch the rest.

### How it fails

Each of the eight entries below starts from a symptom you can see, so match your own screen against them. Find the one that matches, then run the diagnose step before you change anything. Changing the first thing that looks wrong is how a small failure becomes a long afternoon.

#### 1. A space in a filename, an unquoted variable
**Symptom:** `cp: cannot stat 'my': No such file or directory`, or a loop acts on half-names. **Cause:** the shell splits an unquoted expansion on spaces. **Diagnose:** `printf '<%s>\n' $var` shows the pieces. **Fix:** quote every expansion, as in `"$var"` or `"$@"`. For file lists, consider NUL separators, such as `find -print0 | xargs -0` (chapter 1.4).

#### 2. `rm -rf "$DIR"/*` with an empty `DIR`
**Symptom:** `/` or the home directory starts disappearing. **Cause:** if `DIR` is unset or empty, `"$DIR"/*` becomes `/*`. **Fix:** use `${DIR:?}`, which aborts when the variable is empty. Validate the value with `[ -n "$DIR" ]` and an absolute-path check. Use `set -u` in scripts (chapter 1.9). Confirm the value with `echo` before you run `rm -rf -- "$DIR"`. Do not rely on `--preserve-root`, because it protects `/` only.

#### 3. Errors vanish or appear in the wrong place: redirection order
**Symptom:** a log file is empty while the errors flash on the terminal. **Cause:** the redirections come in the wrong order, as in `cmd 2>&1 > file`. Another cause is forgetting that pipes carry only stdout. **Diagnose:** run `cmd > out 2> err`, then inspect both files. **Fix:** write `cmd > file 2>&1`, or use `cmd 2>&1 | tee file`.

#### 4. The wrong program runs: `PATH` or alias shadowing
**Symptom:** `python3 --version` shows an unexpected version, or a script uses the system Python instead of the conda one. **Diagnose:** check `type -a python3`, `echo $PATH | tr ':' '\n'` and `alias`. **Fix:** order `PATH` on purpose. Avoid aliasing standard command names in scripts. In automation, call tools by their absolute path, so you always know which one runs.

#### 5. "Argument list too long"
**Symptom:** `rm *.tmp` or `cp *` fails in a directory with a huge number of files. **Cause:** the kernel limits the total size of the arguments for one command. Check the limit with `getconf ARG_MAX`. The glob expanded past that limit. **Fix:** let a tool do the looping. Use `find . -name '*.tmp' -delete`, or `find ... -print0 | xargs -0 rm`.

#### 6. `bad interpreter: No such file or directory` on a script that exists
**Symptom:** `./run.sh: /bin/bash^M: bad interpreter`. **Cause:** the script was saved with Windows (CRLF) line endings. The shebang line then names `/bin/bash\r`. This is common when scripts are edited on a laptop and copied to a node. If you see that message, check the line endings before anything else. **Diagnose:** `file run.sh` mentions CRLF. `cat -A run.sh | head -2` shows `^M$`. **Fix:** run `sed -i 's/\r$//' run.sh` (GNU sed) or `dos2unix`. Then configure the editor and Git to use LF endings.

#### 7. A failing pipeline stage hidden by a later one
**Symptom:** a job reports success even though its data step failed. **Cause:** the pipeline's exit status belongs to its last command. **Diagnose:** in bash, run `echo ${PIPESTATUS[@]}` right after the pipeline. It shows each stage's status. **Fix:** add `set -o pipefail` in scripts, and check the status of critical stages.

#### 8. A "bash script" that fails on another distribution: `/bin/sh` is not bash
**Symptom:** a script with `#!/bin/sh` works on one machine and reports `[[: not found` or `Syntax error: "(" unexpected` on another. **Cause:** `/bin/sh` is dash on Debian and Ubuntu, but it is bash on other systems. Bash-only features, such as `[[ ]]`, arrays, `<<<` and `${var//x/y}`, are not POSIX. **Diagnose:** run `ls -l /bin/sh`, `readlink -f /bin/sh`, `bash -n script` or `shellcheck script`. **Fix:** use `#!/usr/bin/env bash` or `#!/bin/bash` when you need bash features. Otherwise write strictly POSIX `sh`. Never run a bash script with `sh script`.

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a terminal, a shell, and a command?</summary>

A terminal is the window, or TTY device, that shows text and captures your keystrokes. A shell (bash, zsh, dash) is the program inside the terminal that interprets your commands. A command is what you ask the shell to run. It can be an alias, a function, a shell builtin, or an external program.
</details>

<details>
<summary>2. List the six steps the shell performs between pressing Enter and a program finishing.</summary>

First, it splits the line into words, respecting quotes. Second, it expands braces, tilde, variables, command substitution, arithmetic and filename globs. Third, it sets up redirections and pipes on file descriptors. Fourth, it finds the command by checking aliases, functions and builtins, and then searching `PATH`. Fifth, it calls `fork`/`clone` and `execve` with the expanded argument array. Sixth, it waits using `wait4` and stores the exit status in `$?`.
</details>

<details>
<summary>3. Why does `ls *.txt` work even though `ls` knows nothing about wildcards?</summary>

When you type `ls *.txt`, the shell expands `*.txt` into the matching filenames in the current directory before it launches `ls`. The `ls` binary only receives the final list of names, as ordinary `argv` strings.
</details>

<details>
<summary>4. Why must `cd`, `export`, `alias`, and `umask` be shell builtins rather than external binaries in `/usr/bin`?</summary>

Every process has its own working directory, environment block and file-creation mask, and a child process cannot change its parent's state. If `cd` were an external program, it would change only its own directory and then exit. The parent shell would stay where it was.
</details>

<details>
<summary>5. How does `cd -` work, and how do `.` and `..` behave in relative paths?</summary>

`cd -` switches back to the previous working directory, so you toggle between the two. A single dot (`.`) names the current directory, so `./prog` runs `prog` from here. Two dots (`..`) name the parent directory, one level up.
</details>

<details>
<summary>6. Why is `*.*` a trap for matching all files on Linux, and why is `rm -r .*` dangerous?</summary>

Linux filenames do not need a dot extension. So `*.*` matches only names that contain a literal dot. `.*` also matches `.` and `..`, the current and parent directories. To match dotfiles safely, use `.[!.]*` or `find`.
</details>

<details>
<summary>7. How do you remove or inspect a file whose name starts with a dash, such as `-rf` or `-weird-file`?</summary>

If you have a file like that, pass `--` before the filename, as in `rm -- -weird-file`. You can also prefix the path with `./`, as in `rm ./-weird-file`. Either way, the command does not read the leading dash as an option.
</details>

<details>
<summary>8. What is the difference between single quotes (`'...'`), double quotes (`"..."`), and a backslash (`\`)?</summary>

Single quotes keep every character literal, with no expansion. Double quotes stop word splitting and globbing, but they still expand `$VAR`, `$(cmd)` and `\` escapes. A backslash escapes only the single character right after it.
</details>

<details>
<summary>9. What are file descriptors 0, 1, and 2, and why is standard error separate from standard output?</summary>

File descriptor 0 is standard input (`stdin`), 1 is standard output (`stdout`), and 2 is standard error (`stderr`). Keeping `stderr` separate lets you redirect normal output to a file or pipe it onward. Error messages stay on the terminal and do not corrupt the data.
</details>

<details>
<summary>10. Explain why `cmd > out.txt 2>&1` captures both streams into `out.txt` whereas `cmd 2>&1 > out.txt` leaves errors on the screen.</summary>

Read the redirections from left to right, because that is how the shell evaluates them. In `cmd > out.txt 2>&1`, fd 1 points at `out.txt` first. Then `2>&1` points fd 2 at wherever fd 1 currently points, which is `out.txt`. In `cmd 2>&1 > out.txt`, fd 2 is pointed at the terminal first, because that is where fd 1 starts. Only after that is fd 1 sent to `out.txt`.
</details>

<details>
<summary>11. How does `my_command 3>&1 1>&2 2>&3 | grep -i warning` pipe only standard error?</summary>

A pipe carries only fd 1. The `3>&1` opens descriptor 3 as a copy of stdout. `1>&2` then points stdout at stderr's destination. `2>&3` points stderr at saved descriptor 3, which is the original stdout. The two streams swap, so errors flow down the pipe into `grep`.
</details>

<details>
<summary>12. Why does `sort data.txt > data.txt` destroy `data.txt`, and what shell option prevents accidental overwrites?</summary>

The shell truncates `data.txt` for the `>` redirection before `sort` starts, so `sort` reads an empty file. `set -o noclobber`, or `set -C`, stops `>` from overwriting existing files in bash. You can still force an overwrite with `>|`.
</details>

<details>
<summary>13. What do exit codes `0`, `126`, `127`, `130`, `137`, and `143` mean?</summary>

Exit `0` means success. Exit `126` means the file was found but is not executable. Exit `127` means the command was not found in `PATH`. With the `128 + N` rule, `130` is `128 + 2`, which is `SIGINT` from Ctrl-C. `137` is `128 + 9`, which is `SIGKILL`, usually from the kernel OOM killer and shown as `OOMKilled`. `143` is `128 + 15`, which is `SIGTERM`.
</details>

<details>
<summary>14. Why does `false | cat` exit with status `0` by default, and how do you fix it in production scripts?</summary>

By default, a pipeline reports the status of its last command, here `cat`, which succeeded with `0`. If you want failures to show, set `set -o pipefail`, which makes the pipeline return the status of the rightmost command that failed. You can also inspect `${PIPESTATUS[@]}`.
</details>

<details>
<summary>15. In what order does a bash login shell read startup files, and how does it differ from an interactive non-login shell and a non-interactive shell?</summary>

A login shell reads `/etc/profile`, then only the first file it finds among `~/.bash_profile`, `~/.bash_login`, and `~/.profile`. An interactive non-login shell reads `~/.bashrc`. A non-interactive shell, such as `ssh host cmd` or a batch script, reads none of these by default, unless `BASH_ENV` is set.
</details>

<details>
<summary>16. Why should `~/.bash_profile` source `~/.bashrc`, and why should `~/.bashrc` never print to stdout or set `LD_LIBRARY_PATH`?</summary>

Sourcing `~/.bashrc` from `~/.bash_profile` keeps `PATH`, `PS1`, `umask` and aliases the same in login and non-login interactive shells. If you print to stdout in `.bashrc`, you break the protocol handshakes of non-interactive `scp` and `rsync`. Setting `LD_LIBRARY_PATH` globally breaks system binaries that rely on the standard libraries.
</details>

<details>
<summary>17. What do the readline keystrokes `Ctrl-A`, `Ctrl-E`, `Ctrl-W`, `Ctrl-U`, `Ctrl-K`, `Ctrl-Y`, and `Ctrl-R` do?</summary>

`Ctrl-A` jumps to the start of the line, and `Ctrl-E` jumps to the end. `Ctrl-W` erases the word before the cursor. `Ctrl-U` erases back to the start of the line, and `Ctrl-K` erases to the end. `Ctrl-Y` pastes the erased text back. `Ctrl-R` searches backward through history as you type.
</details>

<details>
<summary>18. What is the difference between `man 1 passwd` and `man 5 passwd`, and how do you search across manual descriptions?</summary>

Section 1 covers user commands, so `man 1 passwd` documents the `/usr/bin/passwd` tool. Section 5 covers file formats, so `man 5 passwd` documents `/etc/passwd`. To search manual names and descriptions, use `man -k <keyword>` or `apropos <keyword>`.
</details>

<details>
<summary>19. Distinguish the kernel errors `ENOENT`, `EACCES`, `EPERM`, `ENOTDIR`, and `ENOSPC`.</summary>

`ENOENT` means a path component, or a script's `#!` interpreter, is missing. `EACCES` means permission bits or ACLs block access. `EPERM` means the operation itself needs root or a capability. `ENOTDIR` means a regular file was used as a directory component. `ENOSPC` means the filesystem is out of data blocks, which `df -h` shows, or out of inodes, which `df -i` shows.
</details>

<details>
<summary>20. Why can a script starting with `#!/bin/sh` work on Rocky Linux and fail with `[[: not found` on Ubuntu?</summary>

If your script works on Rocky Linux but fails on Ubuntu, check this. On Rocky Linux and RHEL, `/bin/sh` is a symlink to bash, so bash extensions still work, even in POSIX mode. On Debian and Ubuntu, `/bin/sh` is dash. It is a strict POSIX shell and does not support bashisms such as `[[ ]]`, arrays or `{a,b}` brace expansion.
</details>

## 1.4 Text-processing essentials: grep, sed, awk, find, xargs, sort

### 1. The model: lines of text flowing through small tools

Suppose a training log has gone wrong, and you want to know which error message appears most often. No single tool does that on its own, not even a very clever one. Yet the answer is one short line of shell, because these tools were designed to be joined.

Most Unix text tools share one design. Each one reads **lines** from files or from standard input. It does one small thing to each line, and then writes its lines to standard output. Because every tool takes lines and gives back lines, the output of one tool becomes the input of the next, through the pipes you met in chapter 1.2. A pipeline is just that arrangement, and it can do something no single tool in the chain can do by itself.

People call this arrangement the "Unix philosophy": small, sharp tools, composed. Each tool is easy to understand on its own, and the power lives in the combination.

Pick the tool by the job it does. The table maps each task to a tool and a short word to remember it by. Notice that `awk` appears in two rows, because it both slices columns and calculates.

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

A habit worth building right away is to build pipelines one stage at a time. Run the first command by itself and look at what it prints. Add the next stage, then look again. A six-stage pipeline written blind is where small mistakes hide, so do not write one that way.

Before you write any pipeline, run its first stage alone and confirm the output looks right.

### 2. Regular expressions from scratch

![Regular expressions, grep and text tools: cut, sort, uniq, sed, awk, find, xargs](/img/linux-prelims/37a-text-tools.jpg)

*Figure: regex basics, grep, cut/sort/uniq, sed, awk, find and xargs pipelines.*

Suppose you want every line that begins with a date, or every line that mentions `ERROR` or `FATAL`. A plain word search cannot describe a request like that. You need a way to describe the *shape* of the text rather than one exact piece of text.

A **regular expression**, or regex for short, is that description. It is a compact pattern that stands for a whole set of strings, the way a dress pattern stands for a family of dresses rather than one finished dress. `grep`, `sed`, `awk`, `less`, `vim`, Prometheus, Python and nearly every tool you use understand some dialect of it. Learn the core once, and you will recognise it everywhere.

In a regex, most characters simply match themselves. A letter matches that letter, a digit matches that digit, and a space matches a space. A small set of characters carries a special meaning instead, and those are called **metacharacters**. The table lists the ones you will meet most often.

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
| the pipe character (`\|` in table cells), written with a leading backslash in basic regex and plain in extended | alternation: this or that (for example `error` or `fail`) |
| `()` | grouping and capture |
| `{n,m}` | between n and m repetitions |
| `\.` | a literal dot (a backslash removes a special meaning) |
| `[[:digit:]]`, `[[:space:]]`, `[[:alpha:]]` | named character classes (locale-aware) |

Two dialects matter here, and the difference between them trips up many readers. Basic regular expressions, or BRE, are the default in `grep` and `sed`. In BRE, the characters `+ ? | () { }` are literal text unless you put a backslash in front of them. A bare `+` in a BRE pattern therefore means a plus sign, not a repetition.

Extended regular expressions, or ERE, take the opposite view. There, those same characters are operators straight away, and a literal plus now needs the backslash. Turn ERE on with `grep -E` or `sed -E`. `awk` already uses ERE. Use `-E` unless you have a reason not to, because the pattern is easier to read.

One more dialect appears now and then. GNU `grep -P` enables Perl-compatible expressions, such as lookaheads and `\d`. That is a GNU extension, so macOS `grep` does not provide it.

Here are five patterns, each described in words first and then written out:

- A line that starts with a timestamp like `2026-10-23`: `^[0-9]{4}-[0-9]{2}-[0-9]{2}`.
- The word `ERROR` or `FATAL`: `ERROR|FATAL`.
- An IPv4-looking address: `([0-9]{1,3}\.){3}[0-9]{1,3}`, which is a rough match that also accepts 999.
- A line that is empty or only spaces: `^[[:space:]]*$`.
- `step=` followed by digits: `step=[0-9]+`.

Two habits prevent most regex bugs. First, quote the regex in single quotes, so the shell does not interpret `*`, `$`, `|` or `(` before `grep` ever sees them. Second, remember that `.` matches exactly one arbitrary character, and it will happily match a letter you did not intend.

When you mean a literal dot, write `\.` or use `grep -F`, the fixed-string option. One more property surprises beginners. Regex quantifiers, the pieces that say how many times something repeats, are greedy, so `.*` takes as much as it can rather than stopping at the first opportunity.

Try a small practice in your terminal: `echo "step=120 loss=0.43" | grep -oE 'loss=[0-9.]+'` prints just the match, and nothing else from the line comes through. For the full specification, read `man 1 grep` and `man 7 regex`. They are dense, but they are the authoritative reference. To go deeper, Brian Ward's *How Linux Works* recommends *Mastering Regular Expressions*, 3rd edition, by Jeffrey E. F. Friedl (O'Reilly, 2006), and Chapter 20 of *Unix Power Tools*, 3rd edition, by Shelley Powers, Jerry Peek, Tim O'Reilly, and Mike Loukides (O'Reilly, 2002).

Before you trust a pattern, test it on a sample line and check what it matches.

### 3. `grep`: filter lines

Say a training run has failed, and its log holds hundreds of thousands of lines. You do not want all of them. You want the few lines that matter, and that is the job of `grep`.

`grep PATTERN [file...]` prints every line that matches the pattern. Give it a file name and it reads that file. Leave the file name out and it reads standard input, which is why it fits so naturally into pipelines. The options below are the ones you will use constantly.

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

Here is what the common options look like in practice.

```bash
grep -n "ERROR" train.log                        # errors with line numbers
grep -c "ERROR" train.log                        # how many
grep -iE "nccl|timeout" train.log | head         # case-insensitive, either word
grep -C 3 "Xid" <(dmesg -T)                      # three lines around each GPU fault
grep -rn --include='*.yaml' "nvidia.com/gpu" .   # which manifests request GPUs
grep -v '^#' /etc/slurm/slurm.conf | grep -v '^$'   # a config without comments and blank lines
if grep -q "OOM" job.out; then echo "ran out of memory"; fi
```

The fifth example is worth memorising. It reads a config file without its comments and without its blank lines, so the real settings stand out from the noise around them.

Before you use `grep` in a script, test the pattern on a small file and check the exit status with `-q`.

### 4. Slicing, ordering and counting: `cut`, `tr`, `sort`, `uniq`, `wc`, `head`, `tail`

Suppose each line in a log starts with a host name, and you want to know which host logs the most lines. That question needs three steps. First you pull out the host column. Then you bring identical names together. Then you count each group. The tools in this section each handle one of those three jobs well.

**`cut`** extracts fields by position or by a one-character delimiter, which is the character that separates one field from the next.

```bash
cut -d: -f1,3 /etc/passwd          # username and UID (fields 1 and 3, colon-separated)
cut -c1-10 file                    # first ten characters of each line
```

`cut` uses a *single* delimiter character, never a run of them, so it fails on text aligned with runs of spaces. Use `awk` for that, as section 6 shows.

**`tr`** translates or deletes single characters from standard input. Each of its four examples does one character-level job, from upper-casing to splitting the `PATH` variable onto separate lines.

```bash
tr 'a-z' 'A-Z' < file              # upper-case
tr -d '\r' < crlf.txt > lf.txt     # delete carriage returns (Windows line endings)
tr -s ' ' < table.txt              # squeeze runs of spaces to one
tr ':' '\n' <<< "$PATH"            # one PATH entry per line
```

**`sort`** orders lines. By default it compares them as text, under the language rules of the current locale, a word section 9 explains properly. For real data, such as numbers, sizes or versions, plain text order gives the wrong answer, so use the options in the table.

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

**`uniq`** collapses *adjacent* identical lines. That word "adjacent" is the whole story, and it is why `uniq` almost always follows a `sort`. `uniq -c` puts a count in front of each line. `uniq -d` shows only duplicated lines, and `uniq -u` shows only lines that occur once.

**`wc -l`** counts lines, and `-w` and `-c` count words and bytes. **`head -n N`** and **`tail -n N`** show the first or last N lines. `tail -f` follows a file as it grows. **`tail -F`** also follows it across log rotation, which replaces the file, so it is the right choice for logs.

#### The two pipelines you will write a thousand times

```bash
# 1. Count by key, most frequent first
cat file | cut -d' ' -f1 | sort | uniq -c | sort -rn | head -10

# 2. The biggest things first (sizes in human form)
du -sh * | sort -rh | head -10
```

Read that first pipeline one stage at a time. It extracts the key, then sorts the lines so that equal keys sit next to each other. Next it counts the adjacent duplicates, sorts again by that count, and shows the top ten. Knowing why each stage is there, and why `uniq` needs the first `sort`, is the whole skill.

#### Reading long output: `less`, and a few one-line improvements

`less` is the pager you will use all day. A pager shows a file or a stream one screen at a time, and it lets you move both ways without loading everything first. That last part matters when the input is a log far larger than memory.

Press space or `f` to move forward one screen, and `b` to move back one. Type `/word` to search forward or `?word` to search backward. Press `n` for the next match and `N` for the previous one, and `g` or `G` to jump to the first or last line. Press `F` to follow the end of a growing file, as `tail -f` does. Press Ctrl-C to stop following, and `q` to quit.

Some options make `less` far more useful. `-S` stops long lines from wrapping, which matters for wide tables such as `ps` and `nvidia-smi` output. `-R` passes ANSI colour codes through, so coloured `grep` and `ls` output stays readable. `-F` quits at once if the whole input fits on one screen. `-N` shows line numbers, and `-n` hides them. `-f` force-opens a file that looks binary.

Put your favourites in the `LESS` environment variable, such as `export LESS='-FRSX'`, so they apply every time. `less` is the improved descendant of `more`, and on a stripped-down system without `less`, `more` works. The classic use is a pipeline that ends in a pager: `grep ie /usr/share/dict/words | less`.

Three small improvements are worth adopting right away. First, `sort -u file` does what `sort file | uniq` does, giving unique sorted lines, in one step. Second, `grep -E` lets you write `a+bc|xy?z(qwe){1,4}` instead of the backslash-heavy basic form `a\+bc\|xy\?z\(qwe\)\{1,4\}`. Third, `tail -n +N file` prints from line N to the end.

Two shortcuts follow from those. For example, `tail -n +2 data.csv` skips a header line, and `head -5 file` is shorthand for the first five lines. Finally, `diff` has a default human-readable format, but programmers send each other `diff -u`, the unified format, because tools such as `patch` and code-review systems understand it.

#### Combining: `paste`, `join`, `column`, `tee`

`paste a b` places files side by side, line by line. `join` merges two sorted files on a common field, like a small database join. `column -t` aligns whitespace-separated text into a readable table, as in `mount | column -t`. And `tee`, covered in chapter 1.2, copies a stream to a file and passes it onward to the next stage.

Test each stage of a combined pipeline on a small file before you run it on the real data.

### 5. `sed`: edit a stream

Suppose a config file has a debug flag set to the wrong value on many lines. You do not want to open an editor and change each one by hand. `sed`, the stream editor, applies editing commands to each input line as it passes through, and its most used command is substitute.

```bash
sed 's/old/new/' file        # replace the first match on each line
sed 's/old/new/g' file       # replace all matches on each line
sed -E 's/step=([0-9]+)/STEP:\1/' file     # \1 refers to the first capture group
sed 's|/usr/local|/opt|g' file             # use another delimiter when the text contains /
```

Besides substitute, `sed` has a few other commands. `d` deletes lines, `p` prints them, `i` and `a` insert and append text, and `y` transliterates characters, which means it swaps one character for another. An **address** limits where a command applies, and the examples show how addresses pick out lines.

```bash
sed -n '10,20p' file          # print only lines 10 to 20 (-n turns off automatic printing)
sed '1d' file                 # delete the first line (header)
sed '/^#/d' file              # delete comment lines
sed '/\[main\]/,/^\[/ s/debug=1/debug=0/' file    # change inside a section only
```

By default, `sed` writes to standard output and does not modify the file. The `-i` option edits the file in place, and that is where the portability trap starts. On GNU/Linux the command is `sed -i 's/a/b/' file`, but on macOS it is `sed -i '' 's/a/b/' file`, because the BSD version insists on a backup suffix even when it is empty. That difference is a classic trap, covered in section 9. Use `sed -i.bak` to keep a backup. Test a substitution without `-i` first, and `diff` the result.

Use `sed` when you need a quick, simple edit. The moment your change has several steps or real logic, switch to `awk` or a script. For structured formats such as JSON and YAML, never use regex; use `jq` or `yq`, as section 8 explains.

### 6. `awk`: the Swiss army knife for columns

Picture a `ps` or `nvidia-smi` table. Its columns are lined up with runs of spaces, and you want just one of them. `awk` is a small programming language built for data made of lines and fields, and it reads that kind of table correctly.

Its basic form is `awk 'PATTERN { ACTION }' file`. For every input line, awk splits the text into fields on runs of whitespace by default. Field one is `$1`, field two is `$2`, and so on. The variable `$0` holds the whole line, `NF` holds the number of fields, and `NR` holds the current line number. When the PATTERN is true, the ACTION runs.

```bash
awk '{ print $1, $3 }' file                  # fields 1 and 3
awk -F: '{ print $1 }' /etc/passwd           # use ':' as the field separator
awk '$3 > 90' file                           # lines whose third field is greater than 90
awk '/ERROR/ { n++ } END { print n+0 }' f    # count ERROR lines (END runs after the last line)
awk 'NR==1 || /ERROR/' file                  # header plus error lines
awk 'BEGIN { OFS="," } { print $1, $2 }' f   # BEGIN runs first; OFS is the output separator
```

The real power of `awk` lies in variables and associative arrays. An **associative array** is a lookup table keyed by text rather than by a number, so a name such as a host or a user can be the key. That is what lets you aggregate values without `sort | uniq`.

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

Two points save time. First, because awk separates fields on runs of whitespace, it parses the aligned output of `ps`, `df`, `nvidia-smi` tables and `squeue` correctly. `cut -d' '` fails on the same output. Second, awk treats a field as a number when it looks like one. If a field carries units such as `120MiB`, strip them first with `sub(/MiB/,"",$3)`, or ask the tool for machine-readable output, as section 8 shows.

When a field carries units, strip them before you do any arithmetic on it.

### 7. Fan-out: `find`, `xargs`, and parallelism

Many tasks mean "do X to each of these N things." You might compress every old log, change the owner of every file, or check every node in a cluster. `find`, covered in chapter 1.3, produces the list of things. Then **`xargs`** turns each line on its standard input into an argument for another command.

That pattern has a name, fan-out: one list goes in, and many command runs come out. It is also where the sharpest edges of the shell live, because a file name is not always a single tidy word.

```bash
find /data -name '*.tmp' -print0 | xargs -0 rm -f        # safe with spaces and newlines in names
find . -name '*.log' -print0 | xargs -0 -n 50 gzip        # at most 50 files per gzip call
printf '%s\n' gpu01 gpu02 gpu03 | xargs -I{} ssh {} nvidia-smi -L   # one call per host, {} is the item
find . -name '*.png' -print0 | xargs -0 -P 8 -n 20 ./resize.sh      # 8 parallel workers
```

Five options control how `xargs` behaves, and you will use most of them.

- **`-0`** pairs with `find -print0`. It separates items with the NUL byte, the only byte that cannot appear in a file name, so names with spaces or newlines are handled correctly.
- **`-n N`** batches N items into each command invocation.
- **`-I{}`** runs the command once per item, replacing `{}` with that item.
- **`-P N`** runs up to N invocations in parallel. Use it for I/O or network fan-out. Never use it blindly for CPU-heavy work on a shared login node.
- **`-r`** (GNU) skips running the command when the input is empty. Without it, `xargs rm` with no input would run `rm` with no arguments.

The `find ... -exec cmd {} +` form is an alternative that batches arguments without a pipe, as chapter 1.3 explains. For larger fan-out jobs, GNU `parallel` is a more featureful relative of `xargs -P`.

For any fan-out job, start with `-print0` and `-0`, so that odd file names cannot break your run.

### 8. Comparing files and handling structured text

#### `diff`, `comm`, `cmp`

Suppose two config files look almost the same, and one of them broke a service. You need to see the exact difference between them, not a vague impression that they look alike. These commands show it.

```bash
diff -u old.conf new.conf          # unified diff: the format used by patches and code review
diff -r dirA dirB                  # recurse through two directory trees
diff <(sort a.txt) <(sort b.txt)   # compare the sorted output of two commands (process substitution)
comm -12 <(sort a) <(sort b)       # lines present in BOTH sorted files (-1/-2/-3 hide columns)
cmp -l file1 file2 | head          # first differing bytes (for binary files)
sha256sum model.bin                # compare by checksum when files are huge
```

`diff -u` marks removed lines with `-` and added lines with `+`. The command `patch -p1 < change.diff` applies such a diff to a source tree. Before you edit any production config, copy it and run `diff -u` on the result. That is the cheapest change review there is.

#### JSON and friends: use a parser, not regex

Modern tools emit JSON, and a lot of it. Parsing that with `grep` and `sed` works for a while, then it breaks. `jq` is the tool for the job, and you can think of it as `sed` for JSON: it reads the nested structure instead of the raw characters.

```bash
echo '{"gpu":[{"id":0,"mem":1200},{"id":1,"mem":81000}]}' | jq '.gpu[] | select(.mem>80000) | .id'
kubectl get pods -A -o json | jq -r '.items[] | select(.status.phase!="Running") | [.metadata.namespace,.metadata.name,.status.phase] | @tsv'
curl -s http://prometheus:9090/api/v1/query?query=up | jq -r '.data.result[] | [.metric.instance,.value[1]] | @tsv'
```

A handful of `jq` pieces covers most jobs. `.field` reads a field, and `.[]` iterates over an array. `select(condition)` keeps the items that match, and `map(...)` transforms each one. `length` counts items, and `-r` prints raw strings without quotes. `@tsv` or `@csv` produce tables, and `-e` sets the exit status from the result.

For YAML, `yq` plays the same role. For simple Kubernetes questions, `kubectl` has built-in extractors, so you can skip `jq` altogether.

```bash
kubectl get nodes -o custom-columns=NAME:.metadata.name,GPUS:.status.allocatable.nvidia\\.com/gpu
kubectl get pod mypod -o jsonpath='{.status.containerStatuses[0].lastState.terminated.exitCode}'
```

#### Ask tools for machine-readable output first

Before you parse a pretty table, check whether the tool has a parseable mode. Many tools have one, and it saves you from fragile column arithmetic.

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

Option names such as `-h` and `-o` vary slightly between tools and versions. Confirm them in the man page of the tool you are using.

Check the man page for a machine-readable mode before you write any parser.

### How it fails

Most text-pipeline failures look like the tools are lying to you. They are not. Each failure below has a common cause, and each has a fix you can apply in a minute.

#### 1. Different sort order or "wrong" results on two machines: locale

The same pipeline gives a different order, or different matches, on two hosts. Ranges like `[a-z]` behave oddly, and a result you trusted yesterday looks wrong today. The cause is a different `LANG` or `LC_ALL`. To diagnose it, run `locale` and `echo $LC_ALL`. The fix is to set `LC_ALL=C` for byte order in scripts, or to use the same explicit UTF-8 locale everywhere.

#### 2. `uniq -c` shows duplicates: input was not sorted

The same key appears several times, each time with a small count, and the totals come out wrong. `uniq` only collapses adjacent lines, so the input was probably not sorted. Add `sort` before `uniq -c`, or count with `awk '{c[$1]++}'`.

#### 3. The `sed -i` that works on the laptop and fails on the server (or the reverse)

You test a one-line edit at home, then run the same line on the server and the tool refuses. On macOS you see `sed: 1: "file": extra characters at the end of d command`. On Linux you find a stray backup file named `file''`. The cause is the GNU versus BSD syntax for `-i`. Use `sed -i.bak`, which works on both systems, and then delete the backup. You can also install GNU sed, or avoid in-place editing in portable scripts by writing to a temporary file and running `mv`.

#### 4. Files with spaces or newlines in names break an `xargs` pipeline

`xargs rm` complains about non-existent half-names, and the error mentions a file you never saw. Plain `xargs` splits on whitespace, so a name with a space becomes two names. Fix it with `find ... -print0 | xargs -0 ...`.

#### 5. A regex that matches too much: unescaped dots, greedy stars

`grep 10.0.0.1` also matches `10.0.0.100` and `10x0y0z1`. The dot matches any character, and there is no word boundary. Use `grep -F`, escape the dots as `10\.0\.0\.1`, or anchor the match with `-w`, as in `grep -wF 10.0.0.1`.

#### 6. Parsing a pretty table with `cut -d' '`

Columns come out empty or shifted, and the numbers stop making sense. Aligned tables use runs of spaces, and `cut` takes a single space as its delimiter. Use `awk '{print $2}'`, or better, ask the tool for CSV or JSON.

#### 7. Parsing JSON or YAML with regex

It works for a month, then a change in field order, or a value that contains a quote, breaks it silently. Regex does not understand nesting or escaping, so nothing warns you when the structure shifts underneath it. Use `jq` or `yq`.

When a pipeline misbehaves, check the locale, the sort order and the tool's options before you change the logic.

### Checkpoint questions (20)

<details>
<summary>1. What shared property of Unix text tools allows them to be chained into pipelines?</summary>

Every tool reads lines of plain text from standard input (`fd 0`) and writes lines of plain text to standard output (`fd 1`). Diagnostics go to standard error (`fd 2`), so they do not mix into the data.
</details>

<details>
<summary>2. Why must you run `sort` before `uniq -c`, and what happens if you omit `sort`?</summary>

`uniq` compares and collapses only adjacent lines. Without `sort` first, identical keys separated by other lines are counted in separate groups.
</details>

<details>
<summary>3. Write a one-line pipeline that prints the five most frequent values in the third whitespace-separated column of `file`.</summary>

`awk '{print $3}' file | sort | uniq -c | sort -rn | head -5`.
</details>

<details>
<summary>4. What is the difference between Basic Regular Expressions (BRE) and Extended Regular Expressions (ERE), and how do you enable ERE in `grep` and `sed`?</summary>

In BRE, the operators `+`, `?`, `|`, `(`, `)`, `{`, and `}` match literally unless you put a backslash in front of them, as in `\+` or `\|`. In ERE, which you turn on with `grep -E` or `sed -E`, they work as operators directly, with no backslash. `awk` uses ERE natively.
</details>

<details>
<summary>5. Why does `grep 10.0.0.1 hosts.txt` match `10x0y0z1` and `10.0.0.100`, and how do you fix both problems?</summary>

The `.` matches any single character, and an unanchored pattern matches inside a longer string. Use `grep -wF '10.0.0.1' hosts.txt`, where `-F` means a fixed string and `-w` means a whole word. You can also escape the dots as `10\.0\.0\.1`.
</details>

<details>
<summary>6. What does `grep -v '^#' slurm.conf | grep -v '^$'` do?</summary>

The first `grep -v '^#'` removes comment lines that start with `#`. The second, `grep -v '^$'`, removes empty lines. What remains is only the active configuration directives.
</details>

<details>
<summary>7. What is the difference between `grep -c`, `grep -l`, `grep -o`, and `grep -q`?</summary>

`-c` prints only the count of matching lines. `-l` prints only the names of files that contain a match. `-o` prints only the matching part rather than the whole line. `-q` prints nothing and exits with status `0` at the first match, which makes it ideal for `if grep -q` conditionals.
</details>

<details>
<summary>8. In `less`, what do the options `-S`, `-R`, `-F`, and `-N` do, and what key follows a growing log file?</summary>

`-S` stops long lines from wrapping, so wide tables stay aligned. `-R` shows ANSI colour codes. `-F` exits on its own if the output fits on one screen, and `-N` shows line numbers. Press `F` inside `less` to follow a growing file, as `tail -f` does.
</details>

<details>
<summary>9. What is the difference between `tail -n 20` and `tail -n +2`, and between `tail -f` and `tail -F`?</summary>

`tail -n 20` prints the last 20 lines. `tail -n +2` prints from line 2 to the end, which skips a one-line header. `tail -f` follows the open file descriptor. `tail -F` follows the file by name and reopens it when `logrotate` replaces it.
</details>

<details>
<summary>10. Why does `awk '{print $2}'` parse `ps` and `squeue` tables accurately when `cut -d' ' -f2` fails?</summary>

`awk` splits fields on runs of one or more whitespace characters, spaces or tabs, and it ignores leading whitespace by default. `cut -d' '` treats each single space as a separator. Columns padded with several spaces therefore produce empty fields.
</details>

<details>
<summary>11. In `awk '{ s += $3 } END { print s, s/NR }'`, what do `$3`, `NR`, and `END` represent?</summary>

`$3` is the third whitespace-separated field of the current line. `NR` is the number of records, or lines, read so far. `END` is a block that runs once, after all input has been read.
</details>

<details>
<summary>12. How do you group and count occurrences of column 1 in `awk` without running `sort | uniq -c`?</summary>

Use an associative array: `awk '{ c[$1]++ } END { for (k in c) print c[k], k }' file | sort -rn`. The array counts each value in column 1, and `sort -rn` ranks the counts from largest to smallest.
</details>

<details>
<summary>13. What is the difference between `sed 's/old/new/'` and `sed 's/old/new/g'`, and how do you print only lines 10 through 20 with `sed`?</summary>

Without `g`, `sed 's/old/new/'` replaces only the first match on each line. With `g`, it replaces every match on each line. To print only lines 10 to 20, use `-n` to suppress default output and an address range: `sed -n '10,20p' file`.
</details>

<details>
<summary>14. Why does `sed -i 's/a/b/' file` fail on macOS when copied from a Linux runbook, and what is the portable alternative?</summary>

GNU `sed` on Linux treats the backup suffix after `-i` as optional. BSD `sed` on macOS requires that argument, so `sed -i 's/a/b/' file` fails there. Passing a non-empty suffix, as in `sed -i.bak 's/a/b/' file`, works on both systems.
</details>

<details>
<summary>15. Why should you pair `find ... -print0` with `xargs -0`, and what do `xargs -n 50` and `xargs -P 8` control?</summary>

`-print0` and `-0` separate names with the NUL byte (`\0`), so names containing spaces, quotes or newlines do not split into wrong arguments. `-n 50` passes at most 50 items per command invocation. `-P 8` runs up to 8 command processes at the same time.
</details>

<details>
<summary>16. Why does `diff -u old.conf new.conf` use `-u`, and how does `comm -12 <(sort a) <(sort b)` work?</summary>

`-u` produces a unified diff, with context lines plus `-` for removed lines and `+` for added lines, which `patch` and Git both understand. `comm` compares two sorted inputs and prints three columns: lines only in the first file, lines only in the second, and lines in both. `-12` hides columns 1 and 2, so only the lines common to both files remain.
</details>

<details>
<summary>17. Why should you parse JSON with `jq` instead of `grep`/`sed`, and what does `jq -r` do?</summary>

JSON allows arbitrary whitespace, line breaks, and nested objects and arrays, and these break line-oriented regexes. `jq` parses the JSON structure directly. `-r`, which is `--raw-output`, prints string values without surrounding double quotes, so a shell pipeline can use them cleanly.
</details>

<details>
<summary>18. How do you ask `nvidia-smi` for machine-readable GPU utilization and memory usage without headers or units?</summary>

Run `nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader,nounits`. It prints one clean comma-separated line for each GPU.
</details>

<details>
<summary>19. How can `sort` produce different orderings for the exact same file on two Linux machines, and how do you force identical byte order?</summary>

Different `LANG` or `LC_ALL` settings apply different collation rules. In `en_US.UTF-8`, for example, `a` and `B` may be sorted together. Prefix the command with `LC_ALL=C` to get deterministic ASCII byte order, which is also faster.
</details>

<details>
<summary>20. Why does `grep '^ERROR$' file.log` fail on a log file copied from a Windows machine, and how do you fix it?</summary>

Windows text files end each line with `CRLF`, the `\r\n` pair. From Linux's view, the character before `\n` is `\r`, so the line reads `ERROR\r`, and `$` cannot match right after the `R`. Strip the carriage returns with `tr -d '\r' < file.log > clean.log`, or use `dos2unix`.
</details>

## 1.5 Working remotely: SSH keys, file transfer, tmux and editors

### 1. How SSH works

![SSH: handshake, keys, agent, config, tunnels, file transfer and tmux](/img/linux-prelims/35b-ssh-tmux.jpg)

*Figure: SSH handshake and trust, keys, agent, config, tunnels, scp/rsync and tmux sessions.*

Picture your first connection to a GPU server. You type the hostname and press Enter, and instead of a login prompt your terminal stops to ask you a question about a fingerprint. Many newcomers click through it without reading a word. That question is there to protect you, so this section explains what it is really asking.

**SSH (Secure Shell)** is a protocol and a pair of programs. The **client**, `ssh`, runs on your machine. The **server**, `sshd`, is the daemon that runs on the remote machine, and it listens on TCP port 22 by default. SSH replaced older tools such as `telnet` and `rsh`. Those older tools sent everything, passwords included, as plain text across the network.

SSH gives you three guarantees, and it pays to name them once. The traffic is **encrypted**, so nobody sitting on the path can read it. The server is **authenticated** to you, so you know you reached the right machine. And you are **authenticated** to the server, so the server knows who you are.

A connection goes through four stages, shown in the diagram below.

Two separate key pairs take part in that exchange, and it helps to keep them apart in your mind. One belongs to the machine, and the other belongs to you.

- **The server's host key.** Each server has its own long-lived key pair, stored under `/etc/ssh/` in files such as `ssh_host_ed25519_key`. The first time you connect, your client shows the server's fingerprint, a short hash of its public key, and asks whether to trust it. If you say yes, the client saves the key in `~/.ssh/known_hosts`. On later connections it checks that the server presents the same key. That check protects you from an impostor in a man-in-the-middle attack.
- **Your user key.** You generate a key pair. The private key stays secret on your machine, and the public key goes onto the server, into `~/.ssh/authorized_keys` for the account you log in to. To log in, your client proves it holds the private key by signing a challenge. The server checks that signature against the stored public key. No secret ever crosses the network, and there is nothing to guess or brute-force the way you can with a password.

Now take the warning you will eventually meet: `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED`. It means the server answering to this name is not the one your client remembered. Often the cause is harmless. The machine was rebuilt or reimaged with new host keys, or a cloud VM's IP address was reassigned to a different VM. The dangerous cause is an attack. So verify the new key out of band, through the cloud console serial output or a fingerprint from your platform team, before you remove the old entry with `ssh-keygen -R hostname`. Treat a changed host key as a question to answer, not an error to click past.

### 2. Keys: create, install, protect

Typing a password on every login gets tedious, and a password can be guessed or reused from somewhere else. A key pair fixes both problems at once. You generate the pair once, copy the public half to the server, and from then on you log in with the private half.

```bash
ssh-keygen -t ed25519 -C "alice@laptop-2026"       # create a key pair; choose a passphrase when asked
ls -l ~/.ssh                                        # id_ed25519 (private), id_ed25519.pub (public)
ssh-copy-id -i ~/.ssh/id_ed25519.pub alice@gpu01     # append the public key to the server's authorized_keys
ssh alice@gpu01                                      # now logs in with the key
ssh-keygen -lf ~/.ssh/id_ed25519.pub                # show the key's fingerprint
```

A few notes now will save you a ticket later.

Choose the algorithm with care. Ed25519 is the modern default: it is small, fast and strong. RSA with at least 3072 bits is still acceptable where Ed25519 is unsupported. Avoid DSA and short RSA keys.

Protect the private key with a passphrase. A stolen laptop or a copied file then does not become an instant breach. To avoid retyping the passphrase, use an agent.

Permissions are enforced, so `sshd` and `ssh` refuse keys with sloppy modes. Your `~/.ssh` directory should be `700`, and private keys and `authorized_keys` should be `600`. Your home directory must not be writable by group or others, and `StrictModes`, which is enabled by default, checks this. A large share of `Permission denied (publickey)` tickets are simply wrong file modes.

Give each device or role its own key, such as one for your laptop and one for CI. Then you can revoke one without breaking the others. Never copy a private key between machines casually, and never commit one to Git.

The agent, ssh-agent, is a small background process. It holds your decrypted keys in memory, so you type the passphrase once. Start it with `eval "$(ssh-agent -s)"`, then load your key with `ssh-add ~/.ssh/id_ed25519`. Use `ssh-add -t 3600` to make the key expire after an hour. Agent forwarding, set with `ssh -A` or `ForwardAgent yes`, lets a remote host use your local agent. That is handy for hopping onward or pulling from a Git server. It also lets anyone with root on that remote host use your identity while you are connected. Forward the agent only to hosts you trust, or avoid forwarding altogether by using a jump host.

Server-side policy is covered fully in chapter 1.21. In production, disable password logins with `PasswordAuthentication no`, forbid direct root login with PermitRootLogin no, and restrict who may log in. Large fleets increasingly use SSH certificates, signed by a central certificate authority, instead of distributing public keys everywhere. That way access can be time-limited and revoked centrally.

Before you copy a key anywhere, check its permissions and decide who should hold it.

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

Two details trip people up. The first is quoting. The line you give `ssh` is expanded by your local shell first. It is then sent as text to the remote shell, which parses it a second time. Put single quotes around the remote command so your local shell does not expand it by accident. The second is the environment. `ssh host command` starts a non-interactive shell, which does not read `~/.bashrc` in chapter 1.2. A command that works in your interactive session may therefore say "not found" over SSH. Use full paths, or set `PATH` where non-interactive shells read it.

#### The config file: `~/.ssh/config`

A configuration file turns long command lines into short names. It also records your access path once, so you never have to type it again. The file below is close to what most engineers end up with, and every line earns its place.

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

With this file, `ssh gpu01` means something specific. It connects to the bastion, jumps to `10.20.0.11`, and logs in as `alice` with the right key.

`ProxyJump` is the clean way to traverse a bastion, and you can also pass it on the command line as `ssh -J bastion gpu01`. A jump host is just a machine your connection passes through on the way to the final one. The connection to the final host stays end-to-end encrypted through the bastion, and your agent does not need to be exposed there.

`ControlMaster` and ControlPersist share one TCP connection across many ssh, scp and rsync runs. That makes repeated commands, and tools such as Ansible, dramatically faster. The first matching value wins in the file, so put specific hosts before the catch-all `Host *`. When a setting seems ignored, run `ssh -G hostname` to print the effective configuration.

#### Port forwarding (tunnels)

Suppose a Jupyter server is running on a compute node that nothing outside the cluster can reach. An SSH connection can carry other TCP connections for you. That lets you reach a service that is not exposed to the network, without opening a firewall.

| Form | Meaning | Example |
|---|---|---|
| **Local forward** `-L` | listen on a port on **your** machine; traffic is delivered via the server to a destination | `ssh -L 6006:localhost:6006 gpu01` then open `http://localhost:6006` to reach TensorBoard on gpu01 |
| **Remote forward** `-R` | listen on a port on the **server**; traffic comes back to your side | `ssh -R 9000:localhost:8000 server` |
| **Dynamic forward** `-D` | your side runs a SOCKS proxy through the server | `ssh -D 1080 bastion`, then point a browser at the proxy |
| Flags `-N -f` | do not run a remote command; go to background | `ssh -N -f -L 8888:localhost:8888 gpu01` |

Read each row by asking two questions. Which side listens, and where does the traffic go? The `-L` form listens on your machine, while `-R` listens on the server.

A typical use is a Jupyter or TensorBoard server running on a compute node. From your laptop, `ssh -L 8888:localhost:8888 gpu01` forwards the port, and with `ProxyJump` configured, the bastion is used automatically. By default `-L` binds only to localhost on your machine, which is the safe setting. Exposing the forwarded port to the whole network, with `-L 0.0.0.0:...`, is rarely what you want. Kubernetes has its own equivalent, `kubectl port-forward`, which chapter 5.25 covers.

X11 forwarding is a separate case. When you forward graphical applications with `ssh -X` or `ssh -Y`, which chapters 1.29 and 1.30 cover, you must have the `xauth` program installed on both computers. Be careful with remote `sudo` inside such a session. You need to pass your `XAUTHORITY` environment variable through `sudo`. That is the variable `ssh` set for you after you logged in, and it lets the privileged process read your X11 authentication cookie.

#### Debugging a connection

A login fails and the server says no. Resist the urge to change settings at random. Start with verbose output instead. `ssh -v host`, with up to `-vvv`, prints the negotiation step by step. It shows which keys were offered, which authentication methods the server allows, and where the attempt stopped. It is the single best tool for any login problem. On the server, the authentication log says why the server refused you. On Debian and Ubuntu, that log is `/var/log/auth.log`. On the Red Hat family, it is `/var/log/secure`. You can also use `journalctl -u ssh` or `journalctl -u sshd`. Read the client-side negotiation first, then the server log, before you change any setting.

### 4. Copying files: `scp`, `sftp`, `rsync` and cloud tools

You have a directory to move, and a choice to make. Do you want one copy, or two trees kept in step? The answer decides the tool. SSH includes two built-in file transfer protocols, `scp` and `sftp`. They pair with `rsync`, and with ad-hoc HTTP or FUSE tools. Brian Ward's *How Linux Works* summarizes when to pick each tool.

| Goal / Scenario | Tool | Notes |
|---|---|---|
| Make a file or directory temporarily available to other machines on a trusted LAN | `python3 -m http.server` (formerly Python 2 `SimpleHTTPServer`) | Serves current directory over HTTP on port `8000`; zero setup |
| Quick one-off copy of a file or two over SSH | `scp src user@remote_host:dest` | Simple; recent OpenSSH runs `scp` over SFTP; not resumable |
| Interactive file browsing and transfer over SSH | `sftp host` | Supports `get`, `put`, `ls`, `cd` |
| **Distribute or synchronise directory trees regularly across machines** | **`rsync`** | Transfers only differences; preserves permissions; resumable |
| Stream a directory tree with no temporary archive file | `tar \| ssh` | `tar -cf - dir \| ssh host 'tar -xf - -C /dest'` (chapter 1.3) |
| Mount a remote directory over SSH with near-zero setup | `sshfs host:/path mnt` | FUSE user-space mount; convenient for editing, slow for heavy I/O |
| Regularly share files among Linux/Unix machines on a local network | **NFS** | Kernel network filesystem (`/etc/exports`, `mount -t nfs4`) |
| Share files with Windows machines on a local subnet | **Samba** (`smbd` / `nmbd`) | SMB/CIFS protocol (chapter 1.30) |
| Move large datasets and checkpoints to/from cloud object stores | `rclone`, `gcloud storage`, `aws s3` | Parallel multipart transfers to S3/GCS |

Read the table by matching your goal to a row. A one-off copy suits `scp`, while a directory you keep in step suits `rsync`. Notice why `scp -r` falls short for directories, too.

```bash
scp -r directory user@remote_host:dest_dir
```

`scp -r` does get a first-time copy done. After a second transfer, though, the remote host may not have an exact copy of `directory`. If `directory` already exists on the remote host, `scp -r` places a *second* nested copy inside the existing directory, at `dest_dir/directory/directory`. It does not update the copy in place. It also copies every byte unconditionally, even when nothing changed.

#### `rsync` properly

`rsync` solves both problems. It compares source and destination, transfers only what changed, and uses SSH as its default transport. Learn this small core first, and you will use it for the rest of your career.

```bash
rsync -avh --progress data/ gpu01:/scratch/data/      # archive mode, verbose, human sizes, progress
rsync -avhn --delete data/ gpu01:/scratch/data/       # DRY RUN (-n): show what would happen, change nothing
rsync -avhP --partial big.tar gpu01:/scratch/         # resume interrupted large transfers (-P = --partial --progress)
rsync -av --exclude '*.pyc' --exclude '.git/' src/ gpu01:/opt/src/
rsync -az --bwlimit=10000 ckpt/ gpu01:/ckpt/          # limit bandwidth to 10,000 KB/s (~10 MB/s), or --bwlimit=50m
rsync -aHAX / /mnt/newroot --exclude=/proc --exclude=/sys --exclude=/dev # system-style copy: hard links, ACLs, xattrs
```

The `-a` flag stands for archive mode. It copies recursively, keeps symlinks as symlinks, and preserves permissions, modification times, owner and group where allowed, and device nodes. The `-v` flag makes the output verbose, and `-h` prints sizes in human-readable form.

Two options deserve the most caution. The first is `-n`, or `--dry-run`, which shows what would happen and changes nothing. The second is `--delete`, which removes files in the destination that are not in the source, so the destination becomes an exact mirror.

Other useful flags include `-z` to compress in transit, `-P` for partial resume and progress, and `--exclude` and `--include` for filtering. Use `-c` to compare by checksum instead of by size and time. Use `-e "ssh -p 2222"` to run a custom SSH command.

Limiting bandwidth matters on shared links. As *How Linux Works* explains in Section 12.2.7, it is easy to clog the uplink of an internet or WAN connection when you upload a large dataset or checkpoint to a remote host. You may not be using your downlink at all during an upload. Even so, a saturated uplink delays outgoing TCP `ACK` packets, and the whole connection then feels stalled.

Passing `--bwlimit=10000` limits `rsync` to `10,000 KB/s`, about `10 MB/s`. Recent `rsync` versions also accept unit suffixes, such as `--bwlimit=50m`. The cap leaves headroom for interactive traffic.

The trailing slash is the single most important `rsync` detail.

- `rsync -a src/ dest/` copies the contents of `src` into `dest`.
- `rsync -a src dest/` copies the directory itself, producing `dest/src/`.

Get it wrong and you either nest a duplicate level or, with `--delete`, remove things you meant to keep. So always run the command with `-n` first, read the list, and only then run it for real. After a transfer, verify when it matters. Running `rsync -avhn` again should show nothing to do, and large files can be checked with `sha256sum`.

### 5. Sessions that survive: `tmux`

You start a long build over SSH, close the laptop lid, and walk away. When you come back, the connection is gone and so is the build. This happens because every program started in that terminal receives a hangup signal when the connection drops. Laptop sleep, Wi-Fi trouble and a firewall idle timeout can all cause it.

For anything interactive and long, such as a build, a debugging session or a data conversion, run it inside a terminal multiplexer. tmux, or `screen` in older setups, keeps the session alive on the server, independent of your connection. You reconnect and reattach, and the work is still there.

```bash
tmux new -s train           # start a named session
#   ... run your commands ...
#   press Ctrl-b, then d    # DETACH: the session keeps running; you can close the terminal
tmux ls                     # list sessions
tmux attach -t train        # reattach later, possibly from a different laptop
tmux kill-session -t train  # end it
```

Once you are inside tmux, every command is a keystroke that follows the prefix `Ctrl-b`. Press `c` for a new window, and `n` or `p` to move to the next or previous one. Press `%` to split into left and right panes, and `"` to split into top and bottom. Arrow keys move between panes. `[` starts scroll mode, and `q` leaves it. `d` detaches, and `?` lists all the keys. A common debugging layout puts a job in one pane, `watch -n1 nvidia-smi` in a second, and a shell in a third.

Two cautions apply. First, tmux protects you from a dropped connection. It does not protect you from the machine rebooting or the job being preempted. For production batch work on a cluster, submit a batch job to the scheduler with `sbatch`, covered in chapter 6.11, instead of leaving something running in tmux on a login node. Login nodes are shared, and long CPU-heavy processes there are usually forbidden. Second, `nohup cmd &` and `disown` are lighter options for fire-and-forget background commands, and chapter 1.8 covers them. They give you no way to reattach, though.

### How it fails

The failures below are the ones you will meet most often. Read each one as a short pattern: what you see, why it happens, and what to check first.

#### 1. `Permission denied (publickey)`
The server refuses your key, and the message tells you very little. Check the likely causes in this order. First, the username may be wrong, or the public key is not in the target account's authorized_keys. Next, the permissions on `~/.ssh`, authorized_keys or the home directory may be wrong. The client may also offer the wrong key when many keys are loaded and `IdentitiesOnly` is missing. Finally, the server may disable public-key authentication. A cloud-metadata or OS Login service may overwrite authorized_keys. On Red Hat family systems, the SELinux context on `~/.ssh` may be wrong, and `restorecon -R ~/.ssh` fixes that. To diagnose, run `ssh -vvv user@host`, read the server's auth log, and inspect the modes with `ls -ld ~ ~/.ssh ~/.ssh/authorized_keys`. Then check the server settings with `sshd -T | grep -i -E "authorizedkeys|pubkey|password|permitroot"`. Fix the actual cause. Do not hide it by turning passwords on.

#### 2. `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED`
The client refuses to connect, because the host key differs from the entry in known_hosts. The usual reasons are that the node was reinstalled, the VM was recreated, or an IP address was reused by another machine. Someone intercepting the traffic is the dangerous reason. Confirm the change is legitimate through a trusted channel first. Then run `ssh-keygen -R host`, reconnect, and verify the new fingerprint. For fleets, manage host keys deliberately. Provision the same host key in the image, or publish keys through SSH certificates or DNS. That keeps this warning meaningful, instead of something people click through.

#### 3. Hangs, timeouts and "Connection refused"
A stalled or immediately failing connection tells you which layer broke. A timeout usually means packets are dropped, by a firewall, a security group, a wrong IP address, a bad route, or a host that is down. Connection refused means the host answered, but nothing listens on that port, because sshd is stopped or runs on a different port. To diagnose, use `ping`, `nc -vz host 22` and `traceroute`, and check the security groups and the host firewall. If the OS is unreachable, check the BMC console. Then fix the network or service layer you found.

#### 4. Sessions drop and kill your work
You see "Broken pipe", or a long job started in the foreground dies with the connection. The cause is usually a NAT or firewall idle timeout, laptop sleep, or a Wi-Fi change. Set `ServerAliveInterval` in your config to keep the connection alive. Run long jobs in tmux or under `nohup`, and for real work, use a scheduler job.

#### 5. rsync mirrors the wrong thing: the trailing slash and --delete
You find a nested duplicate directory, or files disappear from the destination. The cause is the difference between `src` and `src/`, combined with --delete removing files you wanted. Always dry-run first with -n, read the output, and keep --delete out of habit. For anything valuable, use `--backup --backup-dir` or snapshots. Remember that --delete makes the destination match the source. If the source is accidentally empty, such as an unmounted filesystem, it deletes the destination's contents.

#### 6. Agent forwarding exposes you, and keys leak
You see unexplained logins using your identity, or you find a key in a Git history. The cause is `ForwardAgent` set to a compromised or shared host, or private keys copied around or committed. Prefer ProxyJump over agent forwarding. Keep agent lifetimes short with `ssh-add -t`, and use one key per device. If you suspect a leak, rotate and revoke at once. Remove the key from authorized_keys, or revoke the certificate. Then scan your repositories for secrets.

#### 7. Works in the terminal, fails over `ssh host command` or in automation
You see `command not found`, or a script behaves differently. Non-interactive shells skip `~/.bashrc`, so `PATH` and the environment differ. Some tools need a terminal and fail without `-t`. And host key prompts can block an unattended run. Use full paths, set the environment explicitly, and add `-t` when a tool requires it. Pre-populate known_hosts with `ssh-keyscan -H host >> ~/.ssh/known_hosts`, after you verify the key out of band. Do not disable host key checking to get past the prompt.

### Checkpoint questions (20)

<details>
<summary>1. What three security guarantees does SSH provide, and which keys participate in each?</summary>

SSH first checks the server with its host key, which lives in `/etc/ssh/ssh_host_*_key` and is compared against `~/.ssh/known_hosts`. It then encrypts the channel with ephemeral session keys that both sides negotiate during key exchange. Finally, it checks you with your user key pair, `~/.ssh/id_ed25519` and `~/.ssh/authorized_keys`, or with a certificate.
</details>

<details>
<summary>2. What is the difference between the server's host key and your personal user key pair?</summary>

The server's host key identifies the machine. It stays in `/etc/ssh/` on the server, and clients record its public key in `~/.ssh/known_hosts`. Your user key pair identifies you. The private key stays encrypted on your laptop, and the public key goes into `~/.ssh/authorized_keys` on each server you log in to.
</details>

<details>
<summary>3. What does `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!` mean, when is it benign, and how do you handle it safely?</summary>

The server at that hostname or IP presented a host public key that differs from the entry in `~/.ssh/known_hosts`. The change is benign when a node was reimaged or a cloud IP was reassigned. It is dangerous when an attacker intercepts the connection, a man-in-the-middle attack. Verify the new fingerprint out of band, through the BMC or the cloud console, before you run `ssh-keygen -R hostname`.
</details>

<details>
<summary>4. What permission modes do sshd (`StrictModes`) and ssh require on `~`, `~/.ssh`, `~/.ssh/authorized_keys`, and `~/.ssh/id_ed25519`?</summary>

Your home directory `~` must not be writable by group or others, so 0750 or 0755 works. `~/.ssh` must be 0700. `~/.ssh/authorized_keys` must be 0600, with no group or world write. Your private key, `~/.ssh/id_ed25519`, must be 0600 or 0400.
</details>

<details>
<summary>5. Why is ProxyJump (`ssh -J bastion gpu01`) safer than ForwardAgent yes (`ssh -A bastion`) for reaching internal cluster nodes?</summary>

With ForwardAgent yes, the bastion gets a Unix domain socket connected to your local ssh-agent. Anyone with root on the bastion can then sign challenges as you. With ProxyJump, your client builds an end-to-end encrypted SSH connection through the bastion straight to gpu01. Your agent is never exposed on the bastion.
</details>

<details>
<summary>6. How does `~/.ssh/config` resolve conflicting settings across multiple matching `Host` blocks, and how do you inspect the result?</summary>

OpenSSH applies a first-match-wins rule to each setting. The first matching `Host` block that sets an option locks in that value. Specific stanzas, such as `Host gpu01`, must therefore sit above wildcards such as `Host gpu*` and `Host *`. To see the result, run `ssh -G gpu01`, which prints the effective configuration.
</details>

<details>
<summary>7. What do `ControlMaster` auto, `ControlPath`, and ControlPersist 10m do in `~/.ssh/config`?</summary>

These settings let several SSH, scp and rsync sessions to one host share a single connection that is already authenticated. `ControlMaster` auto sets the sharing up, and `ControlPath` says where the shared connection lives. ControlPersist 10m keeps the connection alive in the background for 10 minutes. That removes the repeated TCP and SSH handshakes.
</details>

<details>
<summary>8. Explain `ssh -L 6006:localhost:6006 gpu01` versus `ssh -R 9000:localhost:8000 server` and `ssh -D 1080 bastion`.</summary>

`-L 6006:localhost:6006 gpu01` listens on port `6006` on your local client, and forwards traffic through gpu01 to `localhost:6006` there. `-R 9000:localhost:8000 server` listens on port `9000` on the remote server, and sends traffic back to `localhost:8000` on your client. `-D 1080 bastion` runs a local SOCKS proxy on port `1080`, and routes traffic dynamically through bastion.
</details>

<details>
<summary>9. When using X11 forwarding (`ssh -X`), what utility must be installed, and what happens if you run sudo on the remote host?</summary>

Both hosts need xauth to manage the MIT-MAGIC-COOKIE-1 display token. If you run sudo on the remote host to start a graphical tool, you must pass the `XAUTHORITY` variable that ssh set at login. Then the root process can read your X11 cookie.
</details>

<details>
<summary>10. Why does `scp -r dir host:/dest` behave differently on the first run versus the second run when `/dest` already exists?</summary>

If `/dest` does not exist, `scp -r dir host:/dest` creates `/dest` with the contents of `dir`. If `/dest` already exists, `scp -r` nests a copy inside it, at `/dest/dir`. Unlike rsync, it copies every file again, whether or not it changed.
</details>

<details>
<summary>11. Explain the rsync trailing-slash rule (`rsync -a src/ dest/` vs `rsync -a src dest/`) and why -n (`--dry-run`) is mandatory with --delete.</summary>

`rsync -a src/ dest/` copies the contents of `src` straight into `dest/`. `rsync -a src dest/` copies the directory itself, creating `dest/src/...`. --delete removes anything in `dest/` that is not in the source. A wrong slash, or an empty source such as an unmounted filesystem, could wipe out `dest/`. A preview with -n lets you catch that first.
</details>

<details>
<summary>12. Why can an unthrottled rsync upload stall your downloads on the same link, and how does `--bwlimit=10000` help?</summary>

An unthrottled upload saturates the outbound uplink. That queues the outgoing TCP ACK packets your downloads need, so the senders on the other end stall. `--bwlimit=10000` caps the upload at `10,000 KB/s`, about `10 MB/s`, which keeps the uplink queue latency low.
</details>

<details>
<summary>13. What happens to a foreground training script when your SSH session drops, and how does tmux prevent it?</summary>

When the SSH session disconnects, the kernel sends `SIGHUP`, the hangup signal, to the session's foreground process group. That ends the job. tmux runs a persistent server on the remote machine that owns the pseudo-terminals. If you detach with `Ctrl-b d`, or lose the SSH connection, the session keeps running, and `tmux attach` brings you back.
</details>

<details>
<summary>14. Why should long multi-hour jobs on a Slurm cluster be submitted with `sbatch` rather than left inside tmux on a login node?</summary>

Login nodes are shared entry points with limited CPU and RAM, and they have no dedicated GPUs. tmux does not survive a login-node reboot, and it does not enforce cgroup isolation. `sbatch` runs the job on dedicated compute nodes under Slurm accounting and resource limits.
</details>

<details>
<summary>15. How do `pdsh` (`dshbak -c`) and ClusterShell (`clush -b`) simplify checking 100 GPU nodes at once?</summary>

Both tools run one SSH command across a host range, such as `gpu[01-100]`, in parallel. They coalesce identical outputs into one grouped block, such as `gpu[01-99]: 8`. The single outlier, `gpu100: 7`, then stands out at once.
</details>

<details>
<summary>16. In `vim`, what are the four primary modes, and what do `i`, `Esc`, `x`, `dd`, `yy`, `p`, `u`, `:wq`, and `:q!` do?</summary>

The modes are normal, insert (`i`), visual (`v`) and command-line (`:`). `Esc` returns you to normal mode. `x` deletes the character under the cursor, `dd` cuts the current line, and `yy` copies it. `p` pastes. `u` undoes the last change, `:wq` saves and quits, and `:q!` quits without saving.
</details>

<details>
<summary>17. Why should you use `sudoedit` (`sudo -e`) instead of `sudo vim`, and why `visudo` for `/etc/sudoers`?</summary>

`sudoedit` copies the protected file into a temporary file that you own. It runs your editor as your unprivileged user, so editor plugins or shell escapes cannot run as root. Then it copies the result back. `visudo` locks `/etc/sudoers` and validates the syntax before saving, so a typo cannot lock everyone out of sudo.
</details>

<details>
<summary>18. What is the difference between a TCP connection timeout and Connection refused when running `ssh host`?</summary>

A timeout means SYN packets were silently dropped along the path. A firewall, a cloud security group, a routing black hole, or a powered-off host can do that. Connection refused means a TCP RST came back. The packets reached the host, but no process listens on TCP port 22. Usually sshd is stopped, or it listens on a different port.
</details>

<details>
<summary>19. What is a BMC, and how does `ipmitool -I lanplus -H bmc-gpu01 -U admin -E sol activate` rescue an unbootable GPU server?</summary>

A Baseboard Management Controller, or BMC, is an independent microcontroller on the server board. It has its own network interface and standby power. `sol activate` connects over encrypted RMCP+, using `lanplus`, and reads the password from `IPMI_PASSWORD` through `-E`. It attaches to the host's serial console, ttyS0 or ttyS1. From there you can see BIOS, GRUB and kernel panic output, even when the OS network stack is dead.
</details>

<details>
<summary>20. List the five checks to run in order when troubleshooting `Permission denied (publickey)`.</summary>

Check these five things in order. First, verify the target username in `user@host`. Second, run `ssh -vvv user@host` to see which key files were offered, and whether `IdentitiesOnly` blocked the key. Third, confirm the public key line is in `~/.ssh/authorized_keys` on the server. Fourth, check the `StrictModes` permissions: `~/.ssh` should be `700`, and authorized_keys should be `600`. Fifth, read `/var/log/auth.log` or `/var/log/secure`, and check the SELinux labels with `restorecon -R ~/.ssh`.
</details>
