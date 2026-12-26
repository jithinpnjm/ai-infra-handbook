---
id: "tr-py-05"
title: "Classes, Dataclasses, Typing, Generators and Context Managers"
sidebar_label: "5. Classes, typing, generators, context managers"
sidebar_position: 5
description: "Classes and dataclasses, type hints, iterators and generators, decorators and context managers from zero, with runnable examples tuned to SRE tooling and practice problems."
---

# Classes, Dataclasses, Typing, Generators and Context Managers

The interviewer says: "Design a small rate limiter class that other services can use." You have written scripts for years, but a script is a list of steps. This request asks for a thing with state and behaviour, something that remembers how many calls were made and decides whether to allow the next one. That is what a class is for. Soon after, the interviewer asks you to stream a huge log without loading it, which is a generator, and to make sure a lock is always released, which is a context manager.

This chapter covers the object features that appear in SRE coding rounds. It does not try to teach every corner of Python object-oriented design. It teaches what you need to read and write tidy tools.

## Why classes at all

A function takes inputs and gives an output. If you need to keep information between calls, such as a counter, a cache, a connection or a configuration, you need somewhere to hold it. A class bundles data and the functions that work on that data.

Definitions:

- A class is a blueprint.
- An object, or instance, is one thing built from the blueprint.
- An attribute is a piece of data stored on an object.
- A method is a function that belongs to a class. It receives the object as its first argument, named `self` by convention.

## Your first class

```python
class Counter3:
    """Counts calls and says when a limit is reached."""

    def __init__(self, limit):
        self.limit = limit
        self.count = 0

    def hit(self):
        self.count += 1
        return self.count <= self.limit

    def reset(self):
        self.count = 0

c = Counter3(2)
print(c.hit(), c.hit(), c.hit())   # True True False
c.reset()
print(c.hit())                      # True
```

What happens:

1. `Counter3(2)` creates an empty object, then calls `__init__` with `limit=2`.
2. `__init__` is the initializer. It sets the starting attributes.
3. `c.hit()` is the same as `Counter3.hit(c)`. Python passes `c` as `self`.

Each instance has its own attributes. Two `Counter3` objects do not share `count`.

### Class attributes versus instance attributes

An attribute set in the class body is shared by all instances. An attribute set through `self` belongs to one instance.

```python
class Host:
    registry = []                 # shared by every Host

    def __init__(self, name):
        self.name = name          # one per object
        Host.registry.append(name)

a, b = Host("web1"), Host("web2")
print(Host.registry)              # ['web1', 'web2']
```

A mutable class attribute, like that list, is a risk, because every instance sees changes. It is the class version of the mutable default trap from chapter 1. Prefer instance attributes unless sharing is the point.

### Special methods

Methods whose names are wrapped in double underscores, called dunder methods, let your objects behave like built-in ones.

```python
class Duration:
    def __init__(self, seconds):
        self.seconds = seconds

    def __repr__(self):                       # for developers, shown in the console
        return f"Duration({self.seconds})"

    def __str__(self):                        # for people, used by print
        m, s = divmod(self.seconds, 60)
        return f"{m}m{s:02d}s"

    def __eq__(self, other):
        return isinstance(other, Duration) and self.seconds == other.seconds

    def __lt__(self, other):                  # enables sorting
        return self.seconds < other.seconds

    def __add__(self, other):
        return Duration(self.seconds + other.seconds)

    def __hash__(self):                       # needed if you define __eq__ and want a set member
        return hash(self.seconds)

d = Duration(125)
print(d, repr(d), d + Duration(10), sorted([Duration(9), Duration(3)]))
```

Others worth knowing: `__len__` for `len(obj)`, `__getitem__` for `obj[key]`, `__iter__` for loops, `__contains__` for `in`, `__enter__` and `__exit__` for `with`, and `__call__` to make an object callable like a function.

### Properties, class methods and static methods

