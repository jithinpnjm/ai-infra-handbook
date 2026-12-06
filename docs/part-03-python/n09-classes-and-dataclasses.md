---
id: "py-09"
title: "Python 9: Classes and dataclasses"
sidebar_label: "Python 9: Classes and dataclasses"
sidebar_position: 9
description: "Model real things such as hosts and jobs with classes and dataclasses: attributes, methods, self, __init__, __repr__, defaults, simple inheritance and when not to use classes."
---

# Python 9: Classes and dataclasses

**Time:** about 75 minutes. **You need:** Python 8. **You will build:** a `Host` record with behaviour, and a `Cluster` that holds many hosts.

So far your data has lived in dicts and tuples. That works until you have many fields and many functions that must agree on them. A **class** bundles data and the functions that work on it into one named thing. Most infrastructure code needs only a small part of this subject, so we cover the useful part.

## 9.1 A class and its objects

![A Host class blueprint on the left and two objects built from it on the right](./img/py09-class.svg)

*Figure 9.1. A class is written once. Each object made from it has its own data.*

```python
class Host:
    def __init__(self, name, gpus):
        self.name = name
        self.gpus = gpus

    def describe(self):
        return f"{self.name}: {self.gpus}"

a = Host("gpu-01", 8)
b = Host("gpu-02", 4)

print(a.name)
print(a.describe())
print(b.describe())
a.gpus = 6
print(a.gpus, b.gpus)
```

```text
gpu-01
gpu-01: 8
gpu-02: 4
6 4
```

What each part does:

- `class Host:` creates a new type called `Host`.
- `def __init__(self, name, gpus):` is the **constructor**. It runs once when you write `Host(...)`. It stores the starting data on the new object.
- `self` means "this particular object". You never pass it yourself. Python fills it in.
- `self.name = name` creates an **attribute**: a piece of data that belongs to this object.
- `def describe(self):` is a **method**: a function that belongs to the object. You call it with a dot: `a.describe()`.
- `a` and `b` are two separate objects (**instances**). Changing `a.gpus` does not touch `b`.

## 9.2 Printing an object

```python
class Host:
    def __init__(self, name, gpus):
        self.name = name
        self.gpus = gpus

print(Host("gpu-01", 8))
```

```text
<__main__.Host object at 0x...>
```

The default print is not helpful. Define `__repr__` to say what the object is:

```python
class Host:
    def __init__(self, name, gpus):
        self.name = name
        self.gpus = gpus

    def __repr__(self):
        return f"Host(name={self.name!r}, gpus={self.gpus})"

print(Host("gpu-01", 8))
print([Host("a", 1), Host("b", 2)])
```

```text
Host(name='gpu-01', gpus=8)
[Host(name='a', gpus=1), Host(name='b', gpus=2)]
```

Names with two underscores on each side (`__init__`, `__repr__`) are **special methods**. Python calls them for you at the right moment.

## 9.3 Dataclasses: the shortcut

Most classes in infrastructure code just hold fields. Writing `__init__` and `__repr__` by hand is repetitive. A **dataclass** writes them for you.

![Hand-written class versus the same thing with the dataclass decorator](./img/py09-dataclass.svg)

*Figure 9.2. `@dataclass` generates the boring methods from your list of fields.*

```python
from dataclasses import dataclass

@dataclass
class Host:
    name: str
    gpus: int = 8
    temp_c: float = 0.0

    def is_hot(self, limit=80):
        return self.temp_c > limit

a = Host("gpu-01")
b = Host("gpu-02", gpus=4, temp_c=86.5)

print(a)
print(b)
print(a == Host("gpu-01"))
print(b.is_hot())
```

```text
Host(name='gpu-01', gpus=8, temp_c=0.0)
Host(name='gpu-02', gpus=4, temp_c=86.5)
True
True
```

