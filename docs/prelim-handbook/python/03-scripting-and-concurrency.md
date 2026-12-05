---
id: "ph-py-03"
title: "Errors, files, subprocess and scripting"
sidebar_label: "3. Errors, files, subprocess"
sidebar_position: 3
description: "Exceptions, logging, files, subprocess, robust scripts, threads, processes and asyncio."
---

# Errors, files, subprocess and concurrency

## 3.5 Errors, files, text and bytes, subprocess and system scripting

### 1. Exceptions

![Exceptions cheat sheet: try/except/else/finally, hierarchy, chaining, context managers, exit codes, retry, timeouts, partial failure](/img/linux-prelims/py-12-exceptions.jpg)

*Figure: Exceptions: control flow, hierarchy, chaining, cleanup, exit codes, retry with backoff, timeouts and partial failure.*

#### Why exceptions exist

A nightly script has run for a year, and one morning the cleanup step is found to have deleted the wrong directory while reporting success for months. The culprit is a bare `except:` that swallowed a variable-name typo. Nothing failed loudly, so nobody looked.

When something goes badly wrong deep in a plan (the oven breaks in the bake step), there is no point finishing it; control should jump straight to code that handles the problem. An exception is a structured goto: a `try` statement leaves a marker, and a later exception sends Python back to it, abandoning the functions called since. The payoff is simpler code: you do not check a status code after every call, and you catch errors only where you can recover.

#### Exception roles

- **Error handling:** Python raises an exception when it finds an error at run time. Catch it to recover, or let Python stop and print a message.
- **Event notification:** a search routine that raises when nothing is found beats an integer result code that might also be a real answer.
- **Special-case handling:** handle rare conditions once in a handler higher up instead of everywhere; `assert` checks conditions during development.
- **Termination actions:** `finally` (and `with`) guarantee closing work runs whether or not an error happened.
- **Unusual control flow:** Python has no goto or built-in backtracking, but a `raise` can jump out of several nested loops, which `break` cannot.

#### Mechanics

An **exception** is an object representing an error or unusual condition. Raising one unwinds the call stack until a matching handler is found; with none, the program prints a traceback and exits with status 1.

```python
try:
    value = int(text)
    result = 100 / value
except ValueError as exc:                 # specific exception first
    print(f"not a number: {exc}")
except ZeroDivisionError:
    result = float("inf")
except (KeyError, IndexError) as exc:     # multiple types
    raise                                  # bare raise re-raises the current exception with its traceback
else:                                      # runs only if no exception occurred in try
    print("ok", result)
finally:                                   # ALWAYS runs: cleanup
    print("done")
```

Handlers are checked in order using `isinstance`, so put specific ones first. At the root of the built-in family sits `BaseException`, with `Exception` directly under it, where nearly everything you catch lives: `OSError` (with `FileNotFoundError`, `PermissionError`, `TimeoutError`, `ConnectionError`), `ValueError`, `TypeError`, `RuntimeError`, `AttributeError`, `ImportError`, `StopIteration`, and `LookupError` (parent of `KeyError` and `IndexError`). `KeyboardInterrupt` and `SystemExit` derive from `BaseException` on purpose, so `except Exception` does not swallow Ctrl-C or `sys.exit()`.

**Never use a bare `except:`** (it catches `KeyboardInterrupt` and `SystemExit`), and avoid `except Exception: pass`, because silent failure is how data loss hides. Catch the narrowest exceptions you can actually handle and let the rest propagate to a boundary that logs and exits.

The `else` clause keeps the `try` body small: only code that may raise what you catch belongs there. `finally` and `with` both guarantee cleanup; avoid `return` inside `finally`, which swallows exceptions.

Raise with context: `raise ConfigError(f"missing key {key!r} in {path}")`. `raise NewError("...") from exc` sets `__cause__`, making the translation from a low-level to a domain error explicit; without `from`, Python chains implicitly ("During handling of the above exception, another exception occurred"). Use `raise ... from None` when the original is noise.

Handles on an exception: `exc.args`, `str(exc)`, `repr(exc)`, `exc.__traceback__`; 3.11 added `exc.add_note("hint")`. `traceback.format_exc()` returns the traceback as text, and `logging.exception()` (call it in a handler) logs your message with the traceback.

**The `except Exc as var:` scope rule.** `var` lives only inside its `except` block; Python **automatically unbinds it (`del var`) when the block exits**, even if `var` held a value before the `try`. Otherwise the exception's `__traceback__` frames (which hold locals) would point back at the exception, a reference cycle that delays garbage collection. To keep the exception afterwards, assign it to another name inside the handler:

```python
X = 99
try:
    1 / 0
except Exception as X:
    print(X)               # division by zero
    saveit = X             # assign to another name if you need the exception after the block
# Here X is unbound (NameError: name 'X' is not defined), whereas saveit is ZeroDivisionError('division by zero')
```

**Custom exceptions.** Name each after the condition (`NodeUnreachable`) and derive from `Exception` (never a class that does not inherit from `BaseException`). Group related library exceptions under a common superclass: in Learning Python ch. 35, `class NumErr(Exception): pass` is the category, with `Divzero(NumErr)`, `Oflow(NumErr)`, `Uflow(NumErr)`, so `except mathlib.NumErr:` also catches future subclasses without editing the `except` list. Positional arguments to `Exception(...)` are stored in `exc.args` and shown by `str(exc)`; to customise the display override `__str__`, not `__repr__`. Better still, attach explicit attributes and methods: in `parsely.py`, `class FormatError(Exception): def __init__(self, line, file): self.line = line; self.file = file; def logerror(self): ...`.

**Control flow and nested `try` statements.** Python does not undo mutations made before an exception: `L.append('added')` inside a `try` stays in `L` after `except IndexError:` runs. Once an `except` block finishes, execution continues after the whole `try`, not at the line that raised. Python keeps a runtime stack of active `try` handlers (nested across function calls or in the source); on a raise it unwinds to the nearest matching `except`, running **every** enclosing `finally` on the way.

Inside an `except` handler without `as var`, **`sys.exception()`** (3.11+) returns the active exception, and **`sys.exc_info()`** returns `(exc_type, exc_value, exc_traceback)`; `traceback.print_exc(file=...)` and `traceback.format_exc()` build on it.

Two classic bugs show why a bare `except:` is dangerous. In `exiter.py`, `sys.exit(62)` raises `SystemExit` (a `BaseException`), a bare `except:` catches it, and the program prints `Got it` and `Continuing...` instead of terminating. And in `try: x = myditctionary[key] except: x = None`, the typo raises `NameError`, the bare `except:` swallows it, and the typo becomes silent data corruption with no traceback pointing at it.

```python
class OpsError(Exception):
    """Base class for errors in this tool."""
class ConfigError(OpsError): ...
class RemoteError(OpsError):
    def __init__(self, host, status, body=""):
        super().__init__(f"{host}: HTTP {status}")
        self.host, self.status, self.body = host, status, body

def load_config(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    ...
```

