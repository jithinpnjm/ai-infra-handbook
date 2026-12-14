---
id: "tr-py-01"
title: "Python Basics for SREs"
sidebar_label: "1. Python basics for SREs"
sidebar_position: 1
description: "Types, names and objects, control flow, functions, comprehensions and exceptions in plain language, with runnable examples, common mistakes and practice problems for the SRE coding round."
---

# Python Basics for SREs

It is 02:10 and a deploy has gone wrong. Someone pastes a file of 40,000 log lines into the incident channel and asks, "Which service is throwing the most errors?" You could scroll. You could try `grep` and `sort` and `uniq`. Or you could write ten lines of Python that read the file, count by service and print the answer in order. The ten lines can then be reused tomorrow, tested, and handed to a teammate. That is why SREs learn Python. It is the glue language of operations.

This chapter teaches the core of the language from zero. It assumes you can use a Linux shell and have seen code before, but it does not assume you know Python. Every term is explained when it first appears. At the end there are practice problems with full solutions, the same kind you will meet in a coding round.

All code here uses Python 3.11 or newer and the standard library only. You can paste every example into a file and run it with `python3 file.py`, or type it into the interactive console started by running `python3`.

## How Python runs your code

![How Python runs your code](/img/tr/py-01/01-how-python-runs.jpg)

*Figure 1.1. From source file to bytecode to the virtual machine, imports and the main guard.*

Python is an interpreted language. That means a program called the interpreter reads your text file and carries out the instructions. You do not compile to a machine program first, the way you would with C or Go.

Here is what happens when you run `python3 report.py`.

1. The interpreter reads the text of `report.py`.
2. It turns the text into a compact internal form called bytecode.
3. A small virtual machine runs that bytecode one instruction at a time.

You rarely need to think about bytecode. What matters is the order. Python runs the file from the top to the bottom. A `def` line does not run the function. It only creates it. The function body runs later, when something calls it.

There are two ways to use Python, and an interviewer may ask for both.

- A script is a file you run once from start to end.
- The console, also called the REPL (read, evaluate, print, loop), is where you type one line and see the answer at once. Start it with `python3`. It is perfect for trying an idea in five seconds.

A tiny script shows the shape of most real programs.

```python
import sys

def main():
    name = "payments-api"
    replicas = 3
    print(f"{name} has {replicas} replicas")
    return 0

if __name__ == "__main__":
    sys.exit(main())
```

Four ideas are in this short file.

- `import sys` loads a module. A module is just another Python file with ready-made tools in it.
- `def main():` defines a function named `main`.
- The `f"..."` string is an f-string. Anything inside curly braces is replaced by its value.
- The `if __name__ == "__main__":` line means "run this part only when the file is run directly, not when another file imports it." This is the standard way to start a script.

The value passed to `sys.exit` becomes the exit code of the process. Zero means success. Anything else means failure. Your shell, cron and CI systems all read that number, so returning the right one is part of writing a good operations script. Chapter 4 goes deeper.

## Names, objects and types

![Names, objects and mutability](/img/tr/py-01/02-names-mutability.jpg)

*Figure 1.2. Names are labels, mutable versus immutable types, the default-argument trap and copies.*

This is the most important idea in the chapter. Many strange bugs come from not understanding it.

In Python, a value is an object. An object lives in memory and has a type, such as integer or string. A name, such as `replicas`, is a label that points at an object. Assignment does not copy a value into a box. It sticks a label on an object.

```python
a = [1, 2, 3]
b = a
b.append(4)
print(a)        # [1, 2, 3, 4]
print(a is b)   # True, both labels point at one list
```

Both names point at the same list. Changing it through `b` changes what `a` sees, because there is only one list. If you want a separate copy, ask for one.

```python
a = [1, 2, 3]
b = list(a)     # a new list with the same items
b.append(4)
print(a, b)     # [1, 2, 3] [1, 2, 3, 4]
```

### Mutable and immutable

Some objects can change after they are made. They are mutable. Others can never change. They are immutable.

