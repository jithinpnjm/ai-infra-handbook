---
id: "py-11"
title: "Python 11: Running commands, options and logging"
sidebar_label: "Python 11: Commands, options, logging"
sidebar_position: 11
description: "Run other programs with subprocess, read command-line options with argparse, write proper logs with logging, and combine them into a real command-line tool."
---

# Python 11: Running commands, options and logging

**Time:** about 75 minutes. **You need:** Python 10. **You will build:** a command-line tool with options, logging and a clean exit code.

This is where Python becomes a tool for operations work. Scripts need to **run other programs** (`df`, `kubectl`, `nvidia-smi`), **accept options** from the person using them, and **log** what they did so you can debug at 3 a.m.

## 11.1 Running another program

![subprocess.run starts a separate process and gives back stdout and returncode](./img/py11-subprocess.svg)

*Figure 11.1. Pass the command as a list. Read `stdout` and `returncode` from the result.*

```python
import subprocess

r = subprocess.run(["echo", "hello"], capture_output=True, text=True)
print(repr(r.stdout))
print(r.returncode)
```

```text
'hello\n'
0
```

What each part does:

- `subprocess.run([...])` starts the program and **waits** for it to finish.
- The command is a **list**: the program first, then each argument as its own item. Python passes them directly, with no shell involved.
- `capture_output=True` collects what the program prints, instead of letting it appear on screen.
- `text=True` gives you text (`str`) instead of raw bytes.
- `r.stdout` is what the program printed. `r.returncode` is its **exit code**. By long convention, `0` means success and anything else means failure.

### When the command fails

```python
import subprocess

r = subprocess.run(["ls", "/definitely/not/here"], capture_output=True, text=True)
print(r.returncode != 0)
print("No such file" in r.stderr)

try:
    subprocess.run(["ls", "/definitely/not/here"], capture_output=True, text=True, check=True)
except subprocess.CalledProcessError as e:
    print("failed with code", e.returncode)

try:
    subprocess.run(["no-such-program-xyz"])
except FileNotFoundError:
    print("missing program")
```

```text
True
True
failed with code 1
missing program
```

- By default a failing command does **not** raise an error. You must look at `returncode` yourself.
- `check=True` makes Python raise `CalledProcessError` when the exit code is not 0. This is usually what you want, because a forgotten check hides failures.
- `r.stderr` holds the error output. Programs print problems there.
- If the program itself does not exist, you get `FileNotFoundError`.

### Timeouts

A command that hangs will hang your script too. Always set a timeout for anything that talks to the network or hardware:

```python
import subprocess
import sys

try:
    subprocess.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)
except subprocess.TimeoutExpired:
    print("timed out")
```

```text
timed out
```

(`sys.executable` is the path of the Python that is running your script. Here it starts a second Python that sleeps for 5 seconds.)

### Safety: lists, not shell strings

Do **not** build a command by gluing text together, and avoid `shell=True`:

```python
host = "gpu-01; rm -rf /"          # imagine this came from a file or a user
# BAD:  subprocess.run(f"ping {host}", shell=True)   -> runs the rm command too
# GOOD: subprocess.run(["ping", host])               -> host is just one argument
```

With a list, the weird text is passed as a single argument and cannot start a second command. This one habit prevents a whole class of security problems.

## 11.2 Command-line options with argparse

In chapter 1 you used `sys.argv`. That is fine for one argument, but real tools need named options, defaults, type checks and help text. `argparse` does all of that.

![A command line split into a positional host, an option with a value and a flag](./img/py11-argparse.svg)

*Figure 11.2. `argparse` turns words on the command line into named, typed values.*

```python
import argparse

parser = argparse.ArgumentParser(prog="check.py", description="Check one host")
parser.add_argument("host")
parser.add_argument("--limit", type=float, default=80.0, help="temperature limit in C")
parser.add_argument("--verbose", action="store_true")

a = parser.parse_args(["gpu-01", "--limit", "85", "--verbose"])
print(a.host, a.limit, a.verbose)

a = parser.parse_args(["gpu-02"])
print(a.host, a.limit, a.verbose)
```

```text
gpu-01 85.0 True
gpu-02 80.0 False
```

