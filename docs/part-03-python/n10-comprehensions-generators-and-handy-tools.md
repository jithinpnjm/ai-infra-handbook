---
id: "py-10"
title: "Python 10: Comprehensions, generators and handy tools"
sidebar_label: "Python 10: Comprehensions and handy tools"
sidebar_position: 10
description: "List, dict and set comprehensions, generators and yield, any and all, sorting, Counter, defaultdict and dates and times, with a worked log-analysis example."
---

# Python 10: Comprehensions, generators and handy tools

**Time:** about 75 minutes. **You need:** Python 9. **You will build:** a compact log analyser.

You now know enough Python to write any script. This chapter teaches the small tools that make scripts shorter and clearer. None of them is required, but you will see them in almost all real code, so you need to be able to read them.

## 10.1 List comprehensions

A **comprehension** builds a list from another collection in one line.

![A for loop beside the equivalent comprehension, with the three parts labelled](./img/py10-comprehension.svg)

*Figure 10.1. A comprehension has an expression, a source, and an optional filter.*

```python
temps = [71.5, 83.0, 65.2, 93.1]

result = []
for t in temps:
    if t > 80:
        result.append(t * 2)
print(result)

result2 = [t * 2 for t in temps if t > 80]
print(result2)
print(result == result2)
```

```text
[166.0, 186.2]
[166.0, 186.2]
True
```

Read the comprehension as English: "give `t * 2` **for** each `t` **in** `temps` **if** `t > 80`".

```python
hosts = ["gpu-01", "gpu-02", "cpu-01"]
print([h.upper() for h in hosts])
print([h for h in hosts if h.startswith("gpu")])
print([len(h) for h in hosts])
print([(i, h) for i, h in enumerate(hosts)])
```

```text
['GPU-01', 'GPU-02', 'CPU-01']
['gpu-01', 'gpu-02']
[6, 6, 6]
[(0, 'gpu-01'), (1, 'gpu-02'), (2, 'cpu-01')]
```

### Dict and set comprehensions

```python
hosts = ["gpu-01", "gpu-02", "cpu-01"]
temps = [71.5, 83.0, 65.2]

by_host = {h: t for h, t in zip(hosts, temps)}
print(by_host)

racks = {h.split("-")[0] for h in hosts}
print(sorted(racks))

hot = {h: t for h, t in by_host.items() if t > 70}
print(hot)
```

```text
{'gpu-01': 71.5, 'gpu-02': 83.0, 'cpu-01': 65.2}
['cpu', 'gpu']
{'gpu-01': 71.5, 'gpu-02': 83.0}
```

- `{key: value for ...}` builds a dict.
- `{item for ...}` builds a set, so duplicates disappear.

**Rule of thumb:** if the comprehension is longer than one short line, or nests two loops, write a normal `for` loop. Readability beats cleverness.

## 10.2 any and all

```python
temps = [71.5, 83.0, 65.2]
print(any(t > 80 for t in temps))
print(all(t > 60 for t in temps))
print(any([]), all([]))
```

```text
True
True
False True
```

- `any(...)` is true if **at least one** item is true. It stops at the first true one.
- `all(...)` is true if **every** item is true.
- On an empty collection, `any` is `False` and `all` is `True`. Keep that in mind.

## 10.3 Generators

A list holds all its items in memory. A **generator** produces items one at a time, only when asked.

![A list builds a million numbers up front; a generator makes one at a time](./img/py10-generator.svg)

*Figure 10.2. Use a generator for large data, or when you may stop early.*

```python
def count_up(limit):
    n = 1
    while n <= limit:
        yield n
        n += 1

gen = count_up(3)
print(next(gen))
print(next(gen))
print(list(gen))
print(list(gen))
```

```text
1
2
[3]
[]
```

- A function that contains `yield` becomes a generator function. Calling it does not run the body. It returns a generator object.
- `next(gen)` runs the body until the next `yield`, hands back that value, and **pauses** there.
- `list(gen)` collects whatever is left, which is why the first `list` gives `[3]`.
- After that the generator is **exhausted**. A second `list` gives `[]`. A generator can be used only once.

A generator expression looks like a comprehension with round brackets:

```python
total = sum(n * n for n in range(1000000))
print(total)
print(sum([1, 2, 3]), sum(n for n in [1, 2, 3]))
```