| Type | Example | Mutable? |
| --- | --- | --- |
| int, float, bool | `42`, `0.5`, `True` | No |
| str | `"nginx"` | No |
| tuple | `(1, 2)` | No |
| list | `[1, 2]` | Yes |
| dict | `{"a": 1}` | Yes |
| set | `{1, 2}` | Yes |

If you "change" a string, Python makes a new string and moves your label to it.

```python
s = "abc"
t = s.upper()
print(s, t)     # abc ABC, the original is untouched
```

This matters in three places. First, only immutable objects can be dictionary keys or set members, because their value must never change under the dictionary's feet. Second, a function that receives a list can change the caller's list. Third, default arguments that are mutable cause one of the best-known Python bugs, covered below.

### The core types

- `int` is a whole number of any size. `10 ** 30` works with no overflow.
- `float` is a decimal number, such as latency in seconds. Floats are approximate. `0.1 + 0.2` is not exactly `0.3`.
- `bool` is `True` or `False`.
- `str` is text. Strings are sequences of characters, so you can index and slice them.
- `bytes` is raw bytes, such as data read from a socket.
- `None` means "no value." It is the only object of its type.

Use `type(x)` to see a type and `isinstance(x, int)` to test one. Python decides the type at run time. This is called dynamic typing. Chapter 5 covers optional type hints.

### Truthiness

In an `if` test, Python treats these as false: `False`, `None`, `0`, `0.0`, `""`, `[]`, `{}`, `set()` and `()`. Everything else is true. So `if items:` means "if the list is not empty." Be careful, because `0` is false too. If zero is a valid value, test `if x is None` instead.

Use `is` to compare to `None`, and `==` to compare values. `is` asks "same object?" and `==` asks "equal value?"

## Numbers and strings you will actually use

### Numbers

```python
print(7 / 2)     # 3.5, true division always gives a float
print(7 // 2)    # 3, floor division
print(7 % 2)     # 1, the remainder
print(2 ** 10)   # 1024
print(round(2.675, 2))   # 2.67, because floats are approximate
print(divmod(125, 60))   # (2, 5), two hours and five minutes
```

`divmod` gives the quotient and remainder together. It is handy when you turn seconds into minutes.

For money or exact decimals use the `decimal` module. For SRE work, floats are fine for latency and ratios.

### Strings

Strings are used constantly for log lines, hostnames and commands. These methods cover most needs.

```python
line = "  2026-12-14 ERROR payments timeout after 30s  "
clean = line.strip()                 # remove outer whitespace
parts = clean.split()                # split on any whitespace
print(parts[1])                      # ERROR
print(clean.startswith("2026"))      # True
print("timeout" in clean)            # True
print(clean.replace("ERROR", "WARN"))
print(",".join(["a", "b", "c"]))     # a,b,c
print(clean[:10])                    # 2026-12-14, a slice
print(clean[-3:])                    # 30s
```

A slice `s[start:stop]` includes `start` and excludes `stop`. Negative numbers count from the end. Slices never raise an error when they go out of range. Plain indexing does.

Format with f-strings. You can add format codes after a colon.

```python
latency = 0.123456
count = 1234567
print(f"p99 = {latency:.3f}s")     # p99 = 0.123s
print(f"total = {count:,}")        # total = 1,234,567
print(f"{'host':<10}|{'ok':>5}")   # padded columns
```

Strings are immutable, so building a big string with `+=` in a loop is slow in theory. Collect the pieces in a list and call `"".join(pieces)` once.

## Control flow

Control flow decides which lines run and how many times.

### Decisions

```python
def classify(status):
    if status >= 500:
        return "server error"
    elif status >= 400:
        return "client error"
    elif status >= 200:
        return "ok"
    return "other"

print(classify(503), classify(404), classify(200))
```

Python uses indentation, usually four spaces, to show which lines belong to a block. There are no braces. Mixing tabs and spaces causes errors, so set your editor to spaces.

