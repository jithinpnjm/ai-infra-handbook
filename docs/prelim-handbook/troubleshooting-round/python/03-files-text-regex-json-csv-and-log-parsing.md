---
id: "tr-py-03"
title: "Files, Text, Regex, JSON, CSV and Log Parsing"
sidebar_label: "3. Files, regex, JSON/CSV, logs"
sidebar_position: 3
description: "Reading and writing files safely, text handling, regular expressions, JSON and CSV, and building a log parser that counts and aggregates, with runnable examples and practice problems."
---

# Files, Text, Regex, JSON, CSV and Log Parsing

A customer says their requests failed between 14:00 and 14:20. The load balancer wrote an access log that is 3 GB. You cannot open it in an editor. You can search it with `grep`, but the question is richer: which paths failed, from which clients, and how many per minute? The answer is a small program that reads the file one line at a time, picks the fields out of each line, and adds them up. That program is the heart of most SRE coding questions.

This chapter shows how to read and write files without leaks, how to handle text and bytes, how to use regular expressions, how to read JSON and CSV, and how to put all of it together into a log parser you can write in ten minutes.

## Text, bytes and encodings

Computers store bytes. Text is bytes plus an agreement about meaning. That agreement is called an encoding. The most common one is UTF-8.

- `str` holds text. `"é"` is one character.
- `bytes` holds raw numbers from 0 to 255. `b"abc"` is bytes.
- `text.encode("utf-8")` turns `str` into `bytes`.
- `data.decode("utf-8")` turns `bytes` into `str`.

```python
text = "naïve café"
raw = text.encode("utf-8")
print(len(text), len(raw))        # 10 12, accented letters take two bytes
print(raw.decode("utf-8") == text)  # True
print(b"\xff".decode("utf-8", errors="replace"))   # a replacement mark, no crash
```

Logs often contain bad bytes. If you decode with the default strictness, one bad byte raises `UnicodeDecodeError` and stops your whole run. When you open a file, pass `errors="replace"` or `errors="ignore"` so a stray byte does not kill a three-hour job. Also always pass `encoding="utf-8"` explicitly, because the default depends on the machine.

## Opening files the safe way

A file object is a handle to something on disk. You must close it when you finish, or you leak a file descriptor, which is a limited resource. The `with` statement closes it for you, even when an error happens.

```python
from pathlib import Path
import tempfile, os

folder = Path(tempfile.mkdtemp())
path = folder / "notes.txt"

with open(path, "w", encoding="utf-8") as f:
    f.write("first line\n")
    f.write("second line\n")

with open(path, encoding="utf-8") as f:
    for line in f:                 # one line at a time
        print(line.rstrip("\n"))
```

The second argument to `open` is the mode.

| Mode | Meaning |
| --- | --- |
| `"r"` | read text. The default |
| `"w"` | write, and wipe the file first |
| `"a"` | append to the end |
| `"x"` | create, and fail if it exists |
| `"rb"`, `"wb"` | read or write bytes |
| `"r+"` | read and write |

Be careful with `"w"`. It erases the file the moment you open it, before you write a single character.

### Reading: three ways, three costs

```python
with open(path, encoding="utf-8") as f:
    everything = f.read()          # whole file into memory, one string

with open(path, encoding="utf-8") as f:
    lines = f.readlines()          # whole file, as a list of lines

with open(path, encoding="utf-8") as f:
    for line in f:                 # streaming, constant memory
        pass
```

For small files any of these is fine. For a 3 GB log, only the last one works, because it holds one line at a time. The rule is simple: iterate over the file object unless you truly need everything at once. Say this in an interview. It shows you think about memory.

Each line from the file includes its newline character at the end. Use `line.rstrip("\n")` or `line.strip()` before you work on it.

### Writing safely

If your program crashes halfway through writing a config, you can be left with a half-written file. The safe pattern is to write to a temporary file in the same folder, then rename it over the target. A rename is atomic on the same filesystem, which means readers see either the old file or the new one, never a mix.

