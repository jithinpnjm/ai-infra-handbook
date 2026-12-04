---
id: "ph-py-02"
title: "Classes and data classes"
sidebar_label: "2. Classes and data classes"
sidebar_position: 2
description: "Classes and dataclasses, type hints, modules, packages and virtual environments."
---

# Classes, dataclasses, typing and modules

## 3.4 Classes, dataclasses, typing and protocols

### 1. Classes and objects

![Classes and objects cheat sheet: attributes, methods, dunder methods, inheritance and MRO, composition, context managers](/img/linux-prelims/py-classes-objects.jpg)

*Figure: Classes and objects: attributes, method kinds, special methods, inheritance, composition and context managers.*

#### Class definition and instances

Someone defines one shared tag list at the top of a node class, one node appends a tag, and every node in the cluster reports it. Nothing looks wrong, which is why the bug is common.

A **class** describes a thing once; an **instance** is one concrete object built from it.

```python
class Node:
    """A compute node in the cluster."""
    cluster = "ai-prod"                      # class attribute: shared by all instances
    _count = 0

    def __init__(self, name: str, gpus: int = 8) -> None:
        self.name = name                      # instance attributes live in the instance __dict__
        self.gpus = gpus
        self._state = "unknown"               # leading underscore: "internal" by convention
        Node._count += 1

    def __repr__(self) -> str:
        return f"Node(name={self.name!r}, gpus={self.gpus})"

    def drain(self) -> None:                  # instance method: first parameter is self
        self._state = "draining"

    @property
    def state(self) -> str:                   # read-only computed attribute, accessed as node.state
        return self._state

    @state.setter
    def state(self, value: str) -> None:      # validation on assignment
        if value not in {"ready", "draining", "down", "unknown"}:
            raise ValueError(f"bad state {value!r}")
        self._state = value

    @classmethod
    def from_dict(cls, d: dict) -> "Node":    # alternative constructor; cls supports subclasses
        return cls(d["name"], d.get("gpus", 8))

    @staticmethod
    def valid_name(name: str) -> bool:        # utility namespaced in the class; no self/cls
        return name.isidentifier() or "-" in name
```

`class` is an executable statement that creates a class object (itself an instance of `type`). Calling the class creates an instance: `__new__` allocates, `__init__` initialises. `self` is only a convention. Methods are ordinary functions stored on the class; reaching one through an instance gives a **bound method** that carries the instance, so `node.drain` needs no explicit instance argument.

Four ideas explain the rest.

**1. Attribute lookup.** Every `object.attr` searches the instance (`self.__dict__`), then the class, then every superclass in `__mro__` order (bottom up, left to right), and returns the first match. A data descriptor (a `@property` or `__slots__` entry) takes precedence over the instance dictionary. If nothing is found, `__getattr__` is the fallback. A subclass overrides an attribute simply by redefining it. Assignment (`obj.attr = v`) does not climb the tree: it writes into the object's own namespace or calls a descriptor's setter. So **class attributes are shared, but assigning through an instance only shadows them**: `node.cluster = "x"` creates an instance attribute and `Node.cluster` is unchanged.

**2. Scope.** A `class` body runs in its own namespace, which becomes the class's attribute dictionary, but a class is not an enclosing scope for its methods. An unqualified name inside a method skips the class (LEGB) and resolves in enclosing functions, module globals or built-ins. Methods must use `self.attr` or `ClassName.attr`:

```python
# Learning Python's classscope3.py example:
X = 1
def nester():
    X = 2                        # enclosing function scope (E)
    class C:
        X = 3                    # class attribute C.X (not in LEGB for methods)
        def method1(self):
            print(X)             # prints 2 (from nester's E scope, NOT 3 in class C)
            print(self.X)        # prints 3 (via inheritance on self -> C.X)
```

**3. Shared mutable class attributes.** A list or dict defined at class level is shared by every instance, so mutating it through one changes all. Create per-instance mutable state in `__init__`.

**4. Name mangling.** A single leading underscore (`_name`) is only a convention for "internal". Inside a `class` body, a double leading underscore `__X` is rewritten to `_ClassName__X`. In Learning Python's `pseudoprivate.py`, `C1` sets `self.__X = 88` and `C2` sets `self.__X = 99`; `class C3(C1, C2): pass` ends up with `{'_C1__X': 88, '_C2__X': 99}`, so both survive. Mangling prevents collisions in deep hierarchies but not deliberate access (`I._C1__X` still works). Python trusts programmers: document the public API.

**Bound methods.** With `class Hack: def doit(self, message): print(message)`, `meth = inst.doit` is a bound method holding the instance (`meth.__self__ is inst`) and the function (`meth.__func__ is Hack.doit`), so `meth('bonjour')` works with `self` filled in and can be stored as a callback. Fetching `Hack.doit` through the class returns the plain function, and you pass the instance yourself: `Hack.doit(inst, 'privit')`.