Combine tests with `and`, `or` and `not`. Python stops early. In `a and b`, if `a` is false, `b` is never evaluated. This is useful for guards such as `if items and items[0] == "x":`.

A conditional expression picks a value on one line.

```python
errors = 0
label = "healthy" if errors == 0 else "degraded"
```

### Loops

`for` walks over any iterable, meaning anything you can loop over: lists, strings, dictionaries, files and more.

```python
hosts = ["web1", "web2", "db1"]
for host in hosts:
    print("checking", host)

for i, host in enumerate(hosts, start=1):
    print(i, host)

for name, port in zip(["web", "db"], [80, 5432]):
    print(name, port)

for n in range(3):          # 0, 1, 2
    print(n)
```

`enumerate` gives a counter along with each item. `zip` walks several lists together and stops at the shortest. `range(n)` counts from 0 up to but not including `n`. Avoid `for i in range(len(xs))` unless you really need the index.

`while` repeats as long as a test is true. It suits retry loops and polling.

```python
attempts = 0
while attempts < 3:
    attempts += 1
    print("try", attempts)
```

Two keywords change a loop. `break` leaves it at once. `continue` skips to the next item. A loop can also have an `else` block that runs only when the loop ended without `break`. It is rarely needed, but interviewers like to ask about it.

```python
for n in [4, 6, 8]:
    if n % 2 == 1:
        print("found odd", n)
        break
else:
    print("no odd numbers")      # runs, no break happened
```

### Unpacking

You can split a sequence into names in one line. This keeps code short and clear.

```python
host, port = "db1:5432".split(":")
first, *rest = [10, 20, 30]
print(host, port, first, rest)   # db1 5432 10 [20, 30]
a, b = 1, 2
a, b = b, a                      # swap without a temp variable
```

## Functions

A function is a named, reusable block of code. It takes inputs, called parameters when you define it and arguments when you call it. It may return an output.

```python
def error_rate(errors, total, *, digits=2):
    """Return errors as a percent of total. Zero total gives 0.0."""
    if total == 0:
        return 0.0
    return round(100 * errors / total, digits)

print(error_rate(5, 200))              # 2.5
print(error_rate(5, 300, digits=4))    # 1.6667
```

Points to note.

- The text in triple quotes right under the `def` line is a docstring. Tools and `help()` show it.
- `digits=2` is a default value. The caller may leave it out.
- The bare `*` means every parameter after it must be passed by name. This makes calls readable.
- A function with no `return`, or a bare `return`, gives back `None`.

### Positional and keyword arguments

```python
def connect(host, port=443, timeout=5):
    return f"{host}:{port} timeout={timeout}"

print(connect("api"))                       # defaults used
print(connect("api", 8443))                 # positional
print(connect("api", timeout=1))            # keyword
```

Two special forms collect extras. `*args` gathers extra positional arguments into a tuple. `**kwargs` gathers extra keyword arguments into a dict.

```python
def log(level, *messages, **fields):
    text = " ".join(messages)
    extra = " ".join(f"{k}={v}" for k, v in fields.items())
    return f"{level}: {text} {extra}".strip()

print(log("INFO", "deploy", "done", service="api", build=42))
```

The star also works when calling. `connect(*["api", 80])` unpacks a list into arguments, and `connect(**{"host": "api"})` unpacks a dict.

### The mutable default trap

This bug appears in nearly every list of Python interview questions.

```python
def add_bad(item, bucket=[]):
    bucket.append(item)
    return bucket

print(add_bad(1))   # [1]
print(add_bad(2))   # [1, 2], surprise
```

The default list is created once, when the `def` line runs, and then shared by every call. The fix is to use `None` and make a fresh list inside.

```python
def add_good(item, bucket=None):
    if bucket is None:
        bucket = []
    bucket.append(item)
    return bucket

print(add_good(1), add_good(2))   # [1] [2]
```

### Scope

A name made inside a function is local. Reading a global name works, but assigning to it creates a new local one unless you say `global`. Better still, pass values in and return values out. Functions that touch only their inputs and outputs are easy to test.