```python
class Service:
    def __init__(self, name, replicas):
        self.name = name
        self._replicas = replicas            # leading underscore: "internal, please don't touch"

    @property
    def replicas(self):                      # read like an attribute, computed by code
        return self._replicas

    @replicas.setter
    def replicas(self, value):
        if value < 0:
            raise ValueError("replicas cannot be negative")
        self._replicas = value

    @classmethod
    def from_string(cls, text):              # an alternative constructor
        name, _, count = text.partition(":")
        return cls(name, int(count))

    @staticmethod
    def is_valid_name(name):                 # no self, no cls: just a grouped function
        return name.isidentifier()

s = Service.from_string("api:3")
s.replicas = 5
print(s.name, s.replicas, Service.is_valid_name("api"))
```

A property lets you add checks later without changing how callers use the attribute. A class method receives the class and is the usual way to offer a second way to build an object.

### Inheritance and composition

Inheritance lets one class extend another.

```python
class Check:
    def run(self):
        raise NotImplementedError

class PortCheck(Check):
    def __init__(self, port):
        self.port = port
    def run(self):
        return f"port {self.port} open"

class DiskCheck(Check):
    def run(self):
        return "disk ok"

for check in [PortCheck(80), DiskCheck()]:
    print(check.run())
```

Both subclasses answer `run`. Callers need not know which kind they hold. This is polymorphism. Use `super().__init__(...)` when a subclass needs the parent's setup.

Inheritance is easy to overuse. A good guide is to ask "is it a kind of the parent?" If not, give the object the other one as an attribute. That is composition. A `Deployer` has a `Logger`, it is not a kind of logger. In interviews, prefer small classes that hold other objects.

## Dataclasses

![Classes and dataclasses](/img/tr/py-05/01-classes-dataclasses.jpg)

*Figure 5.1. Classes, self, instance and class attributes, special methods and dataclasses.*

Many classes only hold data: a host record, a log entry, a config. Writing `__init__`, `__repr__` and `__eq__` for each is tedious. The `dataclasses` module writes them from a list of fields with type hints.

```python
from dataclasses import dataclass, field, asdict, replace

@dataclass
class Host:
    name: str
    zone: str = "a"
    cpu: float = 0.0
    tags: list[str] = field(default_factory=list)

    def is_hot(self) -> bool:
        return self.cpu > 80

h = Host("web1", cpu=91.5)
print(h)                     # Host(name='web1', zone='a', cpu=91.5, tags=[])
print(h.is_hot(), h == Host("web1", cpu=91.5))   # True True
print(asdict(h))             # a plain dict, handy for JSON
h2 = replace(h, zone="b")    # a modified copy
```

Important details:

- Fields with defaults must come after fields without.
- Use `field(default_factory=list)` for mutable defaults. Writing `tags: list = []` raises an error, which protects you from the shared-default bug.
- `@dataclass(frozen=True)` makes instances immutable and hashable, so they can sit in sets or be dict keys.
- `@dataclass(order=True)` adds comparison methods, which compare fields in order.
- `@dataclass(slots=True)` (Python 3.10 and newer) saves memory for millions of small objects.
- `__post_init__` runs after the generated `__init__`. Use it to validate.

```python
@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int = 0

    def __post_init__(self):
        if self.major < 0 or self.minor < 0:
            raise ValueError("negative version")

print(sorted([Version(1, 4), Version(1, 2), Version(0, 9)]))
print(Version(1, 2) in {Version(1, 2)})     # True, thanks to frozen hashing
```

Compare the alternatives. A plain dict has no checking and typos in keys go unnoticed. A `namedtuple` is immutable and light. A dataclass is the most flexible and the easiest to read. For a record with more than three fields, reach for a dataclass.

## Type hints

Type hints, or annotations, say what types a function expects and returns. Python does not enforce them at run time. They help readers, editors and checkers such as `mypy`.