**Where an assignment stores a name** decides its namespace (Learning Python ch. 29): `X = 11` at module top is a module global; `X = 22` inside a function is local; `X = 33` inside `class C:` is a class attribute `C.X` that `I.X` inherits; `self.X = 55` inside a method is an instance attribute in `I.__dict__['X']`. An instance links to its class via `I.__class__`, and `C.__bases__` holds the direct superclasses. Docstrings attach at every layer (`module.__doc__`, `func.__doc__`, `Klass.__doc__`, `Klass.method.__doc__`), and `help(module)` shows them together.

A well-built domain object combines several features. Fluent Python's `Vector2d(3, 4)` (ch. 11) shows five habits worth copying:

1. `__iter__` returns `(i for i in (self.x, self.y))`, so unpacking (`x, y = v1`) and `tuple(self)` work.
2. `__repr__` uses `"{}({!r}, {!r})".format(type(self).__name__, *self)`, so `eval(repr(v1)) == v1` and subclasses inherit the right name.
3. `__bytes__` returns `bytes([ord(self.typecode)]) + bytes(array(self.typecode, self))`, reversed by a `@classmethod frombytes(cls, octets)`: `typecode = chr(octets[0]); memv = memoryview(octets[1:]).cast(typecode); return cls(*memv)`.
4. A custom `__format__(self, fmt_spec='')` extends the format mini-language with a `'p'` suffix for polar coordinates: `format(Vector2d(1, 1), '0.5fp') == '<1.41421, 0.78540>'`.
5. Hashable and immutable: read-only `@property` getters over `self.__x`/`self.__y`, `__hash__` returning `hash((self.x, self.y))`, `__match_args__ = ('x', 'y')` for positional `match` patterns (`case Vector2d(0, 0):`), and `__slots__ = ('__x', '__y')`, which shrinks 10 million instances from 1.62 GiB to 655 MiB. `typecode = 'd'` is a class attribute read through `self.typecode`, so you can change one instance (`v1.typecode = 'f'`) or subclass (`class ShortVector2d(Vector2d): typecode = 'f'`).

A `@property` makes a method look like an attribute, so callers keep writing `node.state` while validation happens behind it. Start with plain attributes and add a property later without changing callers. Good uses: validation, derived values, lazy computation (`functools.cached_property`), read-only fields.

`__slots__` is for millions of instances. Assigning attribute names to `__slots__` reserves fixed storage per instance (via class-level descriptors), with no per-instance `__dict__` or `__weakref__`. Four inheritance rules, whose violation quietly brings the memory cost back:

1. Every class in the hierarchy must define `__slots__`. If a superclass does not, it still creates an instance `__dict__` (`class C: pass; class D(C): __slots__ = ['a']` gives `D()` a `__dict__`). A subclass adding no attributes must still declare `__slots__ = ()`.
2. Do not repeat slot names in subclasses (instances inherit the union along the MRO; repeating hides the superclass descriptor and wastes space).
3. A slot name cannot also have a class-level default (`class C: __slots__ = ['a']; a = 99` raises `ValueError`). Under multiple inheritance at most one base may have a non-empty `__slots__` (otherwise `TypeError: multiple bases have instance lay-out conflict`), so mixins should use `__slots__ = ()`.
4. Slotted instances have no `__dict__` unless `'__dict__'` is in `__slots__`, and `obj.__slots__` shows only the lowest class's list. Generic tools should use `dir(obj)` and `getattr(obj, name)`.

Keep `__init__` cheap: it runs for every object, including in every test. Avoid IO (network calls, file reads); use a factory classmethod or lazy connection. Cheap constructors are easier to test.

#### Object lifecycle and identity

`__new__` is rarely overridden (singletons, immutable types); `__init__` sets up each instance. Avoid `__del__`; for deterministic cleanup use `__enter__/__exit__`. Equality and hashing by value need explicit methods or a dataclass. `copy.copy` and `copy.deepcopy` can be customised via `__copy__` and `__deepcopy__`. `pickle` (and `__getstate__`) is unsafe for untrusted data and breaks across versions; serialise to JSON, YAML or protobuf instead.

#### Classes as factories for many objects

A module is imported once, so its names are shared; a class is a factory you define once and call many times. A class object holds default behaviour; each call creates an instance, its own namespace that can still see the class's names. Each instance holds its own data, so several versions of the same kind of thing can coexist. Closure factories can keep per-call state too, but a class makes that state explicit as attributes.

```python
class FirstClass:                       # Define a class object
    def setdata(self, value):           # Define the class's methods
        self.data = value               # self is the instance
    def display(self):
        print(self.data)                # self.data: per instance
```

Nothing exists until Python runs this statement (usually at import). Each `def` creates a function stored as a class attribute (a method); the first argument, `self`, receives the instance the call is made on.

```
>>> x = FirstClass()     # Make two instances
>>> y = FirstClass()     # Each is a new namespace
```