(In a real script you write `parser.parse_args()` with no list. It then reads `sys.argv` for you. Passing a list here lets us try it without a terminal.)

- `add_argument("host")` is a **positional** argument: required, matched by position.
- `add_argument("--limit", type=float, default=80.0)` is an **option**. `type=float` converts the text for you, and rejects bad input with a clear message.
- `action="store_true"` makes a **flag**: `False` unless the user writes `--verbose`.
- `parse_args` returns an object. You read the values as `a.host`, `a.limit`, `a.verbose`.

You also get help for free. Running `python3 check.py --help` prints:

```text
usage: check.py [-h] [--limit LIMIT] [--verbose] host

Check one host

positional arguments:
  host

options:
  -h, --help     show this help message and exit
  --limit LIMIT  temperature limit in C
  --verbose
```

(Older Python versions print `optional arguments:` instead of `options:`.) If the user types `--limit abc`, argparse prints an error and exits with code 2, so your code never sees bad input.

## 11.3 Logging

`print` is for results. **Logging** is for what the program is doing: progress, warnings, failures. Logs carry a level, a timestamp, and can be redirected to files, without changing your messages.

![The five log levels and a basicConfig example](./img/py11-logging.svg)

*Figure 11.3. Set a level. Anything below it is hidden.*

```python
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
log = logging.getLogger("checker")

log.debug("hidden because level is INFO")
log.info("checking %s", "gpu-01")
log.warning("temp %.1f is high", 86.5)

try:
    1 / 0
except ZeroDivisionError:
    log.exception("math failed")
```

```text
INFO checking gpu-01
WARNING temp 86.5 is high
ERROR math failed
Traceback (most recent call last):
  File "<string>", line 14, in <module>
ZeroDivisionError: division by zero
```

