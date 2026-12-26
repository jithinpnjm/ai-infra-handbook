---
id: "tr-py-04"
title: "Scripting for Operations"
sidebar_label: "4. Scripting for operations"
sidebar_position: 4
description: "argparse, subprocess, pathlib, logging, environment variables, exit codes, retries with backoff, timeouts and HTTP with urllib, using only the standard library, with runnable examples and practice problems."
---

# Scripting for Operations

Your team has a runbook with eleven steps for draining a node. Every on-call engineer follows it by hand and every few weeks somebody skips step seven. You decide to turn it into a script. The script must take the node name as an argument, run commands, stop when one fails, log what it did, retry the flaky step, and exit with a code that the pipeline understands. Each of those features has a standard library tool. This chapter walks through them one by one and then joins them.

Every example uses only the standard library, which is what you should expect in an interview and on a fresh server where you cannot install packages.

## What makes a script operational

A script you run once on your laptop and a script that runs from cron at 03:00 are different animals. An operational script should be:

- Clear about input: arguments and environment variables, with help text.
- Safe to run twice. This property is called idempotent. Running it again leaves the system in the same state.
- Loud on failure: a non-zero exit code and a clear message.
- Quiet on success, or at least neat.
- Time-limited: no step may hang forever.
- Observable: it logs what it did, with timestamps.

Keep these six in mind as you read. The chapter's tools line up with them.

## The script skeleton

```python
#!/usr/bin/env python3
"""Drain a node: example operational script."""
import argparse
import logging
import sys

log = logging.getLogger("drain")

def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(levelname)s %(message)s")
    log.info("starting on node %s dry_run=%s", args.node, args.dry_run)
    return 0

def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("node")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)

if __name__ == "__main__":
    sys.exit(main())
```

Notice `main(argv=None)`. It lets a test call `main(["node1", "--dry-run"])` without touching the real command line. Returning an integer and passing it to `sys.exit` keeps exit handling in one place. The first line, `#!/usr/bin/env python3`, is the shebang. With `chmod +x`, you can run the file directly.

## argparse: command-line arguments

![argparse: building a command-line tool](/img/tr/py-04/01-argparse.jpg)

*Figure 4.1. From command line to parsed arguments, subcommands, help and exit codes.*

`sys.argv` is the raw list of words the user typed. The first item is the script name. You could read it by hand, but `argparse` does the hard parts: types, defaults, help text, and clear error messages.

```python
import argparse

def build_parser():
    p = argparse.ArgumentParser(prog="checker", description="Check hosts.")
    p.add_argument("hosts", nargs="+", help="one or more host names")
    p.add_argument("-p", "--port", type=int, default=443, help="port (default 443)")
    p.add_argument("--timeout", type=float, default=2.0)
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--mode", choices=["fast", "full"], default="fast")
    return p

parser = build_parser()
args = parser.parse_args(["web1", "web2", "-p", "8443", "-v"])
print(args.hosts, args.port, args.timeout, args.verbose, args.mode)
# ['web1', 'web2'] 8443 2.0 True fast
```

Terms:

- A positional argument has no dashes, and its position matters. `hosts` above.
- An option starts with dashes. `--port` is the long form and `-p` the short form.
- `action="store_true"` makes a flag. Present means `True`, absent means `False`.
- `type=int` converts the text. If it cannot, argparse prints an error and exits with code 2.
- `nargs="+"` means one or more values. `"*"` means zero or more.
- `choices` restricts the allowed values.

Dashes in an option name turn into underscores in the result: `--dry-run` becomes `args.dry_run`.

Subcommands, like `git commit` and `git push`, use `add_subparsers`.

```python
p = argparse.ArgumentParser(prog="ops")
sub = p.add_subparsers(dest="cmd", required=True)
drain = sub.add_parser("drain")
drain.add_argument("node")
check = sub.add_parser("check")
check.add_argument("--all", action="store_true")

print(p.parse_args(["drain", "node7"]))   # Namespace(cmd='drain', node='node7')
```

Passing a list to `parse_args` is how you test. With no argument it reads `sys.argv`.

## Environment variables