```text
333332833333500000
6 6
```

This sums a million squares without ever building the list. When the only thing you do is loop or `sum`, drop the square brackets.

### Reading a big file lazily

```python
from pathlib import Path

Path("big.log").write_text("a ERROR x\nb INFO y\nc ERROR z\n", encoding="utf-8")

def errors(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if " ERROR " in line:
                yield line.strip()

for line in errors("big.log"):
    print(line)
```

```text
a ERROR x
c ERROR z
```

`errors` reads one line at a time and hands back only the matching lines. Even a 50 GB log would use almost no memory.

## 10.4 Sorting

```python
rows = [("gpu-02", 83.0), ("gpu-01", 71.5), ("gpu-03", 83.0)]

print(sorted(rows))
print(sorted(rows, key=lambda r: r[1]))
print(sorted(rows, key=lambda r: (-r[1], r[0])))
print(max(rows, key=lambda r: r[1]))
```

```text
[('gpu-01', 71.5), ('gpu-02', 83.0), ('gpu-03', 83.0)]
[('gpu-01', 71.5), ('gpu-02', 83.0), ('gpu-03', 83.0)]
[('gpu-02', 83.0), ('gpu-03', 83.0), ('gpu-01', 71.5)]
('gpu-02', 83.0)
```

- `key=` says what to sort by. `sorted` is stable, so ties keep their original order.
- `(-r[1], r[0])` sorts by temperature **descending** (the minus flips it), then by name ascending. A tuple key lets you sort by several things.
- `max(..., key=...)` returns the first item with the largest key, which is `gpu-02`.

## 10.5 Counter and defaultdict

![Counter and defaultdict compared with a hand-written counting loop](./img/py10-counter.svg)

*Figure 10.3. Two tools from `collections` remove the "is the key there yet?" test.*

```python
from collections import Counter, defaultdict

levels = ["INFO", "ERROR", "INFO", "WARN", "ERROR", "INFO"]
c = Counter(levels)
print(c)
print(c["INFO"], c["MISSING"])
print(c.most_common(2))

groups = defaultdict(list)
for host, rack in [("gpu-01", "R1"), ("gpu-02", "R2"), ("gpu-03", "R1")]:
    groups[rack].append(host)
print(dict(groups))
```

```text
Counter({'INFO': 3, 'ERROR': 2, 'WARN': 1})
3 0
[('INFO', 3), ('ERROR', 2)]
{'R1': ['gpu-01', 'gpu-03'], 'R2': ['gpu-02']}
```

- `Counter(items)` counts every distinct item. A missing key counts as `0` instead of raising an error. `.most_common(n)` gives the top `n`.
- `defaultdict(list)` is a dict where a missing key automatically starts as an empty list. You can `append` straight away.

## 10.6 Dates and times

```python
from datetime import datetime, timedelta

t = datetime(2026, 12, 5, 10, 30, 0)
print(t)
print(t.strftime("%Y-%m-%d %H:%M"))
print(t + timedelta(hours=2, minutes=15))

parsed = datetime.strptime("2026-12-05 10:00:01", "%Y-%m-%d %H:%M:%S")
print(parsed.hour, parsed.minute)
print(t - parsed)
print((t - parsed).total_seconds())
```

```text
2026-12-05 10:30:00
2026-12-05 10:30
2026-12-05 12:45:00
10 0
0:29:59
1799.0
```

- `datetime(...)` makes a moment in time. Subtracting two datetimes gives a `timedelta` (a length of time).
- `strftime(format)` turns a datetime into text. `strptime(text, format)` parses text into a datetime. Remember: "f" for format-out, "p" for parse-in.
- Format codes: `%Y` year, `%m` month, `%d` day, `%H` hour, `%M` minute, `%S` second.
- `.total_seconds()` converts a `timedelta` into a plain number.

For timestamps that cross time zones, store and compare times in **UTC** (`datetime.now(timezone.utc)`) and convert only for display.

## 10.7 Mini-project: analyse a log