```python
def write_atomic(path, text):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())       # ask the OS to push data to disk
    os.replace(tmp, path)          # atomic swap

write_atomic(folder / "config.txt", "retries=3\n")
print((folder / "config.txt").read_text())
```

### Pathlib in one minute

`pathlib.Path` treats paths as objects instead of strings. Chapter 4 uses it more. Here are the basics.

```python
p = Path("/var/log/nginx/access.log")
print(p.name, p.stem, p.suffix, p.parent)   # access.log access .log /var/log/nginx
print(p.exists())
print(Path("logs") / "2026" / "app.log")    # joins with the right slash

for item in folder.glob("*.txt"):           # files matching a pattern
    print(item.name, item.stat().st_size)
```

`Path.read_text()` and `write_text()` are quick for small files. `Path.rglob("*.log")` walks the folders below.

### Handling large files

Three habits keep you safe.

1. Iterate line by line.
2. Do not build a huge list of every line. Keep only counters or aggregates.
3. For a log that is still being written, remember the file position with `f.tell()` and `f.seek()`, or read the last part only. The `tail -f` idea in Python is a loop that reads new lines, sleeps briefly and tries again.

```python
def tail_lines(path, n):
    from collections import deque
    with open(path, encoding="utf-8", errors="replace") as f:
        return list(deque(f, maxlen=n))     # keeps only the last n lines

(folder / "big.log").write_text("".join(f"line {i}\n" for i in range(1000)))
print(tail_lines(folder / "big.log", 2))    # ['line 998\n', 'line 999\n']
```

Passing the file to `deque` with `maxlen` is a neat trick. It streams the whole file but remembers only the last n lines.

## String tools for text

Before you reach for regex, try plain string methods. They are faster and easier to read.

```python
line = "2026-12-14T14:03:22Z host=web1 level=ERROR msg=\"upstream timed out\""

print(line.split(" ", 1))          # split once
print(line.partition(" "))         # head, separator, rest
print("ERROR" in line)
print(line.find("level="))         # index, or -1 when absent
print(line.index("host="))         # index, or ValueError when absent
print(line.lower().count("e"))
print("a,b,,c".split(","))         # ['a', 'b', '', 'c'], keeps empty parts
print("  a   b ".split())          # ['a', 'b'], splits on any whitespace
print("x".center(5, "-"), "7".zfill(3))
```

The difference between `split()` and `split(" ")` is a common trap. With no argument, `split()` collapses runs of whitespace and ignores the ends. With one space it keeps empty strings.

For fixed-format logs, such as the standard access log, `split` often beats regex. A line like `10.0.0.5 - - [14/Dec/2026:14:03:22 +0000] "GET /pay HTTP/1.1" 502 120` can be cut with `split()` and a little indexing. But the quoted part makes it fragile, which is when regex or `shlex.split` shines.

## Regular expressions

![Regular expressions for logs](/img/tr/py-03/01-regex.jpg)

*Figure 3.1. A log line, named groups, regex building blocks, the re functions and the greedy trap.*

A regular expression, or regex, is a short pattern that describes a shape of text. Python's `re` module runs it.

The building blocks:

| Piece | Meaning |
| --- | --- |
| `.` | any one character except newline |
| `\d`, `\w`, `\s` | a digit, a word character, whitespace |
| `\D`, `\W`, `\S` | the opposites |
| `[abc]`, `[0-9]`, `[^x]` | one character from a set, a range, or not in a set |
| `*`, `+`, `?` | zero or more, one or more, zero or one |
| `{3}`, `{2,5}` | exactly three, two to five |
| `^`, `$` | start and end of the text |
| `\b` | a word boundary |
| `( )` | a group, which captures the matched text |
| `(?P<name> )` | a named group |
| `\|` | or |

Always write patterns as raw strings, with an `r` in front, such as `r"\d+"`. Without it, Python treats the backslash itself as special, and `"\d"` triggers warnings.

### The main functions

