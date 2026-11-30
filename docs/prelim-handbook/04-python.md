---
id: ph-04-python
title: "4. Python for SRE and DevOps"
sidebar_label: "4. Python"
sidebar_position: 4
description: "Python basics to practical scripting in one flow: types, control flow, functions, files, errors, modules, subprocess, HTTP, logging and common coding patterns."
---

# 4. Python for SRE and DevOps

Python is the glue language of operations. You read logs, call APIs, run commands and process data. This chapter takes you from the first idea to the patterns used in a coding round.

## 4.1 Values and types

Everything is an object with a type. The ones you use daily:

| Type | Example | Notes |
|---|---|---|
| int, float | `7`, `3.5` | `//` floor division, `%` remainder, `**` power |
| str | `"abc"` | Immutable. Slice with `s[1:3]`. |
| bool | `True`, `False` | Empty things are falsy: `0`, `""`, `[]`, `{}`, `None` |
| None | `None` | "No value". Test with `is None`. |
| list | `[1, 2, 3]` | Ordered, changeable |
| tuple | `(1, 2)` | Ordered, fixed |
| dict | `{"a": 1}` | Key to value, fast lookup |
| set | `{1, 2}` | Unique items, fast membership test |

**Mutable** objects (list, dict, set) change in place. **Immutable** ones (str, tuple, int) do not. This matters when you pass them to functions, because two names can point at the same list.

```python
name = "web-01"
print(f"host {name} has {len(name)} chars")   # f-string

nums = [3, 1, 2]
nums.append(4)
nums.sort()               # in place
sorted_copy = sorted(nums)

d = {"cpu": 40, "mem": 70}
d["disk"] = 20
d.get("net", 0)           # default if missing
for k, v in d.items():
    print(k, v)
```

## 4.2 Control flow

```python
if x > 10:
    ...
elif x == 10:
    ...
else:
    ...

for item in items:        # iterate any sequence
    ...
for i, item in enumerate(items):
    ...
while condition:
    ...
```

`break` leaves a loop, `continue` skips to the next pass. Indentation is the syntax: it defines blocks.

A **comprehension** builds a collection in one line:

```python
squares = [n * n for n in range(5)]
big = {k: v for k, v in d.items() if v > 30}
unique = {x for x in items}
```

## 4.3 Functions

```python
def percent(part, whole=100):
    """Return part as a percentage of whole."""
    if whole == 0:
        return 0.0
    return part / whole * 100
```

- Arguments can be positional or by keyword (`percent(3, whole=12)`).
- A function without `return` returns `None`.
- `*args` collects extra positional arguments, `**kwargs` extra keyword ones.
- Never use a mutable default such as `def f(x=[])`. The same list is reused on every call. Use `None` and create the list inside.
- **Scope**: names assigned inside a function are local.

A **generator** produces values one at a time with `yield`, so it can handle a huge file without loading it:

```python
def lines_with(path, word):
    with open(path) as f:
        for line in f:
            if word in line:
                yield line
```

## 4.4 Files and text

Always use `with`, which closes the file even if an error occurs.

```python
with open("app.log") as f:
    for line in f:             # reads one line at a time
        line = line.strip()
        parts = line.split()
```

Useful string tools: `split`, `join`, `strip`, `replace`, `startswith`, `in`. For patterns use `re`:

```python
import re
m = re.search(r"(\d+\.\d+\.\d+\.\d+) .* (\d{3}) ", line)
if m:
    ip, status = m.group(1), m.group(2)
```

Formats: `json.loads(text)` and `json.dumps(obj)` for JSON; `yaml.safe_load` for YAML (needs PyYAML); the `csv` module for CSV. `pathlib.Path` is the modern way to handle paths: `Path("/var/log") / "app.log"`.

## 4.5 Errors

```python
try:
    value = int(text)
except ValueError:
    value = 0
except (OSError, TimeoutError) as e:
    print("failed:", e)
else:
    print("parsed")          # runs only if no error
finally:
    cleanup()                # always runs
```

Catch the specific exception you can handle. A bare `except:` hides bugs. Raise your own with `raise ValueError("bad input")`.

## 4.6 Modules and structure

A file is a module. `import os`, `from pathlib import Path`. The standard library is large; know these: `os`, `sys`, `pathlib`, `re`, `json`, `subprocess`, `argparse`, `logging`, `datetime`, `collections`, `itertools`, `time`, `shutil`.