Functions are objects too. You can pass them around.

```python
def apply_all(values, fn):
    return [fn(v) for v in values]

print(apply_all([1, 2, 3], lambda x: x * 10))   # [10, 20, 30]
```

A `lambda` is a tiny anonymous function made of one expression. It is used most often as a `key` for sorting, which chapter 2 covers.

## Collections in one page

Chapter 2 treats these in depth. You need the basics now.

```python
servers = ["web1", "web2"]          # list: ordered, changeable
servers.append("db1")
print(servers[0], len(servers))

point = (10, 20)                    # tuple: ordered, fixed
x, y = point

ports = {80, 443, 80}               # set: unique items
print(ports)                        # {80, 443}

status = {"web1": "up", "db1": "down"}   # dict: key to value
print(status["web1"])
print(status.get("cache1", "unknown"))   # safe lookup
for host, state in status.items():
    print(host, state)
```

`status["cache1"]` raises `KeyError`. `status.get("cache1")` returns `None`, or the default you give. Use whichever matches how you want a missing key to behave.

## Comprehensions

A comprehension builds a list, set or dict in one expression. It replaces a common loop pattern.

```python
nums = [1, 2, 3, 4, 5, 6]

squares = [n * n for n in nums]                  # [1, 4, 9, 16, 25, 36]
evens = [n for n in nums if n % 2 == 0]          # [2, 4, 6]
labels = {n: "even" if n % 2 == 0 else "odd" for n in nums}
unique_lengths = {len(w) for w in ["a", "bb", "cc"]}   # {1, 2}
```

The shape is `[expression for item in iterable if condition]`. Read it from the middle: for each item, if the condition holds, compute the expression.

A generator expression uses round brackets and makes values one at a time, without building the whole list. It is ideal for large inputs.

```python
total = sum(len(line) for line in ["ab", "cde", "f"])
print(total)    # 6
```

Handy built-ins that work with these are `sum`, `min`, `max`, `any` and `all`.

```python
codes = [200, 200, 500, 404]
print(any(c >= 500 for c in codes))    # True
print(all(c < 600 for c in codes))     # True
print(max(codes), min(codes))
```

Keep comprehensions short. If you need two nested loops and a condition and a transformation, a normal loop is easier to read. Clarity wins in an interview.

## Errors and exceptions

![Errors and exceptions](/img/tr/py-01/03-exceptions.jpg)

*Figure 1.3. try, except, else and finally flow, bubbling, raising and custom exceptions.*

When something goes wrong, Python raises an exception. An exception is an object that describes the problem. If nothing handles it, the program stops and prints a traceback.

### Reading a traceback

```text
Traceback (most recent call last):
  File "report.py", line 12, in main
    rate = errors / total
ZeroDivisionError: division by zero
```

Read from the bottom up. The last line names the error type and message. The lines above show the chain of calls that led there, with the most recent call last. The bottom frame is where it happened. The top frame is where the journey began.

### Catching exceptions

```python
def safe_ratio(a, b):
    try:
        result = a / b
    except ZeroDivisionError:
        return None
    except TypeError as exc:
        print("bad input:", exc)
        return None
    else:
        return result          # runs only if no error
    finally:
        print("done")          # always runs

print(safe_ratio(6, 3))
print(safe_ratio(1, 0))
print(safe_ratio("x", 2))
```

- `try` holds the risky code. Keep it small.
- `except` names the error you expect. Catch the narrowest type that makes sense.
- `else` runs when no error happened.
- `finally` runs always, with or without an error. Use it to clean up.

Never write a bare `except:` or hide errors with `pass`. A bare except also catches `KeyboardInterrupt`, so you cannot stop the program with Ctrl-C. At the very least catch `Exception`, and log what happened.

### Raising and custom errors

```python
class ConfigError(Exception):
    """Raised when the service config is invalid."""

def load_port(value):
    port = int(value)                 # may raise ValueError
    if not 1 <= port <= 65535:
        raise ConfigError(f"port out of range: {port}")
    return port

for raw in ["8080", "99999", "abc"]:
    try:
        print(load_port(raw))
    except ConfigError as exc:
        print("config problem:", exc)
    except ValueError:
        print("not a number:", raw)
```