```python
import re

line = '10.0.0.5 - - [14/Dec/2026:14:03:22 +0000] "GET /pay HTTP/1.1" 502 120'

print(re.search(r"\d+\.\d+\.\d+\.\d+", line).group())   # 10.0.0.5
print(re.match(r"\d+", line).group())                   # 10, anchored at the start
print(re.findall(r"\b\d{3}\b", line))                   # ['502', '120']
print(re.sub(r"\d+\.\d+\.\d+\.\d+", "x.x.x.x", line)[:20])
print(re.split(r"[ ,]+", "a, b  c,d"))                  # ['a', 'b', 'c', 'd']
```

- `search` finds the pattern anywhere and returns a match object, or `None`.
- `match` requires the pattern to start at the beginning.
- `fullmatch` requires the whole string to match.
- `findall` returns all matches as a list.
- `finditer` yields match objects one at a time, good for big text.
- `sub` replaces matches.

A match object may be `None`, so check before you use it. Calling `.group()` on `None` raises `AttributeError`, the most common regex bug.

### Groups

```python
pattern = re.compile(
    r'(?P<ip>\S+) \S+ \S+ \[(?P<ts>[^\]]+)\] '
    r'"(?P<method>\w+) (?P<path>\S+) [^"]*" '
    r'(?P<status>\d{3}) (?P<size>\d+|-)'
)

m = pattern.match(line)
if m:
    print(m.group("ip"), m.group("status"))   # 10.0.0.5 502
    print(m.groupdict())
```

Compile once with `re.compile` and reuse the result. Python caches patterns, but compiling outside the loop makes the intent plain and saves lookups.

### Greedy and lazy

By default, `*` and `+` are greedy. They take as much text as they can. Add a `?` to make them lazy and take as little as possible.

```python
html = "<b>one</b><b>two</b>"
print(re.findall(r"<b>.*</b>", html))     # ['<b>one</b><b>two</b>'], greedy
print(re.findall(r"<b>.*?</b>", html))    # ['<b>one</b>', '<b>two</b>'], lazy
```

### Flags and a warning

`re.IGNORECASE` ignores case. `re.MULTILINE` makes `^` and `$` match at every line. `re.VERBOSE` lets you add spaces and comments inside a long pattern, which helps readability.

One serious warning: some patterns can take exponential time on certain input, an issue called catastrophic backtracking. Nested repeats such as `(a+)+$` are the typical culprit. In a log pipeline, one bad line can freeze the process. Keep patterns simple, anchor them, and avoid nested quantifiers.

When regex is the wrong tool: parsing JSON, HTML or nested structures. Use a real parser. Regex is for flat patterns.

## JSON

![JSON in Python](/img/tr/py-03/02-json.jpg)

*Figure 3.2. JSON types, loads and dumps, load and dump, safe reads and JSON Lines.*

JSON is a text format for structured data. It is everywhere in operations: API responses, structured logs, cloud configuration, Kubernetes output with `-o json`.

| JSON | Python |
| --- | --- |
| object | dict |
| array | list |
| string | str |
| number | int or float |
| true, false | True, False |
| null | None |

```python
import json

doc = '{"service": "api", "replicas": 3, "ready": true, "tags": ["a", "b"], "owner": null}'
data = json.loads(doc)           # loads = load from string
print(data["service"], data["tags"][1], data["owner"])

out = json.dumps(data, indent=2, sort_keys=True)   # dumps = dump to string
print(out)

with open(path.with_suffix(".json"), "w", encoding="utf-8") as f:
    json.dump(data, f)                             # dump = write to file
with open(path.with_suffix(".json"), encoding="utf-8") as f:
    again = json.load(f)                           # load = read from file
print(again == data)
```

An easy way to remember: names ending in `s` work on strings. `load` and `dump` work on files.

Bad JSON raises `json.JSONDecodeError`, which is a kind of `ValueError`. Catch it.

```python
try:
    json.loads("{'single': 'quotes'}")
except json.JSONDecodeError as exc:
    print("bad json:", exc.msg, "at char", exc.pos)
```

JSON needs double quotes. Python dict syntax with single quotes is not valid JSON. Also, JSON object keys are always strings, so `{1: "a"}` becomes `{"1": "a"}` after a round trip. Sets, tuples and datetimes cannot be dumped directly. Tuples become lists. For other types pass `default=str`, or write a small converter.

