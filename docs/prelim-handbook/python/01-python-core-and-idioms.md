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

![How Python runs programs: source, bytecode, PVM, imports, sys.path, ways to run, venv, troubleshooting](/img/linux-prelims/py-01-execution-model.jpg)

*Figure: How Python runs a program: bytecode, the import cache, sys.path, the ways to launch code, and common failures.*

What happens between typing `python3` and seeing output explains the errors you will see, the files in `__pycache__`, and why an import runs module code only once.

#### The execution model

**CPython** is the Python you get when you type `python3`, the reference implementation. It is **interpreted and byte-compiled**: your source is translated into **bytecode** (a compact instruction list for a stack-based virtual machine), which the virtual machine then executes. When you run `python script.py`:

1. The interpreter **compiles** the source to bytecode. Bytecode for imported modules is cached in `__pycache__/*.pyc`; a script run directly is compiled each time.
2. The **Python Virtual Machine (PVM)** executes the bytecode in a loop. There is no separate compile-link-run cycle, so errors in code that never runs are not found until it runs.
3. The **import system** finds, loads and executes module code once and caches it in `sys.modules`.

Other implementations exist (PyPy with a JIT, MicroPython, Jython, GraalPy). CPython 3.13+ adds an experimental JIT and an optional free-threaded build without the global interpreter lock. For infrastructure work you will almost always use CPython; pin the version like any other dependency.

```bash
python3 --version
python3 -c 'import sys; print(sys.version); print(sys.executable); print(sys.path[:3])'
python3 -m dis -- <(echo 'x = 1 + 2')     # disassemble to bytecode (or: python3 -c "import dis; dis.dis('x=1+2')")
python3 -X importtime -c 'import json'     # where import time goes
```

#### Ways to run code

| Way | Command | Use |
|---|---|---|
| Interactive REPL | `python3` (better: `ipython`, `python3 -q`) | Exploration, debugging |
| Script | `python3 tool.py arg1 arg2` | Automation scripts |
| Script then REPL | `python3 -i script.py` | Runs the script, then drops into `>>>` in the same namespace |
| Module | `python3 -m package.module` | Entry points, `-m venv`, `-m pip`, `-m http.server`, `-m json.tool`, `-m pytest` |
| One-liner | `python3 -c 'print(1)'` | Quick checks in shell scripts |
| Executable script | First line `#!/usr/bin/env python3`, `chmod +x` | Command-line tools |
| Notebook | Jupyter | Data/ML exploration (chapter 3.10) |
| Embedded | Frameworks calling your code | Web servers, operators, Airflow |

`python3 -i script.py` runs the script top to bottom and then opens `>>>` in the same global namespace, whether the script finished or crashed. You can inspect variables, call its functions, or run `pdb.pm()` for a postmortem, without adding `print` calls.

The same file's code can run in two very different ways from inside a session:

- **`import` and `importlib.reload(mod)`:** `import script1` compiles the file and runs its top-level statements inside a separate module namespace (`script1`). Imports run only once per process (`sys.modules` caches the module), so repeating `import script1` does nothing; after editing, call `from importlib import reload; reload(script1)`. Top-level assignments stay isolated as attributes (`script1.x`).
- **`exec(open('script1.py').read())`:** runs the code each time, directly in the caller's namespace, as if pasted at the call site. If your session has `x = 999` and `script1.py` assigns `x = 'hacked'`, your `x` is silently overwritten. Pass explicit namespace dictionaries to `exec` to prevent that.

Running a file sets `__name__ == "__main__"`; importing it sets `__name__` to the module name. The standard guard keeps a file usable as both library and script:

```python
def main() -> int:
    print("hello")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
```

Exit codes matter because CI, systemd, cron and Kubernetes jobs all key off them: `0` is success, non-zero is failure. `raise SystemExit(code)` and `sys.exit(code)` are equivalent. Uncaught exceptions exit with status 1 and print a traceback to standard error.

#### Writing and running a script

A file of Python statements is a module; one you run directly is a script, one that other code imports is a library module. Save as `hostinfo.py`:

```python
import platform
import socket

print(socket.gethostname())
print(platform.platform())
print(2 ** 100)
```

```text
$ python3 hostinfo.py
```

Unlike the REPL, a file shows nothing unless you call `print`. Redirection (`python3 hostinfo.py > hostinfo.txt`) is a shell feature, not Python. If Python is not on `PATH`, give the full interpreter path.

#### Importing modules and module attributes

Any `.py` file is a module. An import loads the file, runs its top-level code, and the names it defines become its attributes. With `settings.py` containing `REGION = "eu-north-1"`:

```text
$ python3
>>> import settings
>>> settings.REGION
'eu-north-1'
>>> from settings import REGION
>>> REGION
'eu-north-1'
```

`import` keeps the name inside the module (`settings.REGION`); `from` copies the name into your code (`REGION`). A module is mostly a namespace: the set of names it defines, separate per file so names do not collide.

An import runs the file only once per process, even if you edit it. `reload` re-runs it but updates only importers that used `import`, not those that used `from`; for repeatable runs, start a fresh process. Imports search the current directory and then `PYTHONPATH` (chapter 3.2).

#### Launching other programs

`os.system('python3 hostinfo.py')` runs a command as if typed into the shell and returns `0` on success. `subprocess.run` gives far more control over arguments, output and errors (chapter 3.5). Be careful with these and with `exec`: they run whatever you give them, including a command that erases files.

#### Debugging your first programs

Read the error message first: it names the file and line, and may add a "Did you mean" hint. Then, in rough order of how often you will reach for them:

- **`print` statements:** add a message or value and run again.
- **`logging`:** levelled messages with control over where they go; better for services.
- **`pdb`:** `python3 -m pdb file.py` steps through lines, shows variables and sets breakpoints; `pdb.pm()` shows state at the failure.
- **`python3 -i script.py`:** inspect variables after the script ends or crashes.
- **Exception handling:** errors are exceptions your code can catch (chapter 3.5).

On servers you will mostly work in a shell and an editor: REPL to explore, scripts to automate, `-m` to run modules.

#### Python versions, `python` vs `python3`, and installation

Use the distribution's `python3` for system scripts. For applications, use an isolated, pinned interpreter in a virtual environment (chapter 3.2). Never `pip install` into the system Python; distributions manage it themselves. `python3 -m site` and `pip --version` show which interpreter you are really using. Check `python3 --version` before installing; if you need another version, use your distribution or a version manager, and pin it in a virtual environment.

### 2. Objects, names and references

![Objects, names and references cheat sheet: aliasing, mutability, copying, reference counting, mutable default trap](/img/linux-prelims/py-02-objects-names.jpg)

*Figure: Names, objects and references: identity vs equality, mutability, aliasing, copies, reference counting and the mutable default trap.*

A function appends an item to a list, and later a different variable holds the item too, though nobody touched it. The cause: in Python, a name is a label, not a box.

#### Everything is an object

In C, a variable is a named piece of memory. In Python, **objects** live in memory and **names are labels (references) bound to them**. Every object has:

- an **identity** (`id(obj)`; in CPython the memory address, constant for the object's lifetime),
- a **type** (`type(obj)`; determines behaviour, cannot normally change),
- a **value** (its content).

```python
x = 10
print(id(x), type(x), x)      # int object with value 10
y = x                         # y is another label on the SAME object
x = x + 1                     # creates a new int object 11 and rebinds x; y still refers to 10
print(x, y)                   # 11 10
```

Assignment never copies objects: it **binds names to objects**. This explains most "mysterious" Python behaviour.

#### Mutability

**Mutability** is whether an object can change in place once it exists:

- **Immutable:** `int`, `float`, `complex`, `bool`, `str`, `bytes`, `tuple` (of immutables), `frozenset`, `None`, `range`. Operations produce new objects.
- **Mutable:** `list`, `dict`, `set`, `bytearray`, most user-defined class instances.

```python
a = [1, 2, 3]
b = a              # two names, one list
b.append(4)
print(a)           # [1, 2, 3, 4]: a changed too, because it is the same object
c = a.copy()       # shallow copy: new list, same element objects (also a[:], list(a))
import copy
d = copy.deepcopy(a)   # recursively copies nested mutable structures
```

**Shallow vs deep copy:** `copy.copy` duplicates the container but shares the elements, so with nested structures (a dict of lists) you can still mutate the shared inner lists. Deep copy duplicates everything, cycles included, at a time cost.

**Equality vs identity:** `==` compares values (calls `__eq__`); `is` compares identity. Use `is` only for singletons: `x is None`, rarely `x is True`. CPython **interns** small integers (about -5 to 256) and many short strings, reusing one object per value, so `is` on them sometimes appears to work. Never rely on it.

**Tuples** are immutable but contain references: `t = ([1], 2)` cannot change which objects it holds, yet `t[0].append(5)` mutates the inner list. A tuple is hashable (usable as a dict key or set element) only if all its elements are.

#### Reference counting and garbage collection

CPython frees an object when its **reference count** (the number of labels on it) drops to zero, immediately and deterministically for non-cyclic garbage. A **cycle collector** (the `gc` module) periodically handles reference cycles where objects keep each other's count above zero. `del name` removes a binding, not necessarily the object.

Practical consequences: close files and sockets explicitly (`with` does it for you); `__del__` is a poor cleanup mechanism; memory growth in long-running services usually comes from references you still hold (caches, globals, closures, stored exception tracebacks); `weakref` suits caches; diagnose leaks with `sys.getrefcount`, `tracemalloc` and `objgraph`.

#### Dynamic typing and duck typing

Names have no type; objects do. A name can be rebound to any type, and checks happen when an operation is attempted, hence **duck typing**: if it supports the operation, it works.

Dynamically typed does not mean loosely typed. Python is **strongly typed**: `"1" + 1` raises `TypeError`, with no silent coercion, so convert explicitly. Optional **type hints** (chapter 3.4) document and statically check intent without changing runtime behaviour.

### 3. Numbers and expressions

Numeric bugs rarely crash: a metric is off by a hair, a percentage flips sign on a negative value, a billing total rounds the wrong way. `float` and `decimal.Decimal` sit at the root of most rounding surprises.

| Type | Notes |
|---|---|
| `int` | Arbitrary precision; no overflow; `0x1f`, `0o17`, `0b101`, `1_000_000` |
| `float` | IEEE 754 double (about 15 to 17 significant digits); `0.1 + 0.2 != 0.3`; `math.isclose`; `float("inf")`, `nan` (never equals itself) |
| `complex` | `3 + 4j`; rarely used in infra |
| `bool` | Subclass of `int`: `True == 1` |
| `decimal.Decimal` | Exact decimal arithmetic for money/billing; construct from strings |
| `fractions.Fraction` | Exact rational numbers |

Operators: `+ - * / // % **`. `/` is always true division (float); `//` floors toward negative infinity (`-7 // 2 == -4`); `%` takes the sign of the divisor; `divmod(a, b)`; `round()` rounds half to even (`round(2.5) == 2`); bitwise `& | ^ ~ << >>` (useful for IP masks and flags: `0xFF & addr`). Comparison chains work: `1 <= x < 10`. Use `math` (`ceil`, `floor`, `sqrt`, `log2`, `isclose`), `statistics` (`mean`, `median`, `quantiles`), and `random` (not for security: use `secrets`).

#### Floor division (`//`, `math.floor`) versus truncation (`math.trunc`, `int`)

`//` is **floor division**: it rounds down toward negative infinity. **Truncation** (`math.trunc()`, `int()`) drops the fractional part, rounding toward zero. They agree for positives and differ by 1 for negatives:

```python
import math

math.floor(2.5), math.floor(-2.5)     # (2, -3)  -- rounds down toward -infinity
math.trunc(2.5), math.trunc(-2.5)     # (2, -2)  -- truncates toward zero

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

Three quiet traps: floating-point rounding in metrics and thresholds (compare with tolerance), integer division in percentages (`//` vs `/`), and `bool` being an `int` (`True + True == 2`). Use the `ipaddress` module (chapter 3.5) for IP arithmetic instead of hand-rolling it with strings.

### 4. Strings and bytes

![Strings and bytes cheat sheet: encode/decode boundary rule, f-strings, methods, Unicode errors, regex](/img/linux-prelims/py-04-strings-bytes.jpg)

*Figure: Strings and bytes: the decode-at-input, encode-at-output rule, formatting, building strings, Unicode errors and regex basics.*

Data read from a file or socket comes back as `bytes` (`b'...'`), not text, and mixing the two raises `TypeError` on the spot.

A `str` is an **immutable sequence of Unicode code points**. `bytes` is an immutable sequence of integers 0 to 255 (raw data), and `bytearray` is its mutable form. Python never converts between text and bytes silently: **encode** with `s.encode("utf-8")`, **decode** with `b.decode("utf-8")`. Files, sockets and subprocess pipes deal in bytes unless opened in text mode with an encoding (chapter 3.5).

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

- **Immutability:** `+=` in a loop builds a new string each time (quadratic in the worst case); collect parts in a list and `"".join(parts)`.
- **Slicing** `s[start:stop:step]` is half-open; negative indices count from the end; out-of-range slices don't raise.
- **Raw strings** `r"C:\path\n"` skip escape processing (regexes, Windows paths); **triple-quoted** strings span lines; **bytes literals** `b"\x00\xff"`.
- **Formatting mini-language:** `:>10`, `:^10`, `:08.3f`, `:,` thousands separators, `:%`, `!r` for repr (`f"{value!r}"` is essential in log and error messages to show quoting and whitespace).
- **`str` vs `repr`:** `str(x)` is for humans, `repr(x)` for developers (unambiguous).
- **`string.Template`** substitutes `$name` or `${name}` placeholders from keywords or a dict and does not evaluate expressions, which makes it safer for user-supplied or file-loaded templates:

```python
from string import Template

t = Template('The $num ${tool}s')
t.substitute(num=4, tool='formatter')             # 'The 4 formatters'
Template('$host has ${gpus} GPUs').substitute(host='node1', gpus=8)
# safe_substitute leaves missing placeholders intact instead of raising KeyError:
Template('$host has ${gpus} GPUs').safe_substitute(host='node1')  # 'node1 has ${gpus} GPUs'
```

- **`str.maketrans` and `str.translate`** replace or delete many characters in one pass. `maketrans(x, y, z)` maps `x[i]` to `y[i]` and deletes the characters in `z`; a one-argument dict maps characters to replacement strings or `None` (delete):

```python
table = str.maketrans(':-', '__', ' ()')   # map ':' and '-' to '_', delete spaces and parens
'gpu-01: (rack-2)'.translate(table)        # 'gpu_01_rack_2'
```

- Use `str.removeprefix/removesuffix`, `casefold` for case-insensitive comparison, `unicodedata.normalize` for Unicode equivalence.
- **Security:** never build shell commands or SQL by string formatting from untrusted input (injection); use argument lists with `subprocess` and parameterised queries.
- **Regular expressions** (`re`) parse logs and outputs: `re.compile(r"...")`, `search`, `fullmatch`, `findall`, `finditer`, named groups `(?P<name>...)`, `re.VERBOSE`. Prefer structured output (`--json`, `ip -j`, `kubectl -o json`) over parsing text.

```python
import re
LINE = re.compile(r"(?P<ts>\S+ \S+) (?P<host>\S+) (?P<proc>\w+)\[(?P<pid>\d+)\]: (?P<msg>.*)")
m = LINE.match("Oct 24 01:02:03 gpu01 sshd[1234]: Failed password for root")
if m:
    print(m["host"], int(m["pid"]), m["msg"])
```

### 5. Core collections

![Core collections cheat sheet: list, tuple, dict, set, str, deque, Counter, defaultdict with complexity and common mistakes](/img/linux-prelims/py-05-core-collections.jpg)

*Figure: Core collections: what each is for, mutability, ordering, operation costs and common mistakes.*

Checking each of many hostnames against a list is slow; against a set it is nearly instant. The collection you pick sets the speed and the bugs.

| Type | Literal | Properties | Typical use | Costs |
|---|---|---|---|---|
| `list` | `[1, 2, 3]` | Ordered, mutable, indexable, duplicates allowed | Sequences of results, small queues | Index O(1); append amortised O(1); insert/delete at front O(n); `in` O(n) |
| `tuple` | `(1, 2)` or `1, 2` | Ordered, immutable, hashable if elements are | Fixed records, dict keys, multiple returns | Index O(1) |
| `dict` | `{"a": 1}` | Mapping, insertion-ordered (3.7+), hashable keys | Config, JSON-like data, indexes | Lookup/insert O(1) average |
| `set` | `{1, 2}`; empty is `set()` | Unordered unique elements, mutable | Membership, dedupe, set algebra | `in` O(1) average |
| `frozenset` | `frozenset({1})` | Immutable set, hashable | Dict keys of sets | |
| `collections.deque` | `deque([1,2])` | Double-ended queue | O(1) at both ends: queues, sliding windows | |
| `Counter`, `defaultdict`, `OrderedDict`, `ChainMap` | | Specialised mappings | Counting, grouping | |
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

- **Dict keys must be hashable:** strings, numbers, tuples of hashables, frozensets; lists and dicts cannot be keys.
- **Never modify a collection while iterating over it** (`for x in lst: lst.remove(x)` skips elements; changing a dict's size raises `RuntimeError`): iterate over a copy or build a new collection.
- **Aliasing traps:** `grid = [[0] * 3] * 3` makes three references to one inner list; use `[[0] * 3 for _ in range(3)]`. `dict.fromkeys(keys, [])` shares one list across all keys.
- **Membership:** use sets or dicts for repeated `in` checks on large data; `x in list` is linear.
- **`sorted` and `list.sort`** are stable; `key=` takes a function (`key=lambda n: (n.rack, n.name)`); `operator.itemgetter/attrgetter` beat lambdas.
- **Slicing** returns shallow copies. `len`, `min`, `max`, `sum`, `any`, `all`, `enumerate`, `zip`, `reversed`, `sorted` work on everything.
- **`Counter(error_codes).most_common(5)`** counts; **`defaultdict(list)`** groups: `by_rack[rack].append(node)`.

#### Truthiness and `None`

Empty containers, `0`, `0.0`, `""`, `None` and `False` are falsy; everything else is truthy. Prefer `if not items:` to `if len(items) == 0:`.

The trap fires when `0` or empty are valid values. Use `is None` / `is not None`: `if timeout is None: timeout = 30`, not `if not timeout`, which would replace a valid timeout of `0`. `None` is the single null object and the default return value of functions without `return`.

### 7. Statements and syntax

#### Structure

Python uses **indentation** (4 spaces, never tabs mixed with spaces) to delimit blocks, and a colon introduces each block. Statements end at the newline; continuation runs through brackets or a backslash. Comments start with `#`. `pass` is a no-op placeholder where a statement is required. Use a formatter (`black` or `ruff format`) and linter (`ruff`, `flake8`) so style is never debated (chapter 3.9).

#### Statement syntax compared with C-like languages

The same test in a C-like language and in Python:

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

Python drops the parentheses, braces and semicolons and adds one thing: the colon. Every compound statement (one that holds other statements) has a header line ending in a colon and an indented block below it. Forgetting the colon is the most common beginner error, and Python stops with a clear message:

```
>>> if x
if x
^
SyntaxError: expected ':'
```

#### Why indentation is part of the syntax

Making indentation part of the syntax forces the code's visual shape to match its logic. C has a classic trap: in the code below the `else` pairs with the inner `if`, though it looks like it belongs to the outer one.

```
if (x)
if (y)
statement1;
else
statement2;
```

In Python the `else` lines up with the `if` it belongs to, and that is the one that runs:

```python
if x:
    if y:
        statement1
else:
    statement2
```

What you see is what you get, no matter who wrote the code. Do not mix tabs and spaces in the same block (Python raises an error, and another editor may show a tab at a different width). Indent deeper for nested blocks and less to close a block.

#### Special cases

Two rules cover most code: the end of a line ends its statement, and nesting is shown by indentation. A few optional rules add flexibility; use them sparingly.

Several simple statements can share a line, separated by semicolons (the only place Python needs them). Compound statements like `if` and `while` must stay on their own lines.

```python
a = 1; b = 2; print(a + b) # Three statements on one line
```

A statement can span lines when part of it sits inside parentheses, square brackets or curly braces; Python keeps reading until the closing character. Continuation-line indentation does not matter, and comments work inside.

```python
mylist = [1111, # Continuation lines
2222, # Any code in (), [], {}
3333]
```

Parentheses are the catch-all: wrap any expression to continue it on the next line, including inside compound statements.

```python
X = (A + B +
C + D)

if (A == 1 and
B == 2 and
C == 3):
    print('hack' * 3)
```

An older rule lets a line end in a backslash to continue:

```python
X = A + B + \
C + D # An error-prone older alternative
```

Avoid it: nothing, not even a space or comment, may follow the backslash, and if you forget it the next line silently runs as its own statement. Use brackets instead.

The body of a compound statement can sit on the header line when it holds only simple statements:

```python
if x > y: print(x)
```

Keep most statements on their own lines (some profiling and coverage tools cannot separate squeezed statements); the one-line `if` that breaks out of a loop is a common exception.

#### Statements at a glance

| Statement | Role | Example |
|---|---|---|
| Assignment | Creating references | `a, b = 'python', 3.12`; `a = (b := next()) + more` |
| Calls and other expressions | Running functions | `log.write('app crash')` |
| `print` | Printing objects | `print(hack, code, file=log)` |
| `if/elif/else` | Selecting actions | see below |
| `match/case` | Multiway selection | see below |
| `for/else`, `while/else` | Iteration, general loops | see below |
| `pass`, `break`, `continue` | Placeholder, loop exit, loop continue | see below |
| `def`, `return`, `yield` | Functions, results, generators | see below |
| `global`, `nonlocal` | Namespaces | see below |
| `async`, `await` | Coroutine designator, transfer | `await asyncio.sleep(1)` |
| `import`, `from` | Module and attribute access | `import sys`; `from sys import stdin as f` |
| `class` | Building objects | see below |
| `try/except/finally` | Catching exceptions, termination actions | see below |
| `raise` | Triggering exceptions | `raise EndSearch(location)` |
| `assert` | Debugging checks | `assert X > Y, 'X too small'` |
| `with` | Context managers | see below |
| `del` | Deleting references | `del data[k]`, `del data[i:j]`, `del obj.attr`, `del variable` |
| `type` | Type alias | `type vector = list[float]` |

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

Fine points: `:=` is an expression, not a statement. `print` is really a built-in function. `yield` and `await` are expressions too, and their results can be used. Most words in statements are reserved (`and`, `in`, `if`, `for`, `while` cannot be variable names); newer statements use soft keywords (`match`, `case`, `type`) that are reserved only inside their own statements. `async` and `await` are not soft.

#### Assignment forms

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

In Python 3, `print` is a built-in function:

```python
print([object, ...][, sep=' '][, end='\n'][, file=sys.stdout][, flush=False])
```

It converts each object with `str()`, joins them with `sep`, appends `end`, and writes with `file.write()`. `flush=True` forces buffered output out immediately. `sep`, `end`, `file` and `flush` are keyword-only.

```python
import sys

x, y, z = 'python', 3.12, ['lp6e']
print(x, y, z, sep='...', end='!\n')                # python...3.12...['lp6e']!
print('Bad!' * 8, file=sys.stderr, flush=True)      # write to standard error and flush

# Per-call stream redirection with file= (leaves sys.stdout untouched):
log = open('log2.txt', 'w')
print(1, 2, 3, file=log)
log.close()

# Process-wide redirection by reassigning sys.stdout:
temp = sys.stdout                                   # save original stream (or use sys.__stdout__)
sys.stdout = open('log.txt', 'a')                   # redirect every print() in the process
print('lp6e was here')
sys.stdout.close()
sys.stdout = temp                                   # restore original stream
```

Prefer `file=log` or `file=sys.stderr` for per-call redirection. Any object with a `write(string)` method works as `file=` or as `sys.stdout`.

#### `if` / `elif` / `else` and conditional expressions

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

`and`/`or` short-circuit (stop as soon as the answer is decided) and return one of their operands, not necessarily a bool. `not`, `in`, `not in`, `is`, `is not` are the other boolean and comparison operators.

#### The `match` statement (3.10+)

Structural pattern matching takes a value apart and binds the parts to names, which suits parsing commands, API events and mixed data.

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

Patterns: literals, captures, wildcard `_`, sequences, mappings, class patterns `Point(x=0, y=0)`, alternatives `|`, guards `if`. It is not a C-style switch: the first matching case wins, and matched parts are bound to names.

#### `while` and `for` loops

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

`continue` skips to the next iteration. The loop `else` is Python's "no break happened" branch, ideal for search and retry loops. Prefer `for` over `while` with indices; use `enumerate`, `zip`, `itertools`. Avoid `while True` without a clear exit and timeout, and add backoff and jitter to retries.

#### The iteration protocol (preview)

`for` calls `iter(obj)` to get an iterator, then calls `next()` repeatedly until `StopIteration` ends the loop. Lists, tuples, dicts (keys), sets, strings, files (lines), `range` and generators are iterable. Iterators are **single-use**: once exhausted they yield nothing. Files and generators stream lazily, which is how a script processes a 50 GB log in constant memory. Chapter 3.3 goes deep on iterators, generators and comprehensions.

#### Comprehensions (preview)

```python
squares = [n * n for n in range(10) if n % 2 == 0]
by_name = {n.name: n for n in nodes}
unique_racks = {n.rack for n in nodes}
lazy = (line for line in f if "ERROR" in line)         # generator expression: lazy
```

### 8. Functions

![Python functions cheat sheet: parameter kinds, LEGB scope, closures, decorators, recursion, mutable default trap](/img/linux-prelims/py-08-functions.jpg)

*Figure: Functions: parameter kinds, scope, closures, decorators, return values, recursion and the mutable default trap.*

Pasting the same ten lines into five places means a bug fix lands in four of them. A function keeps the logic in one place, defers code until called, lets you split a large system into small testable pieces, and (paired with an object) becomes a method.

#### The function toolbox at a glance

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

`def` creates a function and assigns it to a name; `return` sends a result back; `lambda` creates a small unnamed function as an expression. `global` lets a function assign a module-level name; `nonlocal` lets it assign a name from the enclosing function (state without a shared global); `yield` returns a value, remembers where it stopped and resumes later; `async`/`await` pause a waiting function so other tasks can run.

#### Definition, calls and return

```python
def gib(nbytes: int, *, decimals: int = 1) -> float:
    """Convert bytes to GiB (1024**3)."""
    return round(nbytes / 1024**3, decimals)

gib(3_840_755_982_336)            # positional
gib(10**12, decimals=2)           # keyword-only argument
```

A function is a first-class **object**: it can be assigned, stored in data structures, passed to and returned from other functions. A function without `return` returns `None`; `return a, b` returns a tuple. A function should do one thing, have a verb-phrase name, and carry a docstring describing arguments, return value, side effects and exceptions.

#### def runs at runtime

`def` is a statement that runs when Python reaches it and creates the function object at that moment, so it can sit inside an `if`:

```python
if test:
    def func():        # Define func this way
        ...
else:
    def func():        # Or else this way
        ...
func()                 # Call the version selected and built
```

`def` works like `=`: it assigns a name at runtime, and the body does not run until the call. The name is only a label for the object, and you can attach attributes to functions:

```python
othername = func       # Assign function object
othername()            # Call func again
func.attr = value      # Attach attributes
```

#### lambda makes an anonymous function

```python
name = lambda arg1, arg2,… argN: expression
name(val1, val2,… valN)
```

The header takes the same arguments as a `def` without parentheses. The body is a single expression that is also the return value (no `return`). A `lambda` returns the function as the result of an expression, so it can go where a `def` cannot (inside a call or a literal). Larger jobs need a `def`. Python has expression forms for several statements: `lambda` for `def`, `:=` for `=`, the ternary for `if`, and a comprehension for `for`.

#### Polymorphism in Python

In `def times(x, y): return x * y`, the meaning of `*` depends on the objects: it multiplies two numbers or repeats a string. This is polymorphism: an operation behaves differently depending on the objects it works on. A function can process any object that supports the expected interface (protocol), including classes you have not written yet. If an object lacks the operation, Python raises the exception itself:

```
>>> times('not', 'quite')
TypeError: can't multiply sequence by non-int of type 'str'
```

Adding your own type checks usually just limits the function to the types you tested. Code should care about the interface, not the data type. The trade-off is that some errors surface later than in a statically typed language, in return for less code and more flexibility.

#### Parameters

| Form | Example | Meaning |
|---|---|---|
| Positional-or-keyword | `def f(a, b)` | Call as `f(1, 2)` or `f(b=2, a=1)` |
| Default | `def f(a, b=10)` | Used if omitted; **evaluated once at definition time** |
| `*args` | `def f(*args)` | Extra positional arguments collected in a tuple |
| `**kwargs` | `def f(**kwargs)` | Extra keyword arguments collected in a dict |
| Keyword-only | `def f(a, *, b)` | Parameters after `*` must be passed by name |
| Positional-only | `def f(a, b, /, c)` | Parameters before `/` cannot be passed by name (3.8+) |

Calling-side unpacking: `f(*args_list, **kwargs_dict)`; `print(*items, sep=", ")` is the everyday example. Matching order is positional first, then keyword; duplicates raise `TypeError`. Prefer keyword-only parameters for booleans and options (`deploy(app, *, dry_run=True)`) so calls read clearly.

#### Formal parameter-ordering rules in `def` and `lambda` headers

Four optional sections in strict left-to-right order:

```python
def func(pos_only, /, normal, *args, kw_only, **kwargs): ...
```

1. **Positional-only** parameters, before `/`.
2. **Positional-or-keyword** parameters.
3. **`*` or `*name`** collector, optionally followed by keyword-only parameters.
4. **`**name`** keyword collector, which must be last.

Before `*`, once one parameter has a default, every later one up to `*` must too (`def f(a, b=2, /, c):` is a `SyntaxError`). After `*`, keyword-only parameters can freely mix with and without defaults (`def kwonly(a, *, b=2, c, d=4):` is valid). Combining all four:

```python
def f(a, /, b, c=3, *ps, e=4, **ks):
    print(f'{a=}, {b=}, {c=}, {ps=}, {e=}, {ks=}')

f(0, 1, 2, 3, 4, e=5, f=6, g=7)
# a=0, b=1, c=2, ps=(3, 4), e=5, ks={'f': 6, 'g': 7}
```

#### Call-site argument-ordering rules

1. Plain positional arguments come before plain keyword arguments.
2. Multiple `*iterable` and multiple `**mapping` unpackings are allowed in one call (3.5+).
3. Positional arguments and `*iterable` unpackings must precede `**mapping` unpackings (`func(*[1], **dict(b=2, c=3), *[4])` raises `SyntaxError`).

```python
def func(a, b, c, d): print(a, b, c, d)

func(*[1], *(2,), **dict(c=3), **{'d': 4})   # 1 2 3 4
func(*[1], 2, **dict(c=3), d=4)              # 1 2 3 4
```

#### The mutable default argument trap

A function appends to a list that is a default argument, and on the second call the first call's items are still there. Nothing crashes. The cause: default values are evaluated **once**, when `def` runs, so a mutable default is shared by every call:

```python
def add_node(ip, nodes=[]):            # BUG
    nodes.append(ip); return nodes
add_node("10.0.0.1"); add_node("10.0.0.2")      # second call returns both: state leaked between calls

def add_node_safe(ip, nodes=None):     # idiom
    if nodes is None:
        nodes = []
    nodes.append(ip); return nodes
```

In a long-running operator, web service or Lambda container this leaks state across requests and tenants, one of the most common production Python bugs. It also applies to `{}`, `set()` and defaults computed at import time (`now=datetime.now()` is evaluated once). Linters (`ruff B006`) flag it.

#### Local variables

Every name assigned inside a function is local by default: the variables assigned in the body, the arguments (passed by assignment), and loop variables. They appear when the call starts and disappear when it ends; the returned object lives on but the name does not. So function variables never clash with names elsewhere and do not remember values between calls; to keep state, use the scope rules below.

#### Scope: LEGB

Name lookup follows **L**ocal, **E**nclosing function, **G**lobal (module), **B**uilt-in, in that order. Assignment inside a function makes the name local unless declared `global` or `nonlocal`. A **closure** is a function that remembers a name from the function that created it.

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

Reading a global needs no declaration. Assigning without `global` creates a local, and reading that local earlier in the same function raises `UnboundLocalError`. Prefer passing values and returning results over mutable globals; UPPER_CASE module constants are fine.

**Late binding in closures:** the lambdas in `[lambda: i for i in range(3)]` all see the final `i`. Bind at creation time with a default argument (`lambda i=i: i`) or `functools.partial`.

#### Lambdas, higher-order functions

```python
nodes.sort(key=lambda n: (n["rack"], n["name"]))
squares = list(map(lambda x: x * x, range(5)))        # comprehensions are usually clearer
alive = list(filter(None, results))                    # drop falsy
from functools import partial, reduce
ping3 = partial(ping, count=3)
total = reduce(lambda a, b: a + b, values, 0)
```

A **higher-order function** takes a function as an argument or returns one (`map`, `filter`, `partial`; `sorted`, `max`, `min` take `key=`). For anything longer than one expression, write a named `def`. `functools` offers `partial`, `lru_cache`/`cache` (memoisation), `wraps` and `singledispatch`; `operator` offers `itemgetter`, `attrgetter`, `add`.

#### Recursion and limits

A function calling itself is **recursion**. CPython has no tail-call optimisation and a recursion limit (1000 by default, `sys.getrecursionlimit()`); deeper recursion raises `RecursionError`. Use iteration or an explicit stack for large trees such as directory trees and dependency graphs.

#### Docstrings, annotations, introspection

A string literal as the first statement is the **docstring** (`func.__doc__`, shown by `help(func)`); follow Google, NumPy or reStructuredText style. **Annotations** (`def f(x: int) -> str:`) are stored in `__annotations__` and used by mypy, pyright, FastAPI and pydantic but not enforced at runtime. Introspection helpers: `type`, `dir`, `vars`, `getattr`, `hasattr`, `callable`, `inspect.signature`.

#### Generators (preview)

A function containing `yield` returns a lazy iterator: each value is produced only when asked for, and the function resumes where it stopped.

```python
def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            yield line.rstrip("\n")

errors = sum(1 for l in read_lines("/var/log/syslog") if "ERROR" in l)
```

Generators process arbitrarily large inputs (log files, object listings, paginated APIs) in constant memory. Chapter 3.3 covers them thoroughly.

### 11. Common mistakes

- Treating names as boxes: mutating a list through an alias and wondering why "another" variable changed.
- Mutable default arguments, module-level mutable state in services, defaults computed at import time.
- Comparing with `is` instead of `==` (except `None`); using `==` with floats; relying on `round` or integer interning.
- Modifying a collection while iterating over it; using `list` for membership tests on large data.
- Building strings with `+=` in loops; building commands or queries by interpolating untrusted input.
- Catching exceptions too broadly or silently (`except: pass`), turning failures into silent data loss (chapter 3.5).
- `from module import *`; shadowing built-ins (`list`, `dict`, `id`, `type`, `input`) with variable names.
- Mixing tabs and spaces; global `pip install` into the system Python.
- Trusting dynamic types without validation at boundaries (API input, config files, environment variables).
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

CPython compiles source to platform-independent **bytecode** (`dis.dis()`), then runs it on the stack-based **Python Virtual Machine (PVM)**. A file that is **imported** has its bytecode cached in `__pycache__/mod.cpython-312.pyc`, so later runs skip recompilation while the `.py` timestamp matches. A file run directly as the top-level script (`python3 script.py`) is compiled in memory and not saved.
</details>

<details>
<summary>2. Compare `python3 -i script.py`, `import script1` (+ `importlib.reload`), and `exec(open('script1.py').read())`.</summary>

- **`python3 -i script.py`:** runs the script to completion (or an unhandled exception) and opens the `>>>` REPL **inside that script's global namespace**, for inspection and postmortem debugging.
- **`import script1`:** runs the file **once per process** (cached in `sys.modules`) in an **isolated module namespace** (`script1.x`); re-running after edits needs `importlib.reload(script1)`.
- **`exec(open('script1.py').read())`:** runs the code on every call, **directly in the caller's namespace**, silently overwriting caller variables with matching names.
</details>

<details>
<summary>3. What are the three attributes of every Python object, and what does `b = a` actually do?</summary>

Every object has an **identity** (`id(obj)`, its address in CPython, constant for its lifetime), a **type** (`type(obj)`, which defines its operations and mutability) and a **value**. Variables are **names bound to objects**, not memory boxes. `b = a` never copies; it binds `b` to the same object `a` refers to (`a is b` is `True`).
</details>

<details>
<summary>4. Classify Python's built-in types into immutable and mutable, and explain the "tuple containing a list" nuance.</summary>

- **Immutable:** `int`, `float`, `complex`, `bool`, `str`, `bytes`, `tuple`, `frozenset`, `range`, `None`.
- **Mutable:** `list`, `dict`, `set`, `bytearray`.

A **tuple** is immutable in that the references it holds cannot be rebound, grown or shrunk. If one refers to a mutable object (`t = ([1, 2], "a")`), that object can still change (`t[0].append(3)` works), and such a tuple is **not hashable**, so it cannot be a `dict` key or `set` element.
</details>

<details>
<summary>5. Contrast a shallow copy with a deep copy.</summary>

A **shallow copy** (`list.copy`, `dict.copy`, `a[:]`, `copy.copy(a)`) builds a new outer container holding **references to the same child objects**, so mutating a nested list (`d["rack1"].append("gpu03")`) changes both copies. **`copy.deepcopy()`** recursively duplicates all nested containers and elements, tracking object IDs in a memo dict to preserve shared structure and survive reference cycles.
</details>

<details>
<summary>6. What is the difference between `==` and `is`, and why does `a is b` appear to work for `256` but fail for `257`?</summary>

`==` compares **values** (`__eq__()`); `is` compares **identity** (`id(a) == id(b)`). CPython pre-allocates (**interns**) the integers `-5` to `256` and short identifier-like strings, so `is` works for those by accident. Use `is` / `is not` **only for singletons like `None`**.
</details>

<details>
<summary>7. How does CPython manage memory and garbage collection?</summary>

Primarily by **reference counting**: when an object's count (`sys.getrefcount()`) reaches `0`, its memory is freed immediately. Objects in an unreachable cycle (`a.peer = b; b.peer = a`) keep each other's count at 1 or more, so CPython adds a generational **cycle detector (`gc` module)** that periodically collects unreachable cycles.
</details>

<details>
<summary>8. How does floor division differ from truncation on negative numbers?</summary>

- **Floor division** (`//`, `math.floor`) rounds toward **negative infinity**: `5 // 2 == 2`, **`5 // -2 == -3`**, `math.floor(-2.5) == -3`.
- **Truncation** (`math.trunc`, `int`) drops the fraction toward **zero**: `math.trunc(-2.5) == -2`, `int(5 / -2) == -2`.

Also, `round()` uses round-half-to-even: `round(2.5) == 2`, `round(3.5) == 4`.
</details>

<details>
<summary>9. State the relative operator precedence of `**`, unary `-`, `* / // %`, `+ -`, bitwise `& ^ |`, comparisons and logical `not`/`and`/`or`.</summary>

Highest to lowest: `()`/`[]`/`{}`, then indexing, calls and attributes, then **`**`** (right-associative; `-2 ** 2 == -4` because `**` binds tighter than unary `-`), unary `+x -x ~x`, `* @ / // %`, `+ -`, shifts, bitwise `&`, `^`, `|`, comparisons (`< <= > >= == != is in`, chained), **`not`**, **`and`**, **`or`**, ternary `if/else`, `lambda`, walrus `:=`, `yield`.
</details>

<details>
<summary>10. Why is `str` concatenation with `+=` in a loop slow, and how do `string.Template` and `str.maketrans`/`str.translate` work?</summary>

`str` is immutable, so `s += chunk` allocates and copies the growing string each iteration. Collect parts in a list and call **`"".join(parts)`** to allocate once in `O(n)`.
- **`string.Template('$host has ${gpus} GPUs')`** substitutes placeholders with `.substitute()` or `.safe_substitute()` without evaluating Python code (safe for user-supplied templates).
- **`str.maketrans(x, y, z)` + `s.translate(table)`** maps each character in `x` to `y` and deletes each in `z`, in one fast pass.
</details>

<details>
<summary>11. Compare the cost of `x in c` for `list`/`tuple` versus `set`/`dict`, and explain why `[[0] * 3] * 3` is a bug.</summary>

`x in list` scans linearly, **`O(n)`**; `x in set` or `dict` hashes and looks up in **`O(1)` average** (thousands of times faster on 100,000 items). In `grid = [[0] * 3] * 3`, the outer `* 3` creates **three references to one inner list**, so `grid[0][0] = 9` changes column 0 of every row. Write **`[[0] * 3 for _ in range(3)]`**.
</details>

<details>
<summary>12. What is the full signature of `print()`, and how do you redirect output per call versus process-wide?</summary>

`print(*objects, sep=' ', end='\n', file=sys.stdout, flush=False)`.
- **Per call (preferred):** pass any object with `.write(str)` as **`file=`** (`print("error", file=sys.stderr, flush=True)`).
- **Process-wide:** save `orig = sys.stdout` (or use `sys.__stdout__`), assign `sys.stdout = open('log.txt', 'a')`, then restore it; or use `contextlib.redirect_stdout(f)`.
</details>

<details>
<summary>13. When does the `else:` block of a `for` or `while` loop run, and how is it used in retry/search loops?</summary>

**Only when the loop ends normally (iterable exhausted or condition false) without hitting `break`.** In `for attempt in range(1, 6):` you `break` when `connect()` succeeds (skipping `else`); if all 5 attempts fail, `else:` runs and raises `RuntimeError("all retries exhausted")`, with no flag variable needed.
</details>

<details>
<summary>14. How does `match`/`case` (3.10+) differ from a C `switch`?</summary>

It **destructures** nested data (mappings `case {"type": "temp", "value": float(v)} if v > 85:`, sequences `case ["stop", service, *flags]:`, class instances, OR patterns `|`), **binds the matched parts to names**, supports `if` guards, never falls through, and uses `_` as the catch-all.
</details>

<details>
<summary>15. State the four-section parameter ordering rule in `def` headers and the three call-site rules.</summary>

`def func(pos_only, /, normal, *args, kw_only, **kwargs):`
1. Positional-only (before `/`).
2. Positional-or-keyword (between `/` and `*`).
3. `*` or `*args` followed by keyword-only parameters.
4. `**kwargs` last.

Before `*`, once a parameter has a default, all later ones up to `*` need defaults; after `*`, keyword-only parameters mix freely. At the call site: plain positionals before plain keywords, and all `*iterable` unpackings before `**mapping` unpackings.
</details>

<details>
<summary>16. Explain the mutable default argument trap and how to fix it.</summary>

Default expressions are evaluated **once, when `def` executes** (at import time), not per call. The single list for `nodes=[]` lives on the function (`add_node.__defaults__`) and is **reused by every call that omits it**, leaking state across requests and tenants. Use `None` as the sentinel and allocate inside the body:

```python
def add_node(ip, nodes=None):
    if nodes is None: nodes = []
```
</details>

<details>
<summary>17. Explain the `LEGB` rule, why `UnboundLocalError` occurs, and `global` versus `nonlocal`.</summary>

Names resolve through **L**ocal, **E**nclosing functions, **G**lobal (module), **B**uilt-in (`len`, `open`, `Exception`).
- Any assignment (`x = ...` or `x += 1`) in a function makes `x` local for the whole function at compile time; reading `x` before assigning it, without `global`/`nonlocal`, raises **`UnboundLocalError`**.
- **`global x`** makes assignments rebind the module-level name.
- **`nonlocal x`** makes assignments rebind the name in the nearest enclosing function.
</details>

<details>
<summary>18. What is the late-binding closure trap (`[lambda: i for i in range(3)]`), and how do you fix it?</summary>

The lambda looks up `i` in the enclosing scope **when called**, not when created. After the loop `i` is `2`, so calling all three gives **`[2, 2, 2]`**. Capture the value as a default argument: **`[lambda i=i: i for i in range(3)]`**.
</details>

<details>
<summary>19. How does a generator function process a 100 GB log file in constant RAM?</summary>

A function with **`yield`** returns a generator iterator without running its body. Each `next()` runs to the next `yield`, returns one item and **suspends the frame**. Reading a file line by line through generators holds **one line in memory (`O(1)`)**, instead of `readlines()` building an `O(N)` list.
</details>

<details>
<summary>20. Why read required secrets with `os.environ["API_TOKEN"]` instead of `.get("API_TOKEN", "default")`, and why check `is None` for numeric defaults?</summary>

`os.environ["API_TOKEN"]` **fails fast at startup with a `KeyError`** if the secret was not injected, instead of silently using an empty or hardcoded fallback. For optional numbers (`timeout = 0`, `retries = 0`), `if not timeout:` treats a valid `0` as missing and overwrites it; test **`if timeout is None:`**.
</details>

## 3.3 Idiomatic Python: the data model, comprehensions, generators

### 2. Sequences

The sequence type you choose affects both memory and speed, more so as data grows.

#### The sequence family

Two axes separate every sequence type. **Container** sequences hold references to objects stored elsewhere (`list`, `tuple`, `collections.deque`); **flat** sequences hold values of one type side by side in memory (`str`, `bytes`, `bytearray`, `memoryview`, `array.array`). **Mutable** sequences change in place (`list`, `deque`, `bytearray`, `array`); **immutable** ones build a new object on every change (`tuple`, `str`, `bytes`).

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

`sort()` sorts in place and returns `None`; `sorted()` returns a new list. Timsort is **stable** (equal keys keep their original order) and runs in O(n log n), O(n) on partly ordered data. Use `key=` rather than a comparison function; tuple comparison is lexicographic, so the first field decides.

`list.insert(0, x)` and `list.pop(0)` are O(n) because every item shifts. Use `collections.deque` (`appendleft`, `popleft`, and `maxlen=N` for a ring buffer holding the last N metrics or log lines).

```python
from collections import deque
recent = deque(maxlen=1000)           # keeps only the last 1000 entries
recent.append(sample)
from array import array
temps = array("f", [71.0, 72.5])      # compact numeric storage (4 bytes each) vs list of float objects (~32 bytes each)
mv = memoryview(bytearray(1024)); chunk = mv[100:200]     # zero-copy views over binary buffers (sockets, mmap, NumPy)
```

`memoryview` gives a window into a binary buffer without copying.

Augmented assignment differs by mutability. On a mutable sequence, `a += [1]` calls `__iadd__` and extends the shared list in place, visible to every name pointing at it. On an immutable one (tuple, string), Python falls back to `__add__` and rebinds the name to a new object, so repeated `+=` copies the whole sequence each time.

A puzzle that has surprised careful engineers: `t = (1, 2, [30, 40]); t[2] += [50, 60]` raises `TypeError: 'tuple' object does not support item assignment` and still leaves `t` as `(1, 2, [30, 40, 50, 60])`. `dis.dis('s[a] += b')` shows why: `BINARY_SUBSCR` pushes the list, `INPLACE_ADD` succeeds and extends it, then `STORE_SUBSCR` tries `s[a] = result` and fails because `s` is a tuple. Avoid mutable items inside tuples, and remember `+=` is not atomic.

More everyday patterns, with `ports = [22, 80, 443, 8080, 9100]`:

- `[p for p in ports if p > 1023]` returns `[8080, 9100]` and reads better than `list(filter(lambda p: p > 1023, ports))`.
- Generator expressions can fill a tuple or array without an intermediate list: `tuple(p * 2 for p in ports)`, `array.array('I', (p for p in ports))`.
- Cartesian products replace nested loops: `[(rack, role) for rack in racks for role in roles]`, or lazily `(f'{r}-{x}' for r in racks for x in roles)`.

Tuples also work as unnamed records where position carries meaning (`rack_position = (4, 17)`, `divmod(20, 8) == (2, 4)`). To test whether a tuple is recursively immutable, try `hash(o)` and catch `TypeError`: `(10, 'alpha', (1, 2))` hashes, `(10, 'alpha', [1, 2])` does not.

Nested unpacking reads naturally with records like `('dc-east', 'us', 480, (39.04, -77.49))`: `for name, _, _, (lat, lon) in sites:` extracts coordinates directly, and pattern matching does the same with `case [str(name), _, _, (float(lat), float(lon))] if lon <= 0:`.

For fixed-width files, named slices keep index math readable: define `HOST = slice(0, 8); STATE = slice(8, 16); LOAD = slice(16, 22)` once, then use `line[HOST]`, `line[STATE]`, `line[LOAD]`. Slices take a step (`'gpu0123'[::2] == 'g03'`, `'gpu0123'[::-1] == '3210upg'`), and NumPy accepts `...` (`Ellipsis`) for multidimensional data. Named tuples (`collections.namedtuple`, `typing.NamedTuple`) give tuple behaviour with named fields; chapter 3.4 compares them with dataclasses.

#### Memory and performance notes

- A list stores 8-byte pointers to separate objects, so a million floats costs about 32 MB before counting the objects. For large numeric data use NumPy or `array` (chapter 3.10).
- Prefer comprehensions and built-ins (`sum`, `max`, `any`, `all`, `join`) over manual loops; they are faster and clearer.
- `x in list` is a linear scan; convert to a `set` when testing membership repeatedly.
- `copy.copy`, slicing and `list()` each make a shallow copy.

### 3. Mappings and sets

Dictionaries and sets answer "have I seen this before?" in near-constant time, which is behind most infrastructure scripts: group nodes by rack, count error codes, look up a port by name.

```python
d = {"gpu01": 8, "gpu02": 8}
d["gpu03"] = 4; d.get("x", 0); d.pop("gpu01"); d.setdefault("gpu04", 8); d |= {"gpu05": 2}; dict(zip(keys, values))
{k: v for k, v in d.items() if v >= 8}; sorted(d.items(), key=lambda kv: kv[1], reverse=True)
for k in list(d):                       # iterate over a copy of keys if you delete
    if d[k] == 0: del d[k]
```

Keys must be hashable: the hash never changes, and `a == b` implies `hash(a) == hash(b)`. Dict and set lookups are O(1) on average, degrading toward O(n) if many keys collide.

Dicts keep insertion order: CPython 3.6 adopted PyPy's compact layout and 3.7 made the order a language guarantee. PEP 412 key-sharing instance `__dict__`s also cut object memory by 10 to 20%. `OrderedDict` still exists and adds `move_to_end` (useful for LRU caches) and order-sensitive equality.

Dict comprehensions turn pairs into lookup tables: with `services = [(22, 'ssh'), (80, 'http'), (443, 'https'), (9100, 'node_exporter')]`, `{name: port for port, name in services}` builds `port_of`, and `{port: name.upper() for name, port in sorted(port_of.items()) if port < 1024}` filters it. Pattern matching also destructures JSON events, such as `case {'type': 'node', 'api': 2, 'tags': [*tags]}:`.

**Missing keys** have three common handling styles. For an index of word locations, `occurrences = index.get(word, []); occurrences.append(location); index[word] = occurrences` does two hash lookups per word; `index.setdefault(word, []).append(location)` does one, and so does `index = collections.defaultdict(list); index[word].append(location)`.

When `d[key]` misses, `dict.__getitem__` calls `__missing__(self, key)`, only for `d[k]`, not for `d.get(k)` or `k in d`. A `StrKeyDict0(dict)` with `def __missing__(self, key): if isinstance(key, str): raise KeyError(key); return self[str(key)]` lets integer and string keys find each other (`d[2] == d['2']`), given also `get` and `__contains__` overrides. The `isinstance` guard prevents infinite recursion when `str(key)` is also absent. For a custom mapping that normalises keys in `__setitem__`, subclass `collections.UserDict` (it stores the dict in `self.data` and extends `abc.MutableMapping`) rather than `dict`, so built-in C methods cannot bypass your overrides.

`Counter` is a multiset: `ct = collections.Counter('abracadabra'); ct.update('aaaaazzz'); ct.most_common(3)`; it supports `+`, `-`, `&` (minimum) and `|` (maximum). `shelve.open` gives persistent, DBM-backed mapping storage for string keys.

`ChainMap` gives layered lookups without copying, ideal for configuration precedence: `ChainMap(cli_args, os.environ, file_cfg, defaults)`. Python's own scope lookup is the same idea (`ChainMap(locals(), globals(), vars(builtins))`). A write such as `chain['c'] = -1` changes only the first mapping.

`types.MappingProxyType(d)` is a read-only view that still reflects later updates to `d`. `dict.keys()` and `dict.items()` are live, copy-free views that support set operations (`&`, `|`, `-`, `^`).

Sets: `{1, 2}` or `set(iterable)`; `{}` is an empty dict, so write `set()`. Operators: `|` union, `&` intersection, `-` difference, `^` symmetric difference, `<=` subset, `>=` superset, plus `isdisjoint`. Elements must be hashable; `frozenset` is the hashable version. Sets suit comparing desired and actual state and removing duplicates. They are unordered; for order use `dict.fromkeys(items)`.

Equality notes: dicts compare equal regardless of key order, lists are order-sensitive, and `1 == 1.0 == True` hash the same, so `{1, 1.0, True}` has one element. For two-level grouping use `defaultdict(lambda: defaultdict(list))`; for deeply nested configuration prefer typed models (chapter 3.4). Merge with `a | b`, `{**a, **b}` or `ChainMap`; a deep merge needs recursion.

```python
from collections import defaultdict, Counter, ChainMap
by_rack = defaultdict(list)
for n in nodes: by_rack[n["rack"]].append(n["name"])
errors = Counter(e["code"] for e in events)
cfg = ChainMap({"retries": 5}, {"retries": 3, "timeout": 10})        # first mapping wins
cfg["timeout"], cfg["retries"]
```

### 5. Object references, mutability and recycling

A helper removes a passenger from one bus object and the name vanishes from an earlier copy too. The two objects share one inner list.

Variables are labels, not boxes. In `x = Pool()`, Python builds the `Pool` first, then binds `x`. Aliasing binds two labels to one object: after `prod = {'name': 'gpu-prod', 'nodes': 8}; same = prod`, `same is prod`. A second dict with equal content is `==` but not `is`.

Copying shows the same point. With `rack1 = Rack(['gpu01', 'gpu02', 'gpu03', 'gpu04'])`, `rack2 = copy.copy(rack1)` and `rack3 = copy.deepcopy(rack1)`, `rack1.drain('gpu02')` also removes it from `rack2.hosts` (shared inner list) but not from `rack3.hosts`. `deepcopy` handles cycles (`a = [10, 20]; b = [a, 30]; a.append(b)`) by recording copied IDs in a `memo` dict.

Arguments are passed by object reference (call by sharing): the parameter aliases the caller's object. Two classic bugs follow:

1. **Mutable default** `def __init__(self, hosts=[]):` is shared by every instance (stored in `Rack.__init__.__defaults__[0]`). Default to `hosts=None` and set `self.hosts = []`.
2. **Aliasing the caller's list:** `self.hosts = hosts` means `rack.drain('gpu02')` removes the host from the caller's own `maintenance` list. Defensive copy: `self.hosts = list(hosts)` (which also accepts any iterable).

`del s1` deletes the name, not the object; the object is collected only after its last reference goes. With `weakref.finalize(s1, bye)` registered on `s1 = s2 = {1, 2, 3}`, `del s1` leaves `ender.alive` `True`; `bye()` runs only when `s2 = 'spam'` rebinds the last reference.

Weak references (`weakref.ref`, `WeakValueDictionary`, `WeakKeyDictionary`, `WeakSet`) keep a cache or registry without keeping its objects alive. In API design, functions should not change their arguments unless documented; a pure function returns new objects, and values are best kept in tuples or frozen dataclasses.

Do not rely on `__del__`; use a context manager, `try/finally` or `weakref.finalize`. `gc.collect()` and `gc.get_stats()` show what the collector is doing, and `gc.freeze()` before forking workers reduces copy-on-write memory growth in preforking servers (inference and data-loader workers).

### 7. Comprehensions

A comprehension builds a collection in one expression, reads like a description of the result, and is usually faster than the equivalent loop.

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

A filter `if` sits after the `for`; a conditional expression that picks a value sits before it. Nested `for` clauses read left to right like nested statements.

Rules that catch people out: the loop variable lives in the comprehension's own scope and does not leak (unlike a `for` statement), but an assignment expression `:=` does bind in the enclosing scope. `yield` inside a comprehension is forbidden.

```python
# Comprehension variables do not leak:
X = 99
[X for X in range(5)]                                  # [0, 1, 2, 3, 4]; outer X is still 99
for X in range(5): pass                                # regular for statement changes outer X to 4

S = 'hack'
[(temp := S[i]) + temp.upper() for i in range(len(S))] # ['hH', 'aA', 'cC', 'kK']
# temp == 'k' in the enclosing scope, whereas i raises NameError: name 'i' is not defined
```

The walrus operator also avoids repeated work: in `[y for x in data if (y := expensive(x)) is not None]`, `expensive` runs once per item. Keep comprehensions readable: with more than two `for` or `if` clauses, or side effects, use a loop. Never use one for side effects (`[print(x) for x in xs]` builds a useless list).

A list comprehension builds every item at once. When `sum`, `any`, `all`, `max`, `sorted`, `",".join`, `set(...)` or `tuple(...)` only needs to read the items, pass a generator expression. Comprehensions avoid repeated attribute lookups such as `list.append` and are usually 20 to 50% faster than loops, but algorithm choice (a set instead of a list for lookups) matters far more. Pitfalls: do not modify the source while comprehending it; do not build lists of lists with shared references (`[[0]*c for _ in range(r)]`); you cannot catch exceptions inside a comprehension, so wrap risky code in a function.

Matrix example with `M = [[1, 2, 3], [4, 5, 6], [7, 8, 9]]` and `N = [[2, 2, 2], [3, 3, 3], [4, 4, 4]]`:

- column: `[row[1] for row in M] == [2, 5, 8]`
- main diagonal: `[M[i][i] for i in range(len(M))] == [1, 5, 9]`; anti-diagonal: `[M[i][len(M)-1-i] for i in range(len(M))] == [3, 5, 7]`
- `[col + 10 for row in M for col in row]` gives a flat list; `[[col + 10 for col in row] for row in M]` creates a row list per outer iteration.
- pairwise product: `[[c1 * c2 for (c1, c2) in zip(r1, r2)] for (r1, r2) in zip(M, N)]` returns `[[2, 4, 6], [12, 15, 18], [28, 32, 36]]`.

If you must rewrite a deeply nested comprehension as loops to understand it, write the loops from the start.

Parsing `key=value` pairs from an environment-style file in one expression, skipping comments and blanks:

```python
env = {
    k.strip(): v.strip()
    for line in Path("/etc/default/myapp").read_text().splitlines()
    if (line := line.strip()) and not line.startswith("#") and "=" in line
    for k, _, v in [line.partition("=")]
}
```

If a comprehension needs a second look, split it into a loop.

### 8. Iterables, iterators and generators

![Comprehensions, iterables, iterators and generators cheat sheet with a lazy log pipeline](/img/linux-prelims/py-07-iterators-generators.jpg)

*Figure: Comprehensions, the iterator protocol and generators, and how they build memory-efficient log pipelines.*

Reading a large log file cannot load it all at once. Iterators and generators handle one item at a time with flat memory.

#### The iterator protocol: multiple-pass iterables vs single-pass iterators

An **iterable** has an `__iter__()` method that returns a fresh iterator each call (if it lacks `__iter__`, Python falls back to `__getitem__(0, 1, ...)` until `IndexError`). Built-in sequences (`L = [1, 2, 3, 4]`, `R = range(5)`) are multiple-pass: `iter(R) is R` is `False`, and `I1, I2 = iter(L), iter(L)` have independent positions. The list is a book you can reopen; each iterator is a bookmark that moves only forward.

An **iterator** has `__next__()` (returns the next item or raises `StopIteration`), and its `__iter__()` returns `self`, so `iter(G) is G`. That is why iterators are single-pass and stateful: every loop over one shares a single cursor. Generator objects, `enumerate`, `zip`, `map`, `filter`, `os.walk` and open files are iterators. Iterate a file directly line by line instead of `.readlines()`. With `G = (c * 4 for c in 'hack')`, `I1 = iter(G)` and `I2 = iter(G)` point at the same position: `next(I1)` gives `'hhhh'`, then `'aaaa'`, and `next(I2)` gives `'cccc'`. Once exhausted, a new loop yields nothing until you build a new generator.

Three ways to write a `LogLine(text)` class that yields its words (`RE_WORD = re.compile(r'\w+')`): (1) `__getitem__` over `self.words = RE_WORD.findall(text)`, working through sequence fallback; (2) the classic Gang-of-Four pattern with a separate iterator class holding `self.index` and `__next__` (verbose; never give the iterable class itself a `__next__`); (3) a lazy `__iter__` generator, `for match in RE_WORD.finditer(self.text): yield match.group()`, or the equivalent generator expression, which yields on demand and never builds a list.

`for x in obj:` calls `it = iter(obj)` and loops with `x = next(it)` until `StopIteration`. Unpacking, `list()`, `sum()`, `any()`, `all()`, `max()`, `min()`, `in`, `zip`, `enumerate` and comprehensions consume iterables the same way. The two-argument `iter(callable, sentinel)` calls a function until it returns the sentinel: `for block in iter(lambda: f.read(65536), b""):` reads a binary file in 64 KiB chunks.

Reusing an iterator is a quiet bug: a second loop over a generator, `map`, `filter` or `zip` yields nothing. For two passes, convert to a list or tuple, or wrap the generator in an iterable class whose `__iter__` returns a fresh generator each time. `itertools.tee` also works but buffers the items it has not yet handed out.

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

Both lists contain the full countdown because `Countdown` builds a new generator on each call.

#### Pipelines

A pipeline chains generators so each stage handles one item at a time: constant memory, and each stage is testable alone. This counts the top IPs behind 5xx errors in compressed nginx logs:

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

Paginated APIs follow the same pattern: fetch one page at a time and yield each item.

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

When an API accepts only a limited number of items per call, batch them. Python 3.12+ has `itertools.batched` (yields tuples):

```python
from itertools import islice
def batched(iterable, n):
    it = iter(iterable)
    while batch := list(islice(it, n)):
        yield batch
for ids in batched(all_instance_ids, 100): client.bulk_delete(ids)       # API limits of 100 per call
```

#### `itertools`, `functools`, `operator`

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

`groupby` only groups neighbouring items, so sort by the same key first. `pairwise` gives the change between adjacent samples, and `product` builds a grid of benchmark settings:

```python
from itertools import groupby, accumulate, pairwise, product, chain
rows = sorted(nodes, key=lambda n: n["rack"])
for rack, grp in groupby(rows, key=lambda n: n["rack"]): print(rack, [n["name"] for n in grp])
rates = [b - a for a, b in pairwise(counter_samples)]                # per-interval deltas
matrix = list(product(["bf16", "fp8"], [1, 8, 64], [128, 2048]))      # benchmark parameter grid
```

### 9. Idioms for clarity and correctness

**EAFP** ("easier to ask forgiveness than permission"): `try: value = d[key] except KeyError: ...` often beats `if key in d:`. For files, `try: open(...)` is race-free, while `os.path.exists` can be stale by the time you open. Use LBYL ("look before you leap") only when the check is cheap and failure is rare.

Test truthiness with `if items:`, but use `is None` when `None` must be told apart from other empty values. Use `enumerate`, `zip`, `reversed` and `sorted` instead of index arithmetic (`for i, x in enumerate(xs, 1)`). Unpacking handles swaps and head/tail splits (`a, b = b, a`, `head, *tail = xs`); name an ignored value `_`. For deduplication use `sorted(set(xs))` or `dict.fromkeys`.

Use `with` for resources, `pathlib` for paths, `str.join` for concatenation and f-strings for formatting, with `!r` in log messages. `any()` and `all()` stop as soon as the answer is known when fed a generator expression. Prefer `dict.get`, `setdefault`, `defaultdict` and `Counter` over manual key checks.

Check types with `isinstance` against abstract base classes (`collections.abc.Mapping`), not exact types. Accept the most general useful type (`Sequence`, `Iterable`) and return a concrete one.

Avoid a bare `except:`, mutable defaults, `from x import *`, `eval`/`exec` on external input, SQL or shell commands built by string formatting, shadowing built-ins, overusing lambdas, and premature optimisation. The Zen of Python (`import this`): errors should never pass silently; flat is better than nested.

### 12. Common mistakes

- `range(len(x))` index loops instead of iteration helpers.
- Consuming an iterator twice, or returning a generator where callers expect a list (or the reverse) without documenting it.
- Modifying a collection while iterating, or changing arguments unintentionally.
- Defining `__eq__` without `__hash__`, or hashing mutable objects.
- Treating `str` as bytes (or the reverse), and relying on the default locale encoding.
- Comprehensions for side effects, or nested so deeply that nobody can read them.
- Using a list as a queue with `pop(0)`, or `in` on large lists.
- Unbounded caches with `lru_cache(maxsize=None)` in long-running services.
- Leaving a file handle open inside a generator abandoned halfway.
- `except Exception: pass` inside a generator pipeline, which hides data loss.

### 13. Interview angles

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

The **data model** is the set of special (**dunder**) methods (`__len__`, `__getitem__`, `__iter__`, `__repr__`, `__add__`, `__enter__`/`__exit__`) that the interpreter calls implicitly to support syntax and built-ins. `len(x)` is preferred because for built-ins (`list`, `str`, `dict`) CPython reads `ob_size` from the C struct directly in constant time; for user classes it dispatches to `type(x).__len__(x)`. A `NodeInventory` with just `__len__` and `__getitem__` (delegating to `self._nodes[position]`) supports `len()`, indexing, slicing (`inv[12::13]`), iteration, `reversed()`, `in`, `random.choice()` and `sorted(inv, key=drain_order)`.
</details>

<details>
<summary>2. Contrast `__repr__` and `__str__`, explain why binary operator dunders return `NotImplemented`, and state the `__eq__`/`__hash__` contract.</summary>

- **`__repr__`** is the unambiguous developer representation, ideally valid Python (`Vector(3.0, 4.0)`), and the fallback when `__str__` is missing. **`__str__`** is the display string used by `print()` and `str()`.
- **`NotImplemented`:** when `__add__` or `__eq__` gets an unsupported operand type, it returns this singleton instead of raising `TypeError`, letting Python try the reflected method (`other.__radd__(self)`) before raising.
- **`__eq__`/`__hash__`:** objects that compare equal **must** hash equal. Defining `__eq__` without `__hash__` sets `__hash__ = None` (unhashable). Mutable objects should not implement `__hash__`.
</details>

<details>
<summary>3. How does the context manager protocol (`__enter__`/`__exit__` and `@contextmanager`) handle exceptions?</summary>

`with expr as var:` calls `mgr.__enter__()` and binds the result to `var`. On exit, however the block ended, it calls **`mgr.__exit__(exc_type, exc_val, exc_tb)`**. If that returns **`True`**, the exception is **suppressed**; **`False` or `None`** lets it propagate. With `@contextlib.contextmanager`, code before `yield` plays `__enter__` and code after plays `__exit__`, which must sit in `try ... finally:`.
</details>

<details>
<summary>4. Contrast container vs flat sequences, `list` vs `deque(maxlen=N)` vs `array.array` vs `memoryview`, and explain the `t = (1, 2, [30, 40]); t[2] += [50, 60]` puzzle.</summary>

- **Container** sequences (`list`, `tuple`, `deque`) hold pointers to arbitrary objects; **flat** ones (`str`, `bytes`, `bytearray`, `array.array`, `memoryview`) store raw values of one type side by side (`array('f')` uses 4 bytes per float versus about 32 for a list's float object). `memoryview` slices a binary buffer without copying. `deque(maxlen=N)` gives O(1) `appendleft`/`popleft` and works as a ring buffer; `list.pop(0)` is O(n).
- **The puzzle:** Python fetches `t[2]` (the mutable list), `INPLACE_ADD` changes it in place to `[30, 40, 50, 60]`, then `STORE_SUBSCR` tries `t[2] = result` and raises `TypeError`. The statement fails, yet `t` has changed.
</details>

<details>
<summary>5. How does `sort()`/`sorted()` work (Timsort), and how do `itemgetter`, `attrgetter` and `bisect` complement it?</summary>

**Timsort** is an adaptive, **stable** hybrid of merge and insertion sort: O(n log n), O(n) best case on nearly sorted data. Stability lets you sort in passes or once on a tuple key (`key=lambda n: (n.rack, -n.gpus, n.name)`). `list.sort()` sorts in place and returns `None`; `sorted()` returns a new list. `operator.itemgetter('rack', 'name')` and `attrgetter('name', 'coord.lat')` extract keys at C speed without a `lambda`. `bisect.bisect_left` and `bisect.insort` search and maintain a sorted sequence (O(log n) search).
</details>

<details>
<summary>6. How do `dict.setdefault`, `defaultdict` and `__missing__` (`StrKeyDict0`, `UserDict`) handle missing keys?</summary>

- `d.setdefault(k, []).append(v)` inserts `[]` if missing and appends in **one** lookup; `d.get(k, [])` plus `d[k] = ...` takes two.
- `defaultdict(list)` stores a `default_factory` that `__getitem__` calls whenever `d[k]` misses.
- **`__missing__(self, key)`** is called by `dict.__getitem__` on a miss (not by `d.get(k)`). In `StrKeyDict0`, `if isinstance(key, str): raise KeyError(key); return self[str(key)]` converts non-string keys without infinite recursion, and `key in self.keys() or str(key) in self.keys()` avoids a recursive `in`. When customising `__setitem__` and other mapping methods, subclass `collections.UserDict`, not `dict`.
</details>

<details>
<summary>7. When should you use `Counter`, `ChainMap`, `MappingProxyType`, set operations and `dict.fromkeys`?</summary>

- **`Counter`:** multiset counting (`most_common(k)`, `+`, `-`, `&`, `|`).
- **`ChainMap(cli, env, file_cfg, defaults)`:** ordered lookup across mappings without copying; writes change only the first.
- **`MappingProxyType(d)`:** dynamic read-only view of `d`.
- **`set`/`frozenset` and dict views:** O(1) membership and set algebra (`&`, `|`, `-`, `^`, `<=`, `isdisjoint`), e.g. reconciling desired and actual cluster state.
- **`list(dict.fromkeys(items))`:** dedupe while keeping insertion order.
</details>

<details>
<summary>8. How do you handle `str` vs `bytes` at I/O boundaries, Unicode normalisation and locale traps?</summary>

Use the **Unicode sandwich**: decode bytes to `str` as early as possible on input (`data.decode('utf-8', errors='replace')`), work only with `str`, and encode as late as possible on output. Always pass `encoding='utf-8'` to `open()` and `Path.read_text()` so containers with `LANG=C` do not default to ASCII. Normalise visually identical strings (precomposed `'é'` vs `'e' + '́'`) with **`unicodedata.normalize('NFC', s)`**, and compare caselessly with `s.casefold()`.
</details>

<details>
<summary>9. Contrast the mutable-default bug and the aliased-list bug, and explain `del`, `weakref.finalize` and `gc.freeze()`.</summary>

- **Mutable default (`hosts=[]`):** one list shared through `__init__.__defaults__` leaks hosts between instances.
- **Aliasing (`self.hosts = hosts`):** aliases the caller's list, so `.drain()` changes it in place; fix with `self.hosts = list(hosts)`.
- **`del s1`** removes the **name**, not the object. `weakref.finalize(obj, callback)` and `WeakValueDictionary` observe or cache an object without raising its reference count. **`gc.freeze()`** before `os.fork()` in a pre-forking server moves existing objects to the permanent generation so GC updates do not trigger copy-on-write page faults in every worker.
</details>

<details>
<summary>10. How do closures, decorators at import time, `lru_cache` and `singledispatch` work?</summary>

- **Decorators run at import time**, when the `def` is evaluated; `@wraps(func)` preserves metadata.
- **Closures** keep free variables from the enclosing scope (see `avg.__code__.co_freevars` and `avg.__closure__`); with `nonlocal count, total`, a running average uses O(1) memory.
- **`@lru_cache(maxsize=4096)` / `@cache`** memoise pure functions with hashable arguments. Never use unbounded `maxsize=None` for request data of unbounded variety in a long-running service.
- **`@singledispatch`** registers type-specific implementations (`@htmlize.register`), chosen by the first argument's type, including ABCs like `abc.Sequence` and `numbers.Integral`.
</details>

<details>
<summary>11. How do first-class functions and a `@promotion` registry simplify the Strategy and Command patterns?</summary>

Stateless strategy classes (`FidelityPromo`, `BulkItemPromo`, `LargeOrderPromo`) can be plain functions passed directly (`Order(customer, cart, fidelity_promo)`), removing the abstract base class and subclasses. A **`@promotion`** decorator that appends each function to a `promos` list fills the registry at import, so `best_promo(order)` is `max(promo(order) for promo in promos)`.
</details>

<details>
<summary>12. How does scoping work inside comprehensions versus the walrus operator, and where do filter `if` and conditional `if/else` go?</summary>

- **Placement:** a filter `if` goes **after** the `for` (`[x for x in xs if x > 0]`); a conditional expression `a if cond else b` goes **before** it (`["even" if x % 2 == 0 else "odd" for x in xs]`).
- **Scope:** the `for` variable of any comprehension (`[]`, `{}`, `()`) stays local (`X = 99; [X for X in range(5)]` leaves `X == 99`), but a walrus target (`temp := expr`) **does** bind in the enclosing scope.
</details>

<details>
<summary>13. How do nested list comprehensions map to nested `for` statements and matrix operations?</summary>

- Several `for` clauses (`[x + y for x in [0, 1, 2] for y in [100, 200, 300]]`, `[col + 10 for row in M for col in row]`) run left to right like nested loops and give a **flat** list.
- A comprehension nested on the **left** (`[[col + 10 for col in row] for row in M]`, or pairwise multiplication `[[c1 * c2 for (c1, c2) in zip(r1, r2)] for (r1, r2) in zip(M, N)]`) makes the rightmost `for row in M` the outer loop and builds a new inner list per row, keeping the 2D shape.
</details>

<details>
<summary>14. What is the exact difference between an iterable and an iterator, and why is `iter(G) is G` `True` for generators?</summary>

- An **iterable** (`list`, `tuple`, `range`, `Countdown`) implements `__iter__()` returning a **new, independent iterator** each time, so `iter(R) is R` is `False` and it supports several passes.
- An **iterator** implements `__next__()` (next item or `StopIteration`) and `__iter__()` returning **`self`**, so `iter(G) is G` is `True`. Generators, `zip`, `enumerate`, `map`, `filter` and file objects are iterators. An iterator is its own iterator, so it allows one pass: `I1 = iter(G)` and `I2 = iter(G)` share one cursor, and a second loop over an exhausted iterator yields nothing.
</details>

<details>
<summary>15. Compare `scramble1(seq)` (N rotations) with `permute1(seq)` and `permute2(seq)` (`factorial(N)` permutations).</summary>

- `scramble1` yields the N cyclic rotations `seq[i:] + seq[:i]` (4 for `'hack'`).
- `permute1` and `permute2` produce all `factorial(N)` permutations (24 for `'hack'`; `factorial(10) = 3,628,800`; `factorial(20)` is about 2.43 times 10^18). `permute1` builds the whole list in memory (slow at N = 10, out of memory by N = 20); `permute2` is a generator that yields each permutation on demand in O(N) memory.
</details>

<details>
<summary>16. How do you implement generator versions of `mymap`, `myzip` and `mymapPad`?</summary>

- **`mymap`:** `def mymap(func, *seqs): for args in zip(*seqs): yield func(*args)`
- **`myzip` (truncating):** `seqs = [list(S) for S in seqs]; while all(seqs): yield tuple(S.pop(0) for S in seqs)`
- **`mymapPad` (like `zip_longest`):** `seqs = [list(S) for S in seqs]; while any(seqs): yield tuple((S.pop(0) if S else pad) for S in seqs)`
</details>

<details>
<summary>17. What does `yield from subgen` do, and how do `send()`, `throw()`, `close()` and subgenerator `return` values work?</summary>

- **`yield from subgen`** delegates iteration to `subgen` (replacing `for x in subgen: yield x`); `.send(val)` and `.throw(exc)` pass straight into it, and the expression evaluates to its **`return` value** (`result = yield from averager_coro()`, from `StopIteration.value`).
- **`.send(val)`:** first prime the coroutine with `next(g)` or `g.send(None)`; then the paused `yield` evaluates to `val`. **`g.close()`** raises **`GeneratorExit`** at the paused `yield`, so `with` blocks and `finally:` can close files or sockets.
</details>

<details>
<summary>18. How do you stream a 200 GB directory of compressed logs, or paginate a cloud API, in constant memory?</summary>

Chain generators: `files(root)` yields paths (`Path(root).rglob("*.log.gz")`); `lines(paths)` opens each with `gzip.open` in a `with` and `yield from`s lines; `parse(lines)` yields regex match dicts; `Counter(r["ip"] for r in errors(parse(lines(files(...))))).most_common(10)` holds one line in RAM at a time. For a paginated API: `while True: resp = client.list(page_token=token); yield from resp["items"]; token = resp.get("nextPageToken"); if not token: break`.
</details>

<details>
<summary>19. What is the critical requirement of `itertools.groupby`, and what do `islice`, `pairwise`, `batched` and `accumulate` do?</summary>

**`groupby` groups only *consecutive* items with the same key** (like Unix `uniq`), so **sort by the same key first**: `rows = sorted(nodes, key=key_fn); groupby(rows, key=key_fn)`.

- `islice(it, start, stop, step)`: lazy slice of any iterator.
- `pairwise(xs)` (3.10): overlapping adjacent pairs, good for counter rate deltas.
- `batched(xs, n)` (3.12): chunks of up to `n` for bulk API calls.
- `accumulate(xs, func)`: running reductions (cumulative sums, running min/max).
</details>

<details>
<summary>20. Contrast EAFP and LBYL, and explain why `try: open(...)` beats `if os.path.exists(...): open(...)` in system scripts.</summary>

- **LBYL** checks preconditions first (`if key in d: return d[key]`, `if os.path.exists(p): open(p)`).
- **EAFP** just does the operation in a `try` and catches the specific exception (`try: return d[key] except KeyError: ...`).

EAFP avoids extra lookups on the normal path and **TOCTOU (time-of-check to time-of-use) races**, where another process deletes or replaces the file between `os.path.exists(p)` and `open(p)`.
</details>