```python
def error_rate(errors: int, total: int) -> float:
    return 0.0 if total == 0 else errors / total

def first_or_none(items: list[str]) -> str | None:
    return items[0] if items else None

def group(pairs: list[tuple[str, int]]) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for key, value in pairs:
        out.setdefault(key, []).append(value)
    return out
```

Common shapes, using Python 3.10 and newer syntax:

| Hint | Meaning |
| --- | --- |
| `int`, `str`, `float`, `bool` | the basic types |
| `list[int]`, `set[str]` | containers with their item type |
| `dict[str, int]` | mapping from str to int |
| `tuple[int, str]` | fixed positions with a type each |
| `tuple[int, ...]` | any length, all int |
| `str \| None` | a string or nothing |
| `Callable[[int], str]` | a function taking int, returning str |
| `Iterable[str]` | anything you can loop over |

From `typing` you will also meet `Optional[str]` (same as `str | None`), `Any`, `Callable`, `Iterable`, `Iterator`, `Protocol` and `TypedDict`.

```python
from typing import Callable, Iterable, Protocol, TypedDict

class Alert(TypedDict):
    service: str
    severity: int

def worst(alerts: Iterable[Alert]) -> Alert | None:
    return max(alerts, key=lambda a: a["severity"], default=None)

class Notifier(Protocol):           # structural typing: "anything with send()"
    def send(self, text: str) -> None: ...

def page(n: Notifier, text: str) -> None:
    n.send(text)

class Print:
    def send(self, text: str) -> None:
        print("PAGE:", text)

page(Print(), "disk full")
print(worst([{"service": "a", "severity": 2}, {"service": "b", "severity": 5}]))
```

A `Protocol` describes behaviour rather than inheritance. Any object with a `send` method fits. That is Python's duck typing made official: "if it quacks like a duck, treat it as a duck."

Hints are optional. In an interview, light hints on function signatures show care. Do not spend your twenty minutes decorating every variable.

## Iterators and generators

![Iterators and generators](/img/tr/py-05/02-generators.jpg)

*Figure 5.2. yield, next, lazy memory use and chaining generators into a pipeline.*

An iterable is anything you can loop over. An iterator is the object that does the looping: it remembers its position and hands out one item each time you call `next()`. When there are no more items it raises `StopIteration`, and the `for` loop quietly stops.

```python
it = iter([10, 20])
print(next(it), next(it))      # 10 20
try:
    next(it)
except StopIteration:
    print("done")
```

Writing an iterator class by hand takes many lines. A generator function does the same job in a few. Any function containing `yield` is a generator function. Calling it does not run the body. It returns a generator object. Each `next()` runs the body until the next `yield`, hands back that value, and pauses with all variables intact.

```python
def countdown(n):
    while n > 0:
        yield n
        n -= 1

print(list(countdown(3)))      # [3, 2, 1]

def read_errors(lines):
    for line in lines:
        if "ERROR" in line:
            yield line.strip()

source = ["ok\n", "ERROR a\n", "ok\n", "ERROR b\n"]
gen = read_errors(source)
print(next(gen))               # ERROR a, only the first match was computed
print(list(gen))               # ['ERROR b']
```

Why generators matter for SREs:

- Constant memory. A generator over a 50 GB log needs one line at a time.
- Laziness. Work happens only when a value is asked for, so `next(gen)` for the first match avoids reading the rest.
- Pipelines. You can chain generators like a shell pipe.

```python
def lines(text):
    yield from text.splitlines()          # yield from delegates to another iterable

def only_errors(lines_):
    return (l for l in lines_ if "ERROR" in l)

def field(lines_, index):
    return (l.split()[index] for l in lines_)

log = "ok a\nERROR web1\nok b\nERROR web2\nERROR web1"
hosts = list(field(only_errors(lines(log)), 1))
print(hosts)    # ['web1', 'web2', 'web1']
```