Working with nested data safely, because API responses are often missing fields:

```python
resp = {"data": {"pods": [{"name": "a", "ready": True}, {"name": "b"}]}}

pods = resp.get("data", {}).get("pods", [])
not_ready = [p["name"] for p in pods if not p.get("ready", False)]
print(not_ready)    # ['b']
```

One JSON record per line is called JSON Lines. It is the format of most structured logs, and it streams well, since each line parses independently.

```python
log = ['{"level": "ERROR", "svc": "api"}', 'not json', '{"level": "INFO", "svc": "db"}']
errors = 0
for raw in log:
    try:
        rec = json.loads(raw)
    except json.JSONDecodeError:
        continue            # skip damaged lines, but count them in real code
    if rec.get("level") == "ERROR":
        errors += 1
print(errors)    # 1
```

## CSV

CSV is rows of comma-separated values, such as an export from a billing tool or a spreadsheet. Do not split on commas yourself, because quoted fields can hold commas. Use the `csv` module.

```python
import csv, io

sample = 'host,cpu,note\nweb1,45,"ok, mostly"\ndb1,91,hot\n'

reader = csv.DictReader(io.StringIO(sample))
for row in reader:
    print(row["host"], int(row["cpu"]), row["note"])

hot = [r["host"] for r in csv.DictReader(io.StringIO(sample)) if int(r["cpu"]) > 80]
print(hot)    # ['db1']

with open(folder / "out.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["host", "cpu"])
    w.writerows([("web1", 45), ("db1", 91)])
```

Notes:

- `DictReader` uses the header row as keys. `csv.reader` gives plain lists.
- Everything read from CSV is a string. Convert with `int()` and `float()`.
- Pass `newline=""` when opening a file for the csv module. Without it you may get blank lines on Windows.
- `io.StringIO` makes a string behave like a file, which is perfect for testing in an interview.

## Building a log parser

![Building a log parser](/img/tr/py-03/03-log-parser.jpg)

*Figure 3.3. Stream, extract, validate, count and report in constant memory.*

Now put the pieces together. A good parser follows five steps: read lazily, parse each line into a record, skip bad lines, aggregate, and report.

Say the input looks like this.

```text
2026-12-14T14:03:22Z web1 ERROR payments timeout after 30s
2026-12-14T14:03:25Z web2 INFO payments ok
2026-12-14T14:04:01Z web1 ERROR payments timeout after 30s
2026-12-14T14:04:07Z db1 WARN orders slow query
garbage line
```

```python
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

LINE = re.compile(
    r"^(?P<ts>\S+)\s+(?P<host>\S+)\s+(?P<level>[A-Z]+)\s+(?P<svc>\S+)\s+(?P<msg>.*)$"
)

def parse_line(line):
    """Return a dict, or None for a line we cannot parse."""
    m = LINE.match(line.strip())
    if not m:
        return None
    rec = m.groupdict()
    try:
        rec["ts"] = datetime.strptime(rec["ts"], "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None
    return rec

def summarize(lines):
    by_level = Counter()
    errors_by_host = Counter()
    per_minute = defaultdict(int)
    bad = 0
    for line in lines:
        rec = parse_line(line)
        if rec is None:
            bad += 1
            continue
        by_level[rec["level"]] += 1
        if rec["level"] == "ERROR":
            errors_by_host[rec["host"]] += 1
            per_minute[rec["ts"].strftime("%H:%M")] += 1
    return by_level, errors_by_host, dict(per_minute), bad

sample = """\
2026-12-14T14:03:22Z web1 ERROR payments timeout after 30s
2026-12-14T14:03:25Z web2 INFO payments ok
2026-12-14T14:04:01Z web1 ERROR payments timeout after 30s
2026-12-14T14:04:07Z db1 WARN orders slow query
garbage line
""".splitlines()

levels, hosts, minutes, bad = summarize(sample)
print(levels)                     # Counter({'ERROR': 2, 'INFO': 1, 'WARN': 1})
print(hosts.most_common(1))       # [('web1', 2)]
print(minutes)                    # {'14:03': 1, '14:04': 1}
print("bad lines:", bad)          # 1
```