The parentheses matter: calling the class creates instances, giving three linked namespaces (the class and two instances).

#### Instance attributes and inherited method lookup

Instances share methods but keep their own data through a lookup chain: when an instance lacks a name, Python follows the link to its class.

```
>>> x.setdata('coding')     # Call methods: self is x
>>> y.setdata(3.14159)      # Runs: FirstClass.setdata(y, 3.14159)
>>> x.display()             # Runs: FirstClass.display(x)
coding
>>> y.display()             # self.data differs in each instance
3.14159
```

Neither instance has `setdata`; Python finds it on the class each time you write a dot expression. Assignments behave differently: `self.data` stores into the instance, not the class. Instance attributes are not declared or typed; they appear the first time you assign them, so calling `display` before `setdata` fails. Attributes can also be set from outside, even new ones:

```
>>> x.data = 'hacking'     # Can get/set attributes outside the class too
>>> x.display()
hacking
>>> x.anothername = 'apps' # Can set new attributes here too!
```

That freedom has a cost (adding data the class cannot use rarely makes sense, and attribute-access overloading can add privacy checks), but the open style saves syntax and suits simple records.

#### Attribute search climbs a class tree

Picture instances `I1` and `I2`, a class `C1` they were made from, and superclasses `C2` and `C3` above `C1`. For `I2.w`, Python checks `I2`, then `C1`, `C2`, `C3`, stopping at the first `w`; if none has it, it raises an error. A name on the instance is found without climbing, and a redefinition lower in the tree replaces the version above, which is how a class customises what it inherits. Classes higher in the tree are superclasses, lower ones subclasses. A class is a factory and holds shared behaviour; an instance holds the data that differs, like records processed by the class's programs.

Method calls add one step: `I2.w()` becomes `C3.w(I2)`, passing the instance as `self`. `pat.giveRaise()` finds `giveRaise` by inheritance and passes `pat`; `Employee.giveRaise(pat)` performs both steps by hand. (Static and class methods are covered above.)

#### Where an assignment stores an attribute

Assignments at the top level of a `class` body attach names to the class (shared by all instances and subclasses); assignments through `self` inside a method attach names to that instance:

```python
class C2: ... # Make superclass objects
class C3: ...
class C1(C2, C3): # Make and link class C1
    def setname(self, who): # Assign name: C1.setname
        self.name = who # Self is either I1 or I2
I1 = C1() # Make two instances
I2 = C1()
I1.setname('sue') # Sets I1.name to 'sue'
I2.setname('bob') # Sets I2.name to 'bob'
print(I1.name) # Prints 'sue'
```

Every object in a class tree is a namespace, so `C1.setname` is as valid as `I1.setname`.

#### The constructor: `__init__`

Reading `I1.name` before calling `setname` fails. `__init__` fills attributes when the object is built: Python calls it on every instance creation with the instance as `self` and the call's arguments after it.

```python
class C1(C2, C3):
    def __init__(self, who): # Set name when constructed
        self.name = who # Self is either I1 or I2
I1 = C1('sue') # Sets I1.name to 'sue'
I2 = C1('bob') # Sets I2.name to 'bob'
print(I1.name) # Prints 'sue'
```

Special double-underscore names run automatically for matching operations and are inherited. If a class omits one, the operation is unsupported; with no `__init__`, a class call returns an uninitialised instance.

#### Subclasses customise by inheritance

List the superclass in the class header's parentheses; the **subclass** redefines whatever it wants to change.

```python
class SecondClass(FirstClass):          # Inherits setdata
    def display(self):                  # Changes display
        print(f'Current value = "{self.data}"')
```

```
>>> z = SecondClass()
>>> z.setdata('LP6e')     # Finds setdata in FirstClass
>>> z.display()           # Finds overridden method in SecondClass
Current value = "LP6e"
```

The search stops at the first match, so `SecondClass.display` wins and `FirstClass` is untouched; existing `FirstClass` instances keep the old behaviour. You customise a component without editing its source. (Diamonds and metaclasses are in Learning Python chapters 31 and 40.)

#### Polymorphism and programming by customisation

In an employee database, most employees share rules for salary, raises, promotions and retirement, while engineers compute pay differently. A general superclass holds the defaults and a subclass overrides only what differs:

```python
class Employee: # General superclass
    def computeSalary(self): … # Common or default behaviors
    def giveRaise(self): …
    def promote(self): …
    def retire(self): …

class Engineer(Employee): # Specialized subclass
    def computeSalary(self): … # Something custom here

sue = Employee() # Default behavior
bob = Employee() # Default behavior
pat = Engineer() # Custom salary calculator

company = [sue, bob, pat] # A composite object
for emp in company:
    print(emp.computeSalary()) # Run this emp's version: default or custom
```

Each call runs the version belonging to the object's class, and the loop never checks types. That is polymorphism: code cares about what an object does, not what it is. It also hides interface differences: this function needs only objects with `read` and `write`:

```python
def processor(reader, converter, writer):
    while True:
        data = reader.read()
        if not data: break
        data = converter(data)
        writer.write(data)

class Reader:
    def other(self): … # Default behavior and tools
class FileReader(Reader):
    def read(self): … # Read from a local file
class SocketReader(Reader):
    def read(self): … # Read from a network socket
processor(FileReader(…), converter, FileWriter(…))
processor(SocketReader(…), converter, FileWriter(…))
processor(FtpReader(…), converter, JsonWriter(…))
```

Each source keeps its code in one place and the same `processor` serves files, sockets and future sources. New programs often come together by mixing superclasses that already do the work, and frameworks (database access, testing, GUI toolkits) work the same way: you write a subclass that fills in a few expected methods while tested superclasses do most of the work. Getting full reuse takes careful design; design patterns catalogue common structures.

#### Classes as records

A dictionary can hold an entity's facts but not logic; a class holds both.

```python
rec = {}
rec['name'] = 'Pat'                     # Dictionary-based record
rec['age'] = 40.5
rec['jobs'] = ['dev', 'mgr']
print(rec['name'])

class rec: pass                         # Empty namespace object
rec.name = 'Pat'                        # Class-based record
rec.age = 40.5
rec.jobs = ['dev', 'mgr']
print(rec.name)
```

An empty class works as a namespace, but you need a new class per record. Better, make instances of an empty class, one per entity; they need not share the same attribute names:

```python
class rec: pass
pers1 = rec()                           # Instance-based records
pers1.name = 'Bob'
pers1.jobs = ['dev', 'mgr']
pers1.age = 40.5

pers2 = rec()
pers2.name = 'Sue'
pers2.jobs = ['dev', 'cto']
print(pers1.name, pers2.name)           # Bob Sue
```

A class with a constructor and methods keeps every record consistent and adds logic a dictionary cannot hold:

```python
class Person:
    def __init__(self, name, jobs, age=None):   # class = data + logic
        self.name = name
        self.jobs = jobs
        self.age = age
    def info(self):
        return (self.name, self.jobs)

rec1 = Person('Bob', ['dev', 'mgr'], 40.5)  # Construction calls
rec2 = Person('Sue', ['dev', 'cto'])
print(rec1.jobs, rec2.info())
```

Named tuples fill a similar role, mapping attribute names to tuple positions.

### 3. Data class builders

![Data class builders and typing cheat sheet: namedtuple, NamedTuple, dataclass, type hints, Protocol](/img/linux-prelims/py-dataclasses-typing.jpg)

*Figure: Data class builders and typing: namedtuple, NamedTuple, dataclass, type hints, Protocol and how to choose.*

Writing the fourth `__init__`, `__repr__` and `__eq__` for the same kind of record is the moment to reach for a data class builder: a **dataclass** is a class whose boring methods Python writes from the field annotations.

| Builder | Mutable? | Typing | Validation | Notes |
|---|---|---|---|---|
| `collections.namedtuple("P", "x y")` | No (tuple) | Untyped | None | Lightweight, tuple behaviour (unpack, index, hashable) |
| `typing.NamedTuple` | No | Typed fields | None | Class syntax, defaults, methods |
| `@dataclasses.dataclass` | Yes (or `frozen=True`) | Typed annotations (not enforced) | Via `__post_init__` | Standard library; most common |
| `attrs` (`@define`) | Yes/frozen | Optional | Validators/converters | Third party; richer |
| `pydantic.BaseModel` | Yes/frozen | Enforced at runtime (coercion/validation) | Strong, with errors | External data, settings, FastAPI |
| `TypedDict` | A dict | Static only | None | Typing JSON-like dicts; no runtime class |

```python
from dataclasses import dataclass, field, asdict, replace
from typing import ClassVar

@dataclass(order=True, frozen=True, slots=True, kw_only=True)
class GpuNode:
    name: str
    rack: str
    gpus: int = 8
    tags: tuple[str, ...] = ()
    MAX_GPUS: ClassVar[int] = 16                        # class variable, not a field

    def __post_init__(self):                              # validation hook
        if not 0 < self.gpus <= self.MAX_GPUS:
            raise ValueError(f"gpus out of range: {self.gpus}")

@dataclass
class Cluster:
    name: str
    nodes: list[GpuNode] = field(default_factory=list)   # NEVER default=[]: dataclasses reject mutable defaults
    meta: dict[str, str] = field(default_factory=dict)

n = GpuNode(name="gpu01", rack="r1")
n2 = replace(n, gpus=4)                  # frozen: create modified copies
asdict(n)                                # to dict (recursive), for JSON
sorted([n2, n])                          # order=True generates comparisons from field order
```

`frozen=True` makes the node immutable (use `replace` for a modified copy); `order=True` lets `sorted` compare by field order; `Cluster` shows the right mutable default, `field(default_factory=list)`.

