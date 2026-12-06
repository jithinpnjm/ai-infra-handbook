---
id: "py-06"
title: "Python 6: Files, paths, JSON and CSV"
sidebar_label: "Python 6: Files, JSON and CSV"
sidebar_position: 6
description: "Read and write text files with with-open, build paths with pathlib, load and save JSON, read and write CSV, and a worked example that summarises a log file."
---

# Python 6: Files, paths, JSON and CSV

**Time:** about 60 minutes. **You need:** Python 5. **You will build:** a script that reads a log file and writes a JSON summary.

Almost every real script reads or writes files. This chapter covers the four formats and tools you meet every day: plain text, paths, JSON and CSV. All examples create their own files in the folder where you run them, so you can run everything safely.

## 6.1 Reading and writing text files

![with open diagram showing the file opening and closing automatically, plus the three modes](./img/py06-with.svg)

*Figure 6.1. `with` opens the file and always closes it, even if an error happens.*

```python
with open("hosts.txt", "w", encoding="utf-8") as f:
    f.write("gpu-01\n")
    f.write("gpu-02\n")
    f.write("gpu-03\n")

with open("hosts.txt", encoding="utf-8") as f:
    for line in f:
        print(line.strip())
```

```text
gpu-01
gpu-02
gpu-03
```

What each part does:

- `open("hosts.txt", "w")` opens the file for **w**riting. This **erases** any old content. `"a"` appends instead, and `"r"` (the default) reads.
- `encoding="utf-8"` says how characters are stored. Always set it, so your script behaves the same on every machine.
- `with ... as f:` gives you the open file as `f`. When the indented block ends, the file is closed for you. Use `with` every time.
- `f.write(text)` writes exactly what you give it. It does **not** add a new line, so we add `\n` ourselves.
- `for line in f:` reads the file one line at a time. Each line still ends with `\n`, so we call `.strip()`.

### Other ways to read

```python
with open("hosts.txt", encoding="utf-8") as f:
    text = f.read()
print(repr(text))

with open("hosts.txt", encoding="utf-8") as f:
    lines = f.read().splitlines()
print(lines)
```

```text
'gpu-01\ngpu-02\ngpu-03\n'
['gpu-01', 'gpu-02', 'gpu-03']
```

`f.read()` returns the whole file as one string. `.splitlines()` cuts it into a list of lines without the `\n`. For very large files, prefer `for line in f:`, which keeps only one line in memory at a time.

### Appending

```python
with open("hosts.txt", "a", encoding="utf-8") as f:
    f.write("gpu-04\n")

with open("hosts.txt", encoding="utf-8") as f:
    print(len(f.read().splitlines()))
```

```text
4
```

## 6.2 Paths with pathlib

A **path** names a file or folder. Gluing paths with text (`"/var" + "/" + "log"`) breaks on other systems. Use `pathlib`.

![pathlib examples: building a path with slash and reading its parts](./img/py06-pathlib.svg)

*Figure 6.2. A `Path` object knows its name, extension, parent folder and whether it exists.*

```python
from pathlib import Path

base = Path("/var/log")
p = base / "gpu" / "node1.log"

print(p)
print(p.name)
print(p.stem)
print(p.suffix)
print(p.parent)
print(p.exists())
```

```text
/var/log/gpu/node1.log
node1.log
node1
.log
/var/log/gpu
False
```

- The `/` operator joins path pieces, whatever the operating system.
- `.name`, `.stem`, `.suffix` and `.parent` take a path apart.
- `.exists()` asks whether it is really there (here it is not, so `False`).

A `Path` can also read and write directly:

```python
from pathlib import Path

p = Path("notes.txt")
p.write_text("first line\nsecond line\n", encoding="utf-8")
print(p.read_text(encoding="utf-8"))
print(p.exists())
print(p.stat().st_size)
p.unlink()
print(p.exists())
```

```text
first line
second line

True
23
False
```

`write_text` and `read_text` are shortcuts for small files. `stat().st_size` gives the size in bytes. `unlink()` deletes the file. The blank line in the output is because the text itself ends with a newline and `print` adds another.