Environment variables carry settings and secrets into a process: `HOME`, `PATH`, `API_TOKEN`. In Python they live in `os.environ`, which behaves like a dict of strings.

```python
import os

os.environ["DEMO_REGION"] = "eu-north"          # set for this process and its children
print(os.environ.get("DEMO_REGION"))            # eu-north
print(os.environ.get("MISSING", "default"))     # default
print(os.getenv("MISSING_TOO") is None)         # True

retries = int(os.environ.get("RETRIES", "3"))   # values are always strings
debug = os.environ.get("DEBUG", "").lower() in {"1", "true", "yes"}
print(retries, debug)

token = os.environ.get("API_TOKEN")
if not token:
    print("API_TOKEN is not set")               # fail early with a clear message
```

Good habits:

- Read all configuration once near the start, then pass values around. Do not scatter `os.environ` through the code.
- Convert types explicitly. An environment value is always text.
- Prefer environment variables or files over command-line arguments for secrets. Arguments show up in `ps` output.
- Never print a secret into a log.
- A common priority order is command-line option, then environment, then config file, then default.

A child process inherits a copy of the environment. Changing `os.environ` in the child does not change the parent's.

## subprocess: running other programs

![subprocess: running other programs](/img/tr/py-04/02-subprocess.jpg)

*Figure 4.2. subprocess.run options, results, errors and the shell=True risk.*

Operations scripts spend much time running other tools: `kubectl`, `systemctl`, `df`, `ping`. The `subprocess` module starts a child process. Use `subprocess.run`.

```python
import subprocess, sys

result = subprocess.run(
    [sys.executable, "-c", "print('hello'); import sys; sys.exit(3)"],
    capture_output=True,
    text=True,
    timeout=10,
)
print(result.returncode)    # 3
print(result.stdout)        # hello
print(repr(result.stderr))  # ''
```

Understand each argument.

- The command is a list of words, not one string. `["ls", "-l", "/tmp"]`. This avoids the shell, so spaces and special characters in arguments cannot cause trouble.
- `capture_output=True` collects stdout and stderr instead of printing them.
- `text=True` decodes bytes into strings.
- `timeout=10` kills the child after ten seconds and raises `subprocess.TimeoutExpired`. Always set a timeout on anything that talks to the network.
- `check=True` raises `subprocess.CalledProcessError` when the exit code is not zero.

```python
try:
    subprocess.run([sys.executable, "-c", "raise SystemExit(2)"], check=True)
except subprocess.CalledProcessError as exc:
    print("command failed with code", exc.returncode)

try:
    subprocess.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.5)
except subprocess.TimeoutExpired:
    print("timed out")

try:
    subprocess.run(["definitely-not-a-command"])
except FileNotFoundError:
    print("program not found")
```

### Shell versus no shell

`shell=True` passes a single string to a shell, so pipes and wildcards work. It also opens the door to command injection. If the string includes input from a user, an attacker can add `; rm -rf /`. In an interview, say: "I pass a list and keep `shell=False`. If I need a pipe, I connect two processes or do the filtering in Python." Here is a pipe done safely.

```python
ps = subprocess.run(["printf", "b\\na\\nb\\n"], capture_output=True, text=True)
sorted_unique = subprocess.run(["sort", "-u"], input=ps.stdout, capture_output=True, text=True)
print(sorted_unique.stdout.split())    # ['a', 'b']
```

The `input=` argument feeds text to the child's standard input. If you must show a command to a human, quote it with `shlex.join`. To split a string into words the way a shell would, use `shlex.split`.

### Streaming output

`run` waits for the end. For a long-running command whose output you want line by line, use `Popen`.

```python
with subprocess.Popen(
    [sys.executable, "-u", "-c", "for i in range(3): print('step', i)"],
    stdout=subprocess.PIPE, text=True,
) as proc:
    for line in proc.stdout:
        print("got:", line.strip())
    print("exit", proc.wait())
```

Avoid reading stdout and stderr separately from two `PIPE`s in one thread. If one buffer fills while you read the other, both processes freeze, a deadlock. `run` with `capture_output=True` handles this for you.