Common built-in exceptions to know: `ValueError` (right type, wrong value), `TypeError` (wrong type), `KeyError` (missing dict key), `IndexError` (list position out of range), `AttributeError` (no such attribute), `FileNotFoundError`, `PermissionError`, `TimeoutError` and `ZeroDivisionError`.

### Two styles

Python programmers often follow EAFP, "easier to ask forgiveness than permission." They try the action and catch the error. The other style is LBYL, "look before you leap," where you check first. EAFP avoids race conditions. For example, checking that a file exists and then opening it leaves a gap in which another process may delete it. Opening it and catching `FileNotFoundError` has no gap.

### Exception chaining

When you catch one error and raise another, use `raise NewError(...) from exc`. The traceback then shows both, which helps whoever is debugging at 3 a.m.

### The `with` statement, briefly

`with open(path) as f:` makes sure the file closes even when an error occurs. It is the cleanest way to manage resources. Chapter 5 shows how to build your own.

## Modules and imports

A module is a file. A package is a folder of modules. You load code with `import`.

```python
import math
from collections import Counter
from pathlib import Path as P

print(math.sqrt(16))
print(Counter("hello").most_common(1))
```

Prefer `import module` or a short `from module import name`. Avoid `from module import *`, because it hides where names came from. The standard library has hundreds of modules, and you do not need requests, pandas or numpy for the common operations tasks. In an interview you are usually told to use only the standard library anyway.

When you write your own helper file `utils.py` next to your script, `import utils` finds it. Never name your file after a standard module, such as `json.py` or `random.py`. It will shadow the real one and cause confusing errors.

## Working in the console

The console helps you learn fast. Useful tools:

- `help(str.split)` shows documentation.
- `dir(obj)` lists attributes and methods.
- `type(x)` and `repr(x)` show what a value really is. `repr` shows quotes, which exposes hidden spaces.
- `_` holds the last result in the REPL.
- `python3 -i script.py` runs a script and then drops you into the console with all its names loaded. It is a superb way to poke at a failing script.
- `python3 -m pdb script.py` starts the debugger. `breakpoint()` inside code pauses there.
- `python3 -m py_compile file.py` checks for syntax errors without running.

## Common mistakes

1. Using a mutable default argument, such as `def f(x, items=[])`. Use `None`.
2. Comparing with `is` for numbers or strings. Use `==`. Use `is` only for `None`, `True` and `False`.
3. Treating zero as missing. `if count:` is false when count is 0. Write `if count is None` when zero is valid.
4. Forgetting that `/` always gives a float. Use `//` when you want a whole number.
5. Modifying a list while looping over it. Items get skipped. Build a new list instead.
6. Catching everything with a bare `except:` and hiding the real cause.
7. Copying with `b = a` and expecting an independent copy. Use `list(a)`, `a.copy()` or `copy.deepcopy(a)`. Note that a shallow copy still shares nested objects.
8. Off-by-one errors with slices and `range`. The stop value is excluded.
9. Naming a variable `list`, `dict`, `str` or `id`. It hides the built-in and breaks later code.
10. Reading a missing key with `d[key]` when `d.get(key)` was intended.
11. Building long strings with `+=` inside big loops. Use `"".join`.
12. Mixing tabs and spaces. Python raises `IndentationError`.

## What interviewers look for

Interviewers for an SRE role are not hunting for clever tricks. They want to see that you can write short, correct, readable code under time pressure and that you can explain it.

- You can read a traceback and say what went wrong.
- You know mutable and immutable types and can explain the default-argument trap.
- You choose the right collection without being prompted.
- You handle bad input: empty lists, missing keys, zero division, malformed lines.
- You name things clearly and write small functions.
- You say the complexity of your solution out loud.
- You test with a quick example, then with an edge case, before you say "done."
- You can talk about the exception you would catch, and why that one and not a broader one.