Design choices worth saying out loud:

- `parse_line` is one small function that is easy to test alone.
- It returns `None` for bad input rather than crashing. The caller counts the failures, so you can say "1 line in 5 was unreadable" instead of silently dropping data.
- `summarize` takes any iterable of lines. In real use you pass an open file. In a test you pass a list. The same code works on both.
- Memory is proportional to the number of distinct keys, not the number of lines.

### Times and durations

The `datetime` module handles timestamps.

```python
from datetime import datetime, timedelta, timezone

t1 = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)
t2 = t1 + timedelta(minutes=90)
print(t2.isoformat())                  # 2026-12-14T15:30:00+00:00
print((t2 - t1).total_seconds())       # 5400.0
print(datetime.fromisoformat("2026-12-14T14:03:22+00:00").timestamp())
```

Work in UTC and store epoch seconds or timezone-aware objects. Mixing naive and aware datetimes raises `TypeError`. Floor a timestamp to a minute bucket with integer math: `epoch // 60 * 60`.

### Percentiles without a library

```python
def percentile(sorted_values, p):
    """Nearest-rank percentile. p between 0 and 100."""
    if not sorted_values:
        return None
    rank = max(1, -(-len(sorted_values) * p // 100))   # ceiling
    return sorted_values[int(rank) - 1]

latencies = sorted([12, 15, 11, 90, 14, 13, 200, 16, 12, 18])
print(percentile(latencies, 50), percentile(latencies, 95), percentile(latencies, 99))
# 14 200 200
```

The nearest-rank method picks an actual observed value, which is easy to explain. The standard library also has `statistics.quantiles` if you prefer interpolation.

## Common mistakes

1. Reading a huge file with `read()` or `readlines()` and running out of memory.
2. Forgetting `with`, so file handles leak.
3. Opening with `"w"` when you meant `"a"`, wiping the file.
4. Forgetting that lines keep their newline, then comparing wrongly.
5. Omitting `encoding="utf-8"` and getting different behaviour on different machines.
6. Using `re.match` when you meant `re.search`. `match` only works from the start.
7. Calling `.group()` on a `None` result from a failed match.
8. Not using a raw string for a regex.
9. Greedy patterns that swallow too much.
10. Splitting CSV on commas by hand and breaking quoted fields.
11. Treating CSV values as numbers. They are strings.
12. Using single quotes in JSON, or expecting integer keys to survive a round trip.
13. Crashing on one malformed log line instead of skipping and counting it.
14. Mixing naive and timezone-aware datetimes.
15. Building a list of every record when a counter would do.

## What interviewers look for

- You stream large files and say why.
- You write a parse function that returns `None` or raises a clear error for bad lines, and you count rejects.
- You can write a small regex with named groups and explain it, but you also know when `split` is simpler.
- You separate parsing from aggregation so each part is testable.
- You think about edge cases: empty file, blank lines, a line with missing fields, duplicate keys, timestamps out of order.
- You know the difference between `json.load` and `json.loads`.
- You choose `Counter` and `defaultdict` for aggregation without being asked.
- You mention time zones and the cost of the approach, such as "one pass, O(n) time, O(k) memory for k distinct keys."

## Practice problems

### Problem 1: Count status codes in an access log

Given access log lines, return a Counter of the status codes. Skip lines you cannot parse.

```python
import re
from collections import Counter

ACCESS = re.compile(r'"[A-Z]+ \S+ [^"]*" (\d{3}) ')

def status_counts(lines):
    counts = Counter()
    for line in lines:
        m = ACCESS.search(line)
        if m:
            counts[m.group(1)] += 1
    return counts

lines = [
    '1.1.1.1 - - [t] "GET /a HTTP/1.1" 200 10',
    '1.1.1.2 - - [t] "POST /b HTTP/1.1" 502 20',
    '1.1.1.1 - - [t] "GET /a HTTP/1.1" 200 10',
    'broken',
]
print(status_counts(lines))    # Counter({'200': 2, '502': 1})
```