## Exit codes

Every process ends with an exit code, a number from 0 to 255. By long convention:

| Code | Common meaning |
| --- | --- |
| 0 | success |
| 1 | general error |
| 2 | wrong command-line usage (argparse uses this) |
| 126 | found but not executable |
| 127 | command not found |
| 128 + n | killed by signal n. 137 is SIGKILL, 143 is SIGTERM |

The shell stores the last code in `$?`. CI systems, cron wrappers, systemd and Kubernetes Jobs all decide success or failure from it. A script that prints "FAILED" and then exits 0 looks like a success to every tool around it. That is a real operations bug.

```python
import sys

def run_checks():
    failures = []
    # ... fill with names of failed checks ...
    return failures

def main():
    failed = run_checks()
    if failed:
        print("failed:", ", ".join(failed), file=sys.stderr)
        return 1
    print("all good")
    return 0

# sys.exit(main())
```

Print errors to stderr with `file=sys.stderr`. That keeps stdout clean for data that another program may read from a pipe. `sys.exit("message")` prints the message to stderr and exits with code 1.

## Logging

`print` is for output a person reads. The `logging` module is for records of what the program did, with level, time and source. It lets you turn detail up or down without editing code.

Levels, from least to most severe: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`.

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("deploy")

log.debug("not shown at INFO level")
log.info("rolling out %s to %d hosts", "api-v2", 5)
log.warning("host %s is slow", "web3")
try:
    1 / 0
except ZeroDivisionError:
    log.exception("check failed")      # logs ERROR plus the traceback
```

Points that interviewers like:

- Use `log.info("x=%s", x)` with arguments, not an f-string, so the string is built only if the message is actually emitted.
- `log.exception(...)` inside an `except` block records the full traceback.
- Name loggers with `logging.getLogger(__name__)` in modules, and configure handlers once in `main`.
- Logs go to stderr by default, which keeps stdout free for results.
- In production, structured logs, one JSON object per line, are easier to search. A small custom `Formatter` that returns `json.dumps({...})` does this.
- Never log passwords, tokens or full request bodies.

## Files and folders with pathlib

Chapter 3 covered files. For operations scripts, these `Path` tools matter most.

```python
from pathlib import Path
import os, tempfile, shutil, time

root = Path(tempfile.mkdtemp())
(root / "logs").mkdir(parents=True, exist_ok=True)       # no error if present
(root / "logs" / "a.log").write_text("hello\n")
(root / "logs" / "b.log").write_text("world\n")

for p in sorted(root.rglob("*.log")):
    print(p.relative_to(root), p.stat().st_size, "bytes")

old = time.time() - 3 * 86400
os.utime(root / "logs" / "a.log", (old, old))             # pretend it is 3 days old
stale = [p.name for p in (root / "logs").iterdir() if p.stat().st_mtime < time.time() - 86400]
print(stale)                                              # ['a.log']

shutil.copy(root / "logs" / "b.log", root / "b.copy")
shutil.rmtree(root)                                       # remove a tree, with care
```

Take extra care with deletion. Print what you would delete first, and offer a `--dry-run` flag. Resolve paths with `Path.resolve()` and check that they sit under the expected directory before you remove anything.

`shutil.disk_usage("/")` gives total, used and free bytes, which is handy for a disk check:

```python
import shutil
usage = shutil.disk_usage("/")
percent = usage.used / usage.total * 100
print(f"disk {percent:.0f}% used")
```

## Retries, backoff and timeouts

![Retries, backoff and timeouts](/img/tr/py-04/03-retries.jpg)

*Figure 4.3. When to retry, exponential backoff with jitter and per-attempt timeouts.*

Networks fail in short bursts. A request that fails now may work in a second. A retry loop makes a script resilient, but only if it is done well.

Basic ideas:

- A timeout is the longest you will wait for one attempt. Without one, a hung connection stops your script forever.
- Retry only errors that are temporary: timeouts, connection resets, HTTP 429 and 5xx. Never retry a 400 or 404, since the same request will fail again.
- Wait between attempts. Waiting longer each time is called exponential backoff: 1 second, 2, 4, 8 and so on.
- Add jitter, a bit of randomness. If a thousand clients all retry at exactly 2 seconds, they hit the server together again. Jitter spreads them out.
- Cap the number of attempts and the maximum wait. Then fail loudly.
- Retry only idempotent actions. Retrying "charge the card" without a safeguard can charge twice.

```python
import random, time

def retry(fn, attempts=5, base=0.5, cap=8.0, retry_on=(Exception,), sleep=time.sleep):
    """Call fn(). On failure wait base*2**n with jitter. Raise after the last attempt."""
    for n in range(attempts):
        try:
            return fn()
        except retry_on as exc:
            if n == attempts - 1:
                raise
            delay = min(cap, base * 2 ** n)
            delay = random.uniform(0, delay)          # "full jitter"
            print(f"attempt {n + 1} failed ({exc}); waiting {delay:.2f}s")
            sleep(delay)

state = {"calls": 0}
def flaky():
    state["calls"] += 1
    if state["calls"] < 3:
        raise ConnectionError("temporary")
    return "ok"

print(retry(flaky, base=0.01, retry_on=(ConnectionError,)))
```

Passing `sleep` as a parameter lets a test use a fake sleep, so tests run instantly. Passing `retry_on` lets the caller choose which errors count as temporary.

A neat way to reuse this is a decorator, which chapter 5 explains. For now, notice the shape. The function is generic and the policy is explicit.

### Deadlines versus attempts

Sometimes you have a total time budget, such as "give up after 60 seconds." Use `time.monotonic()`, a clock that never jumps backwards when the system time is adjusted.

```python
def wait_until(check, deadline_s=5.0, interval=0.1):
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(interval)
    return False

t0 = time.monotonic()
print(wait_until(lambda: time.monotonic() - t0 > 0.3, deadline_s=2))   # True
```

This pattern, polling until a condition is true or time runs out, appears in nearly every deploy script: wait for a pod to be ready, wait for a port to open.

## HTTP without requests: urllib

The popular `requests` library is not in the standard library. The standard tool is `urllib.request`. It is a little more verbose, but it works anywhere.

```python
import json
import urllib.request
import urllib.error

def get_json(url, timeout=5):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ops-script/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body)
    except urllib.error.HTTPError as exc:       # server answered with 4xx or 5xx
        return exc.code, None
    except urllib.error.URLError as exc:        # DNS failure, refused, timeout
        raise ConnectionError(f"cannot reach {url}: {exc.reason}") from exc
```

Key facts:

- `urlopen` raises `HTTPError` for 4xx and 5xx responses, unlike `requests`. `HTTPError` is a subclass of `URLError`, so catch it first.
- Always pass `timeout`. The default is no timeout.
- Responses are bytes. Decode them.
- To POST JSON, pass `data=json.dumps(payload).encode()` and `headers={"Content-Type": "application/json"}`, with `method="POST"`.
- Build query strings with `urllib.parse.urlencode`, not by gluing strings.

You can practise without any internet. Start a tiny local server in a thread and call it.

```python
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            body = b'{"status": "ok"}'
            self.send_response(200)
        else:
            body = b'{"error": "nope"}'
            self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass                                   # keep the console quiet

server = HTTPServer(("127.0.0.1", 0), Handler)   # port 0 means "any free port"
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

print(get_json(f"http://127.0.0.1:{port}/health"))   # (200, {'status': 'ok'})
print(get_json(f"http://127.0.0.1:{port}/missing"))  # (404, None)
server.shutdown()
```

A health check script then combines everything: argparse for the URL, `get_json` with retry, logging for progress, and an exit code that reflects the result.

## Signals and cleanup, briefly

When someone presses Ctrl-C, Python raises `KeyboardInterrupt`. When systemd or Kubernetes stops a service it sends SIGTERM, which by default ends the process at once. For a script that holds a lock or a temporary file, register a handler.

```python
import signal

stopping = False
def on_term(signum, frame):
    global stopping
    stopping = True

signal.signal(signal.SIGTERM, on_term)
# main loop: while not stopping: do_work()
```

