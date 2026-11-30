---
id: "ph-py-01"
title: "Python core, data model and idioms"
sidebar_label: "1. Core and idioms"
sidebar_position: 1
description: "How Python runs, core types and collections, comprehensions, generators and idiomatic Python."
---

# Python core, data model and idioms

## 3.1 Python core: types, control flow, functions

### 1. How Python runs programs

Every Python story starts the same way: someone types `python3` and something happens. What happens between typing and output is worth knowing, because it explains the errors you will see, the files that appear in `__pycache__`, and why an import runs module code only once. This section walks through that journey, then shows every way you can start it.

#### The execution model

**CPython** is the Python you get when you type `python3`, and it is the reference implementation, the one the language is defined against. CPython is an **interpreted, byte-compiled** language: your source is first translated into **bytecode**, a compact instruction list, and a virtual machine then carries the instructions out one by one. When you run `python script.py`:

1. The interpreter reads the source and **compiles** it to **bytecode**, a compact instruction list for a stack-based virtual machine. Bytecode for imported modules is cached in `__pycache__/*.pyc`; for a script run directly it is compiled each time.
2. The **Python Virtual Machine (PVM)** executes the bytecode in a loop. There is no separate compile-link-run cycle: execution begins immediately, and errors in code that is never executed are not found until it runs.
3. The **import system** finds, loads and executes module code once and caches it in `sys.modules`.

Other implementations exist: PyPy with a JIT, MicroPython, Jython, GraalPy. A JIT, short for just-in-time compiler, translates code to faster machine instructions while the program runs. CPython 3.13+ adds an experimental JIT of its own and an optional free-threaded build without the global interpreter lock. For infrastructure work you will almost always use CPython. Treat the version as a deployment parameter and pin it, just as you would pin any other dependency.

```bash
python3 --version
python3 -c 'import sys; print(sys.version); print(sys.executable); print(sys.path[:3])'
python3 -m dis -- <(echo 'x = 1 + 2')     # disassemble to bytecode (or: python3 -c "import dis; dis.dis('x=1+2')")
python3 -X importtime -c 'import json'     # where import time goes
```

#### Ways to run code

The table lists every way to run code, with the command and its typical use.

| Way | Command | Use |
|---|---|---|
| Interactive REPL | `python3` (better: `ipython`, `bpython`, `python3 -q`) | Exploration, debugging |
| Script | `python3 tool.py arg1 arg2` | Automation scripts |
| Script then REPL | `python3 -i script.py` | Runs `script.py` and drops into the `>>>` prompt in the same namespace |
| Module | `python3 -m package.module` | Package entry points, `-m venv`, `-m pip`, `-m http.server`, `-m json.tool`, `-m pytest` |
| One-liner | `python3 -c 'print(1)'` | Quick checks in shell scripts |
| Executable script | First line `#!/usr/bin/env python3`, `chmod +x` | Command-line tools |
| Notebook | Jupyter | Data/ML exploration (chapter 3.10) |
| Embedded | Frameworks calling your code | Web servers, operators, Airflow |

The `-i` flag is the tool for the moment a script crashes and you want to look inside it. Passing it, as in `python3 -i script.py`, executes `script.py` from top to bottom and then opens the interactive `>>>` prompt in that same global namespace, whether the script finishes normally or stops on an unhandled exception. You land inside the wreckage instead of outside it. You can immediately inspect variable values, call functions defined in the script, or launch `pdb.pm()` for postmortem debugging, and you never have to add temporary `print` calls first.

From inside a session or another script, the same file's code can run in two very different ways, and the difference matters more than it first appears:

- **`import` and `importlib.reload(mod)`:** For example, `import script1` finds `script1.py`, compiles it to bytecode, and executes its top-level statements inside a separate module namespace object (`script1`). Because imports run only once per process, with `sys.modules` caching the loaded module, repeating `import script1` does nothing. To re-run the file after editing it, call `from importlib import reload; reload(script1)`. Every top-level assignment in `script1.py` stays isolated as an attribute (`script1.x`) unless explicitly copied.
- **`exec(open('script1.py').read())`:** The built-in `exec()` compiles and runs a string of Python statements unconditionally each time it is called, without importing a module or needing `reload()`. By default, however, it runs the file's code directly in the caller's current namespace, as if the file's lines were pasted at the call site. For example, if your session has `x = 999` and `script1.py` assigns `x = 'hacked'`, running `exec(open('script1.py').read())` silently overwrites your local `x` with `'hacked'`. You can prevent that by passing explicit namespace dictionaries to `exec`.

Running a file also sets `__name__ == "__main__"`, while importing it sets `__name__` to the module name. That difference is the mechanism behind the standard guard below, which keeps a file usable as both library and script:

```python
def main() -> int:
    print("hello")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
```

Exit codes matter for infrastructure, because CI systems, systemd, cron and Kubernetes jobs all key off them. `0` means success and non-zero means failure. `raise SystemExit(code)` and `sys.exit(code)` are equivalent. Uncaught exceptions exit with status 1 and print a traceback to standard error.

#### Writing and running a script

Interactive code disappears when the session ends. To keep it, save it in a file with a `.py` suffix. A file of Python statements is a module. A module you run directly is usually called a script, and one that other code imports is a library module. Save the example below as `hostinfo.py` in a working folder:

```python
import platform
import socket

print(socket.gethostname())
print(platform.platform())
print(2 ** 100)
```

Run it from the shell, in the folder where you saved it:

```text
$ python3 hostinfo.py
```

Unlike the REPL, a file shows nothing unless you call `print`. That silence is normal, and it is why scripts end with `print` statements. Shell redirection, such as `python3 hostinfo.py > hostinfo.txt`, is a feature of the shell and not of Python. It sends the output to a file, so another program can read it. If the script is in another folder, give its path. If Python is not on `PATH`, give the full path to the interpreter. On Linux, a script runs by name when it has a `#!/usr/bin/env python3` first line and execute permission, as the table above showed.

#### Importing modules and module attributes

Any file that ends in `.py` is a module, with no special syntax needed. Another file reaches its contents with an import. The import loads the file and runs its top-level code, and the names it defines are its attributes. Create `settings.py` with one line:

```python
REGION = "eu-north-1"
```

Then use it in either of two ways:

```text
$ python3
>>> import settings
>>> settings.REGION
'eu-north-1'
>>> from settings import REGION
>>> REGION
'eu-north-1'
```

`import` keeps the name inside the module, so you write `settings.REGION`. `from` copies the name into your code, so you use `REGION` directly. A module is mostly a namespace, which is simply the set of names a module defines. Each file has its own, so names in different files do not collide.

An import runs the file only once per process. Later imports do nothing, even if you edit the file, because Python caches the module in `sys.modules`. To run it again in the same session, call `reload` from `importlib`. Reload has quirks: it updates importers that used `import`, but not those that used `from`. For repeatable runs, start a fresh process. Imports search the current directory and then the folders in `PYTHONPATH`, and chapter 3.2 covers the search path.

#### Launching other programs

Python can start other programs, and that is both useful and dangerous. `os.system('python3 hostinfo.py')` runs a command as if you typed it into the shell, and returns `0` when it worked. `subprocess.run` gives much more control over arguments, output and errors, and chapter 3.5 covers it properly. Be careful with all of these, and with `exec`: they run whatever command line you give them, including one that erases files.

#### Debugging your first programs

Python reports errors as a normal part of running code, not as a sign that something is broken. Read the error message first: it names the file and the line, and it may add a "Did you mean" hint. When that is not enough, these tools help, in rough order of how often you will reach for them.

- **`print` statements.** Add a message or a variable's value and run again. Most Python programmers start here.
- **The `logging` module.** It gives levelled messages with control over where they go, and it suits services better than quick scripts.
- **The `pdb` debugger.** Start it with `python3 -m pdb file.py`. You step through lines, show variables and set breakpoints. After an error, `pdb.pm()` shows the state at the failure.
- **The `-i` flag.** `python3 -i script.py` opens the `>>>` prompt when the script ends, whether it finished or crashed, so you can inspect its variables.
- **Exception handling.** Errors are exceptions, and your own code can catch and handle them (chapter 3.5).

Graphical environments such as IDLE, PyCharm and VS Code add editors and debuggers on top of these tools. On servers you will mostly work in a shell and an editor.

Choose the simplest way that fits. On a server that means a shell, a text editor and `python3`. Use the REPL to explore, scripts to automate, and `-m` to run modules.

#### Python versions, `python` vs `python3`, and installation

Use the distribution's `python3` for system scripts. For applications, use an isolated, pinned interpreter in a virtual environment instead, which chapter 3.2 covers. Never `pip install` into the system Python, because distributions manage it themselves. Check `python3 -m site` and `pip --version` to know which interpreter you are really using.

Before you install anything, check whether Python is already there with `python3 --version`. Linux servers usually have one. If you need a different version, install it from your distribution or use a version manager, and pin it in a virtual environment. Windows and macOS users can use the installer from python.org.

### 2. Objects, names and references

Here is the bug that burns colleagues who come to Python from other languages. A function appends an item to a list. Later, a different variable holds the item too, even though nobody touched it. The cause is not bad luck: in Python, a name is a label, not a box. This section pins down exactly what a name does, which objects can change in place, and what happens when the last label comes off an object.

#### Everything is an object

In C, a variable is a named piece of memory. In Python, the picture is different: **objects** live in memory, and **names are labels bound to them**. People also call these labels **references**, and the label-versus-object picture explains most of what follows. Every object has:

- an **identity** (`id(obj)`; in CPython the memory address, constant for the object's lifetime),
- a **type** (`type(obj)`; it determines the behaviour and cannot normally change),
- a **value** (its content).

```python
x = 10
print(id(x), type(x), x)      # int object with value 10
y = x                         # y is another label on the SAME object
x = x + 1                     # creates a new int object 11 and rebinds x; y still refers to 10
print(x, y)                   # 11 10
```

Assignment never copies objects: it **binds names to objects**. Keep that sentence in mind, because it explains most "mysterious" Python behaviour.

#### Mutability

**Mutability** means whether an object can change in place once it exists. The distinction sorts every type you will use into two families, and the two families behave very differently:

- **Immutable** objects cannot change after creation: `int`, `float`, `complex`, `bool`, `str`, `bytes`, `tuple` (of immutables), `frozenset`, `None`, `range`. Operations produce new objects.
- **Mutable** objects can change in place: `list`, `dict`, `set`, `bytearray`, most user-defined class instances.

```python
a = [1, 2, 3]
b = a              # two names, one list
b.append(4)
print(a)           # [1, 2, 3, 4]: a changed too, because it is the same object
c = a.copy()       # shallow copy: new list, same element objects (also a[:], list(a))
import copy
d = copy.deepcopy(a)   # recursively copies nested mutable structures
```

**Shallow vs deep copy**: `copy.copy` duplicates the container but shares the elements. With nested structures, such as a dict of lists, you can still mutate the shared inner lists, and that is exactly where shallow copies surprise people. Deep copy duplicates everything, cycles included, and the thoroughness costs time.

**Equality vs identity**: `==` compares values, by calling `__eq__`, and `is` compares identity. Use `is` only for singletons: `x is None`, and rarely `x is True`. Small integers, about -5 to 256, and many short strings are **interned** by CPython, which means the interpreter reuses one object for the same value. So `is` on them sometimes appears to work. Never rely on it.

**Tuples** are immutable containers, but they contain references. `t = ([1], 2)` cannot change which objects it holds, yet `t[0].append(5)` mutates the list inside it. A tuple is hashable only if all its elements are, and hashable simply means it can serve as a dict key or a set element.

#### Reference counting and garbage collection

**Garbage collection** is Python's way of reclaiming memory that no code can reach any more, and it works in two parts. CPython frees an object when its **reference count** drops to zero. The count is the number of labels on the object, so the moment the last one disappears, its memory is freed immediately, which is deterministic for non-cyclic garbage. A **cycle collector**, the `gc` module, periodically handles reference cycles, where objects keep each other's count above zero. `del name` removes a binding, not necessarily the object.

The practical consequences are worth listing. Files and sockets should be closed explicitly, and `with` does that for you. `__del__` is a poor cleanup mechanism. Memory growth in long-running services often comes from references you still hold: caches, globals, closures, and exception tracebacks stored somewhere. Weak references, from `weakref`, are available for caches. To diagnose leaks, use `sys.getrefcount`, `tracemalloc` and `objgraph`.

#### Dynamic typing and duck typing

**Dynamic typing** is the idea that names have no type; objects do. A name can be rebound to an object of any type, so the interpreter learns what you meant only when an operation runs. Type checks happen when an operation is attempted, which is why people say **duck typing**: if it supports the operation, it works.

Dynamically typed does not mean loosely typed. Python is **strongly typed**: `"1" + 1` raises `TypeError`, and there is no silent coercion. If you need a number and you have a string, you convert it explicitly. Optional **type hints** (chapter 3.4) document and statically check intent without changing runtime behaviour.

So a colleague burned by dynamic typing was not burned by the language. The type lived in the object all along, and the code forgot which object it had. Type hints and honest boundaries keep that kind of mistake out of services.

### 3. Numbers and expressions

Numbers are where infrastructure scripts hide their first quiet bugs. A metric is off by a hair. A percentage flips sign on a negative value. A billing total rounds the wrong way. None of these is a crash: the script runs and simply reports a wrong answer. This section lays out the numeric types Python offers, then the arithmetic rules that decide what you actually get.

The table lists each type with the notes that matter here. `float` and `decimal.Decimal` repay a close look, because they sit at the root of most rounding surprises.

| Type | Notes |
|---|---|
| `int` | Arbitrary precision; no overflow; `0x1f`, `0o17`, `0b101`, `1_000_000` (underscores allowed) |
| `float` | IEEE 754 double (about 15 to 17 significant digits); `0.1 + 0.2 != 0.3`; `math.isclose`; `float("inf")`, `nan` (never equals itself) |
| `complex` | `3 + 4j`; rarely used in infra |
| `bool` | Subclass of `int`: `True == 1`; truthiness |
| `decimal.Decimal` | Exact decimal arithmetic for money/billing; construct from strings |
| `fractions.Fraction` | Exact rational numbers |

Operators: `+ - * / // % **`; `/` is always true division (float); `//` floors toward negative infinity (`-7 // 2 == -4`); `%` result has the sign of the divisor; `divmod(a, b)`; `round()` rounds half to even (`round(2.5) == 2`); bitwise `& | ^ ~ << >>` (useful for IP/mask and flags: `0xFF & addr`). Comparison chains work: `1 <= x < 10`. Use `math` (`ceil`, `floor`, `sqrt`, `log2`, `isclose`), `statistics` (`mean`, `median`, `quantiles`), and `random` (not for security: use `secrets`).

#### Floor division (`//`, `math.floor`) versus truncation (`math.trunc`, `int`)

The `//` operator is often loosely called truncating division, but it actually performs **floor division**: it rounds the result down toward $-\infty$, the closest whole number less than or equal to the true quotient. By contrast, **truncation**, which `math.trunc()` and `int()` perform, drops the fractional part and rounds toward zero. For positive numbers, floor and truncation give the same answer. For negative numbers, they differ by 1:

```python
import math

# Examples:
math.floor(2.5), math.floor(-2.5)     # (2, -3)  -- rounds down toward -infinity
math.trunc(2.5), math.trunc(-2.5)     # (2, -2)  -- truncates fractional digits toward zero

5 / 2, 5 / -2                         # (2.5, -2.5)
5 // 2, 5 // -2                       # (2, -3)  -- floor division rounds down
5 // 2.0, 5 // -2.0                   # (2.0, -3.0)
math.trunc(5 / -2), int(5 / -2)       # (-2, -2) -- truncates toward zero
```

```python
# Infrastructure arithmetic examples
gib = 1024 ** 3
disk_bytes = 3_840_755_982_336
print(f"{disk_bytes / gib:.1f} GiB")                       # 3577.0 GiB
free_pct = 100 * free / total if total else 0.0            # guard divide by zero
timeout = base * 2 ** attempt                              # exponential backoff
pages, rem = divmod(total_items, 100)                      # pagination
```

Beware three quiet traps. Floating-point rounding affects metrics and thresholds, so compare with tolerance. Integer division for percentages depends on `//` vs `/`. And `bool` is an `int`, so `True + True == 2`. The `ipaddress` module (chapter 3.5) handles IP arithmetic correctly; do not hand-roll it with strings.

### 4. Strings and bytes

Picture a script that reads a log file and prints a line, and the console shows the text wrapped in `b'...'` with a small `b` in front. The data came back as bytes, not text. Every engineer meets that difference in the first week of parsing files or sockets, and mixing the two raises `TypeError` on the spot. This section draws the line between text and bytes, then works through the string tools.

A `str` is an **immutable sequence of Unicode code points**, where each code point is one character of text. `bytes` is an immutable sequence of integers 0 to 255, which is how raw data looks, and `bytearray` is its mutable form. Text and bytes are different types, and Python does not convert between them silently. You **encode** text to bytes with `s.encode("utf-8")` and **decode** bytes to text with `b.decode("utf-8")`. Mixing them raises `TypeError`. Files, sockets and subprocess pipes deal in bytes unless opened in text mode with an encoding, and chapter 3.5 covers this in depth.

```python
s = "GPU-0 temp=71C"
s[0], s[-1], s[0:5], s[::-1]          # indexing and slicing (immutable: s[0] = "x" is an error)
len(s); "temp" in s; s.startswith("GPU")
s.upper(), s.lower(), s.strip(), s.split(" "), "-".join(["a", "b"]), s.replace("C", "°C")
s.partition("="), s.rsplit("=", 1), s.splitlines(), s.find("x"), s.index("t"), s.count("0")
"%s has %d GPUs" % ("node1", 8)                  # legacy printf-style
"{} has {} GPUs".format("node1", 8)              # str.format
name, n = "node1", 8
f"{name} has {n} GPUs; load={0.756:.1%}; id={n:04d}; hex={255:#x}; width=[{name:>10}]; {n=}"   # f-strings (preferred)
```

Key points:

- **Immutability** means `+=` in a loop builds a new string each time (quadratic in the worst case); collect parts in a list and `"".join(parts)`.
- **Slicing** `s[start:stop:step]` is half-open; negative indices count from the end; out-of-range slices don't raise.
- **Raw strings** `r"C:\path\n"` avoid escape processing (regexes, Windows paths); **triple-quoted** strings span lines; **bytes literals** `b"\x00\xff"`.
- **Formatting mini-language** inside f-strings: `:>10`, `:^10`, `:08.3f`, `:,` thousands separators, `:%`, `!r` for repr (`f"{value!r}"` is essential in log messages and error text to show quoting and whitespace).
- **`str` vs `repr`**: `str(x)` is for humans, `repr(x)` for developers (unambiguous).
- **`string.Template` for safe, simple `$` substitutions**: Alongside `%`, `str.format`, and f-strings, the standard library's `string` module provides `Template`. It substitutes `$name` or `${name}` placeholders from keyword arguments or a dictionary, and it does not support arbitrary inline Python expressions, which makes it safer for user-supplied or file-loaded templates:

```python
import string
from string import Template

# Example:
t = string.Template('The $num ${tool}s')
t.substitute(num=4, tool='formatter')             # 'The 4 formatters'
t.substitute(dict(num=4, tool='formatter'))       # 'The 4 formatters'

# Infrastructure example:
Template('$host has ${gpus} GPUs').substitute(host='node1', gpus=8)
# safe_substitute leaves missing placeholders intact instead of raising KeyError:
Template('$host has ${gpus} GPUs').safe_substitute(host='node1')  # 'node1 has ${gpus} GPUs'
```

- **Fast multi-character replacement and deletion (`str.maketrans` and `str.translate`)**: While `S.replace(old, new[, count])` replaces one substring at a time, `S.maketrans(x[, y[, z]])` builds a character-code translation mapping for `S.translate(map)`. A one-argument `dict` maps characters, or code points, to replacement strings or to `None`, which deletes them. Two equal-length strings `x` and `y` map each character `x[i]` to `y[i]`, and an optional third string `z` lists characters to delete in a single pass:

```python
table = str.maketrans(':-', '__', ' ()')   # map ':' and '-' to '_', delete spaces and parens
'gpu-01: (rack-2)'.translate(table)        # 'gpu_01_rack_2'
```

- Use `str.removeprefix/removesuffix`, `casefold` for case-insensitive comparison, `unicodedata.normalize` for Unicode equivalence.
- **Security**: never build shell commands or SQL by string formatting from untrusted input (injection); use argument lists with `subprocess` and parameterised queries.
- **Regular expressions** (`re`) for parsing logs and outputs: `re.compile(r"...")`, `search`, `fullmatch`, `findall`, `finditer`, named groups `(?P<name>...)`, `re.VERBOSE`; prefer structured outputs (`--json`, `ip -j`, `kubectl -o json`) over parsing text.

```python
import re
LINE = re.compile(r"(?P<ts>\S+ \S+) (?P<host>\S+) (?P<proc>\w+)\[(?P<pid>\d+)\]: (?P<msg>.*)")
m = LINE.match("Oct 24 01:02:03 gpu01 sshd[1234]: Failed password for root")
if m:
    print(m["host"], int(m["pid"]), m["msg"])
```

### 5. Core collections

Picture a script that checks whether each of a large set of hostnames is in a list, and takes noticeably long. The same check against a set finishes almost instantly. Collections decide that story: the type you pick sets how fast the script runs and which bugs it can carry. This section compares the core types, then lists the behaviours that surprise people.

| Type | Literal | Properties | Typical use | Costs |
|---|---|---|---|---|
| `list` | `[1, 2, 3]` | Ordered, mutable, indexable, allows duplicates | Sequences of results, queues (small) | Index O(1); append amortised O(1); insert/delete at front O(n); `in` O(n) |
| `tuple` | `(1, 2)` or `1, 2` | Ordered, immutable, hashable if elements are | Fixed records, dict keys, multiple return values | Index O(1) |
| `dict` | `{"a": 1}` | Mapping, insertion-ordered (3.7+), keys must be hashable | Config, JSON-like data, indexes | Lookup/insert O(1) average |
| `set` | `{1, 2}`; empty is `set()` | Unordered unique elements, mutable | Membership tests, dedupe, set algebra | `in` O(1) average |
| `frozenset` | `frozenset({1})` | Immutable set, hashable | Dict keys of sets | |
| `collections.deque` | `deque([1,2])` | Double-ended queue | O(1) at both ends: queues, sliding windows | |
| `collections.Counter`, `defaultdict`, `OrderedDict`, `ChainMap` | | Specialised mappings | Counting, grouping | |
| `array`, `bytearray`, `memoryview` | | Compact numeric arrays / binary buffers | Binary protocols | |

```python
nodes = ["gpu01", "gpu02", "gpu03"]
nodes.append("gpu04"); nodes.extend(["gpu05"]); nodes.insert(0, "login"); nodes.remove("gpu02"); last = nodes.pop()
nodes.sort(); nodes.sort(key=len, reverse=True); sorted(nodes); nodes.reverse(); nodes[1:3]; nodes[::2]
a, *rest = nodes                    # unpacking with star
first, second = ("x", "y")          # tuple unpacking
a, b = b, a                         # swap

cfg = {"name": "leaf1", "asn": 65101}
cfg["mtu"] = 9214; cfg.get("vlan", 100); cfg.setdefault("tags", []).append("rack1")
for k, v in cfg.items(): ...; list(cfg); cfg.keys() & {"asn", "mtu"}      # views support set operations
merged = {**defaults, **overrides}; merged2 = defaults | overrides         # 3.9+ merge; later wins
cfg.pop("mtu", None); del cfg["name"]; cfg.update(asn=65102)

up = {"gpu01", "gpu02"}; expected = {"gpu01", "gpu02", "gpu03"}
missing = expected - up; extra = up - expected; both = up & expected; either = up | expected; symmetric = up ^ expected
```

Important behaviours:

- **Dict keys must be hashable** (immutable-ish): strings, numbers, tuples of hashables, frozensets; lists and dicts cannot be keys. Dicts preserve insertion order.
- **Never modify a collection while iterating over it** (`for x in lst: lst.remove(x)` skips elements; mutating a dict's size during iteration raises `RuntimeError`): iterate over a copy or build a new collection.
- **Aliasing traps**: `grid = [[0] * 3] * 3` creates three references to the same inner list; use `[[0] * 3 for _ in range(3)]`. `d = dict.fromkeys(keys, [])` shares one list across all keys.
- **Membership**: use sets or dicts for repeated `in` checks on large data; `x in list` is linear.
- **`sorted` and `list.sort`**: stable; `key=` takes a function (`key=lambda n: (n.rack, n.name)`), `reverse=True`; `operator.itemgetter/attrgetter` are faster than lambdas.
- **Slicing** returns copies (shallow). `len`, `min`, `max`, `sum`, `any`, `all`, `enumerate`, `zip`, `reversed`, `sorted` are universal helpers.
- **`collections.Counter`**: `Counter(error_codes).most_common(5)`; **`defaultdict(list)`** to group: `by_rack[rack].append(node)`.

#### Truthiness and `None`

**Truthiness** is Python's answer to the question "what counts as false". Empty containers, `0`, `0.0`, `""`, `None` and `False` are falsy; everything else is truthy. Prefer `if not items:` to `if len(items) == 0:`, since both mean the same thing.

The trap fires when `0` or empty are valid values. Use `is None` and `is not None` for that case: `if timeout is None: timeout = 30`, not `if not timeout`, because a timeout of `0` would be treated as missing and replaced. `None` is the single null object, and it is the default return value of functions without `return`.

### 7. Statements and syntax

Statement syntax is where Python shows its personality. The section below compares Python with the C-like languages you may already know, and it walks through the indentation rules that decide where every block starts and stops. If you have ever opened a colleague's script and could not tell where a loop ended, these rules are the fix.

#### Structure

Python uses **indentation** (4 spaces, never tabs mixed with spaces) to delimit blocks, and a colon introduces each block. Statements end at the newline, and continuation runs through brackets or a backslash. Comments start with `#`. `pass` is a no-op placeholder, which stands in where a statement is required and does nothing. Compound statements nest. Use a formatter (`black` or `ruff format`) and linter (`ruff`, `flake8`) so style is never debated (chapter 3.9).

#### Statement syntax compared with C-like languages

If you learned to code in C, Java or JavaScript, your fingers already know how to write an `if` statement. Python asks for a little less typing and uses a different layout. Knowing which habits to drop saves you from quiet surprises later. Here is the same test written both ways.

```
if (x > y) {
x = 1;
y = 2;
}
```

```python
if x > y:
    x = 1
    y = 2
```

The Python version is less cluttered. It has fewer syntax parts, and that is by design. Python is a scripting language, and one of its goals is to make your life easier by asking for less typing. Less typing also leaves less room for mistakes.

#### What Python adds: the colon

Python adds one new piece to the C-like pattern: the colon. A compound statement is a statement that holds other statements inside it. Every compound statement follows the same shape. You write a header line, end it with a colon, and indent the nested block underneath.

The colon is required. Forgetting it is probably the most common mistake new Python programmers make, and you will likely forget it at least once. Python stops with an error message, and most Python-friendly editors make the mistake easy to spot.

```
>>> if x
if x
^
SyntaxError: expected ':'
```

After a while, typing the colon becomes a habit you do without thinking. That habit can leak into your C-like code, and the compiler there will complain about it.

#### Why indentation is part of the syntax

Many programmers from C-like languages find the indentation rule strange at first. Python makes it part of the syntax on purpose. It pushes you to line up code in columns that match its logic. Code like that is easier to read, change and reuse, by you and by others.

Old C++ programs show the problem without this rule. Imagine a `while` loop that the first programmer indented four spaces. The next programmer indented it further right, and the one after that indented it less. Over the years the visual shape of the code stopped matching its logic, and the braces at the end hid the mismatch.

C has a classic trap of the same kind. In this code the `else` pairs with the inner `if`, even though it looks like it belongs to the outer one.

```
if (x)
if (y)
statement1;
else
statement2;
```

Python avoids this trap. The `else` lines up with the `if` it belongs to, and that is the one that runs.

```python
if x:
    if y:
        statement1
else:
    statement2
```

In a sense, Python is WYSIWYG: what you see is what you get. The way the code looks is the way it runs, no matter who wrote it. Some companies enforce consistent indentation in C even though C does not require it. Their tools check indentation when code is checked in, and an inconsistent check-in can trigger an automated email to the author and perhaps to the manager.

Most programmer-friendly editors understand Python indentation. In IDLE, lines are indented for you inside a nested block, and Backspace removes one level. You can set how far IDLE indents. Four spaces is common, but the choice is yours, unless your company has set a standard. Indent further right for deeper blocks, and less to close a block.

Do not mix tabs and spaces in the same block. Use one or the other. Python raises an error for inconsistent use of tabs and spaces. Mixing them in any language is risky, because another person's editor may show a tab at a different width. In the end, if you indent consistently and drop the braces, your code follows Python's rules.

#### Special cases

Two rules cover most Python code. The end of a line ends its statement. Nested statements are grouped by their indentation. Python also has a few special rules that add flexibility. They are not required, and you should use them sparingly.

You can put several statements on one line by separating them with semicolons. This is the only place in Python where semicolons are required.

```python
a = 1; b = 2; print(a + b) # Three statements on one line
```

Only simple statements can share a line this way, such as assignments and calls to `print` or other functions. Compound statements like `if` and `while` must stay on lines of their own.

The reverse also works. Put part of a statement inside parentheses, square brackets or curly braces, and the statement can span several lines. Python keeps reading until it reaches the closing part of the pair.

```python
mylist = [1111, # Continuation lines
2222, # Any code in (), [], {}
3333]
```

Curly braces let dictionaries, sets and comprehensions span lines. Parentheses handle tuples, function calls and expressions. The indentation of continuation lines does not matter, though lining them up helps readers. Comments work in continuation lines too, and every nested bracket must close before the run ends.

Parentheses are the catch-all tool. Any expression can be wrapped in them, so you can drop to the next line inside them. This works inside compound statements too.

```python
X = (A + B +
C + D)

if (A == 1 and
B == 2 and
C == 3):
    print('hack' * 3)
```

An older rule lets a statement continue when the line ends in a backslash.

```python
X = A + B + \
C + D # An error-prone older alternative
```

Programmers now discourage this. Backslashes are hard to notice and maintain. Nothing, not even a space or a comment, may follow the backslash. If you forget it, the next line can silently run as its own statement. In this example, `C + D` would run by itself. In Python, use brackets instead of backslashes.

The body of a compound statement can also sit on the header line, after the colon.

```python
if x > y: print(x)
```

This lets you write single-line `if`, `while` and `for` statements. Like the semicolon rule, it works only when the body holds simple statements. Larger statements, and the `else` part of an `if`, still need lines of their own. Several simple statements separated by semicolons also work, but people frown on it.

Even though these rules are optional, keep most statements on their own lines and indent nested blocks as a habit. Your code will be easier to read and change. Some profiling and coverage tools also cannot tell squeezed statements apart. The one-line `if` that breaks out of a loop is a common exception, and you will see it in the next example. Otherwise, keep things simple.

#### Statements at a glance

Python has a set of statements. Each one has its own purpose and its own syntax. Many share common patterns, and some roles overlap. The table below is a quick lookup. You do not need to memorize it.

| Statement | Role | Example |
|---|---|---|
| Assignment | Creating references | `a, b = 'python', 3.12`; `a = (b := next()) + more` |
| Calls and other expressions | Running functions | `log.write('app crash')` |
| `print` | Printing objects | `print(hack, code, file=log)` |
| `if/elif/else` | Selecting actions | Multi-line, see below |
| `match/case` | Multiway selections | Multi-line, see below |
| `for/else` | Iteration | Multi-line, see below |
| `while/else` | General loops | Multi-line, see below |
| `pass` | Empty placeholder | Multi-line, see below |
| `break` | Loop exit | Multi-line, see below |
| `continue` | Loop continue | Multi-line, see below |
| `def` | Functions and methods | Multi-line, see below |
| `return` | Functions results | Multi-line, see below |
| `yield` | Generator functions | Multi-line, see below |
| `global` | Namespaces | Multi-line, see below |
| `nonlocal` | Namespaces | Multi-line, see below |
| `async` | Coroutine designator | Multi-line, see below |
| `await` | Coroutine transfer | `await asyncio.sleep(1)` |
| `import` | Module access | `import sys` |
| `from` | Attribute access | `from sys import stdin as f` |
| `class` | Building objects | Multi-line, see below |
| `try/except/finally` | Catching exceptions, termination actions | Multi-line, see below |
| `raise` | Triggering exceptions | `raise EndSearch(location)` |
| `assert` | Debugging checks | `assert X > Y, 'X too small'` |
| `with` | Context managers | Multi-line, see below |
| `del` | Deleting references | `del data[k]`, `del data[i:j]`, `del obj.attr`, `del variable` |
| `type` | Type hinting alias | `type vector = list[float]` |

The multi-line examples from the table are shown here.

```python
# if/elif/else
if 'python' in text:
    read(text)

# match/case
match edition:
    case 6:
        print(2024)

# for/else
for x in myiterable:
    print(x)

# while/else
while x := file.readline():
    print(x)

# pass
if 'python' not in text:
    pass

# break
while True:
    if exittest(): break

# continue
while True:
    if skiptest(): continue

# def
def f(a, b, c=2, *more):
    print(a + b + c)

# return
def f(a, b, c=2, *more):
    return a + b + c

# yield
def gen(n):
    for i in n: yield i*2

# global
x = 1
def function():
    global x; x = 2

# nonlocal
def outer():
    x = 1
    def inner():
        nonlocal x; x = 2

# async
async def consumer(a, b):
    await producer()

# class
class Subclass(Superclass):
    classAttr = []
    def method(self): pass

# try/except/finally
try:
    action()
except:
    print('action error')

# with
with open('data') as file:
    process(file)
```

The table leaves out a few fine points. Assignment has many forms, and the next section covers them. The `:=` operator is an expression, not a statement. `print` is really a built-in function, not a statement. People usually call it on a line by itself, so it is grouped here anyway.

`yield` and `await` are expressions too. Scripts may assign or use their results. They are reserved words, unlike `print`. Most words in statements and expressions are reserved, so `and`, `in`, `if`, `for` and `while` cannot be variable names. Newer statements use soft reserved words, such as `match`, `case` and `type`. These are reserved only inside the statements they belong to. `async` and `await` are not soft words.

#### Assignment forms

The code below collects the assignment forms in one place:

```python
x = 1                       # basic
x = y = 0                   # chained (same object)
a, b = 1, 2                 # tuple unpacking
first, *middle, last = [1, 2, 3, 4]       # extended unpacking
(h, m), s = (10, 20), 30    # nested
x += 1                      # augmented (for mutable objects this mutates in place: lst += [1] is lst.extend)
if (n := len(items)) > 10:  # walrus (3.8+): assign inside expressions
    print(n)
x: int = 5                  # annotation (no runtime enforcement)
```

#### `print()` call format and stream redirection

In Python 3, `print` is a built-in function (normally called as an expression statement returning `None`) with the signature:

```python
print([object, ...][, sep=' '][, end='\n'][, file=sys.stdout][, flush=False])
```

It converts each positional `object` to a string using `str()`, joins them with `sep` (default `' '`), appends `end` (default `'\n'`), and writes the result with `file.write()` (default `sys.stdout`). When `flush=True`, it forces buffered output to flush immediately. All four configuration options (`sep`, `end`, `file`, `flush`) are keyword-only and may appear in any order after the objects being printed:

```python
import sys

# Examples:
x, y, z = 'python', 3.12, ['lp6e']
print(x, y, z, sep='...', end='!\n')                # python...3.12...['lp6e']!
print('Bad!' * 8, file=sys.stderr, flush=True)      # write to standard error and flush

# Per-call stream redirection with file= (leaves sys.stdout untouched):
log = open('log2.txt', 'w')
print(1, 2, 3, file=log)
log.close()

# Manual process-wide stream redirection by reassigning sys.stdout:
temp = sys.stdout                                   # save original stream (or use sys.__stdout__)
sys.stdout = open('log.txt', 'a')                   # redirect every print() in the process
print('lp6e was here')
print(1, 2, 3)
sys.stdout.close()
sys.stdout = temp                                   # restore original stream
```

Prefer `file=log` (or `file=sys.stderr`) for per-call redirection so you do not have to save and restore `sys.stdout`. Any object that implements a `write(string)` method can be used as `file=` or assigned to `sys.stdout`.

#### `if` / `elif` / `else` and conditional expressions

The block below shows the conditional forms in one place:

```python
if state == "ready":
    ...
elif state in {"starting", "pending"}:
    ...
else:
    ...
mode = "prod" if env == "production" else "dev"          # ternary
target = os.environ.get("CLUSTER") or "staging"          # or-defaulting (beware falsy valid values)
if 1024 <= port <= 65535 and not is_reserved(port): ...
```

`and`/`or` short-circuit, which means they stop as soon as the answer is decided, and they return one of their operands, not necessarily a bool. `not`, `in`, `not in`, `is`, `is not` are the other boolean/comparison operators.

#### The `match` statement (3.10+)

Structural pattern matching destructures values, which means it takes a value apart and binds the parts to names. That makes it useful for parsing commands, API events and heterogeneous data.

```python
def handle(event: dict) -> str:
    match event:
        case {"type": "node_down", "node": str(name)}:
            return f"drain {name}"
        case {"type": "temp", "value": float(v)} if v > 85:
            return "throttle"
        case {"type": "gpu", "ids": [first, *_]}:
            return f"first gpu {first}"
        case {"type": t}:
            return f"unhandled {t}"
        case _:
            return "unknown"
match cmd.split():
    case ["start", service]: ...
    case ["stop", service, *flags]: ...
    case ["status"]: ...
```

Patterns: literals, captures, wildcards `_`, sequences, mappings, class patterns `Point(x=0, y=0)`, alternatives `|`, guards `if`. It is not a C-style switch: the first matching case wins, and matched parts are bound to names.

#### `while` and `for` loops

The block below shows the loop patterns in one place, including the retry loop with `else`:

```python
while not ready():                    # condition loop
    time.sleep(2)
for node in nodes:                    # iterate any iterable
    ...
for i, node in enumerate(nodes, start=1): ...
for a, b in zip(names, ips, strict=True): ...         # strict raises if lengths differ (3.10+)
for k, v in sorted(cfg.items()): ...
for i in range(0, 100, 10): ...       # range is lazy
for attempt in range(1, 6):
    try:
        connect(); break              # break leaves the loop
    except OSError:
        time.sleep(2 ** attempt)
else:
    raise RuntimeError("gave up")     # else runs only if the loop did NOT break
```

`continue` skips to the next iteration. The loop `else` clause is Python's "no break happened" branch, which is ideal for search and retry loops. Prefer `for` over `while` with indices, and use `enumerate`, `zip`, `itertools` for patterns. Avoid infinite `while True` loops without a clear exit path and timeout, and add backoff and jitter for retries.

#### The iteration protocol (preview)

Here is the preview of what `for` actually does. It calls `iter(obj)` to get an iterator, then calls `next()` repeatedly until `StopIteration` ends the loop. Lists, tuples, dicts (keys), sets, strings, files (lines), `range`, generators and many library objects are iterable. Iterators are **single-use**: once exhausted they yield nothing. File objects and generators therefore stream data lazily, which is how a script processes a 50 GB log with constant memory. Chapter 3.3 goes deep on iterators, generators and comprehensions.

#### Comprehensions (preview)

The block below shows the four comprehension forms:

```python
squares = [n * n for n in range(10) if n % 2 == 0]
by_name = {n.name: n for n in nodes}
unique_racks = {n.rack for n in nodes}
lazy = (line for line in f if "ERROR" in line)         # generator expression: lazy
```

### 8. Functions

Consider the bug that starts most function stories: the same ten lines pasted into five places, and a fix that lands in four of them. Sooner or later someone calls the wrong copy, and the script misbehaves in a way nobody can reproduce. Functions solve that by keeping the logic in one place. This section covers how to define, call and structure them, then walks through the argument and scope rules that decide what a function can see.

#### Why use functions

Suppose the same ten lines of code are pasted into five places in a script. Then you find a bug in those lines. You now have to find and fix all five copies, and you might miss one. A function removes that risk, because the logic lives in one place and every caller uses it.

Functions are the simplest way to package logic you want to use more than once. Most of the code we have written so far runs right away, from top to bottom. A function lets us defer that code and run it as many times as we need. Because the operation lives in one copy, a later change means updating one copy, not many scattered ones.

Functions also help you split a big system into smaller pieces. Think about making a pizza from scratch. You mix the dough, roll it out, add toppings and bake it. A pizza-making robot would need one function for each of those subtasks. Small pieces are easier to build and test on their own than one giant process.

Functions can also become methods. In general, a function describes how to do something, not what it is done to. When a function is paired with an object, it gives that object its own behavior. Classes are largely packages of these functions, and you will see that in the classes material later in this part.

#### The function toolbox at a glance

Python gives you a small set of statements and expressions for writing functions. The table below lists each one with a short example. You do not need to master them today, but it helps to know what each one is for.

| Statement or expression | Example |
|---|---|
| Call expressions | `myfunc('hack', tool=python, *versions)` |
| `def` | `def printer(message): print('Hello', message)` |
| `return` | `def adder(a, b=1, *c): return a + b + c[0]` |
| `lambda` | `funcs = [lambda x: x**2, lambda x: x**3]` |
| `global` | `def changer(): global x; x = 'new'` |
| `nonlocal` | `def changer(): nonlocal x; x = 'new'` |
| `yield` | `yield i ** 2` inside a `def` that loops over `range(x)` |
| Generator expressions | `(i ** 2 for i in range(x))` |
| `async/await` | `async def consumer(a, b): await producer(b)` |
| Decorators and annotations | `@tracer` above `def func(a: 'hack' = None) -> None` |

The basic tools are `def`, `return` and `lambda`. `def` creates a function and assigns it to a name. `return` sends a result back to the caller. `lambda` creates a small function and hands it back as the result of an expression, without giving it a name.

The advanced tools change how names and results behave. `global` lets a function assign a module-level name, which is otherwise local to the function. `nonlocal` lets a function assign a name from the function that encloses it, so it can keep state without a shared global name. `yield` sends a value back, remembers where it stopped, and resumes later.

`async` and `await` pause a waiting function so other tasks can run. This matters when a function waits on slow input or output. We will treat these tools lightly here and return to them when we study generators and coroutines.

#### Definition, calls and return

```python
def gib(nbytes: int, *, decimals: int = 1) -> float:
    """Convert bytes to GiB (1024**3)."""
    return round(nbytes / 1024**3, decimals)

gib(3_840_755_982_336)            # positional
gib(10**12, decimals=2)           # keyword-only argument
```

A function is an **object**, and a first-class one: it can be assigned, stored in data structures, passed to and returned from other functions. `def` executes at definition time, which creates the function object and binds the name. A function without `return` returns `None`, and `return a, b` returns a tuple. A function should do one thing, have a clear name as a verb phrase, and carry a docstring describing arguments, return value, side effects and exceptions.

#### def runs at runtime

In many compiled languages, a function exists before the program starts. Python works differently. A `def` is a statement that runs when Python reaches it, and it creates the function object at that moment.

Because `def` is a real statement, you can place it inside an `if`. This lets a program choose which version of a function to build:

```python
if test:
    def func():        # Define func this way
        ...
else:
    def func():        # Or else this way
        ...
func()                 # Call the version selected and built
```

One way to think about this is that `def` works much like `=`. It assigns a name at runtime. The body of the function does not run until the function is called.

The function's name is only a label. What matters is the object it refers to:

```python
othername = func       # Assign function object
othername()            # Call func again
```

Functions are objects, so you can also attach your own attributes to them. This can store information for later use:

```python
def func(): ...        # Create + assign function object
func()                 # Call object via its name
func.attr = value      # Attach attributes
```

Functions do not support every operation that other objects do. They still sit in the same category as every other object. You can pass them around and store them in other objects, which turns out to be very useful.

#### lambda makes an anonymous function

Some functions are only one expression long. A full `def` feels heavy for them. The `lambda` expression gives you a small function in one line:

```python
name = lambda arg1, arg2,… argN: expression
name(val1, val2,… valN)
```

The header of a `lambda` takes the same arguments as a `def`, but without parentheses. The code after the colon must be a single expression. That expression is the whole body and also the return value, so you never write `return` inside a `lambda`.

A `lambda` does not assign itself to a name. It returns the new function as the result of the whole expression. That is why people call it anonymous, meaning unnamed. You can save the result in a variable if you want, or pass it straight to another piece of code.

Why have a second way to make a function? A `lambda` can go where a `def` cannot, such as inside a call or in an object literal. A `def` handles larger jobs and can be referred to by name. A `lambda` is a small convenience for simple cases.

Python now has expression forms for several statements. `lambda` stands in for `def`, `:=` for `=`, the `if`/`else` ternary for `if`, and a comprehension for `for`. A `lambda` is limited to one expression, but it can use any of these forms to build assignments, logic and loops.

#### Polymorphism in Python

The meaning of `x * y` in `times` depends on what `x` and `y` are. The same function multiplies two numbers, or repeats a string. Python leaves that choice to the objects. The `*` operator simply routes the work to the objects it is given. This idea is called polymorphism: an operation behaves differently depending on the objects it works on.

Python uses this idea everywhere. Printing, indexing and `*` all change behavior with the object. As long as an object supports the expected interface, which is also called a protocol, a function can process it. Any two objects that support `*` will work with `times`. That includes classes you have not written yet.

If an object does not support the operation, Python raises an exception on its own. You get this for free:

```
>>> times('not', 'quite')
TypeError: can't multiply sequence by non-int of type 'str'
```

For this reason, adding your own error checks is often pointless. A type check would limit the function to only the types you tested for. The `type` built-in can test types, but doing so breaks the flexibility your code could have had. In Python, your code should care about the interface, not the specific data type.

The trade-off is that you test more. Python finds some errors later than a statically typed compiled language would. In return, you write less code and get functions that are much more flexible.

#### Parameters

| Form | Example | Meaning |
|---|---|---|
| Positional-or-keyword | `def f(a, b)` | Call as `f(1, 2)` or `f(b=2, a=1)` |
| Default | `def f(a, b=10)` | Used if omitted; **evaluated once at definition time** |
| `*args` | `def f(*args)` | Extra positional arguments collected in a tuple |
| `**kwargs` | `def f(**kwargs)` | Extra keyword arguments collected in a dict |
| Keyword-only | `def f(a, *, b)` | Parameters after `*` must be passed by name |
| Positional-only | `def f(a, b, /, c)` | Parameters before `/` cannot be passed by name (3.8+) |

Calling-side unpacking takes `f(*args_list, **kwargs_dict)`, and `print(*items, sep=", ")` is the everyday example. Argument matching order is positional first, then keyword, and duplicates raise `TypeError`. Prefer keyword-only parameters for booleans and options, as in `deploy(app, *, dry_run=True)`, so calls read clearly.

#### Formal parameter-ordering rules in `def` and `lambda` headers

In a function definition (`def` or `lambda`), the parameter list consists of four optional sections that must appear in strict left-to-right order:

```python
def func(pos_only, /, normal, *args, kw_only, **kwargs): ...
```

1. **Positional-only parameters** (`[positional-only-arguments, /]`): one or more parameters before `/` that must be passed by position.
2. **Positional-or-keyword parameters** (`[positional-or-keyword-arguments]`): normal parameters that callers can pass either by position or by keyword.
3. **Positional collector and keyword-only parameters** (`[* -or- *positional-collector, [keyword-only-arguments]]`): either a bare `*` or a single `*name` tuple collector, optionally followed by parameters that must be passed by keyword only.
4. **Keyword collector** (`[**keyword-collector]`): a single `**name` dict collector, which must appear last.

Any non-starred parameter can specify a `name=expression` default, but before `*` (across both positional-only and normal parameters), once one parameter has a default, every subsequent parameter up to `*` must also have a default (`def f(a, b=2, /, c):` is a `SyntaxError`). After `*` or `*args`, keyword-only parameters can freely mix parameters with and without defaults (`def kwonly(a, *, b=2, c, d=4):` is valid because keyword-only arguments never match by position). An example that combines all four sections:

```python
def f(a, /, b, c=3, *ps, e=4, **ks):
    print(f'{a=}, {b=}, {c=}, {ps=}, {e=}, {ks=}')

f(0, 1, 2, 3, 4, e=5, f=6, g=7)
# a=0, b=1, c=2, ps=(3, 4), e=5, ks={'f': 6, 'g': 7}
```

#### Call-site argument-ordering rules

In a function call, arguments must follow three ordering rules:

1. All plain positional arguments (`value`) must appear before any plain keyword arguments (`name=value`).
2. Multiple `*iterable` positional unpackings and multiple `**mapping` keyword unpackings are allowed in a single call (Python 3.5+).
3. All positional arguments and `*iterable` unpackings must precede `**mapping` unpackings (`func(*[1], **dict(b=2, c=3), *[4])` raises `SyntaxError: iterable argument unpacking follows keyword argument unpacking`).

```python
# Examples:
def func(a, b, c, d): print(a, b, c, d)

func(*[1], *(2,), **dict(c=3), **{'d': 4})   # 1 2 3 4
func(*[1], 2, **dict(c=3), d=4)              # 1 2 3 4
```

#### The mutable default argument trap

Here is the bug that has bitten almost everyone at least once. A colleague writes a function that appends to a list, and the list is a default argument. On the second call, the first call's items are still in the list, even though the caller passed nothing. Nothing crashed, and no error message names the cause.

The mechanism is small. Default values are evaluated **once**, when `def` runs. A mutable default is shared by every call:

```python
def add_node(ip, nodes=[]):            # BUG
    nodes.append(ip); return nodes
add_node("10.0.0.1"); add_node("10.0.0.2")      # second call returns both: state leaked between calls

def add_node_safe(ip, nodes=None):     # idiom
    if nodes is None:
        nodes = []
    nodes.append(ip); return nodes
```

In a long-running Kubernetes operator, web service or Lambda container, this leaks state across requests and across tenants, and it is one of the most common production Python bugs. The same applies to defaults like `{}` and `set()`, and to defaults computed at import time, where `now=datetime.now()` is evaluated once. Linters (`ruff B006`) flag it.

#### Local variables

Look at the names inside `intersect`. The variable `res` is a local variable. It is visible only to code inside the function, and it exists only while the call runs.

Python treats every name assigned inside a function as local by default. In `intersect`, that covers all the names in the `def`:

- `res` is assigned, so it is local.
- `seq1` and `seq2` are arguments, and arguments are passed by assignment, so they are local too.
- The `for` loop assigns each item to `x`, so `x` is local.

All of these names appear when the call starts and disappear when it ends. The `return` sends back the result object, but the name `res` goes away. The `lambda` version works the same way for its arguments. Its compact form hides the loop variable, unless you export it with a nested `:=`.

Because of this, a function's variables do not clash with names elsewhere in the program. They also do not remember values between calls. The object a function returns lives on, but other state needs a different technique. The scope rules below show how to keep state when you need it.

#### Scope: LEGB

**Scope** is the set of names Python can see at a given point, and name lookup follows **L**ocal, **E**nclosing function, **G**lobal (module), **B**uilt-in, in that order. Assignment inside a function makes the name local to that function unless declared `global` or `nonlocal`. The code below shows both declarations, and it also shows what a **closure** is: a function that remembers a name from the function that created it.

```python
counter = 0
def bump():
    global counter          # rebind the module-level name
    counter += 1
def make_counter():
    n = 0
    def inc():
        nonlocal n          # rebind the enclosing function's variable
        n += 1
        return n
    return inc               # a CLOSURE: inc remembers n
c = make_counter(); c(); c()      # 1, 2
```

Reading a global needs no declaration. Assigning to it without `global` creates a local, and reading that local earlier in the same function raises `UnboundLocalError`. Prefer passing values and returning results over mutable globals. Module-level constants, written UPPER_CASE, are fine.

**Late binding in closures**: the lambdas in `[lambda: i for i in range(3)]` all see the final `i`. Bind the value at creation time with a default argument, as in `lambda i=i: i`, or with `functools.partial`.

#### Lambdas, higher-order functions

The block below collects the everyday uses:

```python
nodes.sort(key=lambda n: (n["rack"], n["name"]))
squares = list(map(lambda x: x * x, range(5)))        # comprehensions are usually clearer
alive = list(filter(None, results))                    # drop falsy
from functools import partial, reduce
ping3 = partial(ping, count=3)
total = reduce(lambda a, b: a + b, values, 0)
```

`lambda` is a single-expression anonymous function, and for anything longer you write a named `def`. `sorted`, `max`, `min` take `key=`. A **higher-order function** takes a function as an argument or returns one, and `map`, `filter` and `partial` in the block above are examples. The `functools` module offers `partial`, `lru_cache` and `cache` for memoisation, plus `wraps` and `singledispatch`. The `operator` module offers `itemgetter`, `attrgetter`, `add`.

#### Recursion and limits

Functions can call themselves, which is **recursion**. CPython has no tail-call optimisation, and it keeps a recursion limit, 1000 by default, which `sys.getrecursionlimit()` shows. Deep recursion raises `RecursionError`. Use iteration or an explicit stack for tree walks over large structures, such as directory trees and dependency graphs.

#### Docstrings, annotations, introspection

A string literal as the first statement is the **docstring**, stored in `func.__doc__` and shown by `help(func)`. Follow a convention, such as Google or NumPy style, or reStructuredText for Sphinx. **Annotations**, as in `def f(x: int) -> str:`, are stored in `__annotations__` and used by tools such as mypy, pyright, FastAPI and pydantic, but they are not enforced at runtime. Introspection helpers: `type`, `dir`, `vars`, `getattr`, `hasattr`, `callable`, `inspect.signature`.

#### Generators (preview)

A function containing `yield` returns a lazy iterator, suspending its state between values. The word lazy means each value is produced only when asked for, and the function picks up where it left off afterwards:

```python
def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            yield line.rstrip("\n")

errors = sum(1 for l in read_lines("/var/log/syslog") if "ERROR" in l)
```

Generators let you process arbitrarily large inputs, such as log files, object listings and paginated APIs, in constant memory. Chapter 3.3 covers them thoroughly.

### 11. Common mistakes

These are the mistakes that show up in infrastructure code again and again. Most of them are the same few stories from this chapter, compressed into one list. Read it once now, and once more before you hand a script to production.

- Treating names as boxes. Mutating a list through an alias and then wondering why "another" variable changed.
- Mutable default arguments. Module-level mutable state in services. Default values computed at import time.
- Comparing with `is` instead of `==`, except for `None`. Using `==` with floats. Relying on `round` or integer interning.
- Modifying a collection while iterating over it. Using `list` for membership tests on large data.
- Building strings by `+=` in loops. Building commands or queries by string interpolation of untrusted input.
- Catching exceptions too broadly or silently, as in `except: pass`, so failures become silent data loss (chapter 3.5).
- Using `from module import *`. Shadowing built-ins (`list`, `dict`, `id`, `type`, `input`) with variable names.
- Mixing tabs and spaces. Unversioned global `pip install` into the system Python.
- Trusting dynamic types without validation at boundaries: API input, config files, environment variables.
- Optimising without measuring.

### 13. Interview angles

- "Explain how variables work in Python. What happens on `b = a` for a list? For an int?"
- "What is the mutable default argument problem? Why does it matter in a long-running service?"
- "`is` versus `==`? When is `is` correct?"
- "What is the difference between a shallow and a deep copy?"
- "How does Python resolve names? What are `global` and `nonlocal`?"
- "What is a closure? Give an example and a pitfall."
- "How would you process a 100 GB log file with a small memory footprint?"
- "What does `for ... else` do?"
- "How are `*args` and `**kwargs` used? What are keyword-only parameters for?"
- "How do you decide between a list, a set and a dict?"
- "Why is `str += ...` in a loop slow? What is the alternative?"
- "What is the GIL and how does it affect your scripts?" (Answered in chapter 3.6.)

### Checkpoint questions (20)

<details>
<summary>1. How does CPython execute a `.py` file, and when are `.pyc` bytecode files written to `__pycache__/`?</summary>

CPython first compiles Python source code into platform-independent **bytecode** instructions (`dis.dis()`) and then executes those instructions on the stack-based **Python Virtual Machine (`PVM`)**. When a file is **imported** as a module (`import mod`), CPython saves its compiled bytecode in **`__pycache__/mod.cpython-312.pyc`** so subsequent runs skip recompilation if the `.py` timestamp matches; when a file is executed directly as the top-level script (`python3 script.py`), its bytecode is compiled in memory and not saved to `__pycache__/`.
</details>

<details>
<summary>2. Compare `python3 -i script.py`, `import script1` (+ `importlib.reload`), and `exec(open('script1.py').read())`.</summary>

- **`python3 -i script.py`**: runs `script.py` to completion (or unhandled exception) and immediately opens the interactive `>>>` REPL **inside that script's global namespace** for inspection and postmortem debugging.\n- **`import script1`**: runs `script1.py` **only once per process** (cached in `sys.modules`) inside an **isolated module namespace** (`script1.x`); re-running after edits requires `importlib.reload(script1)`.\n- **`exec(open('script1.py').read())`**: compiles and runs the file's code unconditionally on every call, but executes **directly inside the caller's current namespace** by default—silently overwriting any caller variables with matching names (`x = 'hacked'`).
</details>

<details>
<summary>3. What are the three attributes of every Python object, and what does `b = a` actually do?</summary>

Every Python object has: (1) an **identity** (`id(obj)`, its memory address in CPython, constant for its lifetime), (2) a **type** (`type(obj)`, which defines its operations and mutability), and (3) a **value**. In Python, variables are not memory boxes—they are **names (labels) bound to objects**. The assignment `b = a` **never copies the object**; it simply binds the label `b` to the exact same object that `a` currently references (`a is b` is `True`).
</details>

<details>
<summary>4. Classify Python's built-in types into Immutable and Mutable, and explain the \"tuple containing a list\" nuance.</summary>

- **Immutable**: `int`, `float`, `complex`, `bool`, `str`, `bytes`, `tuple`, `frozenset`, `range`, `None`.\n- **Mutable**: `list`, `dict`, `set`, `bytearray`.\nA **`tuple`** is immutable in that **the sequence of object references it holds cannot be rebound, grown, or shrunk**. However, if a tuple holds a reference to a *mutable* object (`t = ([1, 2], "a")`), the list inside it can still be mutated in place (`t[0].append(3)` succeeds), and such a tuple is **not hashable** (cannot be used as a `dict` key or `set` element).
</details>

<details>
<summary>5. Contrast a Shallow Copy (`a.copy()`, `list.copy`, `dict.copy`, `a[:]`, `copy.copy(a)`) and a Deep Copy (`copy.deepcopy(a)`).</summary>

A **shallow copy** (`list.copy`, `dict.copy`, `a[:]`, `copy.copy(a)`) constructs a new outer container (`list` or `dict`) and populates it with **references to the exact same child objects** held by the original—so mutating a nested list (`d["rack1"].append("gpu03")`) mutates both the original and the shallow copy. **`copy.deepcopy()`** recursively traverses and duplicates all nested containers and elements (tracking object IDs in a memo dictionary to preserve shared structure and avoid infinite loops on reference cycles).
</details>

<details>
<summary>6. What is the difference between `==` and `is`, and why does `a is b` appear to work for `256` but fail for `257`?</summary>

- **`==`** compares **object values** (by calling `__eq__()`).\n- **`is`** compares **object identity (`id(a) == id(b)`)**—whether both names point to the exact same object in memory.\nAs an internal optimization, CPython pre-allocates (**interns**) a small array of integer objects from **`-5` to `256`** and short identifier-like strings. Never use `is` for numbers or strings; use `is` / `is not` **only for singletons like `None`** (`if x is None:`).
</details>

<details>
<summary>7. How does CPython manage memory and garbage collection?</summary>

CPython uses **deterministic reference counting** as its primary mechanism: the instant an object's reference count (`sys.getrefcount()`) drops to `0`, its memory is freed immediately. Because two objects referencing each other in an isolated cycle (`a.peer = b; b.peer = a`) keep each other's reference count `>= 1` even when unreachable from the program, CPython supplements reference counting with a generational **cycle detector (`gc` module)** that periodically finds and collects unreachable reference cycles.
</details>

<details>
<summary>8. How does Floor Division (`//`, `math.floor()`) differ from Truncation (`math.trunc()`, `int()`) on negative numbers?</summary>

- **Floor division (`a // b` and `math.floor(x)`)** rounds down toward **$-\infty$** (the largest integer `<=` the exact quotient): `5 // 2 == 2`, and **`5 // -2 == -3`** (`math.floor(-2.5) == -3`).\n- **Truncation (`math.trunc(x)` and `int(x)`)** strips the fractional part toward **zero**: `math.trunc(2.5) == 2`, and **`math.trunc(-2.5) == -2`** (`int(5 / -2) == -2`).\nAlso remember that Python's `round(x)` uses **round-half-to-even (banker's rounding)**: `round(2.5) == 2` and `round(3.5) == 4`.
</details>

<details>
<summary>9. State the relative operator precedence of `**`, unary `-`, `* / // %`, `+ -`, bitwise `& ^ |`, comparisons `== < in is`, and logical `not` -> `and` -> `or`.</summary>

From highest (tightest binding) to lowest:\n`()` / `[]` / `{}` -> indexing/calls/attributes `x[i]` `x()` `x.attr` -> **`**`** (right-associative; note that `-2 ** 2 == -(2 ** 2) == -4` because `**` binds tighter than unary `-`) -> unary `+x -x ~x` -> `* @ / // %` -> `+ -` -> shifts `<< >>` -> bitwise `&` -> `^` -> `|` -> comparisons `< <= > >= == != is in` (chained) -> **`not`** -> **`and`** -> **`or`** -> ternary `if/else` -> `lambda` -> walrus `:=` -> `yield`.
</details>

<details>
<summary>10. Why is `str` concatenation with `+=` inside a loop slow, and how do `string.Template` and `str.maketrans`/`str.translate` work?</summary>

Because `str` is immutable, `s += chunk` allocates a new buffer and copies the growing string on every iteration (unless CPython's in-place refcount optimization applies); collecting parts in a list and calling **`"".join(parts)`** allocates the final buffer once in `O(n)` time.\n- **`string.Template('$host has ${gpus} GPUs')`**: substitutes `$name` placeholders via `.substitute()` or `.safe_substitute()` without evaluating arbitrary Python code (safe for user-supplied templates).\n- **`str.maketrans(x, y, z)` + `s.translate(table)`**: translates every character in `x` to `y` and deletes every character in `z` in a single fast C pass.
</details>

<details>
<summary>11. Compare the time complexity of `x in c` across `list`/`tuple` versus `set`/`dict`, and explain why `[[0] * 3] * 3` is a bug.</summary>

Membership testing (`x in c`) on a `list` or `tuple` scans elements linearly in **`O(n)`** time, whereas `x in s` on a **`set` or `dict`** computes a hash and looks up the bucket in **`O(1)` average time** (`10,000x` faster on 100,000 items).\nIn `grid = [[0] * 3] * 3`, the outer `* 3` does **not** create three independent inner lists—it creates a list containing **three references to the exact same inner list**, so `grid[0][0] = 9` sets column 0 of all three rows to `9`. Always write **`[[0] * 3 for _ in range(3)]`**.
</details>

<details>
<summary>12. What is the full signature of Python 3's `print()` function, and how do you redirect output per call versus process-wide?</summary>

`print(*objects, sep=' ', end='\n', file=sys.stdout, flush=False)`:\n- **Per-call redirection (preferred)**: pass any file-like object with a `.write(str)` method to **`file=`** (e.g., `print("error", file=sys.stderr, flush=True)` or `print(line, file=log_file)`).\n- **Process-wide redirection**: save `orig = sys.stdout` (or use `sys.__stdout__`), assign `sys.stdout = open('log.txt', 'a')`, and restore `sys.stdout = orig` (or use `contextlib.redirect_stdout(f)`).
</details>

<details>
<summary>13. When does the `else:` block of a Python `for` or `while` loop execute, and how is it used in infrastructure retry/search loops?</summary>

A loop's **`else:` block executes if and only if the loop terminates normally (exhausting the iterable or `while` condition becoming false) WITHOUT hitting a `break` statement**. In a bounded retry or search loop (`for attempt in range(1, 6):`), when `connect()` succeeds you `break` out of the loop (skipping `else:`); if all 5 attempts fail without `break`ing, the `else:` clause runs and raises `RuntimeError("all retries exhausted")` with zero flag variables needed.
</details>

<details>
<summary>14. How does Python 3.10+ Structural Pattern Matching (`match` / `case`) differ from a C `switch` statement?</summary>

Unlike a C `switch` on integer constants (with fall-through), Python's **`match` / `case`** destructures arbitrary nested data structures (mappings `case {"type": "temp", "value": float(v)} if v > 85:`, sequences `case ["stop", service, *flags]:`, class instances, and OR patterns `|`), **binds matched sub-parts to local variables**, supports `if` guard clauses, never falls through, and uses `_` as the wildcard catch-all.
</details>

<details>
<summary>15. State the exact four-section parameter ordering rule in Python `def` headers and the three call-site argument ordering rules.</summary>

In `def func(pos_only, /, normal, *args, kw_only, **kwargs):`:\n(1) **Positional-only parameters** (before `/`),\n(2) **Positional-or-keyword parameters** (between `/` and `*`),\n(3) **`*` or `*args` positional collector followed by Keyword-only parameters** (after `*`), and\n(4) **`**kwargs` keyword collector** (always last).\nBefore `*`, once a parameter has a `=default`, all following parameters up to `*` must also have defaults; after `*`, keyword-only parameters can mix defaults freely. At the **call site**: plain positionals come before plain keywords, and all `*iterable` unpackings must precede `**mapping` unpackings.
</details>

<details>
<summary>16. Explain the Mutable Default Argument Trap (`def add_node(ip, nodes=[]):`) and how to fix it.</summary>

Default argument expressions in `def` are evaluated **exactly once when the `def` statement executes at module import time**, not on each function call. The single list object created for `nodes=[]` is stored on the function object (`add_node.__defaults__`) and **reused across every call that omits `nodes`**—leaking state across requests and tenants in long-running daemons. Always use **`None` as the sentinel default** and allocate the mutable object inside the function body:\n`def add_node(ip, nodes=None):`\n`    if nodes is None: nodes = []`
</details>

<details>
<summary>17. Explain the `LEGB` scope lookup rule, why `UnboundLocalError` occurs, and the difference between `global` and `nonlocal`.</summary>

Python resolves unqualified variable names across four nested scopes in order: **(1) `L`ocal** (current function), **(2) `E`nclosing** (any outer `def`/`lambda` functions), **(3) `G`lobal** (the module), and **(4) `B`uilt-in** (`builtins` module: `len`, `open`, `Exception`).\n- Any assignment (`x = ...` or `x += 1`) inside a function makes `x` a **Local** variable across that entire function at compile time; if you read `x` on a line before assigning to `x` without declaring `global x` or `nonlocal x`, Python raises **`UnboundLocalError`**.\n- **`global x`** tells Python that assignments to `x` rebind the **module-level (`G`)** name.\n- **`nonlocal x`** tells Python that assignments to `x` rebind the name in the nearest **enclosing function (`E`)** scope.
</details>

<details>
<summary>18. What is the \"Late-Binding Closure Trap\" (`[lambda: i for i in range(3)]`), and how do you fix it?</summary>

In `funcs = [lambda: i for i in range(3)]`, the inner `lambda` looks up the name `i` in the enclosing scope **when the lambda is called**, not when it is created. By the time you call `[f() for f in funcs]`, the loop has finished and `i` is `2`, so it returns **`[2, 2, 2]`** instead of `[0, 1, 2]`. Fix it by capturing the current value of `i` as a **default argument** evaluated at creation time: **`[lambda i=i: i for i in range(3)]`**.
</details>

<details>
<summary>19. How does a Generator Function (`yield`) process a 100 GB log file in constant RAM?</summary>

A function containing **`yield`** does not execute its body when called; instead, it returns a **generator iterator object**. On each `next()` call from a `for` loop, the generator runs only until the next `yield`, returns that single item, and **suspends its local stack frame in place**. Reading a 100 GB file line-by-line through a chain of generators (`for line in f:` -> `yield parsed`) holds **only one line in memory at a time (`O(1)` RAM)** instead of `readlines()`'s `O(N)` list allocation.
</details>

<details>
<summary>20. Why should infrastructure scripts read required secrets with `os.environ["API_TOKEN"]` instead of `os.environ.get("API_TOKEN", "default")`, and why check `is None` for numeric defaults?</summary>

Using `os.environ["API_TOKEN"]` **fails fast at startup with a clear `KeyError`** if the secret was not injected, rather than silently connecting with an empty or hardcoded fallback token. For optional numeric settings (like `timeout = 0` or `retries = 0`), testing `if not timeout:` treats valid **`0` as falsy** and overwrites it with the default; always test **`if timeout is None:`**.
</details>

## 3.3 Idiomatic Python: the data model, comprehensions, generators

### 1. The Python data model

Suppose you write a small class and then find that `len()` and `for` refuse to work with it. A list answers `len()` in an instant; your class crashes. Neither piece of code is wrong on its own, so something must be wrong between them. That something is the data model, and it is the subject of this section.

When you write `len(x)`, `x[i]`, `for a in x`, `x + y`, `with x:` or `print(x)`, Python does not search your object for built-in behaviour. It calls special methods on the object's type. These include `type(x).__len__(x)`, `__getitem__`, `__iter__`, `__add__`, `__enter__`/`__exit__` and `__str__`. Their names start and end with double underscores, which is why people call them dunder methods: dunder is short for double underscore.

Implementing these methods lets your classes take part in built-in behaviour. You should rarely call them directly yourself, so write `len(x)` rather than `x.__len__()`. You should also never invent new ones.

```python
from collections import abc
import math

class Vector:
    """2D vector demonstrating the data model."""
    __slots__ = ("x", "y")                       # fixed attributes: smaller, faster objects

    def __init__(self, x=0.0, y=0.0):
        self.x, self.y = float(x), float(y)

    def __repr__(self):                          # unambiguous, for developers/logs: eval-like
        return f"Vector({self.x!r}, {self.y!r})"
    def __str__(self):                           # for humans
        return f"({self.x}, {self.y})"
    def __eq__(self, other):
        if not isinstance(other, Vector): return NotImplemented     # let Python try the reflected operation
        return (self.x, self.y) == (other.x, other.y)
    def __hash__(self):                          # must agree with __eq__ if instances are used in sets/dict keys
        return hash((self.x, self.y))
    def __abs__(self):  return math.hypot(self.x, self.y)
    def __bool__(self): return bool(abs(self))
    def __add__(self, other):
        if not isinstance(other, Vector): return NotImplemented
        return Vector(self.x + other.x, self.y + other.y)
    def __mul__(self, k):
        if not isinstance(k, (int, float)): return NotImplemented
        return Vector(self.x * k, self.y * k)
    __rmul__ = __mul__                           # 3 * v
    def __iter__(self):                          # unpacking: x, y = v
        yield self.x; yield self.y
```

The table below groups the special methods by the behaviour they add. Find the row that matches what your class needs, then implement only those methods. Notice that most rows are triggered by ordinary syntax, such as `x + y` or `for a in x`, rather than by a direct call.

#### Categories of special methods

| Purpose | Methods | Triggered by |
|---|---|---|
| Representation | `__repr__`, `__str__`, `__format__`, `__bytes__` | `repr()`, `print`, f-strings, `bytes()` |
| Truthiness/size | `__bool__`, `__len__` | `if x`, `len(x)` |
| Comparison/hash | `__eq__`, `__lt__`, `__le__`... `__hash__` | `==`, `<`, `sorted`, sets, dict keys; `functools.total_ordering` fills in the rest |
| Arithmetic | `__add__`, `__sub__`, `__mul__`, `__truediv__`, `__floordiv__`, `__mod__`, `__pow__`, `__neg__`, `__abs__` plus reflected `__radd__` and in-place `__iadd__` | operators |
| Container | `__getitem__`, `__setitem__`, `__delitem__`, `__contains__`, `__iter__`, `__reversed__`, `__missing__` | `x[i]`, `in`, `for`, `reversed` |
| Iteration | `__iter__`, `__next__` | `iter()`, `next()` |
| Context managers | `__enter__`, `__exit__` | `with` |
| Callable | `__call__` | `x()` |
| Attribute access | `__getattr__`, `__getattribute__`, `__setattr__`, `__delattr__`, `__dir__`, descriptors `__get__`/`__set__` | `x.a` (chapter 3.11) |
| Lifecycle | `__new__`, `__init__`, `__del__`, `__init_subclass__`, `__class_getitem__` | construction, destruction, subclassing |
| Async | `__aiter__`, `__anext__`, `__aenter__`, `__aexit__`, `__await__` | `async for`, `async with`, `await` (chapter 3.6) |

Four design rules keep these methods safe, and they are worth carrying with you into every class you write.

First, return `NotImplemented` instead of raising an error for operand types you do not support. It tells Python to try the other operand before it gives up. Second, keep `__eq__` and `__hash__` consistent, because equal objects must hash equal, and mutable objects should not be hashable. Third, make `__repr__` always useful by including the fields that identify the object. Finally, prefer composition and the abstract collection base classes, such as `collections.abc.Sequence`, `Mapping` and `MutableMapping`. They supply many methods once you implement a few.

#### A sequence by protocol: a node inventory

Here is a concrete example you can carry to your own classes. You keep an inventory of 52 nodes: 13 slots in each of four racks. A class only has to implement `__len__` and `__getitem__` to behave like a full Python sequence. The class `NodeInventory` in `code/part03/python_idiomatic_data_model.py` does this with a `Node` named tuple of `slot` and `rack`.

Once that is in place, `inv = NodeInventory()` supports `len(inv)`, which returns `52`. For built-in CPython types such as `list` or `str`, `len(x)` takes a shortcut: it reads a size field in the C structure directly, in constant time, rather than calling a method. Indexing works too: `inv[0] == Node(slot='01', rack='r1')` and `inv[-1] == Node(slot='13', rack='r4')`. Random selection comes along for free with `from random import choice; choice(inv)`.

Slicing works as well, with no extra code. `inv[:3]` returns the first three nodes, and `inv[12::13]` picks slot 13 of every rack by starting at index 12 and stepping by 13. Forward and reverse iteration work with `for node in inv:` and `for node in reversed(inv):`. Membership is a sequential scan, so `Node('07', 'r2') in inv` is `True`, while `Node('07', 'r9') in inv` is `False`.

Custom sorting follows the same pattern. The function `drain_order(node)` multiplies the slot position by the number of racks and adds a rack priority from `RACK_PRIORITY = dict(r4=3, r3=2, r2=1, r1=0)`. That ranks slot 01 of rack r1 at `0` and slot 13 of rack r4 at `51`, so `sorted(inv, key=drain_order)` orders the nodes by that rule. One thing the inventory cannot do is shuffle in place with `random.shuffle(inv)`, unless it also implements `__setitem__`.

Host inventories follow the same idea. The `Fleet` class below needs only `__len__` and `__getitem__`.

```python
class Fleet(abc.Sequence):
    """Immutable ordered collection of host names; gets index, count, iteration, 'in', reversed for free."""
    def __init__(self, hosts): self._hosts = list(hosts)
    def __len__(self): return len(self._hosts)
    def __getitem__(self, i):
        if isinstance(i, slice): return Fleet(self._hosts[i])      # slicing returns the same type
        return self._hosts[i]
    def __repr__(self): return f"Fleet({self._hosts!r})"

f = Fleet(["gpu01", "gpu02", "gpu03"])
len(f), f[0], f[-1], f[1:], "gpu02" in f, list(reversed(f)), f.index("gpu03")
```

Only `__len__` and `__getitem__` were needed, and `Fleet` still gained index, count, iteration, `in` and `reversed` along the way. This is the essence of duck typing with protocols. The `collections.abc.Collection` hierarchy unifies `Iterable` (which needs `__iter__`), `Sized` (which needs `__len__`) and `Container` (which needs `__contains__`). `Sequence`, `Mapping` and `Set` specialise those. Anything with the right methods plugs in.

#### Context managers

```python
from contextlib import contextmanager
import time

class Timer:
    def __enter__(self): self.t0 = time.perf_counter(); return self
    def __exit__(self, exc_type, exc, tb):
        self.elapsed = time.perf_counter() - self.t0
        return False                                  # do not swallow exceptions

@contextmanager
def drained(node):
    cordon(node); drain(node)
    try:
        yield node                                    # body of the with statement runs here
    finally:
        uncordon(node)                                # always executes, even on errors
with drained("gpu07") as n: upgrade(n)
```

Read the `drained` function as two conversations with the `with` statement. A context manager is any object that `with` runs acquire-and-release logic for: `__enter__` runs when the block starts, and `__exit__` runs when the body ends, whatever happened inside it. The `Timer` class above keeps a start time and records the elapsed time on the way out. The `drained` function does the same for a node: cordon and drain on the way in, and uncordon in the `finally` clause on the way out, even when the upgrade raises.

The `contextlib` module also provides `suppress`, `closing`, `redirect_stdout`, `ExitStack` (which manages a dynamic number of resources), `nullcontext`, `contextlib.chdir` (3.11) and `asynccontextmanager`. Use `with` for files, locks, sockets, temporary directories, database transactions, timers and any other acquire-and-release pair.

### 2. Sequences

Most of the data in a script sits in sequences, so the choice of sequence type affects both memory and speed. The larger your data grows, the more this choice matters, and the less obvious it becomes from reading the code. This section starts with the two families of sequences, then shows the everyday tools for slicing, unpacking and sorting.

#### The sequence family

Two axes separate every sequence type, and it pays to name them up front. Container sequences hold references to objects. The list, the tuple and `collections.deque` are container sequences; each item is a pointer to some object stored elsewhere. Flat sequences hold values of one type, stored side by side in memory. The `str`, `bytes`, `bytearray`, `memoryview` and `array.array` types are flat.

Mutability is the second axis. The list, deque, bytearray and array types are mutable, which means you can change them in place. The tuple, str and bytes types are immutable, so any change builds a new object instead.

The next block shows slicing, unpacking and sorting, which you will use in almost every script.

```python
# slicing: seq[start:stop:step]; half-open; negative indices; slice objects are first class
data = list(range(10))
data[2:7:2], data[::-1], data[-3:], data[:0]
data[2:5] = ["a", "b"]           # slice assignment (lists): replaces and can change length
del data[::2]
s = slice(0, 4); data[s]

# unpacking
first, *middle, last = data
(a, b), c = (1, 2), 3
for host, (cpu, mem) in {"a": (8, 64), "b": (16, 128)}.items(): ...
def f(a, b, c): ...
f(*[1, 2, 3]); f(**{"a": 1, "b": 2, "c": 3})

# sorting
nodes.sort(key=lambda n: (n.rack, -n.gpus, n.name))      # stable, multi-key, descending on one key
from operator import itemgetter, attrgetter
sorted(rows, key=itemgetter("rack", "name")); sorted(objs, key=attrgetter("rack", "name"))
import bisect; i = bisect.bisect_left(sorted_list, x); bisect.insort(sorted_list, x)
heapq.nlargest(5, items, key=...)      # top-k without full sort
```

Two details matter here. The `sort()` method sorts in place and returns `None`, while `sorted()` returns a new list and leaves the original untouched. Python's sort, Timsort, is stable, which means items with equal keys keep their original order, and it runs in O(n log n) time, with an O(n) best case on data that is already partly ordered. Use `key=` rather than a comparison function, and remember that tuple comparison is lexicographic, so the first field decides the order.

Watch out for `list.insert(0, x)` and `list.pop(0)`. Both are O(n), because every remaining item has to shift one position to close the gap. Use `collections.deque` instead. It supports `appendleft`, `popleft` and a `maxlen=N` ring buffer, which keeps the deque at a fixed size and is ideal for holding the most recent N metrics or log lines.

```python
from collections import deque
recent = deque(maxlen=1000)           # keeps only the last 1000 entries
recent.append(sample)
from array import array
temps = array("f", [71.0, 72.5])      # compact numeric storage (4 bytes each) vs list of float objects (~32 bytes each)
mv = memoryview(bytearray(1024)); chunk = mv[100:200]     # zero-copy views over binary buffers (sockets, mmap, NumPy)
```

The `array` type stores each float in 4 bytes, while a list stores a separate float object of about 32 bytes for each value. That difference in footprint is worth thinking about whenever the list grows large. The `memoryview` gives you a window into a binary buffer without copying it, which matters for sockets and NumPy data.

Augmented assignment, such as `+=`, behaves differently on mutable and immutable sequences. On a mutable sequence, `a += [1]` calls `__iadd__`, which acts like `list.extend` on the shared list, so the change is visible to every name that points at that list. On an immutable sequence such as a tuple or a string, Python falls back to `__add__` and rebinds the variable to a brand-new object. That means repeated `+=` on tuples or strings copies the whole sequence each time.

This becomes a puzzle that has surprised more than one careful engineer. The statement `t = (1, 2, [30, 40]); t[2] += [50, 60]` raises `TypeError: 'tuple' object does not support item assignment`, and it still leaves `t` changed to `(1, 2, [30, 40, 50, 60])`. The same happens with `t = ([1], 2); t[0] += [3]`: an error and a change at the same time. Running `dis.dis('s[a] += b')` shows why. Python first runs `BINARY_SUBSCR` to push the list `s[a]` onto the stack. It then calls `INPLACE_ADD`, which succeeds and extends the list. Finally it runs `STORE_SUBSCR` to assign `s[a] = result`, and that step fails because `s` is a tuple. The lesson is to avoid putting mutable items inside tuples, and to remember that `+=` is not an atomic operation.

Several more everyday patterns are worth knowing. Take `ports = [22, 80, 443, 8080, 9100]`. The list comprehension `[p for p in ports if p > 1023]` returns `[8080, 9100]`, and it reads more clearly than `list(filter(lambda p: p > 1023, ports))`. Generator expressions can fill a tuple or an array without building a list first, as in `tuple(p * 2 for p in ports)` and `array.array('I', (p for p in ports))`. Cartesian products over `racks = ['r1', 'r2']` and `roles = ['gpu', 'login', 'storage']` replace nested loops with `[(rack, role) for rack in racks for role in roles]`, or with the lazy form `(f'{r}-{x}' for r in racks for x in roles)`.

Tuples also work as unnamed records, where the position of each field carries the meaning. Examples include `rack_position = (4, 17)` for rack and slot, and `divmod(20, 8) == (2, 4)`. To check whether a tuple is recursively immutable, run `def fixed(o): try: hash(o) except TypeError: return False; return True`. The call `fixed((10, 'alpha', (1, 2)))` returns `True`, while `fixed((10, 'alpha', [1, 2]))` returns `False`, because the inner list is not hashable.

A list of site records shows how nested unpacking reads. Each tuple holds a name, a region, a node count and a pair of coordinates, for example `('dc-east', 'us', 480, (39.04, -77.49))` and `('dc-west', 'us', 320, (45.59, -121.18))`. The loop `for name, _, _, (lat, lon) in sites:` pulls the coordinates out directly. Structural pattern matching does the same job with `case [str(name), _, _, (float(lat), float(lon))] if lon <= 0:`.

For fixed-width files, named slices keep the index math readable. Define `HOST = slice(0, 8); STATE = slice(8, 16); LOAD = slice(16, 22)` once, and each line parses as `line[HOST]`, `line[STATE]` and `line[LOAD]`. Slices also take a step, so `'gpu0123'[::2] == 'g03'` and `'gpu0123'[::-1] == '3210upg'`. For multidimensional data, NumPy accepts the `...` (`Ellipsis`) index. Named tuples, from `collections.namedtuple` and `typing.NamedTuple`, give you tuple behaviour with named fields. Chapter 3.4 compares them with dataclasses.

#### Memory and performance notes

Four notes about memory and performance come up in almost every data-handling script.

- A list stores pointers, which take 8 bytes each on a 64-bit system, to separate objects. A list of one million floats therefore costs about 32 MB before you count the objects. For large numeric data, use NumPy arrays or `array` instead (chapter 3.10).
- Prefer comprehensions and built-ins such as `sum`, `max`, `any`, `all` and `join` over manual loops. They are faster and easier to read.
- A test like `x in list` scans the list in linear time. Convert the data to a `set` when you test membership many times.
- `copy.copy`, slicing and `list()` each make a shallow copy.

If your code tests membership in a large list, convert it to a set before the loop.

### 3. Mappings and sets

Dictionaries and sets answer the question "have I seen this before?" in almost constant time. That question sits behind most infrastructure scripts: group nodes by rack, count error codes, look up a port by name. They also hold the per-host and per-rack data that most scripts build. The snippet below shows the everyday operations.

```python
d = {"gpu01": 8, "gpu02": 8}
d["gpu03"] = 4; d.get("x", 0); d.pop("gpu01"); d.setdefault("gpu04", 8); d |= {"gpu05": 2}; dict(zip(keys, values))
{k: v for k, v in d.items() if v >= 8}; sorted(d.items(), key=lambda kv: kv[1], reverse=True)
for k in list(d):                       # iterate over a copy of keys if you delete
    if d[k] == 0: del d[k]
```

Keys must be hashable. Their hash value never changes, and if `a == b` then `hash(a) == hash(b)` must also hold. Thanks to hashing, dict and set lookups take O(1) time on average. If many keys collide, though, lookups degrade toward O(n).

Dicts keep insertion order, which is newer than many people expect. CPython 3.6 adopted the compact dict layout from PyPy, and Python 3.7 made that order an official guarantee. The same period brought PEP 412 key-sharing instance `__dict__` dictionaries, which cut object-oriented memory use by 10% to 20%. `OrderedDict` still exists, and it adds `move_to_end`, which is useful for LRU caches, along with order-sensitive equality.

Dict comprehensions turn a list of pairs into a lookup table. Given `services = [(22, 'ssh'), (80, 'http'), (443, 'https'), (9100, 'node_exporter'), (9400, 'dcgm_exporter')]`, the comprehension `{name: port for port, name in services}` builds `port_of`, and `{port: name.upper() for name, port in sorted(port_of.items()) if port < 1024}` filters it. Structural pattern matching also destructures semi-structured JSON events, with patterns such as `case {'type': 'node', 'api': 2, 'tags': [*tags]}:` and `case {'type': 'node', 'api': 1, 'tag': tag}:`.

Missing keys need care, and there are three common ways to handle them. Suppose you index word locations, written as `(line_no, column_no)`, using `WORD_RE = re.compile(r'\w+')`. Writing `occurrences = index.get(word, []); occurrences.append(location); index[word] = occurrences` performs two hash lookups per word. The version `index.setdefault(word, []).append(location)` performs one, and so does `index = collections.defaultdict(list); index[word].append(location)`.

When `d[key]` misses, `dict.__getitem__` calls `__missing__(self, key)`. The method runs only for `d[k]`, not for `d.get(k)` or `k in d`, unless you override those too. The example class `StrKeyDict0(dict)` uses `def __missing__(self, key): if isinstance(key, str): raise KeyError(key); return self[str(key)]`. The `isinstance` guard stops infinite recursion when `str(key)` is also absent. Together with `get` and `def __contains__(self, key): return key in self.keys() or str(key) in self.keys()`, it lets integer and string keys find each other, so `d[2] == d['2'] == 'two'`. If you write a custom mapping that normalises keys in `__setitem__`, subclass `collections.UserDict` rather than `dict`. `UserDict` stores the underlying dict in `self.data` and extends `abc.MutableMapping`, so built-in C methods cannot bypass your overrides.

`Counter` is a multiset. For example, `ct = collections.Counter('abracadabra'); ct.update('aaaaazzz'); ct.most_common(3)` counts letters. It supports `+`, `-`, `&` (minimum) and `|` (maximum). `shelve.open` gives you a `shelve.Shelf`, which is persistent, DBM-backed `MutableMapping` storage for string keys.

`ChainMap` gives you layered lookups without copying. It fits configuration precedence, as in `ChainMap(cli_args, os.environ, file_cfg, defaults)`. Python's own scope lookup uses the same idea: `pylookup = ChainMap(locals(), globals(), vars(builtins))`. A write such as `chain['c'] = -1` changes only the first mapping, `d1`.

`types.MappingProxyType(d)` gives you a read-only view of `d` that still reflects later updates to `d`. This stops callers from changing a hardware pin map while the owner keeps it current. `dict.keys()` (`dict_keys`) and `dict.items()` (`dict_items`) are live views that cost no copying, and they support set operations such as `&`, `|`, `-` and `^`.

Sets are written `{1, 2}` or built with `set(iterable)`. Note that `{}` is an empty dict, so always write `set()` for an empty set. Sets support `|` (union), `&` (intersection), `-` (difference), `^` (`symmetric_difference`), `<=` (subset), `<`, `>=` (superset), `>` and `isdisjoint`. Elements must be hashable, and `frozenset` is the hashable version of a set. Sets are useful for comparing desired state with actual state, and for removing duplicates. They are unordered, so if you need order, use `dict.fromkeys(items)` instead.

Equal containers compare in different ways. Dicts compare equal regardless of key order, while lists compare order-sensitively. The values `1 == 1.0 == True` are equal and hash the same, so `{1, 1.0, True}` has one element. For two-level grouping, use `defaultdict(lambda: defaultdict(list))`, and for deeply nested configuration, prefer typed models from chapter 3.4. To merge mappings, use `a | b`, `{**a, **b}` or `ChainMap`. A deep merge needs recursion.

```python
from collections import defaultdict, Counter, ChainMap
by_rack = defaultdict(list)
for n in nodes: by_rack[n["rack"]].append(n["name"])
errors = Counter(e["code"] for e in events)
cfg = ChainMap({"retries": 5}, {"retries": 3, "timeout": 10})        # first mapping wins
cfg["timeout"], cfg["retries"]
```

The snippet groups nodes by rack, counts error codes and layers two configuration mappings. Use `ChainMap` when the first mapping should win.

### 5. Object references, mutability and recycling

Suppose a helper removes a passenger from one bus object, and the same name vanishes from a copy you made earlier. Nothing raised an error. The two objects simply share one inner list, so the removal touched both. That surprise comes from how Python handles references, so this section explains how names and objects relate.

The key idea is that variables are labels, not boxes. In `x = Pool()`, Python first runs the right-hand side to build the `Pool` object, and only then binds the label `x` to it. Aliasing binds two labels to one object. After `prod = {'name': 'gpu-prod', 'nodes': 8}; same = prod`, `same is prod` is `True`. A second dict, `copy_of = {'name': 'gpu-prod', 'nodes': 8}`, has equal value (`copy_of == prod`) but a different identity (`copy_of is not prod`).

Copying shows the same point. Given `rack1 = Rack(['gpu01', 'gpu02', 'gpu03', 'gpu04'])`, `rack2 = copy.copy(rack1)` and `rack3 = copy.deepcopy(rack1)`, the call `rack1.drain('gpu02')` also removes `'gpu02'` from `rack2.hosts`. A shallow copy shares the inner `hosts` list. The deep copy in `rack3.hosts` keeps all four hosts. `copy.deepcopy` also handles cycles. For `a = [10, 20]; b = [a, 30]; a.append(b)`, it records each copied object's ID in a `memo` dictionary, so it does not loop forever.

Function arguments are passed by object reference, a model often called call by sharing. The parameter becomes an alias of the caller's object, not a private copy of it. This creates two classic bugs, and both have haunted production systems.

1. A mutable default argument, `def __init__(self, hosts=[]):`, is shared by every instance. Two racks created with `Rack()` share the one default list stored in `Rack.__init__.__defaults__[0]`, so adding `'gpu09'` to one rack makes it appear in the other. Default to `hosts=None`, and set `self.hosts = []` when the argument is `None`.
2. A class that stores `self.hosts = hosts` aliases the caller's list. Suppose `maintenance = ['gpu01', 'gpu02', 'gpu03']` is passed to `rack = Rack(maintenance)`. Then `rack.drain('gpu02')` calls `remove` on the caller's own list, and the name vanishes from `maintenance`. The fix is a defensive copy in `__init__`, written as `self.hosts = list(hosts)`. This also accepts any iterable, such as a tuple or a set.

Identity, equality, interning and small-integer caching were covered in chapter 3.1. The `del` statement is worth a second look. `del s1` deletes the name `s1`, not the object. The object is garbage-collected only after its last reference goes away. In a small experiment, the call `ender = weakref.finalize(s1, bye)` is registered on `s1 = s2 = {1, 2, 3}`. After `del s1`, `ender.alive` is still `True`. The callback `bye()` runs only when `s2 = 'spam'` rebinds the final reference, and then `ender.alive` becomes `False`.

Weak references let you keep a cache or registry without keeping its objects alive. The tools are `weakref.ref(obj)`, `WeakValueDictionary`, `WeakKeyDictionary` and `WeakSet`. In API design, functions should not change their arguments unless the documentation says so. A pure function should return new objects, and values are best kept in tuples or frozen dataclasses.

Do not rely on `__del__` for cleanup, because it is unreliable. Use a context manager, a `try/finally` block or `weakref.finalize` instead. The garbage collector also has tools of its own. `gc.collect()` and `gc.get_stats()` show what it is doing, and `gc.freeze()` before forking workers reduces copy-on-write memory growth in preforking servers. That matters for inference and data-loader workers.

### 6. Functions as objects, closures, decorators and design patterns

In Python, a function is an object, like any value you can keep in a variable. It has attributes such as `__name__`, `__doc__`, `__defaults__`, `__kwdefaults__`, `__code__`, `__annotations__` and `__closure__`. You can call it, pass it to another function and return it from one. Python has nine callable flavours. Besides functions, they include built-in functions and methods, user-defined methods, classes, class instances that implement `__call__`, generators, native coroutines and asynchronous generators. Because functions are objects, you can pass them to `map(factorial, range(11))`, `sorted(fruits, key=len)` and `sorted(fruits, key=reverse)`.

```python
def apply(fn, items): return [fn(i) for i in items]
callable(apply); apply.__name__; apply.__defaults__
```

Many small patterns become simpler once functions can be passed around. The sections below start with callable objects and the `operator` tools, then move on to closures and decorators, and finish with the Strategy pattern.

#### Callable objects (`RoundRobin`), `operator` (`itemgetter`, `attrgetter`, `methodcaller`), and `functools.partial`

A class that implements `__call__` behaves like a function that keeps state. A `RoundRobin` class, for example, copies its hosts into `self._hosts` and keeps an index. Its `pick(self)` method returns the next host, and `def __call__(self): return self.pick()` makes the instance callable. After `rr = RoundRobin(['gpu01', 'gpu02'])`, the call `rr()` works the same way as `rr.pick()`, and `callable(rr)` is `True`.

Keyword-only arguments give callers clearer code. In `command(name, *args, user=None, **env)`, the `user=None` parameter comes after `*args`, so callers must pass `user='deploy'` by keyword. The `**env` parameter collects any environment variables, as in `command('restart', 'nginx', user='deploy', LANG='C')`.

The `operator` module gives you fast key and extraction functions without writing `lambda`. The `operator.itemgetter(1)` call extracts one item, and `itemgetter(1, 0)` returns a tuple of items. The `operator.attrgetter('name', 'loc.rack')` call follows nested attributes on `Host = namedtuple('Host', 'name gpus loc')` and `Loc = namedtuple('Loc', 'rack slot')`. The `operator.methodcaller('replace', ' ', '-')` call invokes a method by name with fixed arguments.

`functools.partial` fixes some arguments of a general function. The line `restart_nginx = functools.partial(command, 'restart', 'nginx', user='deploy')` builds a callable that already knows the action, the service and the user. You can inspect the frozen values through `restart_nginx.func`, `restart_nginx.args` and `restart_nginx.keywords`. This is a simple way to fit a general function to a callback signature.

#### Closures (`make_averager`), decorators at import time, `@cache`, and `@singledispatch`

Decorators are the first place where this idea pays off, and there is one subtlety to see early. Function decorators run at import time. The decorator call happens when the `def` statement executes, while the decorated function itself runs only when you call it later. A module that prints from inside its decorator shows this when you import it: the print lands during `import`, before any call. A stack such as `@alpha` above `@beta` is the same as `alpha(beta(f))`.

Variable scope has a trap, and you can see it in the bytecode with `dis.dis`. In `def f2(a): print(a); print(b); b = 9`, CPython sees the assignment to `b` and treats `b` as a local variable. It compiles the reads as `LOAD_FAST` instead of `LOAD_GLOBAL`, so the first `print(b)` raises `UnboundLocalError`. A closure is a function that keeps access to free variables from an enclosing function, even after the outer function has returned. The `Averager` class and the `make_averager` function in the code file compare the two approaches.

In `make_averager()`, the outer scope stores `series = []`. The inner `averager(new_value)` calls `series.append(new_value)`, so the list is kept in `avg.__closure__[0].cell_contents`, and `avg.__code__.co_freevars == ('series',)`. The better version stores only the running values `count = 0; total = 0`. It declares `nonlocal count, total` inside `averager(new_value)`, so the memory use stays O(1) instead of growing with every value in a `series` list.

Decorators such as `@clock` show how wrapping works. A decorator that wraps `func` with `functools.wraps(func)` keeps `__name__` and `__doc__`. A parameterised decorator, such as `@clock('{name}: {elapsed}s')`, needs three levels of nesting: `clock(fmt)`, then `decorate(func)`, then `clocked(*_args)`. You can also write it as a class that implements `__call__`. The `@functools.cache` decorator, and `@lru_cache(maxsize=128, typed=False)`, memoise recursive functions such as `fibonacci(n)`. That turns an exponential number of calls into O(n) calls. The `@functools.singledispatch` decorator turns a base function into a generic one. You write `@singledispatch def htmlize(obj: object) -> str:` and then add handlers with `@htmlize.register def _(text: str) -> str:`, `@htmlize.register def _(seq: abc.Sequence) -> str:` and `@htmlize.register def _(n: numbers.Integral) -> str:`. Python picks a handler by the type of the first argument, and it prefers abstract base classes such as `abc.Sequence` or `numbers.Integral` over concrete types such as `list` or `int`.

### 7. Comprehensions

A comprehension builds a collection in one expression. It reads more like a description of the result than a loop does, and it is usually faster than the equivalent loop. Used well, it makes your intent visible; used badly, it hides a whole program in one line, which is the risk the KISS advice in this section guards against. The block below shows the common forms.

```python
squares   = [n * n for n in range(10)]
evens     = [n for n in range(20) if n % 2 == 0]
labels    = ["even" if n % 2 == 0 else "odd" for n in range(5)]          # conditional expression goes BEFORE 'for'
pairs     = [(r, n) for r in racks for n in nodes_in(r)]                 # nested loops: read left to right like nested for statements
matrix_t  = [[row[i] for row in matrix] for i in range(len(matrix[0]))]  # transpose
flat      = [x for sub in nested for x in sub]
by_name   = {n.name: n for n in nodes}                                    # dict comprehension
inverse   = {v: k for k, v in mapping.items()}
racks     = {n.rack for n in nodes}                                       # set comprehension
lazy      = (len(line) for line in lines)                                 # generator expression: no list built
total     = sum(n.gpus for n in nodes)                                    # generator expression as sole argument: no extra parentheses
```

Notice where the conditional goes. A filter `if` sits after the `for`, while a conditional expression that picks a value sits before it. Nested `for` clauses read from left to right, just like nested `for` statements.

Comprehensions have a few rules that catch people out. The `for` variable in a list, set, dict or generator comprehension lives in the comprehension's own scope. It does not leak out or overwrite a name in the enclosing scope, which is different from a regular `for` statement. An assignment expression written with `:=`, however, does leak out. It binds its target in the enclosing scope. A `yield` inside a comprehension is forbidden.

```python
# Comprehension variables do not leak:
X = 99
[X for X in range(5)]                                  # [0, 1, 2, 3, 4]; outer X is still 99
for X in range(5): pass                                # regular for statement changes outer X to 4

S = 'hack'
[(temp := S[i]) + temp.upper() for i in range(len(S))] # ['hH', 'aA', 'cC', 'kK']
# temp == 'k' in the enclosing scope, whereas i raises NameError: name 'i' is not defined
```

The first comprehension leaves the outer `X` at 99. The second one leaks `temp` out with the final value `'k'`, but `i` stays local and raises `NameError` when you look it up.

The walrus operator also helps you avoid repeated work. In `[y for x in data if (y := expensive(x)) is not None]`, the call to `expensive` runs once per item, and the result is reused. Keep a comprehension readable, though. Picture a teammate opening it cold, six months after you wrote it. If it has more than two `for` or `if` clauses, or it has side effects, use a loop instead. Never use a comprehension for side effects, because `[print(x) for x in xs]` builds a useless list.

Memory matters too. A list comprehension builds every item at once. When `sum`, `any`, `all`, `max`, `sorted`, `",".join`, `set(...)` or `tuple(...)` only needs to read the items, pass a generator expression instead. Comprehensions shine when you filter and map at the same time. You can use `map` or `filter` with a named function when that function already exists.

Comprehensions avoid repeated attribute lookups such as `list.append`, and they are usually 20 to 50% faster than the equivalent loops. Still, your choice of algorithm matters far more, such as using a set instead of a list for lookups. Watch for three pitfalls. Do not modify the source while you comprehend it. Do not build lists of lists with shared references; use `[[0]*c for _ in range(r)]` instead. Finally, you cannot catch exceptions inside a comprehension, so wrap the risky code in a function.

Nested 3x3 lists show matrix comprehensions. Take `M = [[1, 2, 3], [4, 5, 6], [7, 8, 9]]` and `N = [[2, 2, 2], [3, 3, 3], [4, 4, 4]]`. A list comprehension can extract a column, as in `[row[1] for row in M] == [2, 5, 8]`. It can also pull out the main diagonal, `[M[i][i] for i in range(len(M))] == [1, 5, 9]`, and the anti-diagonal, `[M[i][len(M)-1-i] for i in range(len(M))] == [3, 5, 7]`. The order of the `for` clauses matters. `[col + 10 for row in M for col in row]` gives a flat list, while `[[col + 10 for col in row] for row in M]` creates a new row list for each outer iteration. Pairwise multiplication uses `zip`: `[[col1 * col2 for (col1, col2) in zip(row1, row2)] for (row1, row2) in zip(M, N)]` returns `[[2, 4, 6], [12, 15, 18], [28, 32, 36]]`. Still, the KISS principle applies. If you must rewrite a deeply nested comprehension as statement loops to understand it, write the explicit `for` statements from the start.

The next example parses `key=value` pairs from an environment-style file. It skips comments and blank lines in a single expression.

```python
# Parse "key=value" pairs from an environment-style file, ignoring comments and blanks
env = {
    k.strip(): v.strip()
    for line in Path("/etc/default/myapp").read_text().splitlines()
    if (line := line.strip()) and not line.startswith("#") and "=" in line
    for k, _, v in [line.partition("=")]
}
```

If a comprehension needs a second look to understand, split it into a loop.

### 8. Iterables, iterators and generators

A script that reads a large log file cannot afford to load it all at once. Iterators and generators let it handle one item at a time, so the memory use stays flat. The three words in this section's title are easier to keep straight with a picture, so let us build one before the protocol details. Generators, the lazy relatives, then follow from the same idea.

#### The iterator protocol: multiple-pass iterables vs single-pass iterators

An iterable is any object you can loop over. It has an `__iter__()` method that returns a fresh iterator each time you call it. If a class has no `__iter__()`, Python can fall back to `__getitem__(0, 1, ...)`, which starts at `0` and continues until it raises `IndexError`. Built-in sequences such as `L = [1, 2, 3, 4]` and `R = range(5)` are multiple-pass iterables. Each call to `iter(R)` gives you a new object, since `iter(R) is R` is `False`. `I1, I2 = iter(L), iter(L)` gives you two iterators with independent positions.

A short picture helps here. The list is a book: you can open it again and again, at any page. Each iterator is a bookmark: it remembers one position and moves forward only. Two bookmarks in the same book never disturb each other, which is why `L` supports several passes.

An iterator has a `__next__()` method, which returns the next item or raises `StopIteration`. Its `__iter__()` method returns `self`, so `iter(G) is G` is `True`. That last detail is what makes the single-pass rule fall out of the protocol: an iterator is its own iterator, so every loop over it shares one cursor. Generator objects, `enumerate`, `zip`, `map`, `filter`, `os.walk('..')` and open files are iterators. You should iterate an open file directly, line by line, rather than calling `.readlines()`. Iterators are single-pass and stateful. Suppose `I1 = iter(G)` and `I2 = iter(G)` come from the same generator `G = (c * 4 for c in 'hack')`. Both names point at the same position, so `next(I1)` returns `'hhhh'`, the next `next(I1)` returns `'aaaa'`, and `next(I2)` returns `'cccc'`. Once the iterator is exhausted, a new loop over it yields nothing until you build a new generator.

There are three ways to write a `LogLine(text)` class that yields its words, extracted with `RE_WORD = re.compile(r'\w+')`. The first uses `__getitem__` over `self.words = RE_WORD.findall(text)`, which works through sequence fallback. The second is the classic Gang-of-Four Iterator pattern, with a separate iterator class that holds `self.index` and a `__next__` method. It is verbose, and you should never give the iterable class itself a `__next__` method. The third is a lazy `__iter__` generator, `for match in RE_WORD.finditer(self.text): yield match.group()`, which you can also write as the generator expression `(match.group() for match in RE_WORD.finditer(self.text))`. It yields matches on demand and never builds a list.

A `for` loop is simple underneath, now that you have the two words above. `for x in obj:` calls `it = iter(obj)` and then loops with `x = next(it)` until `StopIteration`. Unpacking, `list()`, `sum()`, `any()`, `all()`, `max()`, `min()`, `in`, `zip`, `enumerate` and comprehensions all consume iterables in the same way. The two-argument form `iter(callable, sentinel)` keeps calling a function until it returns the sentinel. For example, `for block in iter(lambda: f.read(65536), b""):` reads a binary file in 65536-byte chunks.

Reusing an iterator is a common bug, and it bites quietly. If you loop over a generator, or a `map`, `filter` or `zip` object, a second loop yields nothing: the bookmark has already moved past the end. If you need two passes, convert the object to a list or tuple first. You can also wrap the generator in an iterable class, such as `Countdown` or `ArithmeticProgression(begin, step, end)`. Its `__iter__` returns a fresh generator each time. `itertools.tee` is another option, but use it with care, because it buffers the items it has not yet handed out in memory.

```python
class Countdown:
    """Iterable producing a fresh iterator each time (restartable)."""
    def __init__(self, n): self.n = n
    def __iter__(self):
        n = self.n
        while n > 0:
            yield n
            n -= 1
list(Countdown(3)), list(Countdown(3))
```

Because `Countdown` builds a new generator on each call, both lists in the last line contain the full countdown.

#### Pipelines

A pipeline chains generators together so that each stage handles one item at a time. The whole chain runs in constant memory, and you can test each stage on its own. The example below counts the top IP addresses behind 5xx errors in a set of compressed nginx logs.

```python
import gzip, re, json
from pathlib import Path
from collections import Counter

def files(root, pattern="*.log.gz"): yield from Path(root).rglob(pattern)
def lines(paths):
    for p in paths:
        with gzip.open(p, "rt", encoding="utf-8", errors="replace") as f:
            yield from f
def parse(lines):
    rx = re.compile(r'(?P<ip>\S+) \S+ \S+ \[(?P<ts>[^\]]+)\] "(?P<req>[^"]*)" (?P<status>\d{3}) (?P<size>\d+|-)')
    for l in lines:
        if m := rx.match(l): yield m.groupdict()
def errors(records): return (r for r in records if r["status"].startswith("5"))

top = Counter(r["ip"] for r in errors(parse(lines(files("/var/log/nginx"))))).most_common(10)
```

Each stage pulls one item from the stage before it, so only one line is in memory at any moment. Because each stage is its own function, you can test one stage without running the others.

Paginated APIs follow the same pattern. The function below fetches one page at a time and yields each item as it arrives. The generator expression at the end filters the results without building a list.

```python
def list_instances(client, project):
    token = None
    while True:
        resp = client.list(project=project, page_token=token, page_size=500)
        yield from resp["items"]
        token = resp.get("nextPageToken")
        if not token: break
running = (i for i in list_instances(c, "p") if i["status"] == "RUNNING")
```

Some APIs accept only a limited number of items per call, so you need to group items into batches. The `batched` helper below does that. On Python 3.12 and later, `itertools.batched` gives you the same result as tuples.

```python
from itertools import islice
def batched(iterable, n):
    it = iter(iterable)
    while batch := list(islice(it, n)):
        yield batch
# Python 3.12+: itertools.batched(iterable, n) yields tuples
for ids in batched(all_instance_ids, 100): client.bulk_delete(ids)       # API limits of 100 per call
```

Here the bulk delete runs in batches of 100, which matches the API limit of 100 per call.

#### `itertools`, `functools`, `operator`

The table below lists the most useful tools. Use it to find a helper before you write a loop by hand.

| Tool | Purpose |
|---|---|
| `islice(it, start, stop, step)` | Lazy slicing |
| `chain(a, b)` / `chain.from_iterable(xs)` | Concatenate iterables lazily |
| `zip_longest`, `zip(strict=True)` | Pairwise combine |
| `groupby(sorted_items, key)` | Group **consecutive** equal keys (sort first) |
| `accumulate(xs, func)` | Running totals (cumulative sums, max) |
| `takewhile`, `dropwhile` | Take/drop by predicate |
| `product`, `permutations`, `combinations`, `combinations_with_replacement` | Combinatorics (test matrices, parameter sweeps) |
| `cycle`, `repeat`, `count` | Infinite iterators (round robin: `cycle(backends)`) |
| `tee(it, n)` | n independent iterators over one (buffers) |
| `starmap(f, tuples)` | Apply f(*args) |
| `pairwise(xs)` (3.10) | Adjacent pairs (deltas of counters) |
| `batched(xs, n)` (3.12) | Chunks |
| `functools.reduce`, `partial`, `lru_cache` | Folding, partial application, memoisation |

The next block shows three of these tools at work. `groupby` only groups neighbouring items, so the nodes must be sorted by rack first. `pairwise` gives the change between adjacent samples, and `product` builds a grid of benchmark settings.

```python
from itertools import groupby, accumulate, pairwise, product, chain
rows = sorted(nodes, key=lambda n: n["rack"])
for rack, grp in groupby(rows, key=lambda n: n["rack"]): print(rack, [n["name"] for n in grp])
rates = [b - a for a, b in pairwise(counter_samples)]                # per-interval deltas
matrix = list(product(["bf16", "fp8"], [1, 8, 64], [128, 2048]))      # benchmark parameter grid
```

Sort by the same key before you call `groupby`, because it only groups consecutive items.

### 9. Idioms for clarity and correctness

Idioms are the small habits that make Python code short and safe. Each one is tiny on its own. Together they separate a script that survives a code review from one that hides its bugs behind cleverness. The first habit to learn is asking forgiveness instead of permission.

Python prefers EAFP, which stands for "easier to ask forgiveness than permission." Writing `try: value = d[key] except KeyError: ...` often beats checking `if key in d:` first. For files, `try: open(...)` is also race-free, while `if os.path.exists` can be out of date by the time you open the file. Use LBYL, "look before you leap," only when the check is cheap and failure is rare.

Test truthiness with `if items:`, but use `is None` when `None` is a value you must tell apart from other empty values. Use `enumerate`, `zip`, `reversed` and `sorted` instead of index arithmetic, so write `for i, x in enumerate(xs, 1)` for a one-based index. Unpacking handles swaps and head-and-tail splits, as in `a, b = b, a` and `head, *tail = xs`, and you can ignore a value by naming it `_`. For removing duplicates, use `sorted(set(xs))` or `dict.fromkeys`.

Use `with` for resources, `pathlib` for paths, `str.join` for concatenation and f-strings for formatting. Use `!r` in log messages to show the `repr` of a value. The functions `any()` and `all()` stop as soon as the answer is known when you feed them a generator expression. Prefer `dict.get`, `setdefault`, `defaultdict` and `Counter` over manual key checks.

When you check types, use `isinstance` with abstract base classes, such as `collections.abc.Mapping`, rather than exact type checks. Accept the most general useful type, such as a `Sequence` or an `Iterable`, and return a concrete one. Callers can then hand you a `tuple` where you expected a `list`, and your code still works.

Avoid a few habits that cause trouble later. Do not write a bare `except:`, use mutable defaults or run `from x import *`. Never run `eval` or `exec` on external input, and never build SQL or shell commands by formatting strings. Avoid shadowing built-ins, overusing lambdas and premature optimisation. The Zen of Python, which you can print with `import this`, puts it plainly: errors should never pass silently, and flat is better than nested.

Use the built-in helpers before you write a loop by hand, and keep the code flat.

### 12. Common mistakes

These mistakes show up again and again in Python code that handles data and services. Most of them are silent until the worst moment, so it pays to know them before your next code review.

- Reaching for index loops such as `range(len(x))` instead of iteration helpers.
- Consuming an iterator twice, or returning a generator where callers expect a list, or the reverse, without documenting it.
- Modifying a collection while you iterate over it, or changing arguments without meaning to.
- Defining `__eq__` but not `__hash__`, or hashing mutable objects.
- Treating `str` as bytes, or the reverse, and relying on the default locale encoding.
- Using comprehensions for side effects, or nesting them so deeply that nobody can read them.
- Using a list as a queue with `pop(0)`, or using `in` on large lists.
- Creating unbounded caches with `lru_cache(maxsize=None)` in long-running services.
- Leaving a file handle open inside a generator that you stopped halfway through.
- Writing `except Exception: pass` inside a generator pipeline, which hides data loss.

### 13. Interview angles

Interviewers use these questions to test how well you understand the mechanisms behind the syntax. Answer each one out loud, and you will notice quickly which concepts you truly know and which you only recognise.

- "What is the Python data model? Implement a class that works with `len`, indexing and `for`."
- "Iterable vs iterator vs generator?"
- "How would you process a 200 GB log file for the top 10 IPs by 5xx errors with 100 MB of RAM?"
- "Generator expression vs list comprehension: when does it matter?"
- "What does `yield from` do? How do `send` and `close` work?"
- "What are the `__eq__`/`__hash__` rules?"
- "Why is `deque` better than `list` for queues? When is a list better?"
- "What is EAFP?"
- "What does `lru_cache` require of its arguments? What are its risks in a service?"
- "Explain `sorted` stability and multi-key sorting with `key`."
- "How do `defaultdict`, `Counter` and `ChainMap` simplify code?"

### Checkpoint questions (20)

<details>
<summary>1. What is the Python data model, why do you call `len(x)` instead of `x.__len__()`, and how does a node inventory class work with only `__len__` and `__getitem__`?</summary>

The **Python data model** is the set of special (**dunder**) methods, such as `__len__`, `__getitem__`, `__iter__`, `__repr__`, `__add__` and `__enter__`/`__exit__`. The interpreter calls them implicitly to support syntax and built-in functions. You call **`len(x)`** rather than `x.__len__()` because, for built-in types such as `list`, `str` and `dict`, CPython reads the `ob_size` field from the C `PyVarObject` struct directly, in constant time. For user classes, it dispatches to `type(x).__len__(x)`. Because `NodeInventory` implements just `__len__` and `__getitem__`, delegating to `self._nodes[position]`, it supports `len(deck)` (`52`), indexing, slicing (`inv[12::13]`), iteration, `reversed()`, `in`, `random.choice()` and `sorted(inv, key=drain_order)`.
</details>

<details>
<summary>2. Contrast `__repr__` and `__str__`, explain why binary operator dunders return `NotImplemented`, and state the `__eq__` / `__hash__` contract.</summary>

- **`__repr__` vs `__str__`:** `__repr__` returns an unambiguous representation for developers and debugging, ideally valid Python such as `Vector(3.0, 4.0)`. It is also the fallback when `__str__` is not defined. `__str__` returns a display string for people, which `print()` and `str()` use.
- **`NotImplemented`:** When `__add__(self, other)` or `__eq__(self, other)` gets an operand type it does not support, it returns the singleton **`NotImplemented`** instead of raising `TypeError`. That lets Python try the reflected method, `other.__radd__(self)`, before it raises `TypeError`.
- **`__eq__` and `__hash__`:** Objects that compare equal, `a == b`, **must** have the same hash, `hash(a) == hash(b)`. If you define `__eq__` without `__hash__`, Python sets `__hash__ = None`, which makes the instances unhashable. Mutable objects should never implement `__hash__`.
</details>

<details>
<summary>3. How does the context manager protocol (`__enter__` / `__exit__` and `@contextmanager`) handle exceptions?</summary>

When Python enters `with expr as var:`, it calls `mgr.__enter__()` and binds the return value to `var`. When the block exits, it calls **`mgr.__exit__(exc_type, exc_val, exc_tb)`**, however the block ended. If `__exit__` returns **`True`**, any exception raised inside the block is **suppressed**. If it returns **`False` or `None`**, the exception propagates as usual. With `@contextlib.contextmanager`, the code before `yield` plays the role of `__enter__`. The code after `yield` plays the role of `__exit__`, and it must sit inside a `try ... finally:` block.
</details>

<details>
<summary>4. Contrast container vs. flat sequences, `list` vs. `deque(maxlen=N)` vs. `array.array` vs. `memoryview`, and explain the `t = (1, 2, [30, 40]); t[2] += [50, 60]` puzzle.</summary>

- **Container sequences** (`list`, `tuple`, `collections.deque`) hold pointers to arbitrary objects. **Flat sequences** (`str`, `bytes`, `bytearray`, `array.array`, `memoryview`) store raw values of one primitive type side by side in memory. For example, `array('f', ...)` uses 4 bytes per float, while a float object in a list takes about 32 bytes. A `memoryview` slices a binary buffer without copying it. `deque(maxlen=N)` gives you O(1) `appendleft` and `popleft`, and it works as a ring buffer. By contrast, `list.pop(0)` is O(n).
- **The `t[2] += [50, 60]` puzzle:** Python first fetches `t[2]`, which is the mutable list `[30, 40]`. It then runs `INPLACE_ADD`, which calls `list.__iadd__` and changes the list in place to `[30, 40, 50, 60]`. Finally it runs `STORE_SUBSCR`, which tries `t[2] = result`. That raises `TypeError: 'tuple' object does not support item assignment`. So the statement fails, and `t` has still been changed.
</details>

<details>
<summary>5. How does Python's `sort()` / `sorted()` work (`Timsort`), and how do `operator.itemgetter`, `operator.attrgetter`, and `bisect` complement it?</summary>

Python's **Timsort** is an adaptive, **stable** hybrid of merge and insertion sort. It runs in O(n log n) time, with an O(n) best case on nearly sorted data. Stability means items with equal keys keep their original order, which lets you sort on several keys in passes, or sort once on a tuple key such as `key=lambda n: (n.rack, -n.gpus, n.name)`. `list.sort()` sorts in place and returns `None`, while `sorted(iterable)` returns a new list. `operator.itemgetter('rack', 'name')` and `operator.attrgetter('name', 'coord.lat')` pull out dict keys or nested attributes at C speed, without a `lambda`. `bisect.bisect_left` and `bisect.insort` search and maintain a sorted sequence in O(log n) search time.
</details>

<details>
<summary>6. How do `dict.setdefault`, `collections.defaultdict`, and `__missing__` (`StrKeyDict0` and `collections.UserDict`) handle missing keys?</summary>

- `d.setdefault(k, []).append(v)` inserts `[]` when `k` is missing and appends `v`, all in a **single** key lookup. By contrast, `d.get(k, [])` followed by `d[k] = ...` takes two lookups.
- `collections.defaultdict(list)` stores a `default_factory`, which `__getitem__` calls automatically whenever `d[k]` misses.
- **`__missing__(self, key)`** is called by `dict.__getitem__` when a key is missing. It runs for `d[k]`, but not for `d.get(k)`. In `StrKeyDict0`, `if isinstance(key, str): raise KeyError(key); return self[str(key)]` converts non-string keys during lookup without infinite recursion. Using `key in self.keys() or str(key) in self.keys()` avoids a recursive `in` check. When you customise `__setitem__` or other mapping methods, subclass `collections.UserDict` rather than `dict`.
</details>

<details>
<summary>7. When should you use `Counter`, `ChainMap`, `MappingProxyType`, `set` operations, and `dict.fromkeys`?</summary>

- **`Counter`** counts hashable items in a multiset. Use `most_common(k)`, `+`, `-`, `&` and `|`.
- **`ChainMap(cli, env, file_cfg, defaults)`** searches several mappings in order without copying. Writes change only the first mapping.
- **`types.MappingProxyType(d)`** gives you a dynamic, read-only view of `d`.
- **`set` and `frozenset`, and `dict` views (`dict_keys`, `dict_items`),** support O(1) membership and set algebra. Use `&` for intersection, `|` for union, `-` for difference, `^` for symmetric difference, `<=` for subset and `isdisjoint`. You can use them to reconcile desired and actual cluster state. To remove duplicates while keeping insertion order, use **`list(dict.fromkeys(items))`**.
</details>

<details>
<summary>8. How do you handle `str` vs. `bytes` at I/O boundaries, Unicode normalization (`NFC`), and locale traps?</summary>

Follow the **Unicode sandwich**. Decode bytes to `str` as early as you can on input, for example with `data.decode('utf-8', errors='replace')`. Process only `str` code points inside your program. Encode `str` to bytes as late as you can on output, for example with `text.encode('utf-8')`. Always pass `encoding='utf-8'` to `open()` and `Path.read_text()`, so that containers with `LANG=C` do not default to ASCII. Normalise visually identical strings, such as `'é'` precomposed and `'e' + '\u0301'` decomposed, with **`unicodedata.normalize('NFC', s)`**. For caseless comparison, use `s.casefold()`.
</details>

<details>
<summary>9. Contrast the mutable-default-argument bug and the aliased-list bug, and explain how `del`, `weakref.finalize`, and `gc.freeze()` work.</summary>

- **Mutable default (`def __init__(self, hosts=[]):`)** changes a default list that is shared through `__init__.__defaults__`, so hosts leak between instances that omit the argument.
- **Aliasing (`self.hosts = hosts`)** aliases the caller's list instead of copying it. The fix is `self.hosts = list(hosts)`. Without it, `.drain()` changes the caller's list in place.
- **`del` and `weakref`:** `del s1` removes the **name `s1`**, not the object. `weakref.finalize(obj, callback)` and `WeakValueDictionary` observe or cache an object without raising its reference count. Calling **`gc.freeze()`** before `os.fork()` in a pre-forking server moves existing objects into the permanent generation. This stops garbage-collector reference-count updates from triggering copy-on-write page faults in every worker.
</details>

<details>
<summary>10. How do closures (`make_averager`), decorators at import time, `@functools.lru_cache`, and `@functools.singledispatch` work?</summary>

- **Decorators run at import time**, when the `def` is evaluated. `@wraps(func)` preserves the metadata.
- **Closures (`make_averager`)** keep free variables, which you can inspect through `avg.__code__.co_freevars` and `avg.__closure__` cells, from an enclosing function scope. With `nonlocal count, total`, a running average uses O(1) memory.
- **`@lru_cache(maxsize=4096)` and `@cache`** memoise pure functions whose arguments are hashable. Never use an unbounded `maxsize=None` cache for request data with unbounded variety in a long-running service.
- **`@singledispatch`** registers type-specific implementations, such as `@htmlize.register`. It chooses one based on the type of the first argument, and it can register against abstract base classes such as `abc.Sequence` and `numbers.Integral`.
</details>

<details>
<summary>11. How do first-class functions and the `@promotion` registry simplify the Gang-of-Four Strategy and Command patterns?</summary>

Concrete strategies such as `FidelityPromo`, `BulkItemPromo` and `LargeOrderPromo` hold no state. Plain functions, `fidelity_promo`, `bulk_item_promo` and `large_order_promo`, can replace the abstract base class and its subclasses. You pass them directly, as in `Order(customer, cart, fidelity_promo)`, which removes all of the class boilerplate. Decorating each function with **`@promotion`**, which calls `promos.append(promo_fn)`, fills the strategy registry when the module imports. Then `best_promo(order)` can compute `max(promo(order) for promo in promos)` in one line.
</details>

<details>
<summary>12. How does variable scoping work inside comprehensions versus the walrus operator (`:=`), and where do filter `if` vs. conditional `if/else` clauses go?</summary>

- **Clause placement:** A filter `if` goes **after** the `for`, as in `[x for x in xs if x > 0]`. A conditional expression, `a if cond else b`, produces the value and goes **before** the `for`, as in `["even" if x % 2 == 0 else "odd" for x in xs]`.
- **Scope and `:=` leakage:** In every comprehension, whether it uses `[]`, `{}` or `()`, the `for` variable, such as `X` or `i`, stays local. It does not leak into the enclosing scope, so `X = 99; [X for X in range(5)]` leaves `X == 99`. A walrus assignment inside a comprehension, such as `temp := expr`, **does** bind `temp` in the enclosing scope, so `temp == 'k'` afterwards.
</details>

<details>
<summary>13. How do nested list comprehensions map to nested `for` statements and matrix operations?</summary>

- A comprehension with several `for` clauses, such as `[x + y for x in [0, 1, 2] for y in [100, 200, 300]]` or `[col + 10 for row in M for col in row]`, runs left to right, like nested `for` loops, and produces a **flat** list.
- A comprehension nested on the **left**, such as `[[col + 10 for col in row] for row in M]` or the pairwise multiplication `[[col1 * col2 for (col1, col2) in zip(row1, row2)] for (row1, row2) in zip(M, N)]`, makes the rightmost `for row in M` the outer loop. It builds a new inner list for each row, so the 2D shape is kept.
</details>

<details>
<summary>14. What is the exact difference between an Iterable and an Iterator, and why is `iter(G) is G` `True` for generators?</summary>

- An **Iterable**, such as a `list`, `tuple`, `range`, `Sentence` or `Countdown`, implements `__iter__()` to return a **new, independent iterator** each time. That is why `iter(R) is R` is `False`, and why it supports several passes.
- An **Iterator** implements both `__next__()`, which returns the next item or raises `StopIteration`, and `__iter__()`, which returns **`self`**. That makes `iter(G) is G` `True`. Generators from a generator function or generator expression are iterators, and so are `zip`, `enumerate`, `map`, `filter` and `open()` file objects. Because an iterator is its own iterator, it allows only one pass. If `I1 = iter(G)` and `I2 = iter(G)` both point at the same generator, they share one cursor. A second `for` loop over an exhausted iterator yields zero items.
</details>

<details>
<summary>15. Compare `scramble1(seq)` (N rotations) with `permute1(seq)` and `permute2(seq)` (`factorial(N)` permutations).</summary>

- `scramble1(seq)` yields the N cyclic rotations, `seq[i:] + seq[:i]` for each `i` in `range(len(seq))`. For `'hack'`, that gives 4 items.
- `permute1(seq)` and `permute2(seq)` each produce all `factorial(N)` permutations, which is 24 for `'hack'`. The count grows fast. `factorial(10) = 3,628,800`, `factorial(20)` is about 2.43 times 10 to the power 18, and `factorial(50)` is about 3.04 times 10 to the power 64. `permute1` builds the whole result list in memory before it returns. At N = 10 it is slow, and at N = 20 it runs out of memory. By contrast, `permute2(seq)` is a generator that yields each permutation as soon as `next()` asks for it, in O(N) memory.
</details>

<details>
<summary>16. How do you implement generator versions of `mymap`, `myzip`, and `mymapPad`?</summary>

- **`mymap`:** `def mymap(func, *seqs): for args in zip(*seqs): yield func(*args)`, or `(func(*args) for args in zip(*seqs))`.
- **`myzip` (truncating):** `seqs = [list(S) for S in seqs]; while all(seqs): yield tuple(S.pop(0) for S in seqs)`, or `(tuple(S[i] for S in seqs) for i in range(min(len(S) for S in seqs)))`.
- **`mymapPad` (padding, like `itertools.zip_longest`):** `seqs = [list(S) for S in seqs]; while any(seqs): yield tuple((S.pop(0) if S else pad) for S in seqs)`.
</details>

<details>
<summary>17. What does `yield from subgen` do, and how do `send()`, `throw()`, `close()`, and subgenerator `return` values work?</summary>

- **`yield from subgen`** hands iteration to `subgen`, which replaces `for x in subgen: yield x`. Generators can chain this way, as in the `tree(cls)` example that walks `cls.__subclasses__()`. Calls to `.send(val)` and `.throw(exc)` pass straight into `subgen`. The expression evaluates to `subgen`'s **`return` value**, so `result = yield from averager_coro()` captures it from `StopIteration.value`.
- **`.send(val)`, `.throw(exc)` and `.close()`:** Before you send values, you must prime the coroutine by running it to its first `yield` with `next(g)` or `g.send(None)`. After that, `g.send(val)` makes the paused `yield` evaluate to `val`. `g.close()` raises **`GeneratorExit`** at the paused `yield`, so `with` blocks and `finally:` clauses can close open files or sockets.
</details>

<details>
<summary>18. How do you stream a 200 GB directory of compressed logs or paginate a cloud API in constant memory?</summary>

Build a **chained generator pipeline**. (1) `files(root)` yields matching paths using `Path(root).rglob("*.log.gz")`. (2) `lines(paths)` opens each file with `gzip.open` inside a `with` block, and it `yield from`s the file one line at a time. (3) `parse(lines)` yields regular-expression match dicts. (4) `Counter(r["ip"] for r in errors(parse(lines(files(...))))).most_common(10)` counts the results, holding only one line in RAM at any moment. For a paginated API, loop with `while True: resp = client.list(page_token=token); yield from resp["items"]; token = resp.get("nextPageToken"); if not token: break`.
</details>

<details>
<summary>19. What is the critical requirement when using `itertools.groupby(data, key=...)`, and what do `islice`, `pairwise`, `batched`, and `accumulate` do?</summary>

**`itertools.groupby(iterable, key=...)` groups only *consecutive* items that share a key.** This works like Unix `uniq`. You **must sort the input by the same `key` function first**, as in `rows = sorted(nodes, key=key_fn); groupby(rows, key=key_fn)`.

- `islice(it, start, stop, step)` slices any iterator lazily, without building a list.
- `pairwise(xs)`, from Python 3.10, yields overlapping adjacent pairs, `(x0, x1), (x1, x2)`, which suits counter rate deltas.
- `batched(xs, n)`, from Python 3.12, groups an iterable into chunks of up to `n` items for bulk API calls.
- `accumulate(xs, func)` yields running reductions, such as cumulative sums or running `min` and `max`.
</details>

<details>
<summary>20. Contrast `EAFP` and `LBYL`, and explain why `try: open(...)` is preferred over `if os.path.exists(...): open(...)` in systems scripts.</summary>

- **`LBYL` (*Look Before You Leap*)** checks preconditions before it acts, as in `if key in d: return d[key]` or `if os.path.exists(p): open(p)`.
- **`EAFP` (*Easier to Ask Forgiveness than Permission*)** does the operation directly inside a `try` block and catches the specific exception, as in `try: return d[key] except KeyError: ...`.

In Python, `EAFP` avoids the extra lookups on the normal path. It also avoids **TOCTOU (*Time-of-Check to Time-of-Use*) race conditions**. Those happen when another process deletes or replaces the file between `os.path.exists(p)` and `open(p)`.
</details>