**Assertions.** `assert cond, "message"` checks a programmer's assumption (an internal invariant or test condition) and works like `if __debug__: if not cond: raise AssertionError("message")`. Under `python -O`, `__debug__` is `False` and every assert is compiled out, so never use assertions for input validation or security checks.

**Warnings.** `warnings.warn("x is deprecated", DeprecationWarning, stacklevel=2)` reports a deprecation; `stacklevel=2` blames the caller. Control warnings with `-W` flags and filters; tests can turn them into errors.

**Exception groups (3.11).** A script waiting on a rack of hosts can fail several ways at once. `ExceptionGroup("batch failed", [IndexError(), TypeError(1), TypeError(2)])` carries them all, and **`except*`** handles part of a group: `except* IndexError as E:` followed by `except* TypeError as E:` lets one `try` run **multiple** handlers, each `E` bound to a sub-group (`E.exceptions`). Unmatched exceptions continue upward in a new group. `asyncio.TaskGroup` (chapter 3.6) uses this. You cannot mix `except*` with plain `except` in one `try`, and cannot `return`, `break` or `continue` inside an `except*` clause.

**Context managers.** `with` guarantees deterministic teardown for `decimal.localcontext()`, `threading.Lock()`, files and more. List several: `with expr1 as v1, expr2 as v2:`; since 3.10 you can wrap the list in parentheses across lines: `with (open('lines1.txt') as input, open('uppers.txt', 'w') as output):`.

Fluent Python ch. 18 builds a `LookingGlass` class: `__enter__` patches `sys.stdout.write` so printed strings come out reversed and returns `'JABBERWOCKY'` to the `as what` variable; `__exit__(self, exc_type, exc_value, traceback)` restores `sys.stdout.write`, and if `exc_type is ZeroDivisionError` it logs a message and returns `True`, which suppresses the exception (any other value lets it continue).

As a `@contextlib.contextmanager` generator (`@contextmanager def looking_glass():`), wrap the `yield` in `try ... finally:` (`try: yield 'JABBERWOCKY' except ZeroDivisionError: ... finally: sys.stdout.write = original_write`), because an unhandled exception in the `with` body is thrown into the generator at the `yield` via `gen.throw(exc)`, and the restore must not be skippable.

For a dynamic number of context managers (one file per name in a list), use **`contextlib.ExitStack`**: `with ExitStack() as stack: files = [stack.enter_context(open(f)) for f in filenames]`. On exit it unwinds all registered callbacks and managers in LIFO order.

#### Catching exceptions

A server that quits on the first bad index is no use. Wrap the risky call in `try` and catch the exception:

```python
try:
    fetcher(food, 5)
except IndexError:          # handle the error here
    print('got exception')
```

```python
def catcher():
    try:
        fetcher(food, 5)
    except IndexError:
        print('got exception')
    print('continuing')

catcher()
```

This prints `got exception` then `continuing`: the program resumes after the whole `try`, Python cannot return to the failed line, and the functions the error exited lose their variables. The `try` is both the catch point and the resume point. Earlier work stays in place: changes to mutable objects and globals survive the error, which matters when designing a retry.

```python
L, S = [], 'text'

def modder():
    L.append('added')           # change a mutable object
    global S; S = 'changed'     # change a global name
    fetcher(food, 5)            # raise an exception

try:
    modder()
except IndexError:
    print('got exception')

L, S    # (['added'], 'changed')
```

#### Raising exceptions

Signal bad state the way Python does, with `raise`:

```python
try:
    raise IndexError            # trigger the exception ourselves
except IndexError:
    print('got exception')
```

Exceptions you raise are caught like Python's own; uncaught ones reach the default handler, which prints a traceback and stops the program. `assert` is a conditional `raise` used for development sanity checks: `assert 1 < 0, 'Not in this universe!'` raises `AssertionError` with that message. A `raise` can also use `from` to chain exceptions.

#### User-defined exceptions

Built-in names cannot describe every problem. Write a class inheriting from `Exception`; inheritance joins the new name to the family tree so existing handlers still recognise it.

```python
class Combust(Exception): pass      # user-defined exception

def makePizza():
    raise Combust()                 # raise an instance

try:
    makePizza()
except Combust:                     # catch the class name
    print('got exception')
```

Exception classes can build categories, inherit behaviour, hold state and define methods; `except ... as e` hands you the object. A class can control the message shown when nothing catches it:

```python
class Combust(Exception):
    def __str__(self):
        return 'Call the fire department!...'

raise Combust()
```

The default handler prints the traceback, ending with the class name and the text your `__str__` returned.

#### Termination actions with `finally`

Code placed after a call never runs if the call raises:

```python
fetcher(food, 4)
print('after fetch')       # skipped if fetcher raises
```

`try`/`finally` runs the closing step on the way out either way:

```python
try:
    fetcher(food, 4)
finally:
    print('after fetch')
```

```python
def after():
    try:
        fetcher(food, 5)
    finally:
        print('after fetch')
    print('after try?')
```

With a bad index, `after()` prints `after fetch` then the traceback; `after try?` never prints, because Python runs `finally` and then passes the exception up. With a legal index, both lines run. Use `except` when you can recover; use `try`/`finally` to ensure files close and connections end. You can combine `except` and `finally` in one `try`.

`with` is the shorter form for objects that support it; it runs setup and cleanup methods even if the block raises:

```python
with open('pizzarobot.txt', 'w') as file:     # always close the file on exit
    file.write('Catch fire!\n')
```

`try`/`finally` is the more general tool and is often simpler than writing a class when `with` is unsupported.

#### Exceptions and backtracking

Python exceptions do not backtrack: locals of functions called inside a `try` are discarded, while globals and objects keep their changes. You can build backtracking yourself by pairing exceptions with logic that unwinds your assignments. Generators save state and resume, but do not fully backtrack either.

#### Why exceptions save code

Without exceptions, every result is checked by hand:

```c
int run_job(void) {
    if (doFirstThing() == ERROR)
        return ERROR;
    if (doNextThing() == ERROR)
        return ERROR;
    ...
    return doLastThing();
}
```

In Python, wrap a large part of the program in one handler and write only the working steps:

```python
def do_stuff():
    do_first_thing()    # no error checks here,
    do_next_thing()     # so we do not need to detect errors
    ...
    do_last_thing()

if __name__ == '__main__':
    try:
        do_stuff()      # the one place where we check results
    except Exception:
        bad_ending()
    else:
        good_ending()
```

(Use `except Exception:`, not a bare `except:`, which also catches Ctrl-C and `sys.exit()`.) Control jumps straight to the handler on error, the normal path runs no extra checks, and Python finds many errors on its own.

#### Exception idioms

Several common patterns use exceptions as a structured control-flow tool.

#### Breaking out of several loops

`break` exits only the closest loop. A `raise` can leave several nested loops at once, with the `except` clause's exception name taking the place of a goto label. You can only jump out of code wrapped in a `try`, which is a useful limit.

```python
class Exitloop(Exception): pass

try:
    while True:
        while True:
            for i in range(10):
                if i > 3: raise Exitloop    # break exits just one level
                print('loop3: %s' % i)      # raise can exit many
            print('loop2')
        print('loop1')
except Exitloop:
    print('continuing')                     # Or just pass, to move on
print(f'{i=}')                              # Loop variable not undone
```