Set a flag, finish the current step, clean up and exit. Do not do heavy work inside the handler. Use `try/finally` for cleanup that must always run.

## Putting it together

A realistic mini tool: check that a list of URLs is healthy, retry flaky ones, log, and exit non-zero when any stays down.

```python
import logging

def check_all(urls, fetch, attempts=3):
    log = logging.getLogger("check")
    failed = []
    for url in urls:
        try:
            status = retry(lambda: fetch(url), attempts=attempts, base=0.01,
                           retry_on=(ConnectionError,))
        except ConnectionError:
            log.error("%s unreachable", url)
            failed.append(url)
            continue
        if status >= 500:
            log.error("%s returned %s", url, status)
            failed.append(url)
        else:
            log.info("%s ok (%s)", url, status)
    return failed

def fake_fetch(url):
    if "down" in url:
        raise ConnectionError("refused")
    return 503 if "sick" in url else 200

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
bad = check_all(["http://a/ok", "http://b/sick", "http://c/down"], fake_fetch)
print("exit code would be", 1 if bad else 0)
```

Passing `fetch` as a parameter keeps the logic testable without a network. That separation is exactly what a strong candidate shows.

## Common mistakes

1. Using `shell=True` with user input. This is command injection.
2. Forgetting `timeout` on subprocess and HTTP calls, so a hung peer hangs you.
3. Ignoring the exit code of a child, or exiting 0 after a failure.
4. Retrying everything, including errors that will never succeed, or retrying with no wait and no cap.
5. No jitter, so all clients retry in step.
6. Retrying non-idempotent actions.
7. Reading secrets from command-line arguments, where `ps` shows them.
8. Printing errors to stdout, which pollutes pipelines.
9. Using f-strings in every log call, or using `print` instead of `logging` in long-running tools.
10. Catching a broad `Exception` around a whole script and continuing as if nothing happened.
11. Deleting files without a dry run or without checking the path.
12. Using `time.time()` to measure elapsed time. It can jump. Use `time.monotonic()`.
13. Treating `urllib` like `requests` and forgetting that 4xx and 5xx raise `HTTPError`.
14. Reading environment variables as numbers without converting the string.

## What interviewers look for

- You use `argparse` and return an integer from `main`.
- You pass a command as a list, set `timeout`, capture output and check the return code.
- You can explain why `shell=True` is risky.
- You write a retry with backoff, jitter, a cap and a list of retryable errors, and you say that the action must be idempotent.
- You separate policy from mechanism: the retry function does not know about HTTP.
- You log with levels and never log secrets.
- You choose exit codes on purpose and print errors to stderr.
- You make code testable by passing functions in, such as `sleep` or `fetch`.
- You mention graceful shutdown on SIGTERM.

## Practice problems

### Problem 1: A safe command runner

Write `run(cmd, timeout)` that returns a tuple `(ok, output)`. It must never raise. A non-zero exit, a timeout, or a missing program all return `ok=False` with a short message.

```python
import subprocess, sys

def run(cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    except FileNotFoundError:
        return False, f"not found: {cmd[0]}"
    if r.returncode != 0:
        return False, f"exit {r.returncode}: {r.stderr.strip()}"
    return True, r.stdout.strip()

print(run([sys.executable, "-c", "print('hi')"]))
print(run([sys.executable, "-c", "import sys; sys.exit(4)"]))
print(run(["no-such-binary"]))
print(run([sys.executable, "-c", "import time; time.sleep(3)"], timeout=0.3))
```

The three expected failure modes are handled one by one, and the list form avoids the shell.

### Problem 2: Retry decorator

Write a decorator `@retrying(attempts=3)` that retries a function on `ConnectionError`.

```python
import functools, time

def retrying(attempts=3, delay=0.01):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for n in range(attempts):
                try:
                    return fn(*args, **kwargs)
                except ConnectionError:
                    if n == attempts - 1:
                        raise
                    time.sleep(delay * 2 ** n)
        return wrapper
    return decorator

calls = {"n": 0}

@retrying(attempts=4)
def fetch():
    calls["n"] += 1
    if calls["n"] < 3:
        raise ConnectionError("blip")
    return "data"

print(fetch(), calls["n"])    # data 3
```

