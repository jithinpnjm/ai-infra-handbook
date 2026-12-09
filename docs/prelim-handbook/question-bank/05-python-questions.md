---
id: "qb-05"
title: "Python question bank"
sidebar_label: "5. Python"
sidebar_position: 5
description: "Python interview questions, tricks and one-liners an SRE should remember, with tested code and output."
---

# Python question bank

Every snippet was run; the output shown is real. Interviews test whether you can read, write and reason about small programs, usually over logs, files, commands and data.

## The ten things to remember

1. **Mutable default arguments are shared** between calls: use `None` and create the list inside.
2. **`is` compares identity, `==` compares values**; `b = a` is not a copy; `a.copy()` is shallow, `deepcopy` is deep.
3. **Truthiness:** `0`, `""`, `[]`, `{}`, `None` are false; test `is None` when 0 is valid.
4. **Dict and set lookups are O(1)**, list `in` is O(n): use a set or dict when you check membership often.
5. **Counter / defaultdict / sorted(key=)** solve most counting and grouping questions.
6. **Generators are lazy** and one-use: use them for big files and streams.
7. **Always use `with open(...)`**, a timeout on network calls, and the narrowest `except`.
8. **Threads for waiting (I/O), processes for computing (CPU)**, because of the GIL; asyncio for very many connections.
9. **Run commands with a list and `check=True`/`capture_output=True`**; never `shell=True` with untrusted text.
10. **Say the complexity** with the variables named; say the brute force first.

For the HackerRank-style problems with walk-throughs, see **7. Coding: 30 problems**.

## A. Language basics that get asked

### 1. Mutable vs immutable, and the mutable default trap?
Lists, dicts and sets can change in place; ints, strings and tuples cannot. A default argument is created **once**, so a mutable default is shared between calls.

```python
def bad(item, bucket=[]):
    bucket.append(item)
    return bucket

def good(item, bucket=None):
    if bucket is None:
        bucket = []
    bucket.append(item)
    return bucket

print(bad(1), bad(2))
print(good(1), good(2))
```

```text
[1, 2] [1, 2]
[1] [2]
```

### 2. `is` vs `==`, and copying lists?
`==` compares values, `is` compares identity. `b = a` makes a second name for the same list; `a.copy()` or `a[:]` is a shallow copy (nested lists are still shared); `copy.deepcopy` copies everything.

```python
a = [[1], [2]]
b = a
c = a.copy()
a[0].append(9)
print(b)
print(c)
print(a == c, a is c)
```

```text
[[1, 9], [2]]
[[1, 9], [2]]
True False
```

### 3. What does `*args` / `**kwargs` do?
`*args` collects extra positional arguments into a tuple, `**kwargs` collects keyword arguments into a dict. The same symbols unpack when calling.

```python
def show(*args, **kwargs):
    print(args, kwargs)

show(1, 2, host="gpu-01")
nums = [1, 2]
opts = {"host": "gpu-02"}
show(*nums, **opts)
```

```text
(1, 2) {'host': 'gpu-01'}
(1, 2) {'host': 'gpu-02'}
```

### 4. Truthiness and None checks?
False values: `0`, `0.0`, `""`, `[]`, `{}`, `set()`, `None`, `False`. Use `is None` to test for None, because `0` and `""` are also falsy: `if not x` is wrong when 0 is a valid value.

### 5. What is a closure and the late-binding trap?
A function remembers variables from the scope it was defined in. Lambdas created in a loop all see the **final** value of the loop variable unless you bind it as a default.

```python
funcs = [lambda: i for i in range(3)]
print([f() for f in funcs])
fixed = [lambda i=i: i for i in range(3)]
print([f() for f in fixed])
```

```text
[2, 2, 2]
[0, 1, 2]
```

### 6. How do decorators work?
A decorator is a function that takes a function and returns a replacement. `@timed` above `def f` means `f = timed(f)`. Use `functools.wraps` to keep the name and docstring.

```python
import functools, time

def timed(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        t = time.perf_counter()
        r = fn(*a, **k)
        print(fn.__name__, "took", round(time.perf_counter() - t, 1), "s")
        return r
    return wrapper

@timed
def work():
    time.sleep(0.1)
    return "done"

print(work())
```

```text
work took 0.1 s
done
```

### 7. Generators vs lists?
A generator (`yield` or `(x for x in ...)`) produces items lazily, one at a time, using almost no memory. Use it for big files and streams; a list when you need to reuse or index the data. A generator can only be consumed once.

```python
def read_errors(lines):
    for line in lines:
        if "ERROR" in line:
            yield line.strip()

log = ["ok", "ERROR disk", "ok", "ERROR net"]
gen = read_errors(log)
print(next(gen))
print(list(gen))
```

```text
ERROR disk
['ERROR net']
```

### 8. Context managers and why `with open`?
`with` guarantees cleanup (file closed, lock released) even if an exception occurs. Write your own with `contextlib.contextmanager` or `__enter__/__exit__`.