```
$ python3 breaker.py
loop3: 0
loop3: 1
loop3: 2
loop3: 3
continuing
i=4
```

Changing the `raise` to `break` gives an infinite loop (it leaves only the innermost `for`; keep Ctrl+C ready). `i` keeps its value after the `try`: assignments in a `try` are not undone, while locals of functions a `raise` exits are discarded with the call stack.

#### Exceptions that are signals, not errors

In Python every error is an exception, but not every exception is an error. File read methods return an empty string at end of file, but `input()` raises `EOFError` at end of input, because an empty string from `input()` means a blank line. Unless EOF should stop the script, wrap `input` in a `try` inside a loop:

```python
while True:
    try:
        line = input()             # Read line from stdin
    except EOFError:
        break                      # Exit loop at end-of-file
    else:
        ...process next line here...
```

`sys.exit()` raises `SystemExit`, and Ctrl+C raises `KeyboardInterrupt`. Some built-in exceptions are warnings (some flag deprecated features); see the `warnings` module.

#### Raising to signal a result

User-defined exceptions can signal normal conditions. A search that raises when it finds a match lets the caller read `try`/`except`/`else` like an `if`/`else` on the result, with no status flag:

```python
class Found(Exception): pass

def searcher():
    if …success…:
        raise Found()              # Raise exceptions instead of returning flags
    else:
        return

try:
    searcher()
except Found:                      # Exception if item was found
    …success…
else:                              # else returned: not found
    …failure…
```

It also helps when no sentinel return value is safe (if every object can be a valid result, `None` cannot mean "no result"):

```python
class Failure(Exception): pass

def searcher():
    if …success…:
        return founditem
    else:
        raise Failure()

try:
    item = searcher()
except Failure:
    …not found…
else:
    …use item here…
```

Because Python is dynamically typed and polymorphic, exceptions are generally preferred over sentinel return values here.

#### Closing files and server connections

Release resources whether or not an error happens: servers may need a connection closed, output files need `close` to flush buffers, and input files hold descriptors. CPython closes files on garbage collection, but the timing is unreliable, and a process leaking file descriptors eventually runs out. The general guarantee is `try`/`finally`:

```python
myfile = open('somefile', 'w')
try:
    ...process myfile...
finally:
    myfile.close()
```

A context manager is often easier:

```python
with open('somefile', 'w') as myfile:
    ...process myfile...
```

#### Outer try for debugging

Wrap the whole program, or one call into it, in an outer `try` to replace Python's default top-level handling. `sys.exc_info()` returns a tuple whose first two items are the exception class and instance:

```python
try:
    ...run program...
except:                            # All uncaught exceptions come here
    import sys
    print('uncaught!', sys.exc_info()[0], sys.exc_info()[1])
```

This keeps a program running after an error and is useful for testing; inside a loop it runs more tests without restarting.

#### Running in-process tests

A test driver can import code and run tests in the same process, logging results:

```python
import sys
log = open('testlog', 'a')
from testapi import moreTests, runNextTest, testName

def testdriver():
    while moreTests():
        try:
            runNextTest()
        except:
            print('FAILED', testName(), sys.exc_info()[:2], file=log)
        else:
            print('PASSED', testName(), file=log)

testdriver()
```

The `try` keeps the driver going after one test fails; the `else` runs only on success. This fits imported functions, modules and classes; external programs need status codes or output checks (`os.system`, `os.popen`, which do not usually raise for external errors). `doctest` and PyUnit go further by comparing expected output with actual results.

#### Exception design tips and gotchas

**What to wrap.** Wrap operations that often fail (file opens, socket calls). Some failures should stop the program; in a simple script, a failure that blocks the rest of the work may be best left to kill it, since Python prints a useful message. Cleanup that must run either way belongs in `try`/`finally` or `with`. Wrapping one function call in a single `try` often means less code than wrapping each step inside it. Servers, test runners and GUIs must catch and recover; a one-shot script often need not.

**Catching too much.** An empty `except` catches everything, including an error another `try` elsewhere was waiting for:

```python
def func():
    try:
        ...                        # IndexError is raised in here
    except:
        ...                        # But everything comes here and dies!

try:
    func()
except IndexError:                 # Exception should be processed here
    ...
```

It also catches events you never meant to touch: memory errors, typos, iteration stops, keyboard interrupts and system exits. `sys.exit(statuscode)` raises `SystemExit`, so `try`/`finally` handlers run on the way out, and an empty `except` can block the exit unnoticed:

```python
import sys

def bye():
    sys.exit(62)                   # Crucial error: abort now!

try:
    bye()
except:
    print('Got it')                # Oops--we ignored the exit
print('Continuing...')
```

```
$ python3 exiter.py
Got it
Continuing...
```

`except Exception:` does not catch `SystemExit`, but it is still a broad net: it catches nearly everything else, including programming errors that should usually pass through. The same mistake in a smaller shape:

```python
mydictionary = {...}
...
try:
    x = myditctionary[key]         # Oops: misspelled name
except:
    x = None                       # Assume we got KeyError – only - here
...continue here with x...
```

The coder assumes only a missing key can fail, but the misspelled name raises `NameError`, which the handler silently turns into `None` (catching `Exception` does the same). If that code runs far from where `x` is used, finding the bug is a long task. Be as specific as you can: listing `KeyError` avoids catching unrelated events.

Related tools: `atexit` runs code at shutdown; `sys.excepthook` changes the top-level handler; `os._exit` ends the program immediately like `sys.exit` but skips cleanup (including `atexit` handlers) and no `try` can intercept it (mostly used in spawned child processes).

**Catching too little.** A specific list breaks when new exceptions appear:

```python
try:
    ...
except (MyExcept1, MyExcept2):     # Breaks if you add a MyExcept3 later
    ...
```

Class-based categories avoid the maintenance trap; catch a common superclass and new subclasses need no change:

```python
try:
    ...
except CommonCategoryName:         # OK if you add a MyExcept3 subclass later
    ...
```

In a large system, the exception policy belongs to the overall design, not to whichever function was edited last.

#### Summary of exception tools

Exceptions are a control-flow tool raised by Python or your code. Uncaught ones reach the default handler, which prints the error and stops the program. `try` catches and recovers, `finally` runs cleanup either way, `raise` and `assert` trigger on demand, and `with` handles termination for objects that support it. Be specific in handlers, let unexpected errors reach one top-level handler, and remember a bare `except:` also catches `SystemExit`.

#### Error-handling strategy for tools and services

1. **Fail fast on programmer errors and invalid input.** Validate config and arguments at the boundary with clear messages.
2. **Handle expected operational failures where you can act sensibly** (network timeouts, missing files, 404s, lock contention): retry with backoff, skip with a log, fall back, or translate to a domain error.
3. **Do not catch what you cannot handle.** Let unexpected exceptions reach one top-level handler that logs the traceback and exits non-zero.
4. **Preserve information.** Chain exceptions, include identifiers (host, path, request id), and log tracebacks once, not at every level.
5. **Make cleanup unconditional and idempotent** with `with` or `finally`.
6. **Be explicit about partial failure.** For 500 hosts, collect results per host, report a summary, and exit non-zero if any failed; do not abort at the first error or hide failures.
7. **Limit retries to transient errors and idempotent operations.** Exponential backoff with jitter and a cap, limits on attempts and total time, log each attempt (`tenacity`, `backoff`, or a small helper from chapter 3.1).
8. **Set timeouts everywhere** on network and subprocess calls; the default is often "forever".