A decorator that takes arguments needs three layers: the outer takes settings, the middle takes the function, the inner is the wrapper. `functools.wraps` keeps the original name and docstring.

### Problem 3: Config from environment with validation

Read `PORT` (int, 1-65535, default 8080) and `DEBUG` (bool, default false) from an environment mapping. Raise `ValueError` with a clear message when invalid.

```python
def load_config(env):
    raw_port = env.get("PORT", "8080")
    try:
        port = int(raw_port)
    except ValueError:
        raise ValueError(f"PORT must be an integer, got {raw_port!r}") from None
    if not 1 <= port <= 65535:
        raise ValueError(f"PORT out of range: {port}")
    debug = env.get("DEBUG", "false").strip().lower() in {"1", "true", "yes", "on"}
    return {"port": port, "debug": debug}

print(load_config({}))
print(load_config({"PORT": "9000", "DEBUG": "Yes"}))
for bad in ({"PORT": "abc"}, {"PORT": "70000"}):
    try:
        load_config(bad)
    except ValueError as exc:
        print("error:", exc)
```

Taking a mapping instead of reading `os.environ` directly makes the function trivially testable. In real use call `load_config(os.environ)`.

### Problem 4: Wait for a condition with a deadline

Write `wait_for(check, timeout, interval)` that returns `True` when `check()` becomes true and `False` at the deadline. It must not sleep past the deadline.

```python
import time

def wait_for(check, timeout=5.0, interval=0.5):
    end = time.monotonic() + timeout
    while True:
        if check():
            return True
        remaining = end - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(interval, remaining))

start = time.monotonic()
print(wait_for(lambda: time.monotonic() - start > 0.2, timeout=1, interval=0.05))   # True
print(wait_for(lambda: False, timeout=0.2, interval=0.05))                           # False
```

The condition is checked once more right before giving up, and the final sleep is shortened with `min`, so the function respects the deadline.

### Problem 5: Disk usage report with a threshold

Given a mapping of mount point to `(used, total)` bytes, return mounts above a threshold percent, worst first, and the exit code a monitoring check would use (0 fine, 1 warning).

```python
def disk_report(mounts, threshold=80):
    over = []
    for mount, (used, total) in mounts.items():
        if total <= 0:
            continue
        pct = used * 100 / total
        if pct >= threshold:
            over.append((mount, round(pct, 1)))
    over.sort(key=lambda item: -item[1])
    return over, (1 if over else 0)

data = {"/": (50, 100), "/var": (95, 100), "/data": (81, 90), "/tmp": (0, 0)}
print(disk_report(data))    # ([('/var', 95.0), ('/data', 90.0)], 1)
```

Guarding against `total == 0` avoids a division error. Time is O(m log m) for m mounts.

### Problem 6: A tiny CLI you can test

Write a `main(argv)` for a tool `count-errors FILE [--level LEVEL]` that prints how many lines contain the level, exits 0, and exits 2 for a missing file with a message on stderr.

```python
import argparse, sys, os, tempfile

def main(argv=None):
    p = argparse.ArgumentParser(prog="count-errors")
    p.add_argument("file")
    p.add_argument("--level", default="ERROR")
    args = p.parse_args(argv)
    try:
        with open(args.file, encoding="utf-8", errors="replace") as f:
            count = sum(1 for line in f if args.level in line)
    except FileNotFoundError:
        print(f"no such file: {args.file}", file=sys.stderr)
        return 2
    print(count)
    return 0

tmp = os.path.join(tempfile.mkdtemp(), "app.log")
with open(tmp, "w") as f:
    f.write("ERROR a\nINFO b\nERROR c\nWARN d\n")
print(main([tmp]))                      # prints 2, then returns 0
print(main([tmp, "--level", "WARN"]))   # prints 1, then returns 0
print(main(["/no/such/file"]))          # message on stderr, then returns 2
```

The file streams line by line. Because `main` takes `argv` and returns a code, a test can call it directly and check the result, with no subprocess needed.