```python
from collections import Counter
from datetime import datetime

lines = [
    "2026-12-05 10:00:01 ERROR gpu-02 ecc error",
    "2026-12-05 10:00:09 INFO gpu-01 heartbeat",
    "2026-12-05 10:01:30 ERROR gpu-02 ecc error",
    "2026-12-05 10:02:00 ERROR gpu-03 thermal",
    "2026-12-05 10:03:00 INFO gpu-01 heartbeat",
]

def parse(line):
    date, time, level, host, *msg = line.split()
    when = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M:%S")
    return when, level, host, " ".join(msg)

events = [parse(l) for l in lines]
errors = [e for e in events if e[1] == "ERROR"]

by_host = Counter(host for _, _, host, _ in errors)
print(by_host.most_common())

first, last = errors[0][0], errors[-1][0]
print("error window:", last - first)

noisy = [h for h, n in by_host.items() if n >= 2]
print("noisy hosts:", noisy)
print(any(m == "thermal" for *_, m in errors))
```

```text
[('gpu-02', 2), ('gpu-03', 1)]
error window: 0:01:59
noisy hosts: ['gpu-02']
True
```

Line by line:

1. `date, time, level, host, *msg = line.split()` unpacks the first four words and puts all the remaining words into the list `msg`. The star means "collect the rest".
2. `parse` returns a tuple, and the first list comprehension applies it to every line.
3. The second comprehension filters to only `ERROR` events.
4. `Counter(host for _, _, host, _ in errors)` counts hosts. The underscore `_` is the usual name for "I do not need this part".
5. Subtracting two datetimes gives the span between the first and last error.
6. The last two lines use a comprehension and `any` to answer yes/no questions.

## 10.8 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Reusing an exhausted generator | Second loop gives nothing | Call the generator function again, or use a list. |
| Unreadable nested comprehension | Nobody understands it | Use a normal loop. |
| Sorting then forgetting `reverse=True` | Wrong order | `sorted(x, reverse=True)` |
| Parsing dates with the wrong format string | `ValueError` | Match every character: `"%Y-%m-%d %H:%M:%S"`. |
| Comparing datetimes of different zones | Wrong results or error | Use UTC everywhere internally. |
| `any()` / `all()` on an empty list | Surprising results | Remember `any([])` is `False`, `all([])` is `True`. |

## 10.9 Practice

1. Make a list of the squares of the even numbers from 1 to 10 using a comprehension.
2. Build a dict that maps each word in `["a", "b", "c"]` to its uppercase form, using a dict comprehension.
3. Write a generator `evens(limit)` that yields even numbers up to `limit`.
4. Given `words = "a b a c b a".split()`, print the most common word.

<details>
<summary>Answers</summary>

1. `[n * n for n in range(1, 11) if n % 2 == 0]` gives `[4, 16, 36, 64, 100]`.
2. `{w: w.upper() for w in ["a", "b", "c"]}` gives `{'a': 'A', 'b': 'B', 'c': 'C'}`.
3. ```python
   def evens(limit):
       for n in range(2, limit + 1, 2):
           yield n
   ```
4. ```python
   from collections import Counter
   print(Counter("a b a c b a".split()).most_common(1)[0][0])
   ```
   This prints `a`.

</details>

## 10.10 Check yourself

1. What are the three parts of a list comprehension?
2. What is the difference between `[...]` and `(...)` around `x for x in data`?
3. Why can you loop over a generator only once?
4. How do you sort by temperature, highest first?
5. What does `Counter` return for a key it has not seen?
6. What is the difference between `strftime` and `strptime`?

<details>
<summary>Answers</summary>

1. The expression to keep, the loop over a source, and an optional `if` filter.
2. Square brackets build a whole list in memory. Round brackets make a generator that produces items on demand.
3. It produces each item once and then it is used up.
4. `sorted(rows, key=lambda r: r[1], reverse=True)`.
5. `0`.
6. `strftime` turns a datetime into text. `strptime` parses text into a datetime.

</details>

## 10.11 What you learned

- Comprehensions build lists, dicts and sets in one readable line. Keep them short.
- `any` and `all` answer yes/no questions about a collection.
- Generators (`yield`) produce items lazily and save memory.
- `sorted` and `max` accept a `key=` function. A tuple key sorts by several fields.
- `Counter` and `defaultdict` remove counting boilerplate.
- `datetime` and `timedelta` handle dates. Use UTC internally.

**Next:** Python 11 shows how to run other programs, read command-line options and write logs.