```python
import sys, logging
log = logging.getLogger("myops")

def main(argv=None) -> int:
    try:
        args = parse_args(argv)
        results = run(args)
    except OpsError as exc:
        log.error("%s", exc)                  # expected, user-facing errors: message only
        return 2
    except KeyboardInterrupt:
        log.warning("interrupted"); return 130
    except Exception:
        log.exception("unexpected failure")   # bug: full traceback
        return 1
    failed = [r for r in results if not r.ok]
    for r in failed: log.error("%s failed: %s", r.host, r.error)
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
```

Conventional exit codes are the only part of a failure the caller always sees: `0` success, `1` general error, `2` usage or argument error (argparse uses it), `126`/`127` command not executable/not found, `128+N` killed by signal N (`130` is SIGINT, `143` SIGTERM). When CI, systemd or schedulers must tell codes apart, use documented codes (for example EX_TEMPFAIL 75 requests a retry).

### 3. Files and paths

![Files and paths cheat sheet: open modes, pathlib, atomic writes, tempfile, JSON and CSV, large files](/img/linux-prelims/py-09-files-paths.jpg)

*Figure: Files and paths: open modes, pathlib, atomic writes, temp files, JSON and CSV, and streaming large files.*

A training job dies while writing the manifest of its checkpoint files; the next job reads a file ending mid-line and fails somewhere unrelated. Or two operators run the same cleanup script at once and delete each other's work. Both start with how you open, write and lock a file.

#### `open()` and modes

```python
with open(path, "r", encoding="utf-8", errors="strict", newline=None) as f: ...
# modes: 'r' read text, 'w' truncate+write, 'a' append, 'x' exclusive create (fails if exists), '+' read/write, 'b' binary
with open("/tmp/x.bin", "rb") as f:
    header = f.read(16); f.seek(0, 2); size = f.tell(); f.seek(0)
for line in f_text: ...        # iterate lazily
data = f.read(); f.readlines(); f.readline(); f.write("text"); f.writelines(items); f.flush(); os.fsync(f.fileno())
```

Text mode decodes and encodes with the `encoding` you pass and translates newlines; always specify it (`utf-8`). Binary mode returns `bytes` with no decoding.

Python buffers writes (a memory staging area so many small writes reach the kernel in few large pieces). `flush()` pushes Python's buffer to the OS; `os.fsync()` forces data onto disk, needed for durability (for example before renaming a checkpoint). `buffering=0` makes a binary file unbuffered; line buffering comes from `buffering=1` or `-u`.

Always use `with` (it closes the file even on exceptions); never leave handles to the garbage collector. For streaming, iterate `for line in f`; `read()` loads everything and suits only small files. For large files: chunked reads (`iter(lambda: f.read(1<<20), b"")`), `mmap` for random access without copying (`mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)`), and `os.sendfile` or `shutil.copyfileobj`. For logs and names that may contain invalid UTF-8, use `errors="replace"`, `"backslashreplace"` or `"surrogateescape"` (which round-trips arbitrary bytes).

#### `pathlib`

```python
from pathlib import Path
p = Path("/etc/kubernetes") / "manifests" / "kube-apiserver.yaml"      # '/' joins
p.exists(), p.is_file(), p.is_dir(), p.is_symlink(), p.stat().st_size, p.stat().st_mtime, p.resolve(), p.parent, p.name, p.stem, p.suffix, p.suffixes, p.with_suffix(".bak"), p.relative_to("/etc"), p.expanduser()
p.read_text(encoding="utf-8"); p.write_text("x\n", encoding="utf-8"); p.read_bytes(); p.write_bytes(b"")
p.mkdir(parents=True, exist_ok=True); p.touch(); p.unlink(missing_ok=True); p.rename(q); p.replace(q); p.rmdir()
Path("/var/log").glob("*.log"); Path("/data").rglob("*.parquet"); sorted(Path(".").iterdir())
Path.home(), Path.cwd(), Path(__file__).resolve().parent
p.chmod(0o640); p.owner(); p.group(); os.chown(p, uid, gid)
p.walk()                       # 3.12+: like os.walk
```