### Finding files

```python
from pathlib import Path

folder = Path("logs_demo")
folder.mkdir(exist_ok=True)
for name in ["a.log", "b.log", "notes.txt"]:
    (folder / name).write_text("x", encoding="utf-8")

for p in sorted(folder.glob("*.log")):
    print(p.name)

for p in folder.iterdir():
    p.unlink()
folder.rmdir()
```

```text
a.log
b.log
```

`glob("*.log")` finds files by pattern. `mkdir(exist_ok=True)` creates a folder and does not complain if it already exists. The last three lines clean up after the demo.

## 6.3 JSON

**JSON** is the standard text format for passing structured data between programs and APIs. It looks almost the same as Python dicts and lists.

![Table mapping JSON types to Python types](./img/py06-json.svg)

*Figure 6.3. JSON objects become dicts, arrays become lists, `null` becomes `None`.*

```python
import json

text = '{"host": "gpu-07", "temp": 91.5, "tags": ["prod", "a100"], "ok": false, "note": null}'
data = json.loads(text)

print(data["host"])
print(data["tags"][1])
print(data["ok"], data["note"])
print(type(data))

back = json.dumps(data)
print(back)
```

```text
gpu-07
a100
False None
<class 'dict'>
{"host": "gpu-07", "temp": 91.5, "tags": ["prod", "a100"], "ok": false, "note": null}
```

- `json.loads(text)` turns JSON **text** into Python values. (Think "load string".)
- `json.dumps(value)` turns Python values into JSON text. (Think "dump to string".)
- Notice `false` and `null` in JSON become `False` and `None` in Python, and back again.

To work with files, drop the `s`: `json.load(f)` and `json.dump(value, f)`.

```python
import json

report = {"hosts": ["gpu-01", "gpu-02"], "errors": 3}

with open("report.json", "w", encoding="utf-8") as f:
    json.dump(report, f, indent=2)

with open("report.json", encoding="utf-8") as f:
    loaded = json.load(f)

print(loaded == report)
print(open("report.json", encoding="utf-8").read())
```

```text
True
{
  "hosts": [
    "gpu-01",
    "gpu-02"
  ],
  "errors": 3
}
```

`indent=2` makes the file easy for humans to read. JSON has limits: keys must be text, and it cannot hold sets, tuples-as-tuples or custom objects. Convert those to lists and dicts first.

## 6.4 CSV

**CSV** holds a table: one row per line, columns separated by commas. Use the `csv` module rather than `split(",")`, because real CSV can have commas inside quoted values.

```python
import csv

rows = [
    {"host": "gpu-01", "temp": 71.5},
    {"host": "gpu-02", "temp": 83.0},
]

with open("temps.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=["host", "temp"])
    writer.writeheader()
    writer.writerows(rows)

with open("temps.csv", newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        print(row["host"], float(row["temp"]) + 1)
```

```text
gpu-01 72.5
gpu-02 84.0
```

- `DictWriter` writes dicts as rows. `writeheader()` writes the column names first.
- `newline=""` is required by the `csv` module on all systems.
- `DictReader` gives each row as a dict keyed by the header names.
- **Everything read from a CSV is text.** That is why we wrote `float(row["temp"])`.

## 6.5 Mini-project: summarise a log file

First create a sample log, then read it and write a JSON summary.

```python
import json
from pathlib import Path

Path("app.log").write_text(
    "10:00 INFO gpu-01 started\n"
    "10:01 ERROR gpu-02 ecc error\n"
    "10:02 INFO gpu-01 heartbeat\n"
    "10:03 ERROR gpu-02 ecc error\n"
    "10:04 WARN gpu-03 hot\n",
    encoding="utf-8",
)

levels = {}
hosts = set()

with open("app.log", encoding="utf-8") as f:
    for line in f:
        parts = line.split()
        if len(parts) < 3:
            continue
        level, host = parts[1], parts[2]
        levels[level] = levels.get(level, 0) + 1
        hosts.add(host)

summary = {"levels": levels, "hosts": sorted(hosts)}
Path("summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print(Path("summary.json").read_text(encoding="utf-8"))
```