Options: `frozen=True` (immutable, hashable with `eq`), `order`, `slots` (3.10+), `kw_only`, `eq`, `unsafe_hash`, `repr=False`. Field options: `field(default_factory, repr=False, compare=False, init=False, metadata={...})`. `InitVar` marks init-only parameters; `dataclasses.fields(obj)` introspects. Inheritance works, but a non-default field cannot follow a default one (`kw_only` helps).

Fluent Python ch. 5 details across the three standard builders:

- **`namedtuple`:** `City = namedtuple('City', 'name country population coordinates')` uses the same memory as a plain tuple (field names live in `City._fields`). `_make(iterable)` builds an instance, `_asdict()` returns a dict for JSON, `defaults=(...)` sets defaults for the rightmost fields.
- **Annotations in three class kinds:** in a plain class (`a: int; b: float = 1.1; c = 'spam'`), `a` exists only in `__annotations__` (`DemoPlainClass.a` raises `AttributeError`). In a `typing.NamedTuple`, `a` and `b` become read-only tuple fields. In a `@dataclass`, they become mutable instance attributes set by the generated `__init__(self, a: int, b: float = 1.1) -> None`. In all three, unannotated `c = 'spam'` stays a plain class attribute.
- **`ClassVar` and `__post_init__`:** a `HackerClubMember` tracks handles shared by the class with `all_handles: ClassVar[set[str]] = set()`; `typing.ClassVar` stops `@dataclass` from making it an instance field. `__post_init__` fills `self.handle = self.name.split()[0]` when empty, raises `ValueError` if the handle is already in `cls.all_handles`, and otherwise adds it.

All three builders generate `__match_args__`, so positional patterns work: `case City(continent='Asia', name=_, country=cc):`. (The built-ins `bytes`, `dict`, `float`, `frozenset`, `int`, `list`, `set`, `str`, `tuple` match a single positional argument directly.) Martin Fowler's warning applies: a **Data Class** with no behaviour can be a code smell when logic that belongs on it is scattered across callers.

Three quiet pitfalls: annotations are not enforced (`GpuNode(name=5)` succeeds), so validate in `__post_init__` or use pydantic at boundaries; a frozen dataclass is only shallowly immutable (a list inside can change), so use tuples or frozensets; equality compares every field by default, so use `compare=False` for frequently changing fields.

### 8. Common mistakes

- Mutable class attributes and mutable default arguments, including forgetting `default_factory` in a dataclass.
- Deep inheritance hierarchies; inconsistent `super().__init__` calls breaking cooperative inheritance; overriding methods with different signatures.
- Classes as namespaces for functions (use a module) or as singletons (use module-level objects).
- Assuming type hints enforce anything at runtime; scattering `Any` and unchecked `# type: ignore`.
- Validating the same data repeatedly, or never. Validate at the boundary.
- Exposing mutable internals (returning the internal list); return copies or tuples.
- Operator overloading with surprising semantics; `__eq__` without `__hash__`.
- IO in `__init__`, or swallowing exceptions in constructors and leaving half-initialised objects.
- Pickling untrusted data; relying on `__del__`.
- Storing secrets in attributes that `repr` shows; use `SecretStr`.

### 9. Interview angles

- "What is the difference between a class attribute and an instance attribute? What bug can class-level lists cause?"
- "Explain MRO and `super()`. What is C3 linearization? Resolve this diamond."
- "Composition versus inheritance: give examples where you chose each."
- "ABC versus Protocol?"
- "Dataclass versus namedtuple versus pydantic versus a plain class?"
- "Do type hints affect runtime? How do you enforce them in CI?"
- "How would you design a multi-cloud provisioning tool in Python?" A good answer covers an interface, a factory, injected clients, typed models, errors and tests.
- "What does `@property` give you? How does `@classmethod` differ from `@staticmethod`?"
- "What is `__slots__` and when would you use it?"
- "How do you make a class hashable and sortable correctly?"

### Checkpoint questions (20)

<details>
<summary>1. How does `object.attr` inheritance search work, why is `class` NOT an enclosing scope in LEGB (`classscope3.py`), and how do bound methods work?</summary>

`object.attr` checks `self.__dict__`, then `self.__class__.__dict__`, then each superclass in `__mro__` order (bottom to top, left to right). Data descriptors (`@property`, `__slots__`) on the class take precedence over `self.__dict__`. Assignment (`obj.attr = val`) writes straight to `obj.__dict__`, shadowing any class attribute of the same name.