Each stage handles one line at a time. Nothing is built in full until the final `list`.

One limit: a generator can be used only once. After it is exhausted it yields nothing.

```python
g = (n for n in range(3))
print(list(g), list(g))    # [0, 1, 2] []
```

Generators can also receive values with `send` and finish with a return value, but you will rarely need that. Know that `itertools` builds on the same idea, and that an infinite generator is fine as long as the consumer stops.

```python
def ids(prefix):
    n = 0
    while True:
        n += 1
        yield f"{prefix}-{n}"

g = ids("req")
print(next(g), next(g))    # req-1 req-2
```

## Decorators

A decorator is a function that takes a function and returns a new one. It wraps extra behaviour around the original: timing, logging, retries, caching. The `@name` line above a `def` is shorthand for `fn = name(fn)`.

```python
import functools, time

def timed(fn):
    @functools.wraps(fn)                  # keeps the name and docstring
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            took = time.perf_counter() - start
            print(f"{fn.__name__} took {took * 1000:.1f} ms")
    return wrapper

@timed
def slow_sum(n):
    return sum(range(n))

print(slow_sum(1_000_000))
```

`*args, **kwargs` lets the wrapper accept any call. `finally` ensures the timing is reported even if the function raises. For a decorator that takes its own options, add one more layer, as in chapter 4's `retrying`. The standard library supplies useful ones: `functools.lru_cache`, `functools.cache`, `property`, `staticmethod`, `classmethod`, and `dataclass` itself.

## Context managers

![Context managers and the with statement](/img/tr/py-05/03-context-managers.jpg)

*Figure 5.3. enter, body and exit, class-based and generator-based context managers.*

A context manager guarantees that setup and cleanup happen as a pair. You have met it already: `with open(...) as f:` opens the file and always closes it.

The protocol is simple. The object has an `__enter__` method that runs at the start and returns a value for the `as` name, and an `__exit__` method that runs at the end, whether or not an error happened.

```python
class Timer:
    def __enter__(self):
        self.start = time.perf_counter()
        return self
    def __exit__(self, exc_type, exc, tb):
        self.elapsed = time.perf_counter() - self.start
        return False            # False means: do not hide an exception

with Timer() as t:
    sum(range(100000))
print(f"{t.elapsed:.4f}s")
```

If `__exit__` returns a true value, the exception is swallowed. Almost always return `False` or `None`.

Writing a class is verbose. The `contextlib.contextmanager` decorator turns a generator into a context manager. Code before `yield` is setup. Code after is cleanup. Put `yield` inside `try/finally`.

```python
from contextlib import contextmanager, suppress, redirect_stdout
import os, tempfile, io

@contextmanager
def lockfile(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)   # fails if it exists
    try:
        yield path
    finally:
        os.close(fd)
        os.remove(path)

lock = os.path.join(tempfile.mkdtemp(), "job.lock")
with lockfile(lock):
    print("holding lock:", os.path.exists(lock))
print("after:", os.path.exists(lock))

with suppress(FileNotFoundError):         # ignore one expected error
    os.remove("/definitely/missing")

buf = io.StringIO()
with redirect_stdout(buf):                # capture print output
    print("captured")
print(repr(buf.getvalue()))
```

Real SRE uses: acquire and release a lock, open and close a database connection, change directory and change back, set an environment variable for a test and restore it, time a block, temporarily change a feature flag. The unifying idea is that cleanup must happen no matter what. Also remember `tempfile.TemporaryDirectory()` and `threading.Lock()`, both context managers, and `contextlib.ExitStack` for a dynamic number of them.

## Enums and choosing the right tool

Some values come from a small fixed list: log levels, deployment states, severities. Strings such as `"RUNNING"` invite typos, because nothing warns you about `"RUNING"`. An enum gives each choice a name and rejects anything else.