```text
{
  "levels": {
    "INFO": 2,
    "ERROR": 2,
    "WARN": 1
  },
  "hosts": [
    "gpu-01",
    "gpu-02",
    "gpu-03"
  ]
}
```

How it works:

1. The first block writes a sample file, so the example runs anywhere.
2. The loop reads one line at a time and splits it. A line with fewer than three words is skipped with `continue`, so one bad line cannot crash the script.
3. `levels` counts each level and `hosts` collects unique hosts (the patterns from chapter 3).
4. A set is not valid JSON, so we convert it with `sorted(hosts)`, which gives a list.
5. The result is written with `indent=2` and then read back and printed.

## 6.6 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Opening with `"w"` by accident | The old file is erased | Use `"a"` to add, `"r"` to read. |
| Forgetting `\n` with `write` | Lines run together | Add `\n` yourself. |
| Not using `with` | Files stay open, data may not be saved | Always `with open(...)`. |
| Forgetting `encoding` | Different results on different machines | `encoding="utf-8"`. |
| Treating CSV values as numbers | `"71.5" + 1` fails | Convert with `float(...)`. |
| Trying to dump a set to JSON | `TypeError` | Convert to a sorted list first. |
| Relative path surprises | File not found | Print `Path.cwd()` to see where Python is looking. |

## 6.7 Practice

1. Write the numbers 1 to 5, one per line, to `nums.txt`. Then read them back and print their sum.
2. Given `data = {"a": [1, 2], "b": None}`, write it to JSON and read it back. What is the type of `loaded["b"]`?
3. Write a function `count_lines(path)` that returns the number of non-empty lines in a file.
4. Read `temps.csv` (made above) and print the hottest host.

<details>
<summary>Answers</summary>

1. ```python
   with open("nums.txt", "w", encoding="utf-8") as f:
       for n in range(1, 6):
           f.write(f"{n}\n")
   with open("nums.txt", encoding="utf-8") as f:
       print(sum(int(line) for line in f))
   ```
   This prints `15`.
2. ```python
   import json
   text = json.dumps({"a": [1, 2], "b": None})
   loaded = json.loads(text)
   print(type(loaded["b"]))
   ```
   This prints `<class 'NoneType'>`, because JSON `null` becomes `None`.
3. ```python
   def count_lines(path):
       with open(path, encoding="utf-8") as f:
           return sum(1 for line in f if line.strip())
   ```
4. ```python
   import csv
   with open("temps.csv", newline="", encoding="utf-8") as f:
       rows = list(csv.DictReader(f))
   hottest = max(rows, key=lambda r: float(r["temp"]))
   print(hottest["host"])
   ```
   This prints `gpu-02`.

</details>

## 6.8 Check yourself

1. What does opening a file with `"w"` do to existing content?
2. Why use `with open(...)`?
3. Which method turns JSON text into a dict: `loads` or `dumps`?
4. Why does `row["temp"] + 1` fail when `row` came from a CSV?
5. How do you join `/var/log` and `app.log` safely?
6. Why convert a set to a list before saving it as JSON?

<details>
<summary>Answers</summary>

1. It erases it.
2. It closes the file automatically when the block ends, even if an error happens.
3. `loads`.
4. CSV values are text. Convert first with `float(...)` or `int(...)`.
5. `Path("/var/log") / "app.log"`.
6. JSON has no set type, so `json.dumps` would raise a `TypeError`.

</details>

## 6.9 What you learned

- Use `with open(path, mode, encoding="utf-8") as f`. Modes: `"r"`, `"w"` (erases), `"a"`.
- Loop over a file with `for line in f` and strip each line.
- `pathlib.Path` builds and inspects paths and reads or writes small files.
- `json.loads/dumps` work on text, `json.load/dump` on files. JSON maps to dict, list, str, number, bool and `None`.
- Use the `csv` module. CSV values are always text.

**Next:** Python 7 handles errors without crashing.