A good habit is to state your plan in one sentence, write the function, then run it on a small case in the console. Silence for five minutes is worse than a slightly imperfect answer that you explain well.

## Practice problems

Try each one before you read the solution. Run your answer in the console.

### Problem 1: Convert seconds to a readable duration

Write `pretty(seconds)` that returns text like `1h 02m 05s`. Hours may exceed 24. Zero seconds gives `0h 00m 00s`.

```python
def pretty(seconds):
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}h {minutes:02d}m {secs:02d}s"

print(pretty(3725))    # 1h 02m 05s
print(pretty(0))       # 0h 00m 00s
print(pretty(90000))   # 25h 00m 00s
```

`divmod` splits twice, and `:02d` pads with zeros. Time is constant and space is constant.

### Problem 2: Classify HTTP status counts

Given a list of status codes, return a dict with the counts of `2xx`, `3xx`, `4xx` and `5xx`. Ignore codes outside 200-599.

```python
def bucket_codes(codes):
    result = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
    for code in codes:
        if 200 <= code < 600:
            result[f"{code // 100}xx"] += 1
    return result

print(bucket_codes([200, 201, 404, 500, 503, 301, 100, 700]))
# {'2xx': 2, '3xx': 1, '4xx': 1, '5xx': 2}
```

Integer division by 100 gives the leading digit. One pass, so time is O(n) and space is O(1), because the result always has four keys.

### Problem 3: Safe average with bad data

Write `average(values)` that takes a list of strings, ignores entries that are not numbers, and returns the average of the rest as a float. If nothing is valid, return `None`.

```python
def average(values):
    good = []
    for raw in values:
        try:
            good.append(float(raw))
        except (TypeError, ValueError):
            continue
    if not good:
        return None
    return sum(good) / len(good)

print(average(["1", "2.5", "x", None, "4"]))   # 2.5
print(average(["a", "b"]))                      # None
```

The `try` wraps only the conversion. We catch two specific errors: `ValueError` for text like `"x"` and `TypeError` for `None`. Time is O(n).

### Problem 4: Find the first duplicate

Return the first value in a list that has already appeared earlier. If there is none, return `None`.

```python
def first_duplicate(items):
    seen = set()
    for item in items:
        if item in seen:
            return item
        seen.add(item)
    return None

print(first_duplicate(["a", "b", "c", "b", "a"]))   # b
print(first_duplicate([1, 2, 3]))                    # None
```

A set gives constant-time membership tests, so the whole function is O(n) time and O(n) space. Comparing every pair would be O(n squared). Say that out loud in an interview.

### Problem 5: Fix the buggy function

This function is meant to collect failing hosts per call, but results leak between calls. Fix it and explain.

```python
def collect_bad(hosts, results=[]):
    for h in hosts:
        if h.endswith("-bad"):
            results.append(h)
    return results
```

Solution.

```python
def collect_bad(hosts, results=None):
    if results is None:
        results = []
    for h in hosts:
        if h.endswith("-bad"):
            results.append(h)
    return results

print(collect_bad(["a-bad", "b"]))   # ['a-bad']
print(collect_bad(["c-bad"]))        # ['c-bad']
```

The default list was created once and shared. Using `None` as the default, and creating the list inside, gives each call its own.

### Problem 6: Parse key=value pairs

Turn a string like `"host=db1 port=5432 mode=ro"` into a dict. Convert numbers to integers. Skip tokens without an equals sign.

```python
def parse_pairs(text):
    out = {}
    for token in text.split():
        if "=" not in token:
            continue
        key, _, value = token.partition("=")
        out[key] = int(value) if value.isdigit() else value
    return out

print(parse_pairs("host=db1 port=5432 mode=ro junk"))
# {'host': 'db1', 'port': 5432, 'mode': 'ro'}
```

`partition` splits at the first equals sign only, so a value that contains `=` stays intact. `isdigit` is a simple test and does not accept negatives, which is fine for ports. Time is O(n) in the length of the text.