```python
from enum import Enum, IntEnum

class State(Enum):
    PENDING = "pending"
    RUNNING = "running"
    FAILED = "failed"

class Severity(IntEnum):          # members compare like integers
    INFO = 1
    WARN = 2
    PAGE = 3

print(State("running"), State.FAILED.value)     # State.RUNNING failed
print(Severity.PAGE > Severity.WARN)            # True
try:
    State("runing")
except ValueError:
    print("unknown state")
```

With so many ways to hold data, how do you choose? Use this short guide.

| You have | Reach for |
| --- | --- |
| A calculation with no memory between calls | a plain function |
| A record with a few fields that never changes | a frozen dataclass or a namedtuple |
| A record you edit as you go | a dataclass |
| Data whose shape you do not control, such as JSON | a dict, and optionally a TypedDict hint |
| State plus rules about changing it | a class |
| A fixed list of choices | an Enum |
| A resource that must be released | a context manager |
| A large or endless stream of items | a generator |

In an interview, a good order of thought is: start with functions and dicts, because they are the quickest to write and read. Move to a class only when you notice that several functions keep passing the same group of variables around. That moment is the signal that those variables belong together as an object.

## Putting it together: a rate limiter class

A token bucket rate limiter allows a burst up to a capacity, and refills tokens at a steady rate.

```python
import time
from dataclasses import dataclass, field
from typing import Callable

@dataclass
class TokenBucket:
    rate: float                 # tokens added per second
    capacity: int               # maximum stored tokens
    clock: Callable[[], float] = time.monotonic
    tokens: float = field(init=False)
    last: float = field(init=False)

    def __post_init__(self):
        self.tokens = float(self.capacity)
        self.last = self.clock()

    def allow(self, cost: int = 1) -> bool:
        now = self.clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens >= cost:
            self.tokens -= cost
            return True
        return False

fake_now = [0.0]
bucket = TokenBucket(rate=1, capacity=2, clock=lambda: fake_now[0])
print([bucket.allow() for _ in range(3)])   # [True, True, False]
fake_now[0] = 1.5
print(bucket.allow())                        # True, 1.5 tokens refilled
```

Injecting `clock` makes the class testable with a fake clock, no sleeping. Chapter 6 returns to rate limiting with threads.

## Common mistakes

1. Forgetting `self` as the first parameter of a method.
2. Forgetting `self.` when setting attributes, so the value vanishes at the end of `__init__`.
3. Mutable class attributes shared between instances.
4. Mutable defaults in dataclass fields. Use `default_factory`.
5. Defining `__eq__` without `__hash__`, then being surprised that the object cannot go in a set.
6. Deep inheritance trees where composition would be clearer.
7. Treating type hints as run-time checks. They are not enforced.
8. Reusing an exhausted generator and getting empty results.
9. Calling `list()` on a huge generator and losing the memory benefit.
10. Forgetting `functools.wraps` in a decorator, which breaks names in logs and tracebacks.
11. Writing a `@contextmanager` without `try/finally`, so cleanup is skipped on error.
12. Returning `True` from `__exit__` and hiding real errors.
13. Calling `time.time()` in a class that you want to test. Inject the clock instead.

## What interviewers look for

- You pick a class when state and behaviour belong together, and a plain function when they do not.
- You use dataclasses for records and know `field(default_factory=...)` and `frozen=True`.
- You write small classes with clear names and a single purpose.
- You know `__repr__`, `__eq__`, `__hash__` and `__lt__` and what they enable.
- You use generators to stream data and can explain the memory benefit.
- You use `with` and write your own context manager for lock-like pairs.
- You can write and explain a decorator, including `functools.wraps`.
- You add type hints on public functions without turning the answer into a typing exercise.
- You make time and randomness injectable so the class is testable.

## Practice problems

### Problem 1: A bounded history

Write a class `History` that stores the last N events, supports `add(event)` and `last(k)`, and reports its length with `len()`.