```python
def main():
    ...

if __name__ == "__main__":
    main()
```

That last line runs `main()` only when the file is executed, not when imported.

Use a **virtual environment** per project so dependencies do not collide: `python3 -m venv .venv`, `source .venv/bin/activate`, `pip install requests`, `pip freeze > requirements.txt`.

## 4.7 Classes, briefly

A class bundles data and behaviour.

```python
class Host:
    def __init__(self, name, cpus):
        self.name = name
        self.cpus = cpus

    def describe(self):
        return f"{self.name} ({self.cpus} cpus)"
```

For plain data use a `dataclass`, which writes the boilerplate for you:

```python
from dataclasses import dataclass

@dataclass
class Host:
    name: str
    cpus: int
```

## 4.8 Running commands and talking to the world

```python
import subprocess

result = subprocess.run(
    ["df", "-h", "/"],
    capture_output=True, text=True, check=True, timeout=10,
)
print(result.stdout)
```

Pass the command as a list, not one string with `shell=True`, to avoid shell injection. `check=True` raises an error if the command fails.

**HTTP and APIs** with the `requests` library:

```python
import requests

r = requests.get("https://api.example.com/items", timeout=5)
r.raise_for_status()
data = r.json()
```

Always set a timeout. Without one a call can hang forever. For flaky services retry with **exponential backoff**: wait 1 s, 2 s, 4 s, and add a little random jitter.

**Command-line arguments** with `argparse`:

```python
import argparse
p = argparse.ArgumentParser()
p.add_argument("path")
p.add_argument("--top", type=int, default=10)
args = p.parse_args()
```

**Logging** instead of `print` in real tools:

```python
import logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.info("started")
```

Exit with a status code: `sys.exit(0)` success, non-zero failure. Shell scripts and CI read it.

## 4.9 Concurrency in one paragraph

Python threads are good for waiting on I/O (network calls, files), and the global interpreter lock stops them speeding up pure CPU work. Use `concurrent.futures.ThreadPoolExecutor` to call many hosts at once. For CPU-heavy work use `ProcessPoolExecutor`. `asyncio` also handles many I/O waits in one thread.

## 4.10 Patterns for the coding round

Most interview problems are one of these. Name the pattern first, then state its cost.

| Pattern | When | Cost |
|---|---|---|
| **Hash map / counter** | Count, group, find duplicates, look up fast | O(n) time, O(n) memory |
| **Two pointers** | Sorted data, pairs, reverse | O(n) time, O(1) memory |
| **Sliding window** | Best run of consecutive items, rate limiting | O(n) |
| **Sorting** | Order, merge intervals, top-k | O(n log n) |
| **Stack** | Matching brackets, undo, nested structure | O(n) |
| **Queue / BFS** | Shortest path in an unweighted graph | O(V + E) |
| **Heap** | Top-k, merge sorted streams | O(n log k) |
| **Binary search** | Sorted data, "first value that satisfies" | O(log n) |

**Counter for log analysis** (the most common ops problem):

```python
from collections import Counter

def top_ips(path, n=3):
    c = Counter()
    with open(path) as f:
        for line in f:
            c[line.split()[0]] += 1
    return c.most_common(n)
```

**Two-sum with a hash map:**

```python
def two_sum(nums, target):
    seen = {}
    for i, x in enumerate(nums):
        if target - x in seen:
            return seen[target - x], i
        seen[x] = i
    return None
```

**Sliding window** (most errors in any 5-minute window): keep a `deque` of timestamps, pop from the left while too old, check its length.

**How to run the 30 minutes:** restate the problem, ask about size and edge cases (empty input, duplicates), say the plan and its cost aloud, write it, then test with one normal and one edge example. Always say what *n* is and the time and memory cost.

## 4.11 Closing questions: answer aloud

1. What is the difference between a list, tuple, set and dict, and when do you use each?
2. Why is `def f(x=[])` a bug?
3. How do you read a 20 GB log file without running out of memory?
4. How do you run a shell command safely and check it succeeded?
5. How do you call an HTTP API reliably? Mention timeout, status check, retry.
6. What does `if __name__ == "__main__"` do?
7. Mutable versus immutable: why does it matter when passing arguments?
8. Write a function that returns the three most frequent IPs in a log, and state its cost.
9. Threads versus processes versus asyncio: when do you pick each?
10. Given a sorted list and a target, how do you find a pair that sums to it in O(n)?