- `@dataclass` above the class is a **decorator**. It adds `__init__`, `__repr__` and `==` automatically.
- Each line `name: str` declares a **field**. The text after the colon is a **type hint**. Python does not enforce it, but tools and humans read it.
- `gpus: int = 8` gives the field a default. Fields with defaults must come after fields without.
- `a == Host("gpu-01")` is `True` because dataclasses compare field by field.
- You can still add normal methods, like `is_hot`.

### Mutable defaults need a factory

The same trap from chapter 5 applies. Use `field(default_factory=...)`:

```python
from dataclasses import dataclass, field

@dataclass
class Cluster:
    name: str
    hosts: list = field(default_factory=list)

    def add(self, host):
        self.hosts.append(host)

    def total_gpus(self):
        return sum(h.gpus for h in self.hosts)

c = Cluster("train-a")
c.add(Host("gpu-01"))
c.add(Host("gpu-02", gpus=4))
print(c.total_gpus())
print(len(c.hosts))
print(Cluster("other").hosts)
```

```text
12
2
[]
```

`default_factory=list` makes a **new** empty list for every cluster. Without it, all clusters would share one list. Notice that `Cluster` holds `Host` objects: this is **composition**, the most useful idea in object design. "A cluster **has** hosts."

### Immutable records

If a record should never change after it is created, freeze it:

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class Point:
    x: int
    y: int

p = Point(1, 2)
try:
    p.x = 5
except Exception as e:
    print(type(e).__name__)
print(p)
```

```text
FrozenInstanceError
Point(x=1, y=2)
```

Frozen dataclasses are safer for configuration values.

## 9.4 Useful methods and properties

```python
from dataclasses import dataclass

@dataclass
class Disk:
    total_gb: float
    used_gb: float

    @property
    def free_gb(self):
        return self.total_gb - self.used_gb

    @property
    def used_pct(self):
        return 100 * self.used_gb / self.total_gb

    @classmethod
    def from_text(cls, text):
        total, used = text.split("/")
        return cls(float(total), float(used))

d = Disk.from_text("500/380")
print(d.free_gb)
print(f"{d.used_pct:.1f}%")
```

```text
120.0
76.0%
```

- `@property` lets you read a calculated value as if it were an attribute: `d.free_gb`, no brackets. It is recomputed each time, so it never goes out of date.
- `@classmethod` defines an alternative constructor. It receives the class as `cls`, so `cls(...)` builds a new object. `Disk.from_text("500/380")` reads nicely and keeps parsing in one place.

## 9.5 Inheritance (use sparingly)

A class can build on another.

![Host with GpuHost inheriting from it, next to the composition advice](./img/py09-inherit.svg)

*Figure 9.3. Inheritance shares code for "is a" relationships. Composition models "has a".*

```python
class Host:
    def __init__(self, name):
        self.name = name

    def kind(self):
        return "generic host"

class GpuHost(Host):
    def __init__(self, name, driver):
        super().__init__(name)
        self.driver = driver

    def kind(self):
        return f"GPU host, driver {self.driver}"

h = GpuHost("gpu-01", "550.54")
print(h.name)
print(h.kind())
print(isinstance(h, Host))
```

```text
gpu-01
GPU host, driver 550.54
True
```

- `class GpuHost(Host):` means GpuHost **inherits** everything from Host.
- `super().__init__(name)` calls the parent's constructor so `name` is still set.
- `kind` is **overridden**: the child's version replaces the parent's.
- `isinstance(h, Host)` is `True`, because a `GpuHost` is a kind of `Host`.

Beginners overuse inheritance. A simple rule: reach for **functions first**, then a **dataclass** for records, and use inheritance only when several types truly share behaviour.

## 9.6 Mini-project: hosts and a cluster

```python
from dataclasses import dataclass, field

@dataclass
class Host:
    name: str
    gpus: int
    temp_c: float

    def status(self, warn=80, crit=90):
        if self.temp_c > crit:
            return "CRITICAL"
        if self.temp_c > warn:
            return "WARN"
        return "OK"

    @classmethod
    def parse(cls, line):
        name, gpus, temp = line.split()
        return cls(name, int(gpus), float(temp))