LEGB skips the class body: inside a method, `print(X)` looks in the Local scope, the Enclosing `def` functions (`nester`'s `X = 2`), the module Global (`X = 1`), then Built-ins, never the enclosing `class C` with `X = 3`. A method must write `self.X` or `C.X`.

`inst.doit` is a bound method holding `inst` as `__self__` and `Class.doit` as `__func__`, callable as `meth(arg)` without passing `self`.
</details>

<details>
<summary>2. What is the difference between a class attribute and an instance attribute, and what happens when a class attribute is a mutable list?</summary>

A class attribute (`cluster = "ai-prod"`) is stored once in `Node.__dict__` and shared by all instances; an instance attribute (`self.name = name`) lives in each instance's `__dict__`. Assigning `node.cluster = "x"` creates a new key in `node.__dict__` and leaves `Node.cluster` unchanged.

With `shared = []` on the class, `x.shared.append('hack')` changes the one list all instances share, so `y.shared` also shows `['hack']`. Create per-instance collections in `__init__` (`self.perobj = []`).
</details>

<details>
<summary>3. Contrast `@property`, `@classmethod` and `@staticmethod`, and show how `Vector2d.frombytes` uses `@classmethod`.</summary>

- **`@property`:** a getter as a computed, read-only attribute (`node.state`, `v.x`); add `@state.setter` later to validate assignment, so a class can start with plain attributes without breaking callers.
- **`@classmethod`:** receives the class as `cls` (`def from_dict(cls, d):`, `def frombytes(cls, octets): return cls(*memv)`), so alternative constructors build the exact subclass: `ShortVector2d.frombytes(...)` returns a `ShortVector2d`. It can also keep a per-class counter.
- **`@staticmethod`:** receives neither `self` nor `cls`; a plain function namespaced in the class.
</details>

<details>
<summary>4. What does `__slots__` do, how much memory does it save on `Vector2d`, and what are its four inheritance rules?</summary>

`__slots__ = ('__x', '__y')` replaces each instance's `__dict__` hash table with a compact fixed array managed by class descriptors; 10 million `Vector2d` instances shrink from 1.62 GiB to 655 MiB. Rules:
1. Every class in the hierarchy must define `__slots__` (use `__slots__ = ()` if adding no fields); otherwise instances still get a `__dict__`.
2. Never repeat a superclass slot name in a subclass.
3. A slot name cannot have a same-named class default (`ValueError`); with multiple inheritance at most one base may have non-empty `__slots__` (else `TypeError: multiple bases have instance lay-out conflict`).
4. Slotted instances have no `__dict__` (and no weakref support unless `'__weakref__'` is listed), so generic tools use `dir(obj)` and `getattr(obj, name)`.
</details>

<details>
<summary>5. How does pseudoprivate name mangling (`__X`) work, and why is it used?</summary>

Inside a `class`, an identifier with two leading underscores and at most one trailing underscore (`self.__X`, `def __method(self):`) is rewritten to `_ClassName__X`. `C1` stores `_C1__X` and `C2` stores `_C2__X`, so in `class C3(C1, C2)` the object holds `{'_C1__X': 88, '_C2__X': 99}` with no collision (likewise `self.__x` in `Vector2d`). It guards against accidental subclass collisions; it is not security, since deliberate access still works.
</details>

<details>
<summary>6. How does C3 MRO linearise diamond hierarchies, and what are the three rules for cooperative `super()`?</summary>

C3 builds `Class.__mro__` so that subclasses come before superclasses, multiple bases keep the left-to-right order of the `class` header, and a common diamond ancestor appears once, at its last visit. For `class D(B, C)` with `B(A)` and `C(A)`: `(D, B, C, A, object)`.

`super().method()` delegates to the next class after the current one in `self.__class__.__mro__`. This works only if (1) every class in the chain calls `super().method()`, (2) the last class before `object` defines `method()` without calling `super()` (for `__init__`, `object.__init__` is the anchor), and (3) every class accepts compatible arguments.
</details>

<details>
<summary>7. What are the four subclass interface patterns in `specialize.py`, and how do mixins (`AttrDisplay`, `UpperCaseMixin`) work?</summary>

- **`Inheritor`:** inherits `Super.method` unchanged.
- **`Replacer`:** overrides `method` completely.
- **`Extender`:** overrides `method` and calls `Super.method` to add to it (as `Manager.giveRaise` does).
- **`Provider`:** implements the abstract `action()` that `Super.delegate()` calls.

A mixin (`AttrDisplay`, `ListInstance`, `UpperCaseMixin`) adds one independent capability through multiple inheritance and is not meant to stand alone. List it before the base class (`class UpperDict(UpperCaseMixin, collections.UserDict):`) so its methods come first in `__mro__`; it forwards work with `super()`.
</details>

<details>
<summary>8. Why should infrastructure code favour composition and dependency injection over deep inheritance?</summary>

Inheritance ("is-a") couples each subclass to its parent's implementation, making deep hierarchies fragile. Composition ("has-a") holds collaborators as attributes and delegates (`RedfishClient(session, retry_policy, logger)`, `PizzaShop` containing `Chef`, `Server`, `Oven`, `Processor(reader, writer)`). Dependency injection passes them into `__init__`, so tests inject an in-memory `FakeCompute` or fake HTTP session with no monkey-patching or network I/O.
</details>

<details>
<summary>9. Compare duck typing, goose typing (`abc.ABC`), static nominal typing and static duck typing (`typing.Protocol`).</summary>

1. **Duck typing (runtime):** call methods (`obj.write(data)`) with no type checks.
2. **Goose typing (`abc.ABC`, runtime):** inherit from an ABC (`Tombola`, `Provider(ABC)` with `@abstractmethod`) or register a virtual subclass (`Tombola.register(TomboList)`); abstract methods are enforced at instantiation and `isinstance(x, collections.abc.Sequence)` works.
3. **Static nominal typing (`mypy`, `pyright`):** the checker verifies explicit class and ABC inheritance from annotations before the code runs.
4. **Static duck typing (`typing.Protocol`, PEP 544):** a structural interface (`class Sink(Protocol): def write(self, data: bytes) -> int: ...`); any class with matching methods satisfies it statically, and at runtime if `@runtime_checkable`, without inheriting.
</details>

<details>
<summary>10. Compare `namedtuple`, `typing.NamedTuple`, `@dataclass`, `TypedDict` and `pydantic.BaseModel`.</summary>

- **`namedtuple` / `NamedTuple`:** immutable tuple subclasses with tuple memory, unpackable and hashable, with `_asdict()` and `_fields`; `NamedTuple` adds annotations and class syntax.
- **`@dataclass`:** generates `__init__`, `__repr__`, `__eq__`; options `order`, `frozen`, `slots`, `kw_only`, plus `replace()` and `asdict()`; mutable defaults via `field(default_factory=list)`, class-level values via `ClassVar`, checks in `__post_init__`; no runtime type enforcement.
- **`TypedDict`:** static hints for plain dicts (`BookDict`); no runtime overhead or validation.
- **`pydantic.BaseModel`:** enforces and coerces types at runtime; `extra="forbid"`, `@field_validator`, `SecretStr`, `BaseSettings`, JSON Schema generation.
</details>

<details>
<summary>11. How do `a: int; b: float = 1.1; c = 'spam'` behave in a plain class, `typing.NamedTuple` and `@dataclass`?</summary>

- **Plain class:** `a` exists only in `__annotations__` (`DemoPlainClass.a` raises `AttributeError`); `b = 1.1` and `c = 'spam'` are ordinary class attributes.
- **`NamedTuple`:** `a` and `b` become read-only tuple element descriptors (`_tuplegetter`), `b` defaulting to `1.1`; `c` stays a class attribute.
- **`@dataclass`:** `a` and `b` become instance attributes set by `__init__(self, a: int, b: float = 1.1)`; `DemoDataClass.a` is not a class attribute, `DemoDataClass.b` holds the default; `c` stays a class attribute.
</details>

<details>
<summary>12. How do Pydantic `BaseModel`, `model_config = {"extra": "forbid", "frozen": True}`, `@field_validator`, `SecretStr` and `BaseSettings` protect infrastructure boundaries?</summary>

At boundaries (YAML/JSON config, REST APIs, environment variables), `NodeSpec.model_validate(data)` turns untrusted dicts into known-valid objects.
- **`extra="forbid"`** rejects unknown keys at once (a misspelt `timout: 30` would otherwise be silently ignored).
- **`Field(ge=1, le=16, pattern=...)` with `@field_validator`** enforces per-field rules at construction; failures raise a structured `ValidationError` (`e.errors()`).
- **`SecretStr`** masks credentials as `'**********'` in `repr()`, `str()` and logs; the value appears only via `.get_secret_value()`.
- **`BaseSettings`** loads and validates environment variables (`env_prefix="MYOPS_"`) and `.env` files.
</details>

<details>
<summary>13. Why should parameters be annotated `Mapping` or `Sequence`/`Iterable` while returns are concrete `list` or `dict`?</summary>

A parameter like `color_map: Mapping[str, int]`, `items: Iterable[str]`, or `Sequence[str]` (when you need `len()` or indexing) lets callers pass a `dict`, `defaultdict`, `ChainMap`, `UserDict`, `tuple`, `set` or generator without converting. A concrete return type (`-> list[str]`, `-> dict[str, int]`) gives callers that container's full API.
</details>

<details>
<summary>14. What is the difference between `Any` and `object` in type hints?</summary>

- **`Any`** is the gradual-typing escape hatch: both a subtype and supertype of **every** type. Values typed `Any` (like the result of `json.loads()`) or calls on them (`x.foo()`) are not checked at all.
- **`object`** is the root of the hierarchy: every type is its subtype, so `x: object` accepts any value, but the checker rejects any operation `object` does not define (`x + 1`, `x.upper()`) until you narrow with `isinstance(x, ...)`.
</details>

<details>
<summary>15. Explain invariance, covariance and contravariance with examples.</summary>

Given `OrangeJuice <: Juice <: Beverage` (or `Biodegradable <: Refuse`):
- **Invariant** (`TypeVar('T')`, mutable containers like `list[T]`): neither `list[OrangeJuice]` nor `list[Beverage]` is a subtype of `list[Juice]`, because a function taking `list[Juice]` could append CranberryJuice to a `list[OrangeJuice]`.
- **Covariant** (`T_co`, read-only producers like `Sequence[T_co]`, `Iterator[T_co]`): same direction; `Sequence[OrangeJuice]` is a subtype of `Sequence[Juice]`.
- **Contravariant** (`T_contra`, write-only consumers like `TrashCan[T_contra]`): opposite direction; `TrashCan[Refuse]` is a subtype of `TrashCan[Biodegradable]`, since a general refuse bin safely accepts biodegradable waste.
- **`Callable[[ParamType], ReturnType]`** is contravariant in `ParamType` and covariant in `ReturnType`, so `Callable[[float], int]` is a subtype of `Callable[[int], float]`.
</details>

<details>
<summary>16. How do bounded `TypeVar`, `@overload`, `TYPE_CHECKING` and `from __future__ import annotations` work?</summary>

- **Bounded `TypeVar`:** with `LT = TypeVar("LT", bound=SupportsLessThan)`, `def top(series: Iterable[LT], length: int) -> list[LT]:` requires elements to support `<` (as `sorted()` does) and guarantees the returned list has the same element type.
- **`@overload`:** several type-level signatures for one function (return `T` when `default` is omitted, `T | U` when `default: U` is passed); one runtime implementation follows.
- **`if TYPE_CHECKING:`** is `False` at runtime and `True` during static analysis, avoiding circular imports and import cost for annotation-only types. `from __future__ import annotations` stores annotations as strings, so forward references like `-> Node` work unquoted.
</details>

<details>
<summary>17. In Fluent Python's N-dimensional `Vector`, how do slice-aware `__getitem__`, `operator.index`, dynamic `__getattr__`/`__setattr__` and XOR `__hash__` work?</summary>

- **Slice-aware `__getitem__`:** if `isinstance(key, slice)`, return `type(self)(self._components[key])`; otherwise convert with **`operator.index(key)`** (calls `__index__()`, rejecting floats and tuples) and return the element.
- **Dynamic `x`, `y`, `z`, `t`:** `__getattr__` looks up `name` in `__match_args__ = ('x', 'y', 'z', 't')` and returns `self._components[pos]`; **`__setattr__` blocks assignment to single lowercase letters** (`AttributeError`), so `v.x = 10` cannot silently create a shadowing instance attribute.
- **XOR `__hash__`:** `functools.reduce(operator.xor, (hash(x) for x in self), 0)` combines all element hashes in O(1) extra space.
</details>

<details>
<summary>18. Trace the dispatch for `a + b` (`__add__`/`__radd__`), `@` (`__matmul__`), in-place `+=` (`__iadd__`) and `@functools.total_ordering`.</summary>

- **`a + b`, `a @ b`:** Python calls `type(a).__add__(a, b)`. If it is missing, or returns **`NotImplemented`** and the types differ, it calls `type(b).__radd__(b, a)`; if both return `NotImplemented`, `TypeError`. For `==`/`!=` it falls back to comparing `id(a)` with `id(b)`.
- **`a += b`:** if `a` defines `__iadd__`, Python calls it; it changes `a` in place and **must return `self`**. Without it, `a += b` becomes `a = a + b` (rebinding).
- **`@functools.total_ordering`:** given `__eq__` and one ordering method such as `__lt__`, generates `__le__`, `__gt__`, `__ge__`.
</details>

<details>
<summary>19. Why does `SkipObject('abcdef')` support nested `for` loops while a single-class iterator (`def __iter__(self): return self`) fails?</summary>

A class returning `self` from `__iter__` with its cursor (`self.offset`) on the instance has one cursor, so an outer and an inner loop advance the same `self.offset` and the first pass exhausts it. `SkipObject.__iter__` returns a fresh iterator on each `iter(skipper)` call (a new `SkipIterator(self.wrapped)` or a generator, `while offset < len(self.wrapped): yield ...`), so each loop has its own `offset` and all 9 pairs from `'aa'` to `'ee'` come out.
</details>

<details>
<summary>20. Explain "Functional Core, Imperative Shell" and how `StrEnum`, Protocols and frozen dataclasses work together.</summary>

Model cluster state as immutable value objects: `@dataclass(frozen=True, slots=True) class Instance` with `class State(StrEnum): PENDING = "pending"; RUNNING = "running"; STOPPED = "stopped"`. Keep decision logic in pure functions that do no network or disk I/O, and put side effects behind small `typing.Protocol` interfaces (`class Compute(Protocol):`).

Unit tests pass a five-line in-memory `FakeCompute` that satisfies the Protocol without inheriting from it, so every reconciliation branch is tested quickly and deterministically without cloud APIs.
</details>