```python
from collections import deque

class History:
    def __init__(self, size):
        self._items = deque(maxlen=size)

    def add(self, event):
        self._items.append(event)

    def last(self, k):
        return list(self._items)[-k:] if k > 0 else []

    def __len__(self):
        return len(self._items)

h = History(3)
for e in "abcde":
    h.add(e)
print(len(h), h.last(2))    # 3 ['d', 'e']
```

The deque drops the oldest event on its own. `add` is O(1). `last` copies up to N items.

### Problem 2: An LRU cache class

Implement `LRU(capacity)` with `get(key)` and `put(key, value)`, both O(1). Evict the least recently used item.

```python
from collections import OrderedDict

class LRU:
    def __init__(self, capacity):
        self.capacity = capacity
        self._data = OrderedDict()

    def get(self, key, default=None):
        if key not in self._data:
            return default
        self._data.move_to_end(key)           # mark as most recent
        return self._data[key]

    def put(self, key, value):
        if key in self._data:
            self._data.move_to_end(key)
        self._data[key] = value
        if len(self._data) > self.capacity:
            self._data.popitem(last=False)     # drop the oldest

c = LRU(2)
c.put("a", 1); c.put("b", 2); c.get("a"); c.put("c", 3)
print(c.get("a"), c.get("b"), c.get("c"))    # 1 None 3
```

`OrderedDict` is a dict that remembers order and can move a key to the end in O(1). Chapter 8 builds the same cache by hand with a dict and a doubly linked list, which interviewers sometimes require.

### Problem 3: A dataclass for log records

Define a frozen `LogRecord(ts, level, message)` that can be sorted by time and parsed from a line `"1700000000 ERROR disk full"`.

```python
from dataclasses import dataclass

@dataclass(frozen=True, order=True)
class LogRecord:
    ts: int
    level: str
    message: str

    @classmethod
    def parse(cls, line):
        ts, level, message = line.split(" ", 2)
        return cls(int(ts), level, message)

recs = [LogRecord.parse("20 ERROR b"), LogRecord.parse("10 INFO a")]
print(sorted(recs)[0])    # LogRecord(ts=10, level='INFO', message='a')
```

Order is by `ts` first, since it is declared first. `split(" ", 2)` splits at most twice so the message keeps its spaces.

### Problem 4: Generator for batches

Write `batched(iterable, n)` that yields lists of up to n items. This is how you send records to an API in groups.

```python
from itertools import islice

def batched(iterable, n):
    it = iter(iterable)
    while True:
        chunk = list(islice(it, n))
        if not chunk:
            return
        yield chunk

print(list(batched(range(7), 3)))    # [[0, 1, 2], [3, 4, 5], [6]]
```

It never holds more than n items and works on infinite streams. Python 3.12 adds `itertools.batched`, but writing it shows that you understand iterators.

### Problem 5: A timing and exception-safe context manager

Write a context manager `cleanup_dir()` that creates a temporary directory, yields its path, and always removes it.

```python
import shutil, tempfile, os
from contextlib import contextmanager

@contextmanager
def cleanup_dir():
    path = tempfile.mkdtemp()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)

saved = None
try:
    with cleanup_dir() as d:
        saved = d
        open(os.path.join(d, "x"), "w").close()
        raise RuntimeError("boom")
except RuntimeError:
    pass
print(os.path.exists(saved))    # False, cleaned up despite the error
```

`finally` runs even when the body raised. Without `try/finally` the directory would leak.

### Problem 6: A decorator that counts calls

Write `@count_calls` that adds a `calls` attribute to the function.

```python
import functools

def count_calls(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        wrapper.calls += 1
        return fn(*args, **kwargs)
    wrapper.calls = 0
    return wrapper

@count_calls
def ping():
    return "pong"

ping(); ping()
print(ping.calls, ping.__name__)    # 2 ping
```

Functions are objects, so you can attach attributes to them. `functools.wraps` keeps `ping.__name__` correct.