@dataclass
class Cluster:
    name: str
    hosts: list = field(default_factory=list)

    def add_line(self, line):
        self.hosts.append(Host.parse(line))

    def summary(self):
        counts = {}
        for h in self.hosts:
            counts[h.status()] = counts.get(h.status(), 0) + 1
        return counts

    def hottest(self):
        return max(self.hosts, key=lambda h: h.temp_c)

c = Cluster("train-a")
for line in ["gpu-01 8 71.5", "gpu-02 8 83.0", "gpu-03 4 93.1"]:
    c.add_line(line)

print(c.summary())
print(c.hottest())
print(sum(h.gpus for h in c.hosts), "GPUs in", c.name)
```

```text
{'OK': 1, 'WARN': 1, 'CRITICAL': 1}
Host(name='gpu-03', gpus=4, temp_c=93.1)
20 GPUs in train-a
```

How the pieces fit:

1. `Host` is a record with one behaviour (`status`) and one alternative constructor (`parse`).
2. `Cluster` holds a list of `Host` objects and offers actions on the whole group.
3. The caller reads like English: `c.add_line(...)`, `c.summary()`, `c.hottest()`.
4. The parsing logic lives in one place, `Host.parse`, so fixing it fixes it everywhere.

## 9.7 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Forgetting `self` in a method definition | `TypeError: takes 0 positional arguments but 1 was given` | `def describe(self):` |
| Forgetting `self.` when setting a field | The value is lost after `__init__` | `self.name = name` |
| Mutable default in a dataclass | `ValueError: mutable default` | `field(default_factory=list)` |
| Using a class when a function would do | More code, no benefit | Start with functions. |
| Deep inheritance trees | Hard to follow | Prefer composition. |
| Expecting type hints to be enforced | Wrong types still run | Hints are documentation and tool input. |

## 9.8 Practice

1. Write a dataclass `Job` with `name: str`, `gpus: int` and `priority: int = 0`. Create two jobs and print them.
2. Add a method `needs_big_node()` that returns `True` when `gpus > 4`.
3. Make a list of three jobs and sort them by priority, highest first.
4. Why does `Cluster` use `field(default_factory=list)`?

<details>
<summary>Answers</summary>

1. ```python
   from dataclasses import dataclass

   @dataclass
   class Job:
       name: str
       gpus: int
       priority: int = 0

       def needs_big_node(self):
           return self.gpus > 4

   print(Job("train", 8), Job("eval", 1, priority=5))
   ```
2. See the method above. `Job("train", 8).needs_big_node()` is `True`.
3. ```python
   jobs = [Job("a", 1, 1), Job("b", 2, 9), Job("c", 4, 5)]
   jobs.sort(key=lambda j: j.priority, reverse=True)
   print([j.name for j in jobs])
   ```
   This prints `['b', 'c', 'a']`.
4. So every cluster gets its own new list instead of all sharing one.

</details>

## 9.9 Check yourself

1. What is `self`?
2. When does `__init__` run?
3. What does `@dataclass` generate for you?
4. What is the difference between a class and an object?
5. What does `@property` let you do?
6. Prefer "has a" or "is a" for most designs?

<details>
<summary>Answers</summary>

1. The object the method is being called on. Python passes it automatically.
2. Once, when you create an object, as in `Host(...)`.
3. `__init__`, `__repr__` and `__eq__`, based on the fields you list.
4. A class is the blueprint. An object (instance) is one thing built from it.
5. Read a calculated value like an attribute, without brackets.
6. "Has a" (composition). Use "is a" (inheritance) only for real shared behaviour.

</details>

## 9.10 What you learned

- A class bundles data (attributes) and behaviour (methods). `self` is the object itself.
- `@dataclass` removes boilerplate for record-style classes. Use `field(default_factory=...)` for lists and dicts.
- `@property` gives calculated attributes. `@classmethod` gives alternative constructors.
- Inheritance shares code. Composition (an object holding other objects) is usually better.
- Functions first, dataclasses next, inheritance last.

**Next:** Python 10 covers comprehensions, generators and a few other tools for writing compact, readable code.