Prefer `pathlib` over string manipulation and `os.path`; a `Path` knows how to join names, and most functions accept it (it implements `os.PathLike`). `os.scandir` is the fast iterator behind `os.walk` and returns file types without extra `stat` calls. On parallel file systems with millions of files, minimise metadata operations (avoid a `stat` per file, batch work, or use the file system's own tools).

#### Safe writes: atomic replace

Writing in place can leave a truncated file if the process crashes or the disk fills, and readers may see partial content. Write to a temporary file in the same directory (same file system), flush and fsync it, then `os.replace()` for an atomic rename. Readers see the old file or the new one, never a mixture.

```python
import os, tempfile
from pathlib import Path

def atomic_write(path, data: str | bytes, mode=0o644):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    binary = isinstance(data, bytes)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"})) as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)                      # atomic on POSIX
        dirfd = os.open(path.parent, os.O_DIRECTORY); os.fsync(dirfd); os.close(dirfd)    # persist the rename
    except BaseException:
        Path(tmp).unlink(missing_ok=True); raise
```

Use it for config, state, checkpoint manifests and anything other processes read. NFS and Lustre keep atomic rename within a directory on most setups, but caching and consistency rules differ, so test first.

#### Temporary files and directories

`tempfile.TemporaryDirectory()`, `NamedTemporaryFile(delete=False)`, `mkstemp()`, `mkdtemp()`. `mkstemp()` creates secure unique files with mode 0600. Never build temp names yourself in `/tmp` (predictable names enable symlink attacks and collisions). Clean up with context managers and put large scratch data on the right file system via `TMPDIR`.

#### Permissions, ownership and umask

`os.chmod`, `os.chown`, `os.umask`, `Path.chmod`, `stat` modes (`stat.S_IRUSR`); `os.access` is subject to TOCTOU races. Create secret files with restrictive modes from the start: `os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)`, not create-then-chmod (the file is readable to others in between). Check your `0o` octal literals.

#### Locking and races

A cron job may overlap its previous run, or two operators run the same tool. A **lock file** with `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` is advisory (enforced only for programs that ask) and released when the process exits. Alternatives: exclusive creation with `os.open(path, O_CREAT | O_EXCL)`, the `filelock` library, the `flock` command, or database or etcd leases for distributed locks.

Avoid TOCTOU races (time of check to time of use): instead of `if not exists: create`, attempt the operation and handle the exception (`open(..., "x")`, `os.mkdir`, `Path.mkdir(exist_ok=True)`).

```python
import fcntl, sys
lock = open("/run/myops.lock", "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit("another instance is running")
```

#### `shutil`, archives and compression

`shutil.copy2` preserves metadata, `copytree(dirs_exist_ok=True)` copies a tree; also `move`, `rmtree` (dangerous: validate the path first), `disk_usage`, `which`, `make_archive`, `unpack_archive`. Archives: `tarfile`, `zipfile`, `gzip`, `bz2`, `lzma`, `zlib`. Extracting untrusted tar files risks path traversal (a member named `../` writes outside the target): use `filter="data"` on 3.12+ or validate each member. For integrity, stream a digest: `for chunk in iter(lambda: f.read(1<<20), b""): h.update(chunk)` with `hashlib.sha256`.

### 6. Running external programs: `subprocess`

![subprocess cheat sheet: run, Popen, timeouts, errors, shell injection, kubectl and nvidia-smi examples](/img/linux-prelims/py-10-subprocess.jpg)

*Figure: Running external programs with subprocess: capture, errors, timeouts, streaming, shell-injection risks and real examples.*

A script pastes a listing's file name into a command string; the name contains a space and the command acts on the wrong file. Later a hostname with a semicolon runs two commands. Both are the same mistake: letting a shell parse something that should have been passed as a value. `subprocess` passes arguments without a shell, collects output, and limits runtime.

#### Safe defaults

```python
import subprocess, shlex

# Preferred: argument list, no shell, capture output, check status, set a timeout
result = subprocess.run(
    ["kubectl", "get", "nodes", "-o", "json"],
    capture_output=True,         # stdout=PIPE, stderr=PIPE
    text=True, encoding="utf-8", errors="replace",
    check=True,                  # raise CalledProcessError on non-zero exit
    timeout=30,                  # raise TimeoutExpired (and kill the child) if it runs too long
    env={**os.environ, "KUBECONFIG": "/etc/kubernetes/admin.conf"},
    cwd="/tmp",
)
nodes = json.loads(result.stdout)
```

Use an argument list, not a string with `shell=True`, whenever any part comes from outside: shell metacharacters (`;`, `$()`, backticks, `&&`, quotes, globs) turn a hostname or file name into command injection (`gpu report.csv` becomes two arguments). If a shell is unavoidable, quote each dynamic part with `shlex.quote()`, or build the pipeline in Python with `Popen` pipes.

With `check=True`, handle `CalledProcessError` (`returncode`, `stdout`, `stderr`, `cmd`), `TimeoutExpired`, and `FileNotFoundError`/`PermissionError` for a missing or non-executable command. `capture_output` buffers everything in memory, so stream huge output. Pass an explicit `env` (a copy of `os.environ` with your changes) rather than mutating the global one, and drop secrets the child does not need. Always set `timeout`; for daemons use `Popen` and manage the lifecycle.

Prefer machine-readable output (`-o json`, `--format=json`, `ip -j`, `lsblk -J`, `nvidia-smi --query-gpu=... --format=csv,noheader,nounits`) over scraping tables. Use `input="data"` to send stdin, `stdin=subprocess.DEVNULL` so prompts cannot hang the script, `stdout=subprocess.DEVNULL` to discard output, and `text=True` with an explicit `encoding` (or keep bytes; `universal_newlines` is the old name).

#### Streaming, pipelines and process control

```python
# Stream output line by line (long-running command), still bounded by a deadline
import time
with subprocess.Popen(["ping", "-c", "5", "10.0.0.1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1) as p:
    deadline = time.monotonic() + 30
    for line in p.stdout:
        handle(line.rstrip())
        if time.monotonic() > deadline:
            p.kill(); break
    rc = p.wait()

# Pipeline without a shell:  dmesg | grep -i error | tail -20
p1 = subprocess.Popen(["dmesg"], stdout=subprocess.PIPE)
p2 = subprocess.Popen(["grep", "-i", "error"], stdin=p1.stdout, stdout=subprocess.PIPE)
p1.stdout.close()                       # allow p1 to receive SIGPIPE if p2 exits
p3 = subprocess.run(["tail", "-20"], stdin=p2.stdout, capture_output=True, text=True)

# Run in a new session/process group so you can kill the whole tree on timeout
p = subprocess.Popen(cmd, start_new_session=True)
os.killpg(os.getpgid(p.pid), signal.SIGTERM)
```

**Deadlocks:** if the parent reads only `stdout` while the child fills the `stderr` pipe buffer, the child blocks and each side waits for the other with no error. Avoid with `communicate()`, `capture_output=True`, merging `stderr=STDOUT`, or threads or `asyncio.create_subprocess_exec` (chapter 3.6).

**Zombies:** a finished child whose exit status nobody collected; `wait()` and `communicate()` reap them, and unreaped ones linger as `<defunct>`. A negative `returncode` means the child was killed by that signal (`-9` is SIGKILL). `shutil.which("kubectl")` searches `PATH`; in privileged scripts pin absolute paths and scrub `PATH`.

Security: never run executable names users control; avoid `sudo` in scripts (if used, `sudo -n`, restricted by sudoers); never pass secrets on the command line (`ps` shows them), use environment variables, stdin, or 0600 files.

For wrappers, write a small `run()` helper that logs the command with secrets redacted, enforces timeout and check, supports dry-run and returns a typed result. Libraries: `sh`, `plumbum`, `invoke`/`fabric`, `pyinfra`; SSH via `paramiko`, `asyncssh`, `fabric`; `ansible-runner` for Ansible.

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class CmdResult:
    cmd: tuple[str, ...]
    rc: int
    out: str
    err: str

def run(cmd: list[str], *, dry_run=False, timeout=60, check=True, **kw) -> CmdResult:
    log.info("exec: %s", shlex.join(cmd))
    if dry_run:
        return CmdResult(tuple(cmd), 0, "", "")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired as exc:
        raise OpsError(f"timeout after {timeout}s: {shlex.join(cmd)}") from exc
    except FileNotFoundError as exc:
        raise OpsError(f"command not found: {cmd[0]}") from exc
    if check and p.returncode != 0:
        raise OpsError(f"{shlex.join(cmd)} exited {p.returncode}: {p.stderr.strip()[:500]}")
    return CmdResult(tuple(cmd), p.returncode, p.stdout, p.stderr)
```

#### Avoid shelling out when Python can do it

Prefer libraries to parsing command output: `socket` and `ipaddress` for networking, `psutil` for processes, CPU, memory, disks and network counters, `os.statvfs` and `shutil.disk_usage` for disk space, `platform` and `pwd/grp` for system questions, `pyudev`, `netifaces` or `pyroute2` for devices and networking, `docker` and `kubernetes` clients for container platforms, `boto3` and `paramiko` for cloud and remote work, and NVML bindings (`pynvml`, `nvidia-ml-py`) instead of scraping `nvidia-smi` (exporters: chapter 3.8). A library call returns values with documented failure modes; parsed text can change shape without warning.

### 7. Interacting with the operating system

![Interacting with the operating system cheat sheet: environment, argparse, exit codes, signals, logging, datetime, systemd](/img/linux-prelims/py-11-os-interaction.jpg)

*Figure: Interacting with the OS: configuration, CLI arguments, exit codes, signals, logging, time and running as a systemd service.*

A script that works by hand fails at 2 a.m. under cron: different Python, shorter `PATH`, current directory `/`, no terminal. The script did not change; the world around it did. This section covers reading that world: environment, arguments, identity, and the kernel's view through `/proc` and `/sys`.

#### Environment, arguments, process info

```python
import os, sys, platform, socket, getpass, pwd, resource
os.environ.get("HOME"); os.environ["X"] = "1"; os.getenv("X", "default"); os.environ.copy()
sys.argv; sys.executable; sys.platform; platform.node(); platform.machine(); platform.release()
os.getpid(); os.getppid(); os.getuid(); os.geteuid(); os.cpu_count(); len(os.sched_getaffinity(0))      # usable CPUs (respects cgroups/affinity better than cpu_count)
socket.gethostname(); socket.getfqdn(); pwd.getpwuid(os.getuid()).pw_name
resource.getrlimit(resource.RLIMIT_NOFILE); resource.setrlimit(resource.RLIMIT_NOFILE, (65536, 65536))
os.nice(5); os.sched_setaffinity(0, {0, 1}); os.setsid()      # Linux process control
```

Use `argparse` (chapter 3.8), never hand-parse `sys.argv`. Put configuration and secrets in environment variables (systemd or Kubernetes can inject them) and never log them wholesale.

#### `/proc`, `/sys`, `psutil`

```python
import psutil
psutil.cpu_percent(interval=1, percpu=True); psutil.virtual_memory()._asdict(); psutil.disk_usage("/"); psutil.net_io_counters(pernic=True)
for p in psutil.process_iter(["pid", "name", "cmdline", "cpu_percent", "memory_info"]): ...
psutil.Process(pid).children(recursive=True); psutil.Process(pid).terminate()
psutil.sensors_temperatures(); psutil.boot_time()
open("/proc/meminfo").read(); Path("/sys/class/net/eth0/speed").read_text(); Path("/proc/loadavg").read_text().split()
```

Reading `/proc` and `/sys` directly is cheap and needs no dependency; values come back as text. Files can vanish when a process exits, so handle `FileNotFoundError` and `ProcessLookupError`. Containers see namespaced, cgroup-limited views (`/sys/fs/cgroup/...`), and `psutil` totals may show the host, not your limit, so a script can believe it has far more memory than it may use.

#### Signals and graceful shutdown

```python
import signal, threading

stop = threading.Event()
def handle(signum, frame):
    log.warning("received %s, shutting down", signal.Signals(signum).name)
    stop.set()
signal.signal(signal.SIGTERM, handle)        # Kubernetes/systemd stop
signal.signal(signal.SIGINT, handle)         # Ctrl-C
signal.signal(signal.SIGHUP, lambda *_: reload_config())       # reload convention
signal.signal(signal.SIGPIPE, signal.SIG_DFL)                  # let 'script | head' end quietly
while not stop.is_set():
    do_work()
    stop.wait(5)                              # interruptible sleep
cleanup()
```

Handlers run in the main thread between bytecode instructions; keep them tiny (set a flag) and do the work in the main loop. You cannot handle `SIGKILL` or `SIGSTOP`. Kubernetes sends `SIGTERM`, waits `terminationGracePeriodSeconds`, then sends `SIGKILL`; use the grace period to finish in-flight work and checkpoint. In a container, Python as PID 1 does not reap zombies or forward signals by default: use `tini` or `--init`, or `exec` from a shell wrapper. `atexit.register(fn)` runs on normal exit, not on `SIGKILL` or `os._exit`. `faulthandler.enable()` dumps tracebacks on crashes, and with `faulthandler.register` also on `kill -SIGUSR1`.

#### Network and system helpers

`socket` covers TCP/UDP clients and servers, `getaddrinfo`, and timeouts (`sock.settimeout(5)`); a connect check is `socket.create_connection((host, port), timeout=3)`. `ipaddress` parses addresses and networks, works out subnets and containment. `ssl` and `urllib.request` handle HTTP without dependencies (`requests` and `httpx` are in chapter 3.7). `select`/`selectors` multiplex; `datetime`, `uuid`, `secrets` (tokens), `hashlib`, `hmac`, `getpass` complete the list; for password hashing use `bcrypt` or `argon2-cffi`.

### 10. Common mistakes

- **Exceptions:** bare `except` and `except Exception: pass`; catching too much around too much code, losing tracebacks and hiding bugs.
- **Files:** writing in place (partial writes), declaring success before `fsync`, exists-then-create gaps, missing `encoding=`, mixing bytes and str.
- **Subprocess:** `shell=True` with interpolated input, missing timeouts, ignored return codes, parsing human-formatted output, secrets in command lines, huge captured output, pipe deadlocks, unreaped children; `os.system`, `os.popen` and the deprecated `commands` module.
- **Global state:** mutating `os.environ` or `os.chdir` inside a library affects every caller; assuming the current directory.
- **Re-runs:** scripts should be safe to re-run: a dry-run mode, a lock against overlapping runs, UTC timestamps rather than naive ones.
- **Signals:** heavy work in handlers; ignoring SIGTERM in containers.
- **Untrusted data:** extracting tar or zip archives without validating paths; `yaml.load` or `pickle` on network data.

### 11. Interview angles

- "What's the difference between `try/except/else/finally`? When use `else`?"
- "Why shouldn't you use a bare `except`? What does `raise ... from` do?"
- "How do you write a file atomically? Why `os.replace` and why same directory?"
- "How do you run a command safely from Python? What's wrong with `shell=True`?"
- "How would you avoid deadlocks when reading a subprocess's stdout and stderr?"
- "A script works interactively but not under cron/systemd. What could differ?" (PATH, env, cwd, locale, TTY, umask, user, HOME, signals.)
- "How do you handle SIGTERM in a container?"
- "How would you make an operational script safe to re-run, and safe to run concurrently?"
- "Explain text vs bytes and the failure modes of encodings."
- "How would you process a 50 GB file safely?"

### Checkpoint questions (20)

<details>
<summary>1. In `try / except / else / finally`, when does `else:` run versus `finally:`, and why keep the `try:` block as small as possible?</summary>

- **`else:`** runs **only if no exception was raised** in the `try:` block (and skips the `except:` clauses). Keep only the statement that can raise the expected exception in `try:` and put follow-up work in `else:`, so `except:` cannot catch unrelated bugs from it.
- **`finally:`** runs **on every exit path**: success, a caught exception, an uncaught exception unwinding the stack, and `return`, `break` or `continue`. Use it, with `with`, for deterministic cleanup.
</details>

<details>
<summary>2. Why should you never use a bare `except:`, and what happens to `X` after `except Exception as X:` exits?</summary>

- **Bare `except:`** catches `SystemExit` (raised by `sys.exit(62)`), `KeyboardInterrupt` and `GeneratorExit`, which inherit from **`BaseException`**, not `Exception`, so `except Exception:` lets the program exit cleanly. A bare `except:` swallows `sys.exit()` and Ctrl-C and hides typos such as `NameError` from `myditctionary`.
- **Unbinding rule:** when the `except` block exits, Python runs **`del X`**, even if `X = 99` existed before. `X.__traceback__` references frames and their locals, so keeping `X` would form a reference cycle that delays garbage collection. To keep it, save `saveit = X` inside the handler.
</details>

<details>
<summary>3. How do `raise NewError(...) from exc`, `raise ... from None` and bare `raise` work?</summary>

- **Bare `raise`** in an `except` handler re-raises the active exception with its original traceback (readable via `sys.exception()` or `sys.exc_info()`).
- **`raise ConfigError("...") from exc`** sets **`__cause__`**; the output reads "The above exception was the direct cause of the following exception". It translates a low-level `FileNotFoundError` into a domain error without losing the root cause.
- **`raise ConfigError("...") from None`** sets `__suppress_context__ = True`, hiding the chained traceback when the low-level exception is noise.
</details>

<details>
<summary>4. Why should library exceptions form a class hierarchy and store structured attributes, and why are `assert` statements unsuitable for input validation?</summary>

- **Hierarchies:** with a common base (`NumErr`, `OpsError`), callers write `except OpsError:` and also catch subclasses added later without changing their `try` statements. `FormatError.__init__(self, line, file)` attaches `exc.line` and `exc.file`, so callers need not parse error strings.
- **`assert`** compiles to `if __debug__: if not test: raise AssertionError(msg)`. **`python -O`** sets `__debug__ = False` and strips every `assert`, so production input and security checks must use explicit `if` tests that raise `ValueError` or `OpsError`.
</details>

<details>
<summary>5. How do Python 3.11+ `ExceptionGroup` and `except*` differ from a standard `try/except`?</summary>

A standard `try` runs at most **one** `except` clause per raised exception. With `ExceptionGroup("msg", [IndexError(), TypeError(1), TypeError(2)])` (as concurrent `asyncio.TaskGroup` tasks can raise), Python checks **every matching `except*` clause in turn**: `except* IndexError as E:` receives a group holding `(IndexError(),)`, then `except* TypeError as E:` receives one holding `(TypeError(1), TypeError(2))`. Unhandled sub-exceptions move upward in a new `ExceptionGroup`.
</details>

<details>
<summary>6. How do `LookingGlass` (`__enter__`/`__exit__`), `@contextlib.contextmanager` and `contextlib.ExitStack` work?</summary>

- **Class:** `__enter__(self)` sets up state and returns the object bound to `as what` (`'JABBERWOCKY'`); `__exit__(self, exc_type, exc_val, exc_tb)` restores state and returns `True` only to intentionally suppress the exception.
- **`@contextmanager` generator:** code before `yield val` runs on entry and `val` goes to `as what`. If the block raises, Python throws it into the generator at the `yield` via `gen.throw(exc)`, so cleanup after `yield` must be in `finally:`.
- **`ExitStack`:** manages a dynamic number of managers (`[stack.enter_context(open(p)) for p in paths]`) and unwinds them in LIFO order.
</details>

<details>
<summary>7. What are the conventional exit codes for operational scripts, and how should a top-level `main()` structure error handling?</summary>

`0` success; `1` general failure or unhandled runtime failure; `2` CLI usage or configuration error (the `argparse` default); `126`/`127` found but not executable / not found; `128 + N` killed by signal N (`130` is `SIGINT`, `143` is `SIGTERM`).

`main(argv=None) -> int` catches expected `OpsError`s, logs a concise message to `stderr` and returns `2`; catches `KeyboardInterrupt`, warns and returns `130`; catches other `Exception`s with `log.exception(...)` (full traceback) and returns `1`; and the script ends with `if __name__ == "__main__": raise SystemExit(main())`.
</details>

<details>
<summary>8. Why should operational scripts log to `sys.stderr` using `%s` lazy formatting, and why should libraries use `NullHandler`?</summary>

- **`stderr`:** diagnostics go to `stderr`, keeping `stdout` clean for machine-readable data when piped (`myops --json | jq .`); systemd and container runtimes capture `stderr` into the journal or log collector.
- **Lazy `%s`:** `log.debug("polling %s", host)` formats only when DEBUG is enabled; `log.debug(f"polling {host}")` pays the cost on every call.
- **Libraries** call `logging.getLogger(__name__).addHandler(logging.NullHandler())` and never configure global handlers or levels; only the application entry point configures root handlers and formatters.
</details>

<details>
<summary>9. Explain `f.flush()` versus `os.fsync(f.fileno())`, and walk through the `atomic_write` pattern.</summary>

- **`f.flush()`** copies data from Python's user-space buffer into the kernel page cache; a power loss or kernel crash can still lose it.
- **`os.fsync(f.fileno())`** flushes those dirty pages to physical disk or NVMe media.

`atomic_write` (so readers never see a half-written file):
1. Create a temp file **in the same directory** (`dir=path.parent`) with `tempfile.mkstemp`, keeping it on the same mount.
2. Write, `f.flush()`, `os.fsync(f.fileno())`.
3. `os.chmod(tmp, mode)`, then **`os.replace(tmp, path)`**, an atomic POSIX `rename(2)`.
4. `os.fsync()` the parent directory's file descriptor to persist the directory entry.
</details>

<details>
<summary>10. How do you prevent TOCTOU file races and overlapping script runs (`open(..., "x")`, `fcntl.flock`)?</summary>

- **TOCTOU:** do not `if not os.path.exists(p)` then open. Use **`open(p, "x", encoding="utf-8")`**, or `os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` for secrets; it fails atomically with `FileExistsError` if another process created the file first.
- **Overlapping cron or systemd runs:** open a lock file (`/run/myops.lock`) and take **`fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`**; if another instance holds it, `flock` raises `BlockingIOError` immediately, and the kernel releases the lock if the holder crashes.
</details>

<details>
<summary>11. Compare `str`, `bytes` and `bytearray`, and explain why `'AÄBèC'` has `len == 5`, 7 UTF-8 bytes and 5 Latin-1 bytes.</summary>

- **`str`:** immutable sequence of Unicode code points; `'AÄBèC'` has 5.
- **`bytes`** (immutable) and **`bytearray`** (mutable): sequences of integers `0..255`.

In **UTF-8** (1 to 4 bytes per code point), `'A'`, `'B'`, `'C'` take one byte each and `'Ä'` (`U+00C4`) and `'è'` (`U+00E8`) two each: **7 bytes**, `b'A\xc3\x84B\xc3\xa8C'`. In **Latin-1**, every code point `0..255` is one byte: 5 bytes, `b'A\xc4B\xe8C'`.
</details>

<details>
<summary>12. What four default encodings exist in Python, and why set `PYTHONUTF8=1` and pass `encoding="utf-8"` explicitly?</summary>

1. `sys.getdefaultencoding()`: used by `str.encode()` and `bytes.decode()`; `'utf-8'`.
2. `locale.getpreferredencoding(False)`: the default for **`open()`** when `encoding=` is omitted. In minimal containers with `LANG=C`/`POSIX`, or Windows (`cp1252`), omitting `encoding="utf-8"` makes `open()` fail or corrupt non-ASCII text.
3. `sys.stdout.encoding` / `sys.stderr.encoding`: used by `print()`; `PYTHONIOENCODING` overrides.
4. `sys.getfilesystemencoding()`: encodes and decodes OS filenames (`os.fsencode`, `os.fsdecode`).

**`PYTHONUTF8=1`** (or `-X utf8`) forces UTF-8 across all locale-dependent defaults.
</details>

<details>
<summary>13. How do Unicode normalisation (`NFC`/`NFD`/`NFKC`), `.casefold()`, `shave_marks_latin()` and `errors="surrogateescape"` work?</summary>

- **`unicodedata.normalize('NFC', s)`** composes base characters and combining marks into canonical precomposed form, so `'café'` equals `'café'`; `'NFD'` decomposes; `'NFKC'`/`'NFKD'` also convert compatibility characters such as `'½'` to `'1⁄2'` (useful for search indexing).
- **`s.casefold()`**: aggressive lowercasing for caseless matching (`'Straße'.casefold() == 'strasse'`).
- **`shave_marks_latin(txt)`**: decompose to `'NFD'`, strip `unicodedata.combining(c)` marks only after ASCII letters, recompose to `'NFC'`.
- **`errors="surrogateescape"`** (PEP 383): maps undecodable bytes `0x80..0xFF` to lone surrogates `U+DC80..U+DCFF` on decode and back to the exact bytes on encode, so broken POSIX filenames can be read, changed and returned without crashing.
</details>

<details>
<summary>14. How do `struct.pack('>i4sh', 7, b'code', 8)` and `r'\d+'` vs `rb'\d+'` work?</summary>

- **`struct.pack('>i4sh', 7, b'code', 8)`**: `>` big-endian (network order), `i` 4-byte signed int (`\x00\x00\x00\x07`), `4s` 4 raw bytes (`b'code'`), `h` 2-byte short (`\x00\x08`): `b'\x00\x00\x00\x07code\x00\x08'`; `struct.unpack('>i4sh', B)` returns `(7, b'code', 8)`.
- **`re.compile(r'\d+')`** matches all Unicode decimal digits (including Tamil digits); **`re.compile(rb'\d+')`** matches only ASCII `0..9`.
</details>

<details>
<summary>15. What are the critical safety and portability rules when parsing JSON, YAML, TOML, CSV and tar archives?</summary>

- **YAML:** always **`yaml.safe_load()`** (`safe_load_all()` for multi-document Kubernetes manifests); `yaml.load()` on untrusted input can instantiate arbitrary Python objects and run code.
- **CSV:** pass **`newline=""`** to `open()` so embedded newlines in quoted fields work; use `encoding="utf-8-sig"` for Excel exports with a UTF-8 BOM.
- **JSON / JSON Lines:** stream large event logs one line at a time (`for line in f: json.loads(line)`).
- **TOML:** standard-library `tomllib.loads()` (3.11+, read-only).
- **`tarfile`:** pass **`filter="data"`** (3.12+) or validate member paths before `extractall()` to prevent `../` traversal.
</details>

<details>
<summary>16. Why must `subprocess.run` use an argument list instead of `shell=True`, and what do `check=True`, `timeout=30` and `stdin=subprocess.DEVNULL` do?</summary>

A list such as `["kubectl", "get", "node", host]` calls `execve(2)` directly with no shell, so metacharacters in `host` (`; rm -rf /`, `$(...)`, backticks) stay literal arguments.
- **`check=True`:** raises `CalledProcessError` on non-zero exit (`.returncode`, `.stdout`, `.stderr`, `.cmd`).
- **`timeout=30`:** kills the child and raises `TimeoutExpired` after 30 seconds.
- **`stdin=subprocess.DEVNULL`:** closes stdin immediately, so a child that unexpectedly prompts fails fast instead of hanging a cron or CI job.
</details>

<details>
<summary>17. What causes a `Popen` pipe deadlock, how do you build a shell-free pipeline, and how do you kill a whole subprocess tree on timeout?</summary>

- **Deadlock:** with `stdout=PIPE, stderr=PIPE` and a `p.stdout.read()` to EOF, a child that writes enough to `stderr` to fill the OS pipe buffer (about 64 KB) blocks while the parent waits for `stdout` EOF. Fix with **`p.communicate(timeout=...)`**, `subprocess.run(..., capture_output=True)`, or `stderr=subprocess.STDOUT`.
- **Pipeline (`p1 | p2`):** `p2 = Popen(cmd2, stdin=p1.stdout, stdout=PIPE)`, then immediately **`p1.stdout.close()`** so `p1` receives `SIGPIPE` if `p2` exits early.
- **Killing a tree:** start with **`start_new_session=True`** (new process group, PGID equal to `p.pid`); on timeout call **`os.killpg(os.getpgid(p.pid), signal.SIGTERM)`** so grandchildren do not survive as orphans.
</details>

<details>
<summary>18. How should a long-running daemon handle `SIGTERM`, `SIGINT`, `SIGHUP` and `SIGPIPE`, and why does PID 1 in a container need `--init`/`tini`?</summary>

- **Minimal handlers:** `def handle(signum, frame): stop.set()` on a `threading.Event`; the main loop finishes its current unit, checkpoints and exits within `terminationGracePeriodSeconds`, before `SIGKILL`. Use `SIGHUP` to reload config, and `signal.signal(signal.SIGPIPE, signal.SIG_DFL)` so piping into `head` exits quietly without `BrokenPipeError`.
- **PID 1:** it reaps orphaned zombies and must register its own signal handlers, because the kernel ignores default `SIGTERM` for PID 1 without a handler. Run under **`tini` or `docker run --init`**, or install explicit `SIGTERM`/`SIGINT` handlers and reap children, to avoid zombie buildup and hung `docker stop` or pod termination.
</details>

<details>
<summary>19. Why use `len(os.sched_getaffinity(0))` instead of `os.cpu_count()`, and `time.monotonic()` instead of `time.time()`?</summary>

- **`os.cpu_count()`** returns all CPUs on the host (for example `128`); **`os.sched_getaffinity(0)`** returns the CPUs this process may run on under `taskset`, Slurm or Kubernetes CPU pinning.
- **`time.time()`** is the wall clock, which can jump when NTP (`chronyd`) steps it; **`time.monotonic()`** only moves forward, essential for timeouts, backoffs and latency measurements.
</details>

<details>
<summary>20. What design properties make an operational script (such as `drain_nodes`) safe at 3 a.m.?</summary>

1. **Idempotency:** re-running on an already cordoned or drained node succeeds with no side effects.
2. **`--dry-run`:** logs every destructive command with `shlex.join(cmd)` without changing state.
3. **Per-item isolation and a failure budget (`--max-failures`):** record a `Result(node, ok, detail)` per node and stop once failures exceed the budget instead of crashing mid-loop with unlogged state.
4. **Bounded timeouts on every external call** (`timeout=120`) and **graceful `SIGTERM`/`SIGINT`** interruption (`stop.is_set()`).
5. **Clean streams and exit codes:** JSON summary to `stdout`, logs to `stderr`; `0` all succeeded, `1` node failure, `2` config or CLI error, `130` interrupted.
</details>