### 9. Exceptions: the pattern to know?
```python
try:
    value = int("abc")
except ValueError as e:
    print("bad number:", e)
else:
    print("ok", value)
finally:
    print("always runs")
```

```text
bad number: invalid literal for int() with base 10: 'abc'
always runs
```

Catch the narrowest exception you can; never a bare `except:`; use `raise ... from e` to keep the cause. Retry only idempotent operations.

### 10. The GIL: threads or processes?
CPython runs Python bytecode in one thread at a time (the GIL). **Threads** help I/O-bound work (network, disk) because the GIL is released while waiting. **Processes** (`multiprocessing`, `ProcessPoolExecutor`) use many cores for CPU-bound work. **asyncio** handles very many concurrent I/O tasks in one thread.

## B. Collections: the tools that solve most problems

### 11. Count things quickly.
```python
from collections import Counter, defaultdict

codes = [200, 500, 200, 404, 500, 500]
print(Counter(codes).most_common(2))

by_host = defaultdict(list)
for host, ms in [("a", 10), ("b", 30), ("a", 20)]:
    by_host[host].append(ms)
print(dict(by_host))
```

```text
[(500, 3), (200, 2)]
{'a': [10, 20], 'b': [30]}
```

### 12. Sort by a key, and sort dict items?
```python
rows = [("gpu-02", 91), ("gpu-01", 78), ("gpu-03", 91)]
print(sorted(rows, key=lambda r: (-r[1], r[0])))
temps = {"a": 70, "b": 55, "c": 80}
print(sorted(temps.items(), key=lambda kv: kv[1], reverse=True)[:2])
```

```text
[('gpu-02', 91), ('gpu-03', 91), ('gpu-01', 78)]
[('c', 80), ('a', 70)]
```

### 13. Comprehensions, `zip`, `enumerate`, `any/all`?
```python
hosts = ["a", "b", "c"]
temps = [70, 85, 60]
print({h: t for h, t in zip(hosts, temps)})
print([h for h, t in zip(hosts, temps) if t > 65])
print(any(t > 80 for t in temps), all(t > 50 for t in temps))
for i, h in enumerate(hosts, start=1):
    print(i, h)
```

```text
{'a': 70, 'b': 85, 'c': 60}
['a', 'b']
True True
1 a
2 b
3 c
```

### 14. Sets for membership, duplicates and differences?
`x in set` is O(1) (a list is O(n)). Use sets for "what is in A but not B".

```python
expected = {"a", "b", "c"}
seen = {"a", "c", "d"}
print(expected - seen, seen - expected, sorted(expected & seen))
print(list(dict.fromkeys([3, 1, 3, 2, 1])))
```

```text
{'b'} {'d'} ['a', 'c']
[3, 1, 2]
```

(Set printing order is not guaranteed for strings, so sort before printing. `dict.fromkeys` removes duplicates and keeps the original order.)

### 15. Time complexity cheat list?
list index O(1), append O(1) amortised, `insert(0, x)` / `pop(0)` / `x in list` O(n); dict/set get, set, `in` O(1) average; `sorted` O(n log n); `heapq` push/pop O(log n); `deque` append/popleft O(1). Say the variable (n = lines) and whether it is average or worst case.

## C. Strings, files, JSON, logs

### 16. Parse a log line.
```python
line = '2026-12-09 10:15:02 ERROR host=gpu-07 latency=412ms msg="disk full"'
date, time_, level, *rest = line.split(" ", 3)
fields = dict(p.split("=", 1) for p in rest[0].split() if "=" in p)
print(level, fields["host"], fields["latency"])
```

```text
ERROR gpu-07 412ms
```

For harder formats use `re`:

```python
import re
line = 'ERROR host=gpu-07 latency=412ms'
m = re.search(r"latency=(\d+)ms", line)
print(int(m.group(1)))
```

```text
412
```

### 17. Read a big file without loading it all?
Iterate the file object (it yields one line at a time).

```python
import tempfile, os
path = os.path.join(tempfile.mkdtemp(), "app.log")
with open(path, "w") as f:
    f.write("ok\nERROR a\nok\nERROR b\n")
count = 0
with open(path) as f:
    for line in f:
        if "ERROR" in line:
            count += 1
print(count)
```

```text
2
```

### 18. JSON in and out?
`json.loads(text)` / `json.load(file)` to Python; `json.dumps(obj, indent=2)` / `json.dump(obj, file)` back. Keys become strings; tuples become lists. Use `.get("key", default)` for optional fields.

```python
import json
data = json.loads('{"host": "gpu-01", "gpus": [{"id": 0, "temp": 71}, {"id": 1, "temp": 88}]}')
hot = [g["id"] for g in data["gpus"] if g["temp"] > 80]
print(hot)
print(json.dumps({"hot": hot}))
```

```text
[1]
{"hot": [1]}
```

### 19. f-strings and formatting?
```python
name, pct, n = "gpu-01", 0.8765, 1234567
print(f"{name:<8}|{pct:.1%}|{n:,}|{n:>10}")
```

