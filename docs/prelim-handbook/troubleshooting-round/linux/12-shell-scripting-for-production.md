---
id: "tr-linux-12"
title: "Shell scripting that survives production"
sidebar_label: "12. Shell scripting for production"
sidebar_position: 12
description: "How to write shell scripts that stay safe in production: the shebang, quoting, exit codes, strict mode, traps, locks, retries, timeouts, cron and systemd timers, and when to switch to Python."
---

# Shell scripting that survives production

It is 3 a.m. A nightly job reported success, yet it copied nothing. Nobody noticed until a user asked why a week of results was missing. Or a cleanup step ran on a build node, and a directory that should have stayed was gone. Nobody had changed the script. Something small had changed around it, and the script did not check for it.

Shell scripts are the glue of a Linux machine. They run on GPU nodes, in containers, in cron, in systemd timers and in Slurm jobs. This chapter shows how to write them so that they fail loudly, clean up after themselves, and stay safe when they run without a person watching. It also shows when a script should stop being a script and become Python.

## 1.9 Shell scripting that survives production

### Basics before you start

In simple words, a shell script is a text file full of commands. The computer reads the lines in order and runs each one, as if you had typed it at the prompt. If you can type a command at a prompt, you can save it in a file and run it again tomorrow.

Several words come up again and again in this part. Here they are in plain language.

- **Script.** A text file of commands that a program called an interpreter runs for you. A script is only as good as its checks, so most of this chapter is about checks.
- **Shell.** The program that reads commands and runs them. Bash is the most common shell on Linux. The shell is itself a process.
- **Interpreter.** The program that reads the script file. For a shell script, the interpreter is the shell. For a Python script, it is Python.
- **Shebang.** The first line of a script, written `#!` followed by the interpreter path. It tells the kernel which program should run the file.
- **Argument.** A value you pass to a script on the command line, such as the path in `./disk-report /var`. The script reads arguments through special names such as `$1`.
- **Variable.** A named box that holds a value, such as `dir=/var/log`. You read it back with `$dir`.
- **Exit code.** A number that every command returns when it ends. Zero means success. Any other number means something went wrong.
- **Standard output and standard error.** The two text streams every program writes to. Normal results go to standard output. Messages for people go to standard error.
- **Cron.** A scheduler that runs commands at set times, such as every night at 02:00. Cron runs with a much smaller environment than your terminal does.
- **Lock.** A marker that says "a copy of this job is already running". A second copy checks for the marker and stops.
- **Idempotent.** A word for an action that gives the same result whether you run it once or ten times.

### 1. The shape of a script

In simple words, a script is the same commands you would type, saved in a file with a few safety lines at the top.

Suppose the disk on a shared server is filling up, and you need to know which directories are to blame. You could type the same three commands by hand every time. Or you could save them in a file, give the file a name, and stop thinking about it.

A **shell script** is exactly that: a file of commands that a shell reads and runs as if you had typed them. Nothing more. If you can type it at a prompt, you can script it.

```bash
#!/usr/bin/env bash
# disk-report: print the five largest directories under a path
set -euo pipefail

dir=${1:-.}
du -x -d1 -- "$dir" 2>/dev/null | sort -rn | head -5
```

Read the script line by line, because each line is doing a job. Four details are worth noticing.

- The first line is the **shebang**. It tells the kernel which interpreter to run. Nothing may come before `#!`: no blank line, no space, no byte-order mark. A UTF-8 BOM, which some editors add silently, breaks it.
- A `#` starts a comment, except for the shebang at the top.
- The script needs the **execute** bit and the **read** bit, because the interpreter has to read the file too. Run `chmod u+rx disk-report` to set them. Use `700` or `750` to keep others out.
- You can run it by path, as in `./disk-report /var`, or place it in a directory on `$PATH`. Running `disk-report` without `./` fails when the current directory is not on `$PATH`. That is deliberate, and the users and permissions lesson explains why.

#### Choosing the interpreter

The shebang decides which shell runs your script, and the choice changes what works. Read this part carefully, because it is a common source of bugs that only show up on another machine.

- `#!/bin/sh` asks for the POSIX shell. On Debian and Ubuntu, `/bin/sh` is **dash**, a small, fast shell without bash extensions such as `[[ ]]`, arrays, `${var//x/y}`, `<<<` and process substitution. On the RHEL family, `/bin/sh` is bash in POSIX mode. A script that uses bash features under `#!/bin/sh` therefore works on one family and fails on the other. This is a classic cross-distribution bug. Rule: if you use any bash feature, say `#!/usr/bin/env bash` or `#!/bin/bash`. If you write `#!/bin/sh`, keep to POSIX and test with `dash`.
- `#!/usr/bin/env bash` finds `bash` on `$PATH`. That works when bash sits in an unusual place, but it means a different `bash` can be picked up, such as one inside a conda environment. In locked-down production scripts, a fixed `#!/bin/bash` is often the better choice.
- The shebang is not limited to shells. `#!/usr/bin/env python3` and `#!/usr/bin/awk -f` are valid too. An executable text file that starts with `#!` runs as `interpreter [one-optional-argument] script-path args...`. Do not count on more than one argument after the interpreter, because systems differ in how they split it.
- Running `bash script.sh` ignores the shebang and the execute bit. Running `sh script.sh` on a bash script uses the wrong shell.

Before you pick a shebang, check which shell your target machines actually provide.

### 2. Quoting and expansion: the heart of shell

In simple words, quotes tell the shell where one word ends and the next begins, and whether it should change what it finds inside.

Here is how a careful deploy script becomes a bad afternoon. Someone writes a cleanup step that removes an old release directory. It is tested on a laptop, where everything works. Months later a variable arrives empty on a build node, and the same line removes something else entirely. Nobody changed the script. What changed was the value that reached it.

You type a command that looks right, and it misbehaves. The cause is usually expansion, the work the shell does before your command runs. The shell performs a series of **expansions** on each line before it executes anything. The command never sees quotes or `$` signs. It sees only the result. Misunderstanding this is the source of most shell bugs.