(The traceback's file name and line number depend on how you run the code.)

- `basicConfig(...)` sets up logging once, at the start of the program. `level=logging.INFO` hides `DEBUG` messages. The `format` decides what each line looks like. Add `%(asctime)s` to get timestamps. By default logs go to the error stream (`stderr`). We used `stream=sys.stdout` only so the example prints in the page.
- `log.info("checking %s", "gpu-01")` passes values separately from the message. Logging fills them in only if the message will actually be shown.
- `log.exception(...)` logs an error **and the traceback**. Use it inside `except`.

Use `info` for normal progress, `warning` for "odd but continuing", `error` when an operation failed, and `debug` for details you only want when investigating. Libraries log; the **program** (your `main`) decides where logs go.

## 11.4 Exit codes

A script's exit code is how other tools (shells, CI, cron, Kubernetes) learn whether it worked.

```python
import sys

def main():
    problems = 0
    # ... do the work, count failures ...
    return 1 if problems else 0

if __name__ == "__main__":
    sys.exit(main())
```

`0` means success. Any other number means failure. Use `1` for "the check found a problem" and `2` for "you used me wrongly" (argparse already does that).

## 11.5 Mini-project: a real command-line tool

This example writes `hostcheck.py` to disk and then runs it twice with `subprocess`, the way a user would from a terminal.

```python
import subprocess
import sys
from pathlib import Path

Path("hostcheck.py").write_text('''
import argparse
import logging
import sys

def parse_args(argv):
    p = argparse.ArgumentParser(description="Classify GPU temperatures")
    p.add_argument("readings", nargs="+", help="host=temp pairs, e.g. gpu-01=71.5")
    p.add_argument("--limit", type=float, default=80.0)
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)

def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
        stream=sys.stdout,
    )
    hot = 0
    for item in args.readings:
        host, _, text = item.partition("=")
        try:
            temp = float(text)
        except ValueError:
            logging.error("bad reading %r", item)
            return 2
        logging.debug("parsed %s -> %.1f", host, temp)
        if temp > args.limit:
            logging.warning("%s is hot (%.1f > %.1f)", host, temp, args.limit)
            hot += 1
        else:
            logging.info("%s ok", host)
    return 1 if hot else 0

if __name__ == "__main__":
    sys.exit(main())
''', encoding="utf-8")

def run(*args):
    r = subprocess.run([sys.executable, "hostcheck.py", *args], capture_output=True, text=True)
    print(r.stdout, end="")
    print("exit code:", r.returncode)

run("gpu-01=71.5", "gpu-02=86.0")
print("---")
run("gpu-01=71.5", "--limit", "90", "-v")
print("---")
run("gpu-09=oops")
```

```text
INFO gpu-01 ok
WARNING gpu-02 is hot (86.0 > 80.0)
exit code: 1
---
DEBUG parsed gpu-01 -> 71.5
INFO gpu-01 ok
exit code: 0
---
ERROR bad reading 'gpu-09=oops'
exit code: 2
```

How it works:

1. `nargs="+"` means "one or more values", so the user can pass any number of `host=temp` pairs.
2. `main(argv=None)` takes the argument list as a parameter. That makes the function easy to test, because tests can pass their own list.
3. `-v` raises logging to `DEBUG`, so the extra `parsed ...` line appears only on request.
4. The exit code tells the caller what happened: `0` all fine, `1` something was hot, `2` bad input.
5. The helper `run` starts the tool as a separate process, exactly as a shell or cron job would, and prints what it printed and how it ended.

This shape (parse options, set up logging, do the work in functions, return an exit code) is the template for nearly every operations script you will write.

## 11.6 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| `shell=True` with variable text | Command injection | Pass a list. |
| Ignoring `returncode` | Failures go unnoticed | `check=True`, or test the code. |
| No timeout on a network command | The script hangs forever | `timeout=...` |
| Using `print` for diagnostics | Cannot filter or redirect | Use `logging`. |
| Configuring logging in a library | Surprising output for users | Configure only in `main`. |
| Always exiting with `0` | CI and cron think it worked | Return a non-zero code on failure. |
| Reading `sys.argv` by hand for many options | Messy, no help text | Use `argparse`. |

## 11.7 Practice

1. Use `subprocess.run` to call `python3 --version` (use `sys.executable`) and print the output, stripped.
2. Add a `--count` option (an integer, default 3) to an `argparse` parser, and print what you get for `["--count", "5"]`.
3. Make the logger print `INFO` and above, then log one `info` and one `error` message.
4. Why is `["ping", host]` safer than `f"ping {host}"`?

<details>
<summary>Answers</summary>

1. ```python
   import subprocess, sys
   r = subprocess.run([sys.executable, "--version"], capture_output=True, text=True)
   print((r.stdout or r.stderr).strip())
   ```
   (Very old Python versions print the version on the error stream, so the code checks both.)
2. ```python
   import argparse
   p = argparse.ArgumentParser()
   p.add_argument("--count", type=int, default=3)
   print(p.parse_args(["--count", "5"]).count)
   ```
   This prints `5`.
3. ```python
   import logging
   logging.basicConfig(level=logging.INFO)
   logging.info("starting")
   logging.error("failed")
   ```
4. In the list form each item is a single argument, so text like `x; rm -rf /` cannot start a second command.

</details>

## 11.8 Check yourself

1. What do `capture_output=True` and `text=True` do?
2. What does `check=True` change?
3. What exit code means success?
4. What is the difference between a positional argument and an option?
5. When would you use `log.warning` instead of `log.error`?
6. Why configure logging in `main`, not inside helper modules?

<details>
<summary>Answers</summary>

1. The first collects the program's output. The second returns it as text instead of bytes.
2. A non-zero exit code raises `CalledProcessError` instead of being ignored.
3. `0`.
4. A positional argument is required and matched by position. An option starts with `--`, has a name, and is usually optional.
5. Warning means "odd but I carried on". Error means an operation failed.
6. The program should decide where logs go and how they look. Helpers should only emit messages.

</details>

## 11.9 What you learned

- `subprocess.run([...], capture_output=True, text=True, check=True, timeout=...)` runs other programs safely. Pass a list.
- `argparse` gives you named, typed options and `--help` for free.
- `logging` replaces `print` for diagnostics. Set levels, use `log.exception` inside `except`.
- Exit codes tell other tools whether the script worked.
- The shape of a good tool: parse options, configure logging, work in small functions, return an exit code.

**Next:** Python 12 talks to web APIs and builds a tiny one.
