---
id: "py-07"
title: "Python 7: Errors and exceptions"
sidebar_label: "Python 7: Errors and exceptions"
sidebar_position: 7
description: "Read tracebacks, catch the right errors with try/except/else/finally, raise your own errors, use with for cleanup, and write a loader that survives bad data."
---

# Python 7: Errors and exceptions

**Time:** about 60 minutes. **You need:** Python 6. **You will build:** a file loader that reports problems clearly instead of crashing.

Things go wrong in real systems: files are missing, numbers arrive as text, networks drop. A good script does not pretend this will not happen. It decides, for each possible failure, what to do. Python signals a failure by raising an **exception**. This chapter shows you how to read exceptions and how to handle them.

## 7.1 Reading a traceback

When an exception is not handled, Python prints a **traceback** and stops.

![An annotated traceback with the last line marked read first](./img/py07-traceback.svg)

*Figure 7.1. Read the last line first. It names the error and the reason.*

The recipe:

1. **Last line**: the error type and message. This is the answer in one line.
2. **Last `File` line above it**: the exact file and line where it failed.
3. **Lines above that**: the chain of calls that led there. Read them when you need to know "who called this with bad data?".

## 7.2 The errors you will meet most

![Table of common exception types with examples that trigger them](./img/py07-types.svg)

*Figure 7.2. Seven exception types cover most day-to-day failures.*

You can see each one safely by catching it:

```python
def attempt(label, func):
    try:
        func()
    except Exception as e:
        print(f"{label}: {type(e).__name__}: {e}")

attempt("int", lambda: int("abc"))
attempt("add", lambda: "8" + 1)
attempt("key", lambda: {"a": 1}["rack"])
attempt("index", lambda: [1, 2][9])
attempt("zero", lambda: 5 / 0)
attempt("name", lambda: oops)
```

```text
int: ValueError: invalid literal for int() with base 10: 'abc'
add: TypeError: can only concatenate str (not "int") to str
key: KeyError: 'rack'
index: IndexError: list index out of range
zero: ZeroDivisionError: division by zero
name: NameError: name 'oops' is not defined
```

(Do not worry about `lambda` here. It is a short way to pass "do this later" to the helper function.)

## 7.3 try and except

![Flow of try, except, else and finally](./img/py07-try.svg)

*Figure 7.3. `except` runs on an error, `else` runs when there is none, `finally` always runs.*

```python
def to_temp(text):
    try:
        return float(text)
    except ValueError:
        return None

print(to_temp("71.5"))
print(to_temp("n/a"))
```

```text
71.5
None
```

Walk through it:

1. Python runs the lines under `try`.
2. If an error of the named type happens, Python jumps to the matching `except` block and the rest of the `try` is skipped.
3. If no error happens, the `except` block is ignored.

### Catch the specific error

```python
readings = ["71.5", "n/a", "83.0", ""]
good = []
for r in readings:
    try:
        good.append(float(r))
    except ValueError:
        print("skipping", repr(r))
print(good)
```

```text
skipping 'n/a'
skipping ''
[71.5, 83.0]
```

Always name the error you expect. A bare `except:` catches **everything**, including your own typing mistakes, and hides real bugs. `except Exception:` is only acceptable at the very top of a program, where you log the problem and exit cleanly.

### Several handlers, and the error object

```python
def safe_ratio(a, b):
    try:
        return a / b
    except ZeroDivisionError:
        return 0.0
    except TypeError as e:
        print("bad input:", e)
        return None

print(safe_ratio(6, 3))
print(safe_ratio(1, 0))
print(safe_ratio("x", 2))
```

```text
2.0
0.0
bad input: unsupported operand type(s) for /: 'str' and 'int'
None
```

`as e` gives you the error object so you can print its message. The first matching `except` wins.

## 7.4 else and finally

```python
def read_first_line(path):
    f = None
    try:
        f = open(path, encoding="utf-8")
        line = f.readline()
    except FileNotFoundError:
        print("no such file:", path)
        return None
    else:
        print("read ok")
        return line.strip()
    finally:
        if f is not None:
            f.close()
            print("file closed")

print(read_first_line("missing.txt"))
```

```text
no such file: missing.txt
None
```

- `else` runs only when the `try` block finished with no error.
- `finally` runs **always**, whether there was an error, a `return`, or nothing. Use it for cleanup.

In practice, the `with` statement from chapter 6 does this cleanup for you, so you rarely need `finally` for files. It exists for other cleanup such as releasing a lock or closing a network connection.

## 7.5 Raising your own errors

Your own functions should refuse bad input clearly, instead of producing nonsense later.

```python
def set_limit(limit_c):
    if not isinstance(limit_c, (int, float)):
        raise TypeError("limit must be a number")
    if limit_c <= 0:
        raise ValueError(f"limit must be positive, got {limit_c}")
    return limit_c

print(set_limit(80))
try:
    set_limit(-5)
except ValueError as e:
    print("rejected:", e)
```

```text
80
rejected: limit must be positive, got -5
```

`raise ValueError("message")` creates the error and stops the function. Pick the built-in type that matches the problem: `ValueError` for a bad value, `TypeError` for a bad type, `KeyError` for a missing key. Write a message that says what was wrong and what was received.

### Custom error types

For errors specific to your program, make your own class:

```python
class HostUnreachable(Exception):
    """Raised when a host does not answer."""

def ping(host):
    if host == "gpu-09":
        raise HostUnreachable(f"{host} did not answer")
    return "ok"

for h in ["gpu-01", "gpu-09"]:
    try:
        print(h, ping(h))
    except HostUnreachable as e:
        print("problem:", e)
```

```text
gpu-01 ok
problem: gpu-09 did not answer
```

`class HostUnreachable(Exception):` makes a new error type that inherits from `Exception`. Classes are explained in chapter 9. For now, copy this three-line pattern when you need a named error.

## 7.6 Do not swallow errors silently

```python
# Bad: hides every problem
try:
    value = int("oops")
except Exception:
    pass
```

After this, `value` does not exist and nothing tells you why. If you catch an error, either **handle** it (use a default, retry, skip) or **report** it (print, log) and, if you cannot continue, re-raise it.

```python
def load_number(text):
    try:
        return int(text)
    except ValueError as e:
        raise ValueError(f"config value is not a whole number: {text!r}") from e

try:
    load_number("12x")
except ValueError as e:
    print(e)
```

```text
config value is not a whole number: '12x'
```

`raise ... from e` adds context ("this happened because of that"), which makes debugging much easier. `{text!r}` inside an f-string shows the value with quotes, so spaces and empty strings are visible.

## 7.7 Mini-project: a tolerant loader

```python
import json
from pathlib import Path

Path("hosts.json").write_text(
    json.dumps([
        {"host": "gpu-01", "temp": "71.5"},
        {"host": "gpu-02", "temp": "n/a"},
        {"host": "gpu-03"},
        {"host": "gpu-04", "temp": "93.1"},
    ]),
    encoding="utf-8",
)

def load_temps(path):
    """Return (temps, problems). One bad row must not stop the rest."""
    temps = {}
    problems = []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, [f"{path}: file not found"]
    except json.JSONDecodeError as e:
        return {}, [f"{path}: not valid JSON ({e.msg})"]

    for i, row in enumerate(data):
        try:
            temps[row["host"]] = float(row["temp"])
        except KeyError as e:
            problems.append(f"row {i}: missing {e}")
        except ValueError:
            problems.append(f"row {i}: bad temp {row['temp']!r}")
    return temps, problems

temps, problems = load_temps("hosts.json")
print(temps)
for p in problems:
    print("problem:", p)

print(load_temps("nope.json"))
```

```text
{'gpu-01': 71.5, 'gpu-04': 93.1}
problem: row 1: bad temp 'n/a'
problem: row 2: missing 'temp'
({}, ['nope.json: file not found'])
```

How it works:

1. The function returns **two things**: the good data and a list of problems. The caller decides what to do about problems.
2. Failures that make the whole file unusable (`FileNotFoundError`, bad JSON) return early with a clear message.
3. Failures in one row are caught **inside the loop**, so the other rows are still processed. `KeyError` is a missing field, `ValueError` is text that is not a number.
4. Nothing is hidden: every skipped row is explained.

## 7.8 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Bare `except:` | Hides real bugs and even Ctrl+C | Name the error type. |
| `except Exception: pass` | Failures vanish silently | Handle, log, or re-raise. |
| Huge `try` block | You cannot tell which line failed | Wrap only the risky line. |
| Using exceptions for normal flow | Hard to read | Use `if` for expected cases like "key may be missing": `d.get(k)`. |
| Generic message `raise Exception("error")` | No clue what went wrong | Say what was wrong and what you got. |

## 7.9 Practice

1. Write `safe_int(text, default=0)` that returns the integer or the default.
2. Write `read_lines(path)` that returns the file's lines, or an empty list if the file does not exist.
3. Write `positive(n)` that returns `n` if it is greater than 0, else raises `ValueError("must be positive")`.
4. What is wrong with `except:` in the middle of a long script?

<details>
<summary>Answers</summary>

1. ```python
   def safe_int(text, default=0):
       try:
           return int(text)
       except ValueError:
           return default
   ```
2. ```python
   def read_lines(path):
       try:
           with open(path, encoding="utf-8") as f:
               return f.read().splitlines()
       except FileNotFoundError:
           return []
   ```
3. ```python
   def positive(n):
       if n > 0:
           return n
       raise ValueError("must be positive")
   ```
4. It catches every error, including typos in your own code and the user pressing Ctrl+C, and hides them.

</details>

## 7.10 Check yourself

1. Which line of a traceback do you read first?
2. What is the difference between `except ValueError` and `except Exception`?
3. When does the `else` block of a `try` run?
4. When does `finally` run?
5. Why is `except: pass` dangerous?
6. What does `raise ... from e` add?

<details>
<summary>Answers</summary>

1. The last line: it names the error and the reason.
2. The first catches only `ValueError`. The second catches almost every error, which is usually too much.
3. When the `try` block finished without raising an error.
4. Always: after success, after a handled error, and even when a `return` or an unhandled error happens.
5. It hides failures, so bugs go unnoticed.
6. It links the new error to the original cause, so the traceback shows both.

</details>

## 7.11 What you learned

- Read tracebacks from the last line up.
- Use `try/except` with a **specific** error type. Use `else` for success code and `finally` for cleanup.
- Raise errors with a clear message. Create your own error class for domain problems.
- Never swallow errors silently.
- Catch failures at the right level: per row inside a loop, per file at the top.

**Next:** Python 8 covers modules, packages and virtual environments.