Read the steps from top to bottom. Each step is one thing the shell does before the program receives its arguments. The classic trap shows the danger. Say the current directory has files `r.input` and `r.output`. The unquoted pattern `r.*t` is a glob, so it matches those two files, and `grep` runs on the wrong arguments.

#### The three kinds of quoting

Quotation marks, and the backslashes that go with them, are where many people get stuck. There are only three kinds, and knowing when and why to use each one is the key to avoiding that.

| Quoting | Effect | Example |
|---|---|---|
| **Single quotes** `'...'` | Everything inside is literal. No expansion at all. Cannot contain a single quote. | `echo '$100 *'` prints `$100 *` |
| **Double quotes** `"..."` | Literal except `$` (parameter/arithmetic/command substitution), backtick, and `\` before `$`, `"`, or `\`. **No word splitting or globbing of the result.** | `echo "There is no * in my path: $PATH"` |
| **Backslash** `\c` | Makes the next single character literal | `echo \$100`, `echo I don\'t` |

Suppose you want to print the string `$100`, so you run `echo $100`. The output is `00`, which surprises most people. The shell reads `$1`, the first positional parameter, which is empty, and then the characters `00`. Double quotes do not help either, because the shell still substitutes variables inside them.

Only `echo '$100'` or `echo \$100` prints `$100`. If you wanted `$1` followed by `00`, write `"${1}00"`. Now look at a different case. When you run `echo "There is no * in my path: $PATH"`, the shell substitutes `$PATH`. It does not glob-expand the `*`.

If you put large multi-line blocks of text inside double quotes, a here document is usually the better tool. As a rule of thumb, reach for single quotes first when you want a literal, because they guarantee no substitutions. Use double quotes when you need variables expanded but want the result kept as one word.

A single quote cannot sit inside single quotes, so you need a trick. Close the quote, add an escaped quote, and reopen: `'this isn'\''t odd'`. That is three pieces: `'this isn'`, then `\'`, then `'t odd'`. Inside double quotes, a lone `'` is fine, as in `echo "isn't"`.

Quotes decide where one argument ends and the next begins. **Everything inside one pair of quotes is a single argument**, spaces included. So `grep 'r.*t /etc/passwd'` passes one argument, and `grep` then reads standard input. The word `a"b c"` is a single word, `ab c`, while `a b c` is three words.

#### Word splitting: why `$var` should almost always be `"$var"`

Here is what happens to an unquoted result. The shell splits it into words wherever it finds whitespace, meaning the characters in `IFS`. Then it glob-expands each word. Look at what that does in practice.

```bash
file="my report.txt"
rm $file              # DANGER: runs  rm my report.txt   (two arguments)
rm "$file"            # correct: one argument
dir=""
rm -rf $dir/*         # DANGER: expands to  rm -rf /*   when dir is empty
rm -rf "${dir:?dir is unset or empty}"/*     # aborts instead
```

Make it a habit to double-quote every expansion, such as `"$var"`, `"$(cmd)"` and `"$@"`. Skip the quotes only when you have a specific reason. There are two exceptions. One is when you want splitting, such as a variable that holds a list of options, where an array usually serves better. The other is when you want globbing. ShellCheck flags the rest with `SC2086`.

### 3. Variables, parameters and special variables

In simple words, a variable is a named place for a value, and special variables are the values the shell gives your script for free, such as its arguments and the result of the last command.

A backup script can run every night for months, report success every single time, and copy nothing at all. Nothing in it ever looked at what the commands returned. Before we can talk about catching that, we need two smaller pieces of the language: the places a script keeps its values, and the way every command reports how it went.

#### Variables

Variables hold the values your script works with, and a few rules trip people up. The block below shows the common forms.

```bash
name="alice"            # NO spaces around =
echo "$name"
echo "${name}_backup"   # braces mark where the name ends
readonly MAX=8          # cannot be changed
export CUDA_VISIBLE_DEVICES=0,1    # exported: visible to child processes
local_var=1             # not exported: only this shell
unset name
```

Shell variables are strings, with arrays and integers as special cases. A variable set on the same line as a command lasts only for that command. For example, `PATH=/opt/tools/bin:$PATH make` sets `PATH` for `make` alone, and no subshell is needed. `export` passes a variable on to child processes. **`local`** inside a function limits the variable's scope.

#### Positional parameters and special variables

Every script receives arguments, and the shell gives you special variables to read them and to inspect the shell itself. The table lists the ones you will use most.

| Variable | Meaning |
|---|---|
| `$0` | The script's name (as invoked); use in usage and error messages |
| `$1` ... `$9`, `${10}` | The arguments (braces are required beyond 9) |
| `$#` | Number of arguments |
| `$@`, `$*` | All arguments |
| `$?` | Exit status of the last command |
| `$$` | PID of the current shell |
| `$!` | PID of the most recent background command |
| `$_` | Last argument of the previous command |
| `$-` | Current shell option flags |
| `$PPID` | Parent's PID |
| `$LINENO`, `$BASH_SOURCE`, `$FUNCNAME`, `$SECONDS`, `$RANDOM`, `$HOSTNAME`, `$UID`, `$EUID` | Bash conveniences |

`shift` discards `$1` and moves the rest down. `shift 2` discards two. That lets you consume arguments in a loop, as in `while [ "$#" -gt 0 ]; do ... shift; done`. A small example shows the idea. A script named `shiftex` runs `echo Argument: $1; shift; echo Argument: $1; shift; echo Argument: $1`. When you invoke it as `./shiftex one two three`, it prints `Argument: one`, `Argument: two`, and `Argument: three`.