One pass, O(n) time, O(k) space for k distinct codes.

### Problem 2: Top 3 clients by request count

From the same lines, return the three client IPs with the most requests.

```python
def top_clients(lines, n=3):
    counts = Counter(line.split(" ", 1)[0] for line in lines if line.strip())
    return counts.most_common(n)

print(top_clients(lines, 2))    # [('1.1.1.1', 2), ('1.1.1.2', 1)]
```

A simple `split` does the job because the IP is the first field. Note that the `broken` line was counted as a client. In a real run, validate the first field, for example with `ipaddress.ip_address` inside a `try`.

### Problem 3: Find the busiest minute

Given ISO timestamps as strings, return the minute with the most events and its count. On a tie, return the earliest minute.

```python
def busiest_minute(timestamps):
    counts = Counter(ts[:16] for ts in timestamps)     # 'YYYY-MM-DDTHH:MM'
    if not counts:
        return None
    return min(counts.items(), key=lambda kv: (-kv[1], kv[0]))

ts = ["2026-12-14T14:03:22Z", "2026-12-14T14:03:50Z", "2026-12-14T14:04:01Z"]
print(busiest_minute(ts))    # ('2026-12-14T14:03', 2)
```

The key is a tuple. The minus sign puts the larger count first, and the minute text breaks ties so the earliest wins. Taking the first 16 characters is a cheap way to floor to the minute because ISO timestamps sort as text. This is O(n).

### Problem 4: Flatten a JSON document

Turn nested JSON into a flat dict with dotted keys. Lists use positions as keys.

```python
def flatten(value, prefix=""):
    out = {}
    if isinstance(value, dict):
        for key, inner in value.items():
            out.update(flatten(inner, f"{prefix}{key}."))
    elif isinstance(value, list):
        for i, inner in enumerate(value):
            out.update(flatten(inner, f"{prefix}{i}."))
    else:
        out[prefix.rstrip(".")] = value
    return out

doc = {"svc": "api", "ports": [80, 443], "meta": {"owner": "sre", "tier": 1}}
print(flatten(doc))
# {'svc': 'api', 'ports.0': 80, 'ports.1': 443, 'meta.owner': 'sre', 'meta.tier': 1}
```

The function calls itself on each nested part. This is recursion, and it ends because each call works on a smaller piece. Time is O(total number of values).

### Problem 5: CSV to a summary

From CSV text with columns `service,latency_ms`, return the average latency per service, rounded to one decimal, and skip rows with a bad number.

```python
import csv, io
from collections import defaultdict

def avg_latency(csv_text):
    total = defaultdict(float)
    count = defaultdict(int)
    for row in csv.DictReader(io.StringIO(csv_text)):
        try:
            value = float(row["latency_ms"])
        except (TypeError, ValueError):
            continue
        total[row["service"]] += value
        count[row["service"]] += 1
    return {svc: round(total[svc] / count[svc], 1) for svc in count}

text = "service,latency_ms\napi,100\napi,200\ndb,x\ndb,50\n"
print(avg_latency(text))    # {'api': 150.0, 'db': 50.0}
```

Two dictionaries hold a running total and a count, so we never keep all the rows. Time is O(n), space is O(k).

### Problem 6: Last N lines that contain a word

Return the last N lines of a file that contain a given word, in original order, using constant memory in N.

```python
from collections import deque

def last_matches(path, word, n):
    window = deque(maxlen=n)
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if word in line:
                window.append(line.rstrip("\n"))
    return list(window)

import tempfile, os
tmp = os.path.join(tempfile.mkdtemp(), "x.log")
with open(tmp, "w") as f:
    f.write("ok\nERROR a\nok\nERROR b\nERROR c\n")
print(last_matches(tmp, "ERROR", 2))    # ['ERROR b', 'ERROR c']
```

The file is streamed, and the deque holds at most n lines. Time is O(total lines), space is O(n).