```text
gpu-01  |87.6%|1,234,567|   1234567
```

### 20. `pathlib` and `os`?
`Path("/var/log").glob("*.log")`, `p.read_text()`, `p.exists()`, `p.parent`, `p.stem`, `p / "sub"`. Prefer pathlib over string joins.

## D. Running commands, CLIs, logging

### 21. Run a shell command safely.
Use a list, not a string, and capture output; check the return code. Never build commands from untrusted text with `shell=True`.

```python
import subprocess
r = subprocess.run(["echo", "hello"], capture_output=True, text=True, timeout=5, check=True)
print(r.stdout.strip(), r.returncode)
```

```text
hello 0
```

### 22. A small CLI with `argparse`?
```python
import argparse
p = argparse.ArgumentParser()
p.add_argument("path")
p.add_argument("--top", type=int, default=3)
args = p.parse_args(["app.log", "--top", "5"])
print(args.path, args.top)
```

```text
app.log 5
```

### 23. Logging instead of print?
`logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")`, then `logging.info(...)`, `logging.exception(...)` inside `except`. Levels: DEBUG, INFO, WARNING, ERROR, CRITICAL. Exit non-zero on failure with `sys.exit(1)`.

### 24. Calling an HTTP API with retry?
Use `requests` with a timeout always. Retry only on transient failures (connection errors, 429, 5xx) with exponential backoff plus jitter.

```python
import random, time

def backoff(attempt, base=0.5, cap=8.0):
    return min(cap, base * 2 ** attempt) * random.uniform(0.5, 1.0)

print([round(min(8.0, 0.5 * 2 ** a), 1) for a in range(6)])
```

```text
[0.5, 1.0, 2.0, 4.0, 8.0, 8.0]
```

## E. Concurrency

### 25. Run many checks in parallel?
```python
from concurrent.futures import ThreadPoolExecutor

def check(host):
    return host, len(host)

hosts = ["gpu-01", "gpu-02", "gpu-03"]
with ThreadPoolExecutor(max_workers=3) as pool:
    for host, n in pool.map(check, hosts):
        print(host, n)
```

```text
gpu-01 6
gpu-02 6
gpu-03 6
```

`pool.map` keeps input order. For results as they finish, use `submit` and `as_completed`. Shared state needs a `Lock`.

## F. Classic interview problems (patterns)

### 26. Two Sum (hash map).
```python
def two_sum(nums, target):
    seen = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return [seen[target - n], i]
        seen[n] = i

print(two_sum([2, 7, 11, 15], 9))
```

```text
[0, 1]
```

### 27. Valid parentheses (stack).
```python
def valid(s):
    pairs = {")": "(", "]": "[", "}": "{"}
    st = []
    for ch in s:
        if ch in pairs.values():
            st.append(ch)
        elif ch in pairs:
            if not st or st.pop() != pairs[ch]:
                return False
    return not st

print(valid("{[()]}"), valid("(]"))
```

```text
True False
```

### 28. Sliding window: longest substring without repeats.
```python
def longest(s):
    last, start, best = {}, 0, 0
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= start:
            start = last[ch] + 1
        last[ch] = i
        best = max(best, i - start + 1)
    return best

print(longest("abcabcbb"))
```

```text
3
```

### 29. Top K frequent (heap or Counter).
```python
from collections import Counter
words = "a b a c b a".split()
print(Counter(words).most_common(2))
```

```text
[('a', 3), ('b', 2)]
```

### 30. Merge intervals (sort, then sweep).
```python
def merge(iv):
    out = []
    for s, e in sorted(iv):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out

print(merge([[1, 3], [2, 6], [8, 10], [15, 18]]))
```

```text
[[1, 6], [8, 10], [15, 18]]
```

### 31. Rate limiter: token bucket.
```python
class TokenBucket:
    def __init__(self, rate, burst):
        self.rate, self.burst, self.tokens, self.t = rate, burst, burst, 0.0

    def allow(self, now):
        self.tokens = min(self.burst, self.tokens + (now - self.t) * self.rate)
        self.t = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False

tb = TokenBucket(rate=1, burst=2)
print([tb.allow(t) for t in (0, 0.1, 0.2, 1.3)])
```

```text
[True, True, False, True]
```

### 32. LRU cache in two lines.
```python
from functools import lru_cache

@lru_cache(maxsize=2)
def f(x):
    print("compute", x)
    return x * 2

f(1); f(1); f(2); f(3); f(1)
```

```text
compute 1
compute 2
compute 3
compute 1
```

## G. How to behave in the coding round

1. **Clarify** inputs, sizes and edge cases (empty, one item, duplicates, negative numbers).
2. **Examples** by hand, including one edge case.
3. **Say the brute force** aloud and its cost; then improve with a hash map, sort, two pointers, a stack, a heap or a window.
4. **Code** simply with clear names. **Test** by tracing your example. **State complexity** with the variables named.
5. If stuck, trace the smallest example, ask for a hint and say what you already tried. Thinking aloud is scored.