Long command lines get hard to read. You can split one across several lines by ending each continued line with a backslash (`\`). Take the Ghostscript command `gs -q -dBATCH -dNOPAUSE -dSAFER -sOutputFile=- -sDEVICE=pnmraw "$@"`. It is a good candidate for that split. Send diagnostics to **standard error**, not standard output, so they cannot corrupt data flowing through a pipeline: `echo "$0: bad option: $1" >&2`.

#### Exit codes

Here is the second piece, and it is the one that separates a script from a wish. Every command ends with an **exit code**. Zero means success. Any other value means failure, and the number can say what went wrong. This is the signal the silent backup script never read.

The shell stores the last code in `$?`. Check it right away, because the next command overwrites it. Even `echo $?` resets it to 0. Your script exits with `exit N`. Without an argument, `exit` returns the status of the last command.

Some codes follow common conventions. The table lists the ones you will meet most often.

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | General error (and, for `grep`/`diff`/`cmp`, "no match" or "files differ", not an error) |
| 2 | Misuse of a command or a real error for `grep`/`diff` |
| 126 | Found but not executable (permissions, wrong architecture) |
| 127 | Command not found |
| 128 + N | Killed by signal N (130 Ctrl-C, 137 `SIGKILL`, 143 `SIGTERM`) |
| 255 | Exit status out of range, or `ssh` connection failure |

Some programs use a non-zero code for normal conditions. `grep` returns 1 when it finds nothing. That is *not* a failure, but it will trip `set -e`, which section 8 covers. When you are unsure what a code means, read the EXIT STATUS section of the manual page.

### 4. Conditionals

![Shell control flow and exit codes](/img/tr/linux-12/02-control-flow.jpg)

*Figure 1.9.2. Exit codes, special parameters, tests, chaining, loops and common traps.*

In simple words, a conditional lets a script choose between two paths, such as "if the GPU count is right, go on, otherwise stop".

Every script you write will have branches: if the GPU count matches, if the mount point exists, if the package is already installed. Shell gives you a small set of tools for those decisions, and they do not behave like the conditionals in other languages.

#### `if` runs a command and tests its exit code

A conditional is where a script makes a decision, and shell makes that decision in a way that surprises almost everyone the first time. **`if` does not test an expression. It runs a command and looks at the exit code.** Zero means "true", and anything non-zero means "false".

```bash
if grep -q '^daemon:' /etc/passwd; then
  echo "found"
elif [ -e /etc/passwd ]; then
  echo "file exists but no daemon user"
else
  echo "no passwd file at all" >&2
fi
```

When you read a script, ask yourself which command each `if` is really running. The words `if`, `then`, `elif`, `else` and `fi` are shell keywords. Everything else is a command. The semicolon before `then` is the ordinary command separator. If `then` sits on its own line, you do not need it.

#### `[`, `test` and `[[`

`[` is a real command. The shell also builds it in for speed, and it is a synonym for `test`. The closing `]` is a required last argument. That is why spacing matters. `[ "$x" = ok ]` is the command `[` with four arguments. By contrast, `[$x = ok]` or `if [$count -gt 10]; then` looks for a command that does not exist, named `[$x` or `[$count`.

The test command sees every word after splitting on spaces, tabs or line feeds. So **quote variables** in tests. Suppose `v=''`. Then `if [ $v = '' ]; then` expands to `[ = '' ]`, which is a syntax error because the first operand vanished. Either `if [ "$v" = '' ]; then` or the classic prefix idiom `if [ "x$v" = 'x' ]; then` works, even when `v` is empty or contains spaces.

Any command in a script can use I/O redirection, and you will see these forms often. Use `mycommand <./infile` to read standard input from a file, and `mycommand >./outfile` to send standard output to one. `mycommand 2>./errfile` sends standard error to a file, and `mycommand &>./fulloutput` sends both streams to a file in bash. `mycommand | grep failed` pipes standard output onward. `mycommand |& grep error` is bash shorthand for `2>&1 |`, which pipes both streams.

Bash adds **`[[ ... ]]`**, a keyword with saner behaviour. No word splitting happens inside it. `&&` and `||` work inside it. `=~` matches regular expressions. `==` compares against a glob pattern on the right, and `<` and `>` compare strings:

```bash
if [[ $name == a* && -f $file ]]; then ...      # $name need not be quoted on the left
if [[ $line =~ ^([0-9]+)\ GPU ]]; then echo "${BASH_REMATCH[1]}"; fi
```

Use `[[ ]]` in bash scripts. In POSIX `sh` scripts, use `[ ]` with quotes.

#### `case`

`case` matches a string against glob patterns without running any commands. It is the clean way to dispatch on a subcommand or an option:

```bash
case "${1:-}" in
  start|up)    start_service ;;
  stop)        stop_service ;;
  status)      status_service ;;
  restart|r*)  stop_service; start_service ;;
  "")          echo "usage: $0 {start|stop|status|restart}" >&2; exit 2 ;;
  *)           echo "unknown command: $1" >&2; exit 2 ;;
esac
```

Each branch ends with `;;`. Patterns can be alternatives separated by `|`, and `*` is the catch-all. Bash also offers `;&` and `;;&` to fall through.

### 5. Loops

In simple words, a loop says "do this same thing for each item in this list". A cluster is a list of machines, and most scripts you will write need to do something to each machine in turn. A loop is how you say that once, instead of repeating yourself and hoping you did not miss a node.

#### `while` and `until`

The Bourne shell's `while` loop uses exit codes just like the `if` conditional. `while` repeats as long as its condition command exits with `0`. `until` repeats as long as its condition command exits non-zero. `break` leaves a loop immediately, and `continue` skips to the next iteration. If you have written loops in another language, you already know the idea. The exit code is what drives this one. A longer example shows the pattern at work: `FILE=/tmp/whiletest.$$; echo firstline > $FILE; while tail -10 $FILE | grep -q firstline; do echo -n Number of lines in $FILE:' '; wc -l $FILE | awk '{print $1}'; echo newline >> $FILE; done; rm -f $FILE`. It appends `newline` for 10 iterations, until `firstline` scrolls out of `tail -10`.

In cluster scripts, `until` is a clean way to wait for a rebooting node:

```bash
until ping -c1 -W1 "$host" >/dev/null 2>&1; do sleep 5; done     # wait for a node to come back
```

#### Reading a file line by line (the right way)

```bash
while IFS= read -r line; do
  printf 'line: %s\n' "$line"
done < input.txt
```

`IFS=` stops leading and trailing whitespace from being trimmed. `-r` stops backslash processing. The redirect feeds the file to the *loop*. A pipe into a `while` loop, as in `cat f | while read ...`, runs the loop in a **subshell**, so any variables set inside are lost afterwards. To split fields, use `while IFS=: read -r user _ uid _; do ...; done < /etc/passwd`.

### 6. Command and process substitution, temporary files

In simple words, these three tools let a script take the output of one command and use it as a value, a file or a block of text. Each one has a classic way to go wrong, so each one gets a warning here.

#### Command substitution

`$(command)` is replaced by the command's output, with trailing newlines removed. Prefer it to the older backticks (`` `command` ``), which nest badly and are harder to read. Always quote it. `files="$(ls)"` is rarely what you want, while `now="$(date +%F)"` is a typical use. Do not use it where a glob works, because `for f in $(ls)` is a bug. Avoid it for capturing a pipeline that produces huge output.

```bash
flags=$(grep -m1 '^flags' /proc/cpuinfo | cut -d: -f2)
gpus=$(nvidia-smi --query-gpu=name --format=csv,noheader | sort -u | wc -l)
```

#### Temporary files (`mktemp` and `trap`)

A fixed name like `/tmp/out` is a bug, because two runs collide. It is also a security problem, since predictable names in a shared directory can be hijacked with a symlink. Use `mktemp`, which comes from GNU `coreutils`. The script below creates two unique temporary files with the template `XXXXXX` and compares device interrupts (`/proc/interrupts`) over a two-second window. It also registers an `INT` trap, so pressing Ctrl-C does not leave stale `/tmp/im*` files behind.

```bash
#!/bin/sh
TMPFILE1=$(mktemp /tmp/im1.XXXXXX)
TMPFILE2=$(mktemp /tmp/im2.XXXXXX)
trap "rm -f $TMPFILE1 $TMPFILE2; exit 1" INT
cat /proc/interrupts > $TMPFILE1
sleep 2
cat /proc/interrupts > $TMPFILE2
diff $TMPFILE1 $TMPFILE2
rm -f $TMPFILE1 $TMPFILE2
```

When you trap `INT` or `TERM`, you **must** include an explicit `exit` inside the handler, as in `trap "rm -f ...; exit 1" INT`. Without it, the shell cleans up the files and then carries on executing the script right where it left off. In `bash`, an `EXIT` trap cleans up for you. For example, `tmp=$(mktemp); tmpdir=$(mktemp -d /tmp/myjob.XXXXXX); trap 'rm -rf -- "$tmp" "$tmpdir"' EXIT` runs on a normal exit, on `exit 1`, and on a `set -e` failure. No user-space trap can run on `SIGKILL` (`kill -9`), though.

### 7. Parameter expansion, functions, grouping and subshells

In simple words, this section is about the tools that turn a pile of commands into a small program. You get string handling that stays inside bash, functions with their own scope, and two ways to group commands that differ in a way that matters.

### 8. Making scripts safe: strict mode, traps, locks, retries

![Safe script](/img/tr/linux-12/01-safe-script.jpg)

*Figure 1.9.1. An annotated production script skeleton and the failure each line prevents.*

In simple words, this section is about the habits that make a script complain at the first sign of trouble, while it still knows which line went wrong.

Picture the page at 3 a.m. A nightly job stopped halfway through, left a half-written file in place, and still reported success. Nobody noticed until a user asked why a week of results was missing. The habits in this section stop that from happening.

#### Strict mode, and its traps

Most production scripts open with the same few lines. They turn on the switches that make bash fail on purpose.

```bash
set -euo pipefail
IFS=$'\n\t'          # optional: split only on newline and tab, not spaces
```

Each switch has a trade-off. The table lists what each one does and where it bites you.

| Option | Effect | Caveat |
|---|---|---|
| `set -e` (`errexit`) | Exit when a command fails | Not applied inside `if`/`while` conditions, in the left side of `&&`/`\|\|`, or when the command is part of a `!` negation. In functions called from those contexts it is suppressed entirely. Commands like `grep` that return 1 "normally" abort the script. `((i++))` returns 1 when `i` was 0. Do not rely on it as your only error handling. |
| `set -u` (`nounset`) | Using an unset variable is an error | Catches typos (`$dri` instead of `$dir`) and the `rm -rf $dir/*` accident. Use `${var:-}` where emptiness is allowed; `"${arr[@]}"` on an empty array fails in old bash (< 4.4). |
| `set -o pipefail` | A pipeline fails if **any** stage fails (not just the last) | `cmd \| head -1` can report failure because `cmd` got `SIGPIPE`. |
| `set -x` (`xtrace`) | Print each command (with expansion) before running it | The debugging switch; set `PS4='+ ${BASH_SOURCE}:${LINENO}: '` to see locations. Beware that secrets in arguments are printed. |

Handle expected failures explicitly, because strict mode cannot know which failures you meant to allow. Write `if ! grep -q pattern file; then ...` when a non-match is normal. Use `grep -q x f || true` to ignore a failure you expect. Or write `cmd || { echo "cmd failed" >&2; exit 1; }` when a failure should stop the script with a message. To debug one section only, wrap it in `set -x; ...; set +x`. Many experienced engineers treat `set -e` as a safety net rather than a design, and they check the commands that matter.

The most important idea here is to **fail loudly and early**. Validate arguments and prerequisites at the top of the script, using `command -v` and `[ -r "$cfg" ]`. Refuse to run when a variable is empty. Then exit non-zero with a message to stderr. A script that returns 0 after silently doing nothing is worse than one that crashes, because nobody goes looking for a problem that reports success.

#### Cleanup with `trap`

A **trap** is a handler that the shell runs when something happens, such as the script ending or receiving a signal. Put all your cleanup in one trap, so it runs on every exit path.

```bash
workdir=$(mktemp -d)
cleanup() { rm -rf -- "$workdir"; }
trap cleanup EXIT                         # always: normal, error, or exit-from-signal
trap 'echo "interrupted" >&2; exit 130' INT
trap 'echo "terminated" >&2; exit 143' TERM
```

Two more traps are useful. `trap 'echo "error on line $LINENO" >&2' ERR` reports where a failure happened. It needs `set -E` or `errtrace` to apply inside functions. `RETURN` and `DEBUG` help with tracing. The processes and signals lesson earlier in this book covers signals and traps in depth. The main point here is to put **cleanup in one place**. If you need the trap to fire promptly, run long-lived commands in the background and use `wait`.

#### Locking: only one copy at a time

A **lock** is a marker that says a job is already running. Scripts run by `cron` or by timers can overlap, so a lock is how the second copy knows to stop. `flock` gives you a reliable advisory lock, and the kernel releases it when the process dies.

```bash
exec 9>/var/lock/mytool.lock
flock -n 9 || { echo "already running" >&2; exit 0; }
# ... work; the lock is held until the script exits ...
```

In this block, `exec 9>` opens the lock file on a numbered file descriptor. `flock -n 9` tries to take the lock without waiting. If another copy holds it, the command fails at once, and the script exits.

You can also wrap a whole command, as in `flock -n /var/lock/mytool.lock mytool`. Avoid hand-made lock files such as `[ -e lock ] || touch lock`. They race with each other, and they stay behind after a crash. A second option, `mkdir lockdir`, is atomic and is sometimes used for portability.

#### Retries and timeouts

External commands fail transiently. A package mirror, a metadata service or a flaky NFS server can each fail for a moment. A retry helper handles those cases.

```bash
retry() {                       # usage: retry 5 2 cmd args...   (attempts, initial delay)
  local attempts=$1 delay=$2; shift 2
  local n=1
  until "$@"; do
    if (( n >= attempts )); then echo "failed after $n attempts: $*" >&2; return 1; fi
    echo "attempt $n failed; retrying in ${delay}s" >&2
    sleep "$delay"; (( n++, delay *= 2 ))
  done
}
retry 5 2 curl -fsS https://example.com/file -o /tmp/file
timeout 30 ssh -o ConnectTimeout=5 -o BatchMode=yes node01 true      # never hang forever
```

Always put a timeout on anything that can block. Use `timeout 60 cmd`, `ssh -o ConnectTimeout=5 -o BatchMode=yes` (which skips password prompts) and `curl --max-time 20`. Exponential backoff with a cap, plus a total deadline, keeps retries from turning into a thundering herd. Backoff means each wait is longer than the last one. A cap stops the wait from growing without limit, and a deadline stops the whole retry loop after a fixed time.

### 10. Common mistakes, collected

In simple words, this list is the set of mistakes that almost every engineer has made at least once. Read it before a release, and check your script against it line by line.

Every engineer has written most of these at least once, and the list is short enough to read before a release. As you go, match each item against a script you have already written. Then check the next script you plan to run in production, line by line, against the same list.

1. **Unquoted variables**, as in `rm $f`, `[ $x = y ]` or `for i in $list`. Quote them.
2. **Spaces missing around `[`, `]`, `=`**, as in `[$x = y]` or `x = 1`. `[` is a command, and an assignment takes no spaces.
3. **Using `||` or `&&` inside `[ ]`**, or using `-o` and `-a` carelessly.
4. **Numeric comparison with `=` or `>`.** Use `-eq`, `-gt` or `(())` instead.
5. **`cd dir` without checking.** The following `rm` then runs in the wrong place. Write `cd "$dir" || exit 1`.
6. **Parsing `ls`**, or looping over `$(find ...)`. Use globs, `find -print0` and `xargs -0`.
7. **`cat file | while read` and then expecting variables afterwards.** The loop ran in a subshell. Use `while ...; done < file` or `< <(cmd)`.
8. **Expecting `$?` to survive after another command intervenes.**
9. **`echo` with data** that may start with `-` or contain backslashes. Use `printf '%s\n'`.
10. **Wrong line endings** (`\r\n` from Windows) produce `bad interpreter: /bin/bash^M`. Run `dos2unix` or `sed -i 's/\r$//'`. A BOM at the start of the file also defeats the shebang.
11. **`#!/bin/sh` with bashisms** that fail on Debian and Ubuntu, where `/bin/sh` is dash.
12. **Relying on the caller's environment**, such as `PATH`, locale, `HOME` or the current directory. `cron`, `systemd`, non-interactive `sshd` sessions and Slurm prologs run with minimal environments. Set `PATH` explicitly, use absolute paths for critical tools, and run `cd "$(dirname "$0")"` or compute `script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)`.
13. **Locale-dependent output** from `sort`, `date` and error messages. Set `LC_ALL=C` for scripts that parse text.
14. **Time-of-check and time-of-use races** with temp files and predictable names. Use `mktemp`.
15. **Over-trusting `set -e`** (section 8).
16. **Unescaped special characters** in `sed` or `grep` patterns built from variables. Use `grep -F` for fixed strings.
17. **Putting secrets on command lines**, where they show up in `ps` and `/proc/PID/cmdline`, or in `set -x` logs. Pass them through files with mode 600, or through the environment of the child only.
18. **Forgetting that `ssh` reads standard input** inside `while read` loops, where it eats the rest of your list. Use `ssh -n`, or `< /dev/null`.
19. **Changing a running script file.** Bash reads scripts incrementally, so edits can corrupt a running execution. Write a new file and `mv` it over the old one.
20. **Long pipelines of tiny steps in loops.** Performance is the subject of the next section.

Pick the three items that apply to your scripts today, and fix them first.

### 12. AI-infrastructure patterns

In simple words, this section shows scripts you will meet on real GPU clusters: a container entrypoint, a Slurm job, a node health check, a staged shutdown, a parallel remote run and a cloud first-boot script. Read each one, then adapt it to your site.

Now let us put the pieces together on the systems you will actually run. Each pattern below is a short script that you adapt rather than copy. Read each one, then make it fit your site.

#### Training container entrypoint

The entrypoint should do the minimum setup it needs, and then hand over with `exec`. That makes the real program PID 1, so it receives signals directly. The processes and signals lesson covers that behaviour.

```bash
#!/usr/bin/env bash
set -euo pipefail
: "${MASTER_ADDR:?MASTER_ADDR must be set}"
: "${NODE_RANK:=0}"
export NCCL_DEBUG=${NCCL_DEBUG:-WARN}
ulimit -l unlimited 2>/dev/null || echo "warning: cannot raise memlock" >&2
exec torchrun --nnodes="${NNODES:-1}" --node_rank="$NODE_RANK" \
     --nproc_per_node="${GPUS_PER_NODE:-8}" \
     --rdzv_backend=c10d --rdzv_endpoint="$MASTER_ADDR:29500" \
     train.py "$@"
```

The flags and variable names here are illustrative. Check the `torchrun` and NCCL documentation for your versions.

#### Slurm batch script

A batch script is a shell script with `#SBATCH` comment directives. Pairing `set -euo pipefail` with an explicit environment makes failures visible in the job's exit code.

```bash
#!/bin/bash
#SBATCH --job-name=train --nodes=2 --ntasks-per-node=8 --gres=gpu:8 --time=04:00:00
#SBATCH --output=%x-%j.out
set -euo pipefail
module purge && module load cuda/12.4 nccl                  # environment modules (the modules lesson covers these)
export NCCL_DEBUG=INFO
head_node=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -n1)
srun --export=ALL bash -c 'echo "$(hostname): rank $SLURM_PROCID of $SLURM_NTASKS"'
srun python train.py --master-addr "$head_node" "$@"
```

#### Node health check

Run this before each job, from a Slurm `HealthCheckProgram` or a prolog. The check has one hard rule: it must be fast, and it must never hang. When it fails, it exits non-zero with a reason, and that reason goes into the drain note.

```bash
#!/usr/bin/env bash
set -u
fail() { echo "HEALTH FAIL: $*"; exit 1; }
want=${EXPECT_GPUS:-8}
have=$(timeout 20 nvidia-smi -L 2>/dev/null | wc -l)
[ "$have" -eq "$want" ] || fail "expected $want GPUs, found $have"
timeout 20 nvidia-smi --query-gpu=ecc.errors.uncorrected.volatile.total --format=csv,noheader 2>/dev/null \
  | awk '$1 > 0 {bad=1} END {exit bad}' || fail "uncorrectable ECC errors"
mountpoint -q /mnt/shared || fail "/mnt/shared not mounted"
timeout 5 ls /mnt/shared >/dev/null 2>&1 || fail "/mnt/shared not responding"
[ "$(df --output=pcent /tmp | tail -1 | tr -dc 0-9)" -lt 95 ] || fail "/tmp over 95%"
exit 0
```

Notice three things. Every command that could hang on a failing device or mount has a `timeout`. The expected counts are explicit. The tests are simple, so they are cheap enough to run on every job.

### 13. Deleting safely

In simple words, `rm` cannot ask "are you sure?" inside a script, so the script must check first. A delete should always be narrow, checked and easy to preview.

Deleting is the one thing a script does that cannot be undone. Most of the rules in this chapter exist to stop a delete from going to the wrong place. The safe pattern has four parts. Check that the directory variable is set. Check that it is a real directory and not a dangerous path. Preview the list of files. Then delete, using `--` so that odd names are not read as options.

```bash
safe_clean() {                      # usage: safe_clean DIR   (removes the items inside DIR, never DIR itself)
  local dir=${1:?safe_clean needs a directory}
  [ -d "$dir" ] || { echo "not a directory: $dir" >&2; return 1; }
  case "$dir" in
    /|/bin|/boot|/etc|/home|/lib|/usr|/var|"") echo "refusing to clean $dir" >&2; return 1 ;;
  esac
  find "$dir" -mindepth 1 -maxdepth 1 -mtime +7 -print        # preview first
  if [ -n "${APPLY:-}" ]; then
    find "$dir" -mindepth 1 -maxdepth 1 -mtime +7 -exec rm -rf -- {} +
  fi
}
```

The function prints the list every time, and it deletes only when `APPLY` is set. Run it once without `APPLY` and read the output. Then run it again with `APPLY=1`. The `-mindepth 1` option is what keeps the top directory safe, and `-mtime +7` limits the delete to items older than seven days.

Three habits support this pattern. Use `find` instead of `rm -rf "$dir"/*`, because the glob skips hidden files and fails on very long lists. Remember that `shopt -s nullglob` makes an empty glob vanish instead of passing a literal pattern to `rm`. Keep backups or snapshots before any cleanup that you have not run before.

### 14. Cron and systemd timers

In simple words, cron and systemd timers run your script on a schedule, without a person typing it. They are friendly to scripts only if the script knows that it runs in a bare environment.

#### A cron entry that stays safe

Cron does not stop a second run from starting while the first is still going. So wrap the job in `flock`, send its output to a log, and give it a time limit.

```bash
# crontab -e  (every 5 minutes; a % sign must be escaped as \% in crontab)
*/5 * * * * flock -n /var/lock/sync-ckpt.lock timeout -k 10 240 /usr/local/bin/sync-ckpt.sh >> /var/log/sync-ckpt.log 2>&1
```

Each part has a job. `flock -n` skips the run if the last one is still busy. `timeout -k 10 240` stops the script after four minutes, and sends a kill signal ten seconds later if it ignores the first one. `>> ... 2>&1` keeps both output streams in one log.

### How it fails

In simple words, these are the script failures seen most often, with the cause and the fix for each. Each item starts with a symptom you may see, and ends with the fix that goes with it.

1. A script works interactively and fails under cron, systemd or Slurm. The `PATH` is different, there is no terminal, no `HOME`, a different working directory, and no modules are loaded. Print the environment in the failing context, then set `PATH` and use absolute paths.
2. `rm -rf "$dir/"*` removes the wrong thing. You will see this when `dir` was empty or unset. Use `${dir:?}` and `set -u`, and test before you delete.
3. Quote errors on file names with spaces or leading dashes. Quote every expansion, use `--`, and pair `find -print0` with `xargs -0`.
4. The script keeps going after a failure. There is no `set -e` and no explicit check, or `set -e` is ignored inside a condition or function. Check the commands that matter.
5. A pipeline hides a failure. `cmd1 | cmd2` returns `cmd2`'s status unless `pipefail` is set. Use `pipefail` and `${PIPESTATUS[@]}`.
6. `bad interpreter: ^M`. The file has Windows line endings. Convert it.
7. A bashism under `#!/bin/sh` on Debian or Ubuntu. You see `[[: not found` or `Syntax error: "(" unexpected`.
8. Variables are empty after a `while read` fed by a pipe. The loop ran in a subshell. Use redirection or process substitution.
9. Two cron runs collide. If you see this, add `flock`, so the second run exits.
10. Cleanup does not run. The process was killed with `SIGKILL`, or the trap was not set before the work began. Set traps early, and make leftover temporary data harmless with a periodic reaper for stale work directories.
11. `ssh` in a `while read` loop swallows the input. Use `ssh -n` or `</dev/null`.
12. A script is edited while it runs. You can avoid this by replacing the file atomically with `mv`.
13. Accidental globbing in variables, such as a `*` in a message. Quote the variable.
14. Secrets leak through `ps`, `set -x` logs, shell history or world-readable temp files.
15. The script is slow. Process-per-line loops are the usual cause. Switch to `awk`, builtins, `xargs -P` or Python.
16. Locale surprises, such as `sort` ordering or decimal commas in `printf`. Set `LC_ALL=C`.
17. The script hangs forever on a dead mount, an unreachable node or a prompt. Wrap the call with `timeout`, use `ssh -o BatchMode=yes -o ConnectTimeout=5`, give `read` a `-t` limit, and never read from a terminal in unattended runs.

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, a short list of checks in order, and a fix. Work through the checks before you touch anything.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: a script works by hand and fails in cron

Situation: a health-report script prints a correct line when you run it by hand. Under cron, the report file is empty. The log shows `nvidia-smi: command not found`, and the crontab line looks correct.

What you check first:

1. `crontab -l` to confirm the exact line and its redirect, `>> /var/log/health-report.log 2>&1`.
2. `tail -n 20 /var/log/health-report.log` to read the error that cron captured.
3. `env -i HOME="$HOME" LOGNAME="$USER" PATH=/usr/bin:/bin SHELL=/bin/sh /path/to/health-report.sh` to reproduce the cron environment by hand.
4. A one-time line `env | sort > /var/tmp/cron-env.txt` at the top of the script, run once from cron, to see what cron really sets.

What the output tells you: `command not found` with exit status `127` means the tool is not on cron's short `PATH`. Many tools live in a directory that your login shell adds but cron does not. A `No such file or directory` error on a relative path such as `./config.env` means the working directory is different under cron. If the job never ran at all, read the cron log with `journalctl -u cron` on Ubuntu, or `journalctl -u crond` on the RHEL family.

The fix: set `PATH` near the top of the script, call the tool by its absolute path, and give every config file an absolute path. Repeat the `env -i` test until it passes, then remove the one-time `env` line.

#### Case 2: an unquoted variable deletes the wrong files

Situation: a cleanup script removes old checkpoints from one run directory. A config change left `RUN_ID` empty. The script ran the line `rm -rf $CKPT_DIR/$RUN_ID/*`, and it removed the checkpoints of every run in `/data/ckpt`.

What you check first:

1. `shellcheck cleanup-ckpt.sh`, which flags the `rm` line with `SC2086` (unquoted variable).
2. `bash -x cleanup-ckpt.sh --dry-run` to print each command after expansion.
3. `grep RUN_ID /etc/training/run.env` to see whether the value is empty.
4. `ls -la /data/ckpt` and `ls -la --time-style=full-iso /data/ckpt | head` to see what is left and when it changed.

What the output tells you: a trace line such as `+ rm -rf /data/ckpt//*` shows that an empty variable turned the path into the whole checkpoint root. ShellCheck's `SC2086` on the same line confirms the cause. The listing shows what is gone. Stop further runs first, with `sudo systemctl stop cleanup-ckpt.timer` or by commenting out the cron line, and then check the backups before you do anything else.

The fix: restore the deleted checkpoints from the latest snapshot or replica, then correct the script. Quote every expansion. Add `set -u` and a required-value check such as `: "${RUN_ID:?}"`. Use `"${CKPT_DIR:?}/${RUN_ID:?}"` with a preview before the delete. Run ShellCheck in CI so that the same line cannot come back.

#### Case 3: a script hangs because a timeout is missing

Situation: a fleet-check script loops over 32 GPU nodes. At 09:40 it stopped printing, and it has been silent for 40 minutes. The Slurm job that runs it still holds the nodes.

What you check first:

1. `ps -eo pid,ppid,stat,etime,cmd | grep -E 'ssh|nvidia-smi|fleet' | grep -v grep` to find the stuck child process and how long it has run.
2. `ssh -vvv -o ConnectTimeout=5 -o BatchMode=yes gpu17 true` to test the node that was last printed, and to see where the connection stops.
3. `cat /proc/<pid>/wchan` for the stuck child, to see what the kernel is waiting on.
4. `grep -n 'ssh\|nvidia-smi' fleet-check.sh` to confirm that no call is wrapped in `timeout`.

What the output tells you: if `ssh -vvv` stops at `Connecting to gpu17 port 22`, the node is not answering, and the default connect wait can last minutes. A `Password:` or "Are you sure you want to continue connecting" prompt means the script is waiting for a person. `BatchMode=yes` would have refused that prompt. A process in `D` state is stuck in the kernel, usually on a hung mount or device. Its `wchan` names the kernel wait. A `D` process does not respond to signals until its I/O returns.

The fix: wrap every remote call in `timeout 30`, and add `-n -o ConnectTimeout=5 -o BatchMode=yes` to each `ssh`. Use `timeout -k 5 30` for commands that ignore `SIGTERM`. Give every `read` a `-t` limit. Set a whole-run time limit in the scheduler, such as `TimeoutStartSec` for a systemd unit. For the job that is holding the nodes, confirm that it is yours, then cancel it with `scancel <jobid>`.

#### Case 4: two instances of a job overlap

Situation: a checkpoint-sync job runs every five minutes from cron. It used to take about two minutes. After a storage slowdown it takes seven. Two copies now write the same index file, and the index on the target is corrupted.

What you check first:

1. `pgrep -af sync-ckpt.sh` to list every running copy with its full command line.
2. `ps -o pid,ppid,lstart,etime,cmd -C sync-ckpt.sh` to see the start time and parent of each copy.
3. `tail -n 30 /var/log/sync-ckpt.log` to see whether the lines from two runs are interleaved.
4. `flock -n /var/lock/sync-ckpt.lock -c true; echo $?` to test the lock. A `1` means another process holds it. A `0` means nobody does, so the script has no lock.

What the output tells you: two PIDs with the same command and different `lstart` times mean that the runs overlapped. A `0` from the `flock` test with a copy still running means the script takes no lock at all, so cron's schedule is the only protection, and that protection is gone once a run lasts longer than the interval.

The fix: confirm which copy is writing the index with `ls -l --time-style=full-iso`, then stop the newer copy with `kill <pid>`. Add `exec 9>/var/lock/sync-ckpt.lock` and `flock -n 9 || exit 0` to the script, and wrap the cron line in `flock -n` as well. Write the index to a temporary file and `mv` it into place, so a reader never sees half a file. Then check the index against its last good copy, and restore it if needed.

### Checkpoint questions (20)

<details>
<summary>1. What must be true of a file for the kernel to execute it directly as a script, and what happens if there is a UTF-8 BOM, blank line, or CRLF before `#!`?</summary>

The file needs both the read and execute permission bits (`chmod u+rx`). Its first two bytes must be `#!`, followed by the interpreter path. A blank line or a UTF-8 BOM before `#!` stops the kernel from recognizing it. With Windows CRLF line endings, each `\r` (shown as `^M`) gets attached to the interpreter path, and you see `bad interpreter: No such file or directory`.
</details>

<details>
<summary>2. What is the difference between `./script.sh`, `source script.sh` (`. script.sh`), and `exec ./script.sh`?</summary>

Suppose you run `./script.sh`. It forks a child process, so any variable or directory change you make disappears when the child exits. `source script.sh` (or `. script.sh`) runs the commands inside your current shell, so the assignments stay. `exec ./script.sh` replaces the current shell with the script through `execve`, and it never returns.
</details>

<details>
<summary>4. List the six shell expansion stages in order and explain why `grep r.*t /etc/passwd` can silently search the wrong files.</summary>

The six stages run in this order: (1) brace expansion, (2) tilde expansion, (3) parameter, arithmetic and command substitution, (4) word splitting on `IFS`, (5) pathname expansion, or globbing, and (6) quote removal. Say the directory holds `r.input` and `r.output`. At stage 5, the unquoted `r.*t` expands to `grep r.input r.output /etc/passwd`. So `grep` searches the wrong files, and nothing reports an error.
</details>

<details>
<summary>5. Why does `echo $100` print `00`, and how do single quotes (`'...'`) and double quotes (`"..."`) differ?</summary>

The shell reads `$100` as `$1`, which is empty, followed by the literal `00`. Single quotes keep every character literal, so `'$100'` prints `$100`. To embed a single quote, use `'isn'\''t'`. Double quotes still expand `$`, backticks and `\`, so `"${1}00"` is the form to use when you want `$1` followed by `00`. Double quotes also suppress word splitting and globbing.
</details>

<details>
<summary>7. What does `if` actually test in shell, and why do `[$x = y]` and `[ $x = y ]` both fail?</summary>

`if` runs a command and branches on its exit status. `0` is true and non-zero is false. `[` is a real command, a synonym for `test`, and it needs a space after `[` and before `]`. Without that space, `[$x` is looked up as a command name. Unquoted `[ $x = y ]` becomes `[ = y ]` when `x` is empty or unset, which is a syntax error.
</details>

<details>
<summary>9. Why does `cat input.txt | while IFS= read -r line; do count=$((count+1)); done` leave `count=0` after the loop?</summary>

In bash, each stage of a pipeline runs in its own child subshell. So the increment of `count` happens only on the subshell's copy, and the parent's `count` stays 0. You can avoid this by redirecting input into the loop, as in `while IFS= read -r line; do ...; done < input.txt`, or use `< <(cmd)`.
</details>

<details>
<summary>16. What does `set -euo pipefail` enable, and what are four contexts where `set -e` is silently ignored?</summary>

`-e` exits when a command returns non-zero. `-u` raises an error on unset variables. `-o pipefail` fails a pipeline if any stage fails. `set -e` is silently ignored in four places: (1) inside `if`, `elif`, `while` or `until` conditions, (2) on the left side of `&&` or `||`, (3) on commands inverted with `!`, and (4) inside any function called from one of those contexts.
</details>

<details>
<summary>17. Why does a non-matching `grep` abort a script under `set -euo pipefail`, and how do you handle it cleanly?</summary>

`grep` exits with status `1` when no lines match, and with `2` on real file or syntax errors. Under `set -e`, a bare `grep` with no match aborts the script. If you put it inside an `if grep -q pat file; then ...` test, or append `|| true`, the script carries on.
</details>

<details>
<summary>19. How does `flock -n` prevent overlapping cron jobs better than checking `[ -e /tmp/job.lock ]`?</summary>

A check like `[ -e /tmp/job.lock ] || touch /tmp/job.lock` has a race window between the test and the creation. It also leaves a stale lock file behind after a crash or a `SIGKILL`. By contrast, `exec 9>/var/lock/job.lock && flock -n 9` takes a kernel-level lock on a file descriptor. The kernel releases it as soon as the process ends, for any reason.
</details>
