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

#### Class definition and instances

Suppose someone defines one shared tag list at the top of a node class, and a single node appends a tag to it. Overnight every node in the cluster reports that tag, including the nodes nobody touched. Nothing in the code looks wrong, and that is what makes this bug so common.

Most infrastructure tools start by modelling one real thing, such as a compute node. A **class** is the place where you describe that thing once. An **instance** is one concrete object built from that description. The example below shows the parts a class can hold, and each part has its own job.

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

The `class` keyword is not a declaration. It is an executable statement, and when Python runs it, it creates a class object. That class object is itself an instance of `type`. Calling the class creates an instance: `__new__` allocates the new object, and `__init__` initializes it.

The name `self` is only a convention for the instance, though every Python programmer follows it. Methods are ordinary functions stored on the class. When you reach one through an instance, Python turns it into a bound method. So `node.drain` is a bound method object that carries `node` along with it, so the caller never passes the instance.

Four ideas explain the rest of this code, and each one is worth a minute of your time.

The first is how Python finds an attribute. Every dot expression, such as `object.attr`, starts a search. Python looks first in the instance, through `self.__dict__`. Next it looks in the class, through `self.__class__`. Then it looks in every superclass above that class, from the bottom of the tree upward and from left to right, in the order given by `self.__class__.__mro__`. It returns the first `attr` it finds. A data descriptor, such as a `@property` or a `__slots__` entry on the class, takes precedence over the instance dictionary. If the search finds nothing, Python calls `__getattr__` as a fallback.

Because lower definitions are found first, a subclass overrides a superclass attribute just by defining it again. Assignment works differently. When you write `obj.attr = v`, Python does not climb the tree. It writes directly into the target object's namespace, or it calls a data descriptor's setter.

Keep one rule in mind for the rest of the chapter. **Class attributes are shared, but assigning through an instance only shadows them.** For example, `node.cluster = "x"` creates an instance attribute on `node`, and `Node.cluster` stays the same.

The second idea concerns scope. A `class` body runs in its own local namespace, and that namespace becomes the class's attribute dictionary. However, a class is not an enclosing scope for the methods inside it. Under the LEGB rule (Local, Enclosing, Global, Built-in), an unqualified name inside a method skips the class entirely. It resolves in enclosing `def` functions, the module's global scope or the built-ins. Methods must therefore reach class attributes through `self.attr` or `ClassName.attr`. The example below is the book's `classscope3.py`:

```python
# In the book's classscope3.py example:
X = 1
def nester():
    X = 2                        # enclosing function scope (E)
    class C:
        X = 3                    # class attribute C.X (not in LEGB for methods)
        def method1(self):
            print(X)             # prints 2 (from nester's E scope, NOT 3 in class C)
            print(self.X)        # prints 3 (via inheritance on self -> C.X)
```

In `method1`, `print(X)` prints 2 because the method finds `X` in `nester`'s scope. The class attribute with the value 3 is invisible to that lookup. `print(self.X)` prints 3, because the lookup goes through `self` and the inheritance search reaches `C.X`. A class body holds names, but it is not a place a method can see.

The third idea is the one from the opening. A list or dict defined at class level is shared by every instance, so changing it through one instance changes it for all of them. That is a common source of bugs, and a quiet one, because the code looks perfectly reasonable. Create per-instance mutable state in `__init__` instead.

The fourth idea is name mangling, which is Python's way of avoiding accidental collisions between subclasses. Mangled names take the form `_Class__name` and `_Class__x`. A single leading underscore, as in `_name`, is only a convention that marks an attribute as internal. A double leading underscore, as in `__X`, does more. Inside a `class` body, the compiler rewrites `__X` to `_ClassName__X`.

This is the Learning Python Chapter 31 example, `pseudoprivate.py`. The class `C1` sets `self.__X = 88` in `meth1`, and the class `C2` sets `self.__X = 99` in `metha`. When `class C3(C1, C2): pass` combines them, the object's dictionary holds `{'_C1__X': 88, '_C2__X': 99}`. Both values survive because the names differ. Mangling prevents collisions in deep hierarchies, but it does not prevent deliberate access. `I._C1__X` is still readable, much as Java `private` fields can be read through `setAccessible(True)` reflection. Python trusts programmers, so you document the public API and leave the rest to convention.

Bound methods come from the same model. Take `class Hack: def doit(self, message): print(message)`. Fetching `meth = inst.doit` returns a bound method object. That object holds the instance, which `meth.__self__ is inst` confirms, and the function, which `meth.__func__ is Hack.doit` confirms. So `meth('bonjour')` works like a plain function with `self` already filled in. You can store it in a callback list or pass it around. Fetching `Hack.doit` through the class returns the plain function instead. You then have to pass the instance yourself, as in `Hack.doit(inst, 'privit')`.

Where you assign a name decides which namespace holds it. This is the Learning Python Chapter 29 example, with `manynames.py` and `docstr.py`. `X = 11` at the top of a module creates a module global, `manynames.X`. `X = 22` inside a function `g()` is local to that call. `X = 33` inside `class C:` becomes a class attribute, `C.X`, which `I.X` inherits. `self.X = 55` inside `def m(self):` creates an instance attribute in `I.__dict__['X']`. The instance links to its class through `I.__class__`, and `C.__bases__` holds the direct superclasses. Docstrings attach at every layer, as `module.__doc__`, `func.__doc__`, `Klass.__doc__` and `Klass.method.__doc__`, and `help(module)` shows them together.

A well-built domain object combines several features. The Fluent Python Chapter 11 example, `Vector2d(3, 4)` (`Examples 11-1` to `11-19`), is modeled in `code/part03/python_classes_typing_protocols.py`. It shows five habits worth copying:

1. `__iter__` returns `(i for i in (self.x, self.y))`, so tuple unpacking such as `x, y = v1` and `tuple(self)` work automatically.
2. `__repr__` uses `"{}({!r}, {!r})".format(type(self).__name__, *self)`. That makes `eval(repr(v1)) == v1` hold, and subclasses inherit the right class name without hardcoding `'Vector2d'`.
3. `__bytes__` returns `bytes([ord(self.typecode)]) + bytes(array(self.typecode, self))`. The `@classmethod` alternative constructor `frombytes(cls, octets)` reverses it with `typecode = chr(octets[0]); memv = memoryview(octets[1:]).cast(typecode); return cls(*memv)`.
4. A custom `__format__(self, fmt_spec='')` extends the Format Specification Mini-Language with a `'p'` suffix for polar coordinates `<r, theta>`. So `format(Vector2d(1, 1), '0.5fp') == '<1.41421, 0.78540>'`.
5. The object is hashable and immutable. Read-only `@property` getters are backed by `self.__x` and `self.__y`, and `def __hash__(self): return hash((self.x, self.y))` supplies the hash. `__match_args__ = ('x', 'y')` allows positional `match` patterns such as `case Vector2d(0, 0):`. The `__slots__ = ('__x', '__y')` declaration shrinks 10 million `Vector2d` instances in `mem_test.py` from 1.62 GiB to 655 MiB. Because `typecode = 'd'` (an 8-byte IEEE 754 float) is a class attribute read through `self.typecode`, you can change one instance with `v1.typecode = 'f'`, or subclass with `class ShortVector2d(Vector2d): typecode = 'f'` (a 4-byte float).

A `@property` makes a method look like an attribute, so callers keep writing `node.state` while validation happens behind the name. Start with plain attributes, and add a property later without changing the callers. Properties suit validation, derived values, lazy computation through `functools.cached_property`, and read-only fields.

`__slots__` is the feature to reach for when millions of instances exist. Assigning a sequence of attribute names to `__slots__` reserves fixed storage for each instance. Class-level descriptors manage that storage, so no per-instance `__dict__` is allocated, and no `__weakref__` either. The saving comes with strict inheritance rules, and breaking them quietly brings the memory cost back. There are four rules:

1. Every class in the hierarchy must define `__slots__`. If a subclass defines it but its superclass does not, the superclass still creates an instance `__dict__` on every object. For example, `class C: pass; class D(C): __slots__ = ['a']` still gives `D()` an instance `__dict__`. A subclass that adds no new attributes must still declare `__slots__ = ()`.
2. Do not repeat slot names in subclasses. Instances inherit the union of all `__slots__` along the MRO. Repeating a superclass slot name hides the superclass slot descriptor and wastes space.
3. A slot name cannot also have a class-level default of the same name. `class C: __slots__ = ['a']; a = 99` raises `ValueError: 'a' in __slots__ conflicts with class variable`. Under multiple inheritance, at most one base may have a non-empty `__slots__`. Mixing two such classes raises `TypeError: multiple bases have instance lay-out conflict`, so mixins should use `__slots__ = ()`.
4. Slotted instances have no `__dict__`, unless `'__dict__'` is listed in `__slots__`. Also, `obj.__slots__` shows only the lowest class's list, not the union across superclasses. Generic tools should therefore use `dir(obj)` and `getattr(obj, name)` instead of indexing `obj.__dict__`.

Keep `__init__` cheap. A constructor runs every time an object appears, including in every test, so heavy work there is paid over and over. Avoid IO such as network calls or file reads, when you can. Use an explicit factory classmethod or a lazy connection instead. Objects that are cheap to construct are also easier to test.

#### Object lifecycle and identity

`__new__` is rarely overridden, though it is used for singletons and immutable types. `__init__` sets up each instance, and it is where most classes do their work. Avoid `__del__`. For deterministic cleanup, use `__enter__/__exit__`. Equality and hashing by value need explicit methods, or you can get them from dataclasses. `copy.copy(obj)` and `copy.deepcopy(obj)` can be customized through `__copy__` and `__deepcopy__`. Be careful with pickling. The `pickle` module, along with `__getstate__`, is unsafe for untrusted data and breaks easily across versions. Serialize to JSON, YAML or protobuf instead.

#### Classes as factories for many objects

Suppose one script tracks a dozen GPU nodes, and each node needs its own name and its own state. A module cannot do this alone. Python imports one copy of a module, so every name inside it is shared. A class solves that problem by acting as a factory. You define the shape once, then call it as many times as you need.

Python's class model has two kinds of objects. A class object holds default behavior, and a `class` statement creates it. An instance object is what your program actually works with. You get one by calling the class like a function. Each call makes a new instance, and each instance is its own namespace that can still see the names on its class.

Modules and classes differ here. Only one copy of each module lives in a program, and `reload` updates that single shared object. Each instance of a class holds its own data, so several versions of the same kind of thing can exist at once. Closure factory functions from Learning Python Chapter 17 can keep per-call state too. A class makes that state explicit, as attributes instead of hidden scope references.

Here is a small class to see this in action:

```python
class FirstClass:                       # Define a class object
    def setdata(self, value):           # Define the class's methods
        self.data = value               # self is the instance
    def display(self):
        print(self.data)                # self.data: per instance
```

Nothing exists until Python reaches and runs this statement. Usually that happens when the module file is imported. Each `def` inside the class creates a function and stores it as an attribute of the class. Functions defined this way are called methods. The first argument, named `self` by convention, receives the instance that the call is made on.

```
>>> x = FirstClass()     # Make two instances
>>> y = FirstClass()     # Each is a new namespace
```

The parentheses matter. Calling the class creates two instances, so you now have three linked namespaces: the class and its two instances. Both `x` and `y` are `FirstClass` objects, so each one inherits the names attached to the class.

#### Instance attributes and inherited method lookup

The next problem is sharing behavior while keeping data separate. Every instance should have the same `setdata` and `display` methods, but each should remember its own value. Python handles this with a lookup chain. When you ask an instance for a name it does not have, Python follows the link to its class.

```
>>> x.setdata('coding')     # Call methods: self is x
>>> y.setdata(3.14159)      # Runs: FirstClass.setdata(y, 3.14159)
```

Neither `x` nor `y` has a `setdata` attribute of its own. Python checks the instance first, then follows the link to the class. The lookup happens each time you write a dot expression, and it only walks through linked objects. Assignments behave differently. Inside `setdata`, `self.data` stores the value in the instance, not in the class.

```
>>> x.display()     # Runs: FirstClass.display(x)
coding
>>> y.display()     # self.data differs in each instance
3.14159
```

The `display` name is the same in both instances because it comes from the class. The `data` value differs because each instance stores its own copy. Instance attributes are not declared ahead of time, and they carry no type. An attribute appears the first time you assign it. If you call `display` before `setdata`, Python raises an undefined name error, since `data` does not exist yet.

Attributes can also change from outside the class. You can set `x.data` directly, and you can even add a brand new attribute to one instance:

```
>>> x.data = 'hacking'     # Can get/set attributes outside the class too
>>> x.display()
hacking
>>> x.anothername = 'apps' # Can set new attributes here too!
```

This freedom has a cost. Adding data that the class cannot use usually does not make sense. Learning Python Chapters 30 and 39 show how attribute-access overloading can add privacy checks. Still, the open style saves syntax, and it suits simple data records well.

#### Attribute search climbs a class tree

Every dot expression starts a search through a tree of linked objects. Picture a tree with two instances, `I1` and `I2`, a class `C1` that both were made from, and two superclasses, `C2` and `C3`, above `C1`. Each object carries its own names. When you ask for `I2.w`, Python checks `I2`, then `C1`, then `C2`, then `C3`. It stops at the first `w` it finds. If no object in the tree has the name, Python raises an error.

In this tree, only `C3` defines `w`. So `I2.w` resolves to `C3.w`, and `I2` inherits `w` from `C3`. Other lookups take shorter paths. Both instances find `x` in `C1` and stop there, because `C1` sits lower in the tree and redefines `x`. A name stored on the instance itself, such as `I2.name`, is found without any climbing.

Classes higher in a tree are superclasses, and classes lower down are subclasses. The two words describe both a position and a role. A superclass provides behavior that all of its subclasses share. Because lookups start at the bottom, a redefinition lower in the tree replaces the version above it. That replacement is how a class customizes what it inherits.

Python makes this literal. The classes and instances are real linked objects, and Python climbs those links each time you write `object.attribute`. A class acts as a factory for instances and holds shared behavior. An instance holds data that differs from one object to the next. In that sense, instances are like records, and classes are the programs that process them.

Method calls follow the same tree with one extra step. When `I2.w` is a function and you write `I2.w()`, Python turns the call into `C3.w(I2)`. The instance becomes the first argument, which the method receives as `self`. Every method call therefore has a subject object. Calling `pat.giveRaise()` first finds `giveRaise` by inheritance, then passes `pat` to it. Writing `Employee.giveRaise(pat)` performs both steps by hand. This is the default case, and Python also has static and class methods, which are covered later.

#### Where an assignment stores an attribute

Attributes appear the first time you assign them. The place where the assignment runs decides which object gets the name. Assignments at the top level of a `class` body attach names to the class, so every instance and subclass shares them. Assignments through `self` inside a method attach names to the instance being processed.

In the next example, `setname` is defined inside the class. A `def` in a class assigns a name to the class, so every instance inherits `setname`. Inside the method, `self` is whichever instance made the call, so each instance stores its own name:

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

Every object in a class tree is a namespace, so you can read or set any attribute by its full path. `C1.setname` is as valid as `I1.setname`, as long as the names `C1` and `I1` are in scope.

#### The constructor: `__init__`

Calling `setname` after you create an instance is easy to forget. If you read `I1.name` before that call, Python raises an undefined name error. A constructor solves this by filling in the attribute when the object is built.

Python calls a method named `__init__` each time it creates an instance from a class. The new instance arrives in `self`, and any values in the class call's parentheses go to the arguments after `self`:

```python
class C2: ... # Make superclass objects
class C3: ...
class C1(C2, C3):
    def __init__(self, who): # Set name when constructed
        self.name = who # Self is either I1 or I2
I1 = C1('sue') # Sets I1.name to 'sue'
I2 = C1('bob') # Sets I2.name to 'bob'
print(I1.name) # Prints 'sue'
```

Special names such as `__init__` start and end with double underscores, so they stand apart from your own names. Python runs them automatically when a matching operation appears, and inheritance passes them down to subclasses. If a class omits one, the matching operation is not supported. If a class has no `__init__`, a class call still returns an instance, but Python does not initialize it.

#### Subclasses customize by inheritance

Sometimes you want a slightly different version of a class without editing the original. Python lets one class inherit from another. You list the superclass in parentheses in the new class header. The new class is the **subclass**, and it can redefine any name it wants to change. The class it builds on is the **superclass**.

```python
class SecondClass(FirstClass):          # Inherits setdata
    def display(self):                  # Changes display
        print(f'Current value = "{self.data}"')
```

The subclass defines `display` with a new format. Python searches from the instance up to the subclass, then to the superclass, and it stops at the first match. Because `SecondClass` defines `display` first, its version wins, and `FirstClass` never learns about the change. The book calls replacing an inherited name overloading.

`SecondClass` still uses the `setdata` method from `FirstClass` without any change:

```
>>> z = SecondClass()
>>> z.setdata('LP6e')     # Finds setdata in FirstClass
>>> z.display()           # Finds overridden method in SecondClass
Current value = "LP6e"
```

The change stays outside `FirstClass`. Older instances keep their old behavior, so `x.display()` still prints the earlier message. This is why subclassing supports reuse so well. You customize a component without touching its source. Python's full inheritance rules include diamond patterns and metaclasses, which Learning Python covers in Chapters 31 and 40. For everyday application code, the instance and class view is enough.

#### Polymorphism and programming by customization

Suppose you build an employee database. Most employees follow the same rules for salary, raises, promotions and retirement. Engineers compute their pay differently, and every other rule still applies to them. You do not want to copy the shared rules for every job type.

Start with a general superclass that holds the default behavior. The bodies are placeholders here:

```python
class Employee: # General superclass
    def computeSalary(self): … # Common or default behaviors
    def giveRaise(self): …
    def promote(self): …
    def retire(self): …
```

Then write a subclass that changes only the method that differs:

```python
class Engineer(Employee): # Specialized subclass
    def computeSalary(self): … # Something custom here
```

Because `computeSalary` in `Engineer` sits lower in the tree, it overrides the version in `Employee`. The other methods pass through unchanged. You then make instances of the class that matches each real employee:

```python
sue = Employee() # Default behavior
bob = Employee() # Default behavior
pat = Engineer() # Custom salary calculator
```

You can make an instance from any class in the tree, not only from the bottom. The class you call decides where the search begins, and so which version of each method runs.

Put the three objects in one list and loop over them:

```python
company = [sue, bob, pat] # A composite object
for emp in company:
    print(emp.computeSalary()) # Run this emp's version: default or custom
```

Each `computeSalary` call runs the version that belongs to that object's class. The loop never checks what each object is. This is polymorphism: the meaning of an operation depends on the object it runs on. Code should care about what an object does, not what it is.

Polymorphism also hides differences in interfaces. Consider a function that copies data from a reader to a writer. It only needs objects with `read` and `write` methods, and it does not care how those methods work:

```python
def processor(reader, converter, writer):
    while True:
        data = reader.read()
        if not data: break
        data = converter(data)
        writer.write(data)
```

You then pass in subclasses that implement `read` and `write` for each data source:

```python
class Reader:
    def other(self): … # Default behavior and tools
class FileReader(Reader):
    def read(self): … # Read from a local file
class SocketReader(Reader):
    def read(self): … # Read from a network socket
…and others…
processor(FileReader(…), converter, FileWriter(…))
processor(SocketReader(…), converter, FileWriter(…))
processor(FtpReader(…), converter, JsonWriter(…))
```

Each source keeps its `read` and `write` code in one place. You can change that code without affecting the callers, and the same `processor` function works for files, sockets and any future source.

After you work this way, a new program often comes together from existing parts. Most of the job is mixing superclasses that already do the required work. An `Employee` or `Reader` class written for one program can serve another program with no changes, so you get its code for free.

Whole collections of superclasses, called frameworks, cover common jobs such as database access, testing and GUI toolkits. With a framework, you often write one subclass that fills in a few expected methods. The framework's classes higher in the tree do most of the work. This style means combining and specializing code that is already tested.

Getting there takes time. Object-oriented work also needs careful design to get the full reuse benefit. Programmers catalog common structures as design patterns, which help with those design choices. The Python syntax itself is simple, so it should not be the hard part.

#### Classes as records

Programs often need to store facts about an entity, such as a person's name, age and jobs. A tuple or a dictionary can hold these facts, but a class can hold them with less noise. Here is the dictionary version:

```python
rec = {}
rec['name'] = 'Pat'                     # Dictionary-based record
rec['age'] = 40.5
rec['jobs'] = ['dev', 'mgr']
print(rec['name'])
```

A class can do the same job with attributes instead of keys:

```python
class rec: pass                         # Empty namespace object
rec.name = 'Pat'                        # Class-based record
rec.age = 40.5
rec.jobs = ['dev', 'mgr']
print(rec.name)
```

The class version has less syntax. It uses an empty `class` statement to create a namespace, then fills it in with attributes. This works, but you need a new class for every distinct record. A better habit is to create instances of an empty class, one for each entity:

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

Each instance starts empty, then collects its own attributes. The two records do not even need the same set of names. Only `pers1` has an `age`. A class with a constructor and methods goes further. It keeps every record consistent and adds processing logic that a dictionary cannot hold:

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

The constructor sets `name`, `jobs` and `age` on every instance. The `age` value can be left out, and the default `None` fills it in. Named tuples fill a similar role. They behave like classes with extra logic that maps attribute names to tuple positions. A dictionary holds the data but has no room for processing logic. A class packages both together.

### 3. Data class builders

You have just written the fourth `__init__`, the fourth `__repr__` and the fourth `__eq__` for what is really the same kind of record. Nothing in those lines is new, and every one of them can drift. That is the moment to reach for a data class builder. A **dataclass** is a class whose boring methods Python writes for you from the field annotations. The table compares the builders, so you can pick one for the job at hand.

| Builder | Mutable? | Typing | Validation | Notes |
|---|---|---|---|---|
| `collections.namedtuple("P", "x y")` | No (tuple) | Untyped | None | Lightweight, tuple behaviour (unpack, index, hashable) |
| `typing.NamedTuple` | No | Typed fields | None | Class syntax, defaults, methods |
| `@dataclasses.dataclass` | Yes (or `frozen=True`) | Typed annotations (not enforced) | Via `__post_init__` | Standard library; most common |
| `attrs` (`@define`) | Yes/frozen | Optional | Validators/converters | Third party; predates dataclasses; richer |
| `pydantic.BaseModel` | Yes/frozen | Enforced at runtime (coercion/validation) | Strong, with errors | Parsing external data, settings, FastAPI |
| `TypedDict` | A dict | Static only | None | Typing JSON-like dicts; no runtime class |

The `@dataclass` decorator is the one you will see most often in the standard library. It is also the one that stops you with an error the first time you try to give a list as a default. The example below uses it with several options, and each option changes behavior in a visible way.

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

In this example, `frozen=True` makes the node immutable, so `replace` is the way to get a modified copy. `order=True` lets `sorted` compare nodes by their fields in order. The `Cluster` class shows the right way to write a mutable default, which is `field(default_factory=list)`. Read that line twice, because forgetting it is the mistake this chapter keeps warning about.

The decorator accepts several options. `frozen=True` makes instances immutable and hashable together with `eq`. `order=True`, `slots=True` (Python 3.10 and later), `kw_only=True`, `eq=True`, `unsafe_hash` and `repr=False` change how the generated class behaves. Field options include `field(default_factory, repr=False, compare=False, init=False, metadata={...})`. `InitVar` marks parameters that are used only during initialization, and `dataclasses.fields(obj)` lets you introspect a class. Inheritance works, but the rule that a non-default field cannot follow a default one can bite you. The `kw_only` option helps with that.

Fluent Python Chapter 5 (`Examples 5-4` to `5-21`) highlights several details across the three standard builders. The first is `collections.namedtuple`, which you create with `City = namedtuple('City', 'name country population coordinates')`. Its instances use the same memory as a plain `tuple`, because the field names live on the class in `City._fields`. The `_make(iterable)` method builds an instance from a sequence. `_asdict()` returns a `dict` for JSON serialization. The `defaults=(...)` option sets default values for the rightmost fields.

The second detail is how annotations behave in three kinds of class. In a plain class, `class DemoPlainClass: a: int; b: float = 1.1; c = 'spam'`, the name `a` exists only in `DemoPlainClass.__annotations__`, so `DemoPlainClass.a` raises `AttributeError`. In `class DemoNTClass(typing.NamedTuple): a: int; b: float = 1.1; c = 'spam'`, `a` and `b` become read-only tuple fields, such as `nt.a` and `nt.b`. In `@dataclass class DemoDataClass: a: int; b: float = 1.1; c = 'spam'`, `a` and `b` become mutable instance attributes. The generated `__init__(self, a: int, b: float = 1.1) -> None` sets them. In all three, the unannotated `c = 'spam'` stays a plain class attribute.

The third detail concerns `ClassVar` and `__post_init__`, which Fluent Python shows in `ClubMember` and `HackerClubMember`. `HackerClubMember(ClubMember)` tracks a set of handles shared by the whole class, `all_handles: ClassVar[set[str]] = set()`. The `typing.ClassVar` annotation tells `@dataclass` not to turn `all_handles` into an instance field, and `mypy` accepts it. `__post_init__(self)` fills in `self.handle = self.name.split()[0]` when it is empty. It then raises `ValueError(...)` if the handle is already in `cls.all_handles`, and otherwise adds the handle to that set. The Dublin Core `Resource` example uses a `ResourceType(Enum)` and a custom multi-line `__repr__` that loops over `for f in fields(cls):`.

All three builders generate `__match_args__` automatically. That lets positional structural pattern matching work, as in `case City(continent='Asia', name=_, country=cc):`. The 9 built-in types `bytes`, `dict`, `float`, `frozenset`, `int`, `list`, `set`, `str` and `tuple` behave differently. They match a single positional argument directly. Martin Fowler's refactoring advice is worth keeping in mind here. A **Data Class** with no behavior can be a code smell when logic that belongs on the class is scattered across its callers.

Dataclasses have three pitfalls, and all three are quiet. Annotations are not enforced, so `GpuNode(name=5)` succeeds. Validate in `__post_init__`, or use pydantic at the boundaries of your code. A frozen dataclass is only shallowly immutable, because a list inside it can still change, so use tuples or frozensets for its contents. Equality compares every field by default, so use `compare=False` for fields that change often.

### 8. Common mistakes

Every chapter earns its own list of scars, and this is ours. The mistakes below are the ones this chapter warns about. When you review your own code, look for each of them in turn.

- Mutable class attributes and mutable default arguments. A common slip is to forget `default_factory` in a dataclass.
- Deep inheritance hierarchies. Calling `super().__init__` inconsistently breaks cooperative inheritance, and overriding methods with different signatures causes trouble too.
- Using classes as namespaces for functions, where a module is the right tool, or as singletons, where module-level objects are simpler.
- Assuming type hints enforce anything at runtime. Sprinkling `Any` and leaving unchecked `# type: ignore` comments both hide real errors.
- Validating the same data over and over, or never validating it. Validate at the boundary instead.
- Exposing mutable internals, such as returning the internal list. Return copies or tuples.
- Overloading operators with surprising semantics, or defining `__eq__` without `__hash__`.
- Doing IO in `__init__`, or catching exceptions in constructors and leaving half-initialized objects behind.
- Pickling untrusted data, or relying on `__del__`.
- Storing secrets in attributes that `repr` shows. Use `SecretStr` for them.

### 9. Interview angles

Interviews for infrastructure roles rarely ask you to recite a definition. They hand you a design and ask what happens next. These questions are a useful way to check what you know about the topics in this chapter.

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
<summary>1. How does `object.attr` inheritance search work, why is `class` NOT an enclosing (`E`) scope in `LEGB` (`classscope3.py`), and how do bound methods work (Learning Python Chapters 26, 29, 31)?</summary>

When you write `object.attr`, Python first checks `self.__dict__`, then `self.__class__.__dict__`, then each superclass in `self.__class__.__mro__` order, from bottom to top and left to right. Data descriptors such as `@property` or `__slots__` on the class take precedence over `self.__dict__`. Attribute assignment, `obj.attr = val`, writes straight to `obj.__dict__`, which shadows any class attribute of the same name.

A `class` body is skipped by `LEGB`. Inside a method, `print(X)` looks in the **L**ocal scope, then the **E**nclosing `def` functions (here `nester`'s `X = 2`), then the module **G**lobal scope (`X = 1`), and finally the **B**uilt-ins. It never checks the enclosing `class C` with `X = 3`. A method must write `self.X` or `C.X` to reach that attribute.

When you access `inst.doit`, you get a bound method object. It holds `inst` as `__self__` and the function `Class.doit` as `__func__`. You can call it directly as `meth(arg)`, without passing `self`.
</details>

<details>
<summary>2. What is the difference between a class attribute and an instance attribute, and what happens when a class attribute is a mutable list (Learning Python Chapters 29 and 32)?</summary>

A class attribute, such as `cluster = "ai-prod"`, is stored once in the class dictionary, `Node.__dict__`, and every instance shares it. An instance attribute, such as `self.name = name`, lives in each instance's own `self.__dict__`. If you assign `node.cluster = "x"`, Python creates a new key in `node.__dict__` and leaves `Node.cluster` unchanged.

A mutable class attribute behaves differently. Suppose `shared = []` is defined on the class. Calling `x.shared.append('hack')` changes the one list that all instances share, so `y.shared` also shows `['hack']`. To avoid this, create per-instance collections inside `__init__`, such as `self.perobj = []`.
</details>

<details>
<summary>3. Contrast `@property`, `@classmethod`, and `@staticmethod`, and show how `Vector2d.frombytes` uses `@classmethod` (Fluent Python Chapter 11 and Learning Python Chapter 32).</summary>

- **`@property`** turns a getter into a computed, read-only attribute, such as `node.state` or `v.x`. You can add an `@state.setter` later to validate assignments. A class can therefore start with plain public attributes and add validation without breaking its callers.
- **`@classmethod`** receives the class as `cls`, as in `def from_dict(cls, d):` or `def frombytes(cls, octets): return cls(*memv)`. Alternative constructors can then build the exact subclass. `ShortVector2d.frombytes(...)` returns a `ShortVector2d`. A classmethod can also keep a per-class instance counter.
- **`@staticmethod`** receives neither `self` nor `cls`. It works like a plain function that is namespaced inside the class.
</details>

<details>
<summary>4. What does `__slots__` do, how much memory does it save on `Vector2d`, and what are its four inheritance rules (Learning Python Chapter 32 and Fluent Python Chapter 11)?</summary>

Defining `__slots__ = ('__x', '__y')` replaces each instance's dynamic `__dict__` hash table with a compact, fixed array of references. Class descriptors manage that array. With this change, 10 million `Vector2d` instances shrink from 1.62 GiB to 655 MiB. The four inheritance rules are these:

1. Every class in the hierarchy must define `__slots__`. Subclasses that add no new fields use `__slots__ = ()`. If any class leaves it out, its instances still get a `__dict__`.
2. Never repeat a superclass slot name in a subclass.
3. A slot name cannot also have a class-level default, which raises `ValueError`. With multiple inheritance, at most one base class may define a non-empty `__slots__`. Otherwise you get `TypeError: multiple bases have instance lay-out conflict`.
4. Slotted instances have no `__dict__`, and no weakref support unless `'__weakref__'` is listed in `__slots__`. Generic introspection tools must therefore use `dir(obj)` and `getattr(obj, name)`.
</details>

<details>
<summary>5. How does pseudoprivate name mangling (`__X`) work (Learning Python Chapter 31 `pseudoprivate.py`), and why is it used?</summary>

Inside a `class` statement, an identifier with two leading underscores and at most one trailing underscore, such as `self.__X` or `def __method(self):`, is rewritten by the compiler to `_ClassName__X`. For example, `C1` stores `_C1__X` and `C2` stores `_C2__X`. When `class C3(C1, C2)` inherits from both, the object's dictionary holds `{'_C1__X': 88, '_C2__X': 99}`, so the two values never collide. The same applies to `self.__x` in `Vector2d`. Mangling guards against accidental collisions between subclasses. It is not a security mechanism, since a deliberate access still works.
</details>

<details>
<summary>6. How does C3 Method Resolution Order (`__mro__`) linearize diamond hierarchies, and what are the three rules for cooperative `super()` (Learning Python Chapters 31 and 32, Fluent Python Chapter 14)?</summary>

Python's C3 algorithm builds the `Class.__mro__` order from the inheritance graph. It follows three ideas. Subclasses always come before their superclasses. Multiple bases keep the left-to-right order given in the `class` header. A common ancestor in a diamond, such as `class D(B, C)` where `B(A)` and `C(A)`, appears only once, at its last visit. For that diamond, the order is `(D, B, C, A, object)`.

Calling `super().method()` delegates to the next class after the current one in `self.__class__.__mro__`. That works only if three rules hold. First, every class along the chain calls `super().method()`. Second, the last class before `object` defines `method()` without calling `super()`. For `__init__`, `object.__init__` already serves as that anchor. Third, every class in the chain accepts compatible arguments.
</details>

<details>
<summary>7. What are the four subclass interface patterns in Learning Python Chapter 29's `specialize.py`, and how do Mixin classes (`AttrDisplay`, `UpperCaseMixin`) work?</summary>

In `specialize.py`, there are four patterns. `Inheritor` inherits `Super.method` unchanged. `Replacer` overrides `method` completely. `Extender` overrides `method` and calls back into `Super.method` to add to its behavior, as `Manager.giveRaise` does. `Provider` implements the abstract `action()` method that `Super.delegate()` calls.

A mixin, such as `AttrDisplay`, `ListInstance` or `UpperCaseMixin`, is a small class that adds one independent capability through multiple inheritance. It is not meant to stand on its own. It must be listed before the base class, as in `class UpperDict(UpperCaseMixin, collections.UserDict):`. That placement puts its methods first in `__mro__`, and it forwards work onward with `super()`.
</details>

<details>
<summary>8. Why should infrastructure code favor Composition and Dependency Injection over deep Inheritance (Learning Python Chapters 28 and 31, Fluent Python Chapter 14)?</summary>

Inheritance, which models an "is-a" relationship, ties each subclass tightly to the implementation details of its parent. Across a deep hierarchy, that makes the code fragile. Composition, which models a "has-a" relationship, holds collaborators as attributes and delegates work to them. Examples include `RedfishClient(session, retry_policy, logger)`, `PizzaShop` containing `Chef`, `Server` and `Oven`, and `Processor(reader, writer)` in `streams.py`. Dependency injection passes those collaborators into `__init__`. Tests can then inject an in-memory `FakeCompute` or a fake HTTP session, with no monkey-patching and no network I/O.
</details>

<details>
<summary>9. Compare the four interface/typing approaches in Python (Fluent Python Chapter 13): Duck Typing, Goose Typing (`abc.ABC`), Static Nominal Typing, and Static Duck Typing (`typing.Protocol`).</summary>

1. **Duck typing (runtime):** You call methods, such as `obj.write(data)`, directly, without type checks.
2. **Goose typing (`abc.ABC`, runtime):** You inherit from an ABC, such as `Tombola` or `Provider(ABC)` with `@abstractmethod`. Or you register a virtual subclass, as `Tombola.register(TomboList)` does. Python then enforces the abstract methods when you create an instance, and `isinstance(x, collections.abc.Sequence)` checks work at runtime.
3. **Static nominal typing (`mypy` and `pyright`):** The checker verifies explicit class and ABC inheritance through type annotations, before the code runs.
4. **Static duck typing (`typing.Protocol`, PEP 544):** You define a structural interface, such as `class Sink(Protocol): def write(self, data: bytes) -> int: ...`, or `@runtime_checkable class SupportsLessThan(Protocol):`. Any class with matching methods satisfies the Protocol statically, and at runtime if it is `@runtime_checkable`. It does not need to inherit from the Protocol.
</details>

<details>
<summary>10. Compare `namedtuple`, `typing.NamedTuple`, `@dataclass`, `TypedDict`, and `pydantic.BaseModel` (Fluent Python Chapter 5).</summary>

- **`collections.namedtuple` and `typing.NamedTuple`** create immutable tuple subclasses. They use the same compact memory as a `tuple`, and they can be unpacked and hashed. They also provide `_asdict()` and `_fields`. `NamedTuple` adds type annotations and class syntax.
- **`@dataclass`** generates `__init__`, `__repr__` and `__eq__`. You can add `order=True`, `frozen=True`, `slots=True`, `kw_only=True`, `replace()` and `asdict()`. Mutable defaults use `field(default_factory=list)`, class-level values use `ClassVar`, as in `HackerClubMember.all_handles`, and custom checks go in `__post_init__`. It does not enforce type hints at runtime.
- **`TypedDict`** gives static type hints to plain `dict` structures, as `BookDict` does. It adds no runtime overhead and performs no validation.
- **`pydantic.BaseModel`** enforces and coerces types at runtime. It supports `extra="forbid"`, `@field_validator`, `SecretStr`, `BaseSettings` for environment variables, and JSON Schema generation.
</details>

<details>
<summary>11. How do type annotations `a: int; b: float = 1.1; c = 'spam'` behave differently in a plain class, `typing.NamedTuple`, and `@dataclass` (Fluent Python Chapter 5)?</summary>

- **Plain class (`DemoPlainClass`):** `a` is recorded only in `__annotations__`. It does not exist as a class attribute, so `DemoPlainClass.a` raises `AttributeError`. The assignments `b = 1.1` and `c = 'spam'` are ordinary class attributes.
- **`typing.NamedTuple` (`DemoNTClass`):** `a` and `b` become read-only tuple element descriptors, called `_tuplegetter`. `b` defaults to `1.1`. The unannotated `c = 'spam'` stays a plain class attribute.
- **`@dataclass` (`DemoDataClass`):** `a` and `b` become instance attributes set by `__init__(self, a: int, b: float = 1.1)`. `DemoDataClass.a` is not a class attribute, while `DemoDataClass.b` holds the default `1.1`. The unannotated `c = 'spam'` stays a plain class attribute.
</details>

<details>
<summary>12. How do Pydantic `BaseModel`, `model_config = {"extra": "forbid", "frozen": True}`, `@field_validator`, `SecretStr`, and `BaseSettings` protect infrastructure boundaries?</summary>

At external boundaries, such as YAML or JSON config files, REST APIs and environment variables, Pydantic parses untrusted dicts. `NodeSpec.model_validate(data)` turns them into objects that are known to be valid.

- **`extra="forbid"`** rejects unknown keys at once. A misspelled YAML field, such as `timout: 30`, would otherwise be ignored without warning.
- **`Field(ge=1, le=16, pattern=...)` with `@field_validator`** enforces the rules for each field when the object is built. Failures raise a structured `ValidationError`, which you can inspect with `e.errors()`.
- **`SecretStr`** masks credentials as `'**********'` in `repr()`, `str()` and logs. The real value appears only after you call `.get_secret_value()` on purpose.
- **`BaseSettings`** loads and validates settings from environment variables with `env_prefix="MYOPS_"` and from `.env` files.
</details>

<details>
<summary>13. Why should function annotations accept `Mapping` or `Sequence`/`Iterable` for parameters while returning concrete `list` or `dict` (Fluent Python Chapter 8)?</summary>

When a parameter is annotated as `color_map: Mapping[str, int]`, or as `items: Iterable[str]`, or as `Sequence[str]` when the code needs `len()` or indexing, callers can pass a `dict`, `defaultdict`, `ChainMap`, `UserDict`, `tuple`, `set` or generator. They do not need to convert anything first. A concrete return type, such as `-> list[str]` or `-> dict[str, int]`, gives callers the full API of that container. They do not have to guess which concrete container they received.
</details>

<details>
<summary>14. What is the difference between `Any` and `object` in Python type hints (Fluent Python Chapters 8 and 15)?</summary>

- **`Any`** is the gradual-typing escape hatch. It is both a subtype and a supertype of **every** type. If you assign an `Any` value, such as the result of `json.loads()`, to a variable, or call any method on it, such as `x.foo()`, the type checker stops checking that code completely.
- **`object`** is the root of the class hierarchy. Every type is a subtype of `object`, so a parameter annotated `x: object` accepts any value. The checker rejects any operation that `object` itself does not define, such as `x + 1` or `x.upper()`. That stays true until you narrow the type with `isinstance(x, ...)`.
</details>

<details>
<summary>15. Explain Invariance (`list[T]`), Covariance (`Sequence[T_co]`), and Contravariance (`TrashCan[T_contra]`, `Callable`) with concrete examples (Fluent Python Chapter 15).</summary>

Take the subtype chain `OrangeJuice <: Juice <: Beverage`, or `Biodegradable <: Refuse`, as the starting point.

- **Invariant (`TypeVar('T')`, mutable containers such as `list[T]`):** Neither `list[OrangeJuice]` nor `list[Beverage]` is a subtype of `list[Juice]`. A function that takes `list[Juice]` could append CranberryJuice to a `list[OrangeJuice]`.
- **Covariant (`TypeVar('T_co', covariant=True)`, read-only producers such as `Sequence[T_co]`, `Iterator[T_co]` and `BeverageDispenser[T_co]`):** Subtyping runs in the **same direction**. `Sequence[OrangeJuice]` is a subtype of `Sequence[Juice]`.
- **Contravariant (`TypeVar('T_contra', contravariant=True)`, write-only consumers such as `TrashCan[T_contra]`):** Subtyping runs in the **opposite direction**. `TrashCan[Refuse]` is a subtype of `TrashCan[Biodegradable]`, because a general refuse bin can safely accept biodegradable waste.
- **`Callable[[ParamType], ReturnType]`** is **contravariant** in `ParamType` and **covariant** in `ReturnType`. So `Callable[[float], int]` is a subtype of `Callable[[int], float]`.
</details>

<details>
<summary>16. How do bounded `TypeVar` (`LT = TypeVar("LT", bound=SupportsLessThan)`), `@overload`, `TYPE_CHECKING`, and `from __future__ import annotations` work (Fluent Python Chapters 8 and 15)?</summary>

- **Bounded `TypeVar`:** In `def top(series: Iterable[LT], length: int) -> list[LT]:`, the bound `LT = TypeVar("LT", bound=SupportsLessThan)` requires each element to support `<`, as `sorted()` does. The returned list is guaranteed to hold that same element type.
- **`@overload`:** You declare several type-level signatures for one function. For example, the return type is `T` when `default` is omitted, and `T | U` when `default: U` is passed. The single runtime implementation follows them.
- **`if TYPE_CHECKING:`** is `False` at runtime and `True` during static analysis. It prevents circular imports and import-time cost for types used only in annotations. `from __future__ import annotations` stores annotations as strings, so forward references such as `-> Node` work without quotes.
</details>

<details>
<summary>17. In *Fluent Python*'s N-dimensional `Vector` (Fluent Python Chapter 12), how do slice-aware `__getitem__`, `operator.index`, dynamic `__getattr__`/`__setattr__`, and XOR `__hash__` work?</summary>

- **Slice-aware `__getitem__`:** If `isinstance(key, slice)` is true, the method builds a new `Vector` with `type(self)(self._components[key])`. Otherwise it converts `key` with **`operator.index(key)`**, which calls `__index__()` and rejects floats and tuples. It then returns the float element.
- **Dynamic `x`, `y`, `z`, `t` (`__getattr__` and `__setattr__`):** `__getattr__` looks up `name` in `__match_args__ = ('x', 'y', 'z', 't')` and returns `self._components[pos]`. **`__setattr__` blocks assignments to single lowercase letters, from `'a'` to `'z'`,** and raises `AttributeError`. So `v.x = 10` cannot quietly create a shadowing instance attribute in `v.__dict__`.
- **XOR `__hash__`:** `functools.reduce(operator.xor, (hash(x) for x in self), 0)` combines all the element hashes in $O(1)$ extra space.
</details>

<details>
<summary>18. Trace Python's dispatch algorithm for `a + b` (`__add__` and `__radd__`), `@` (`__matmul__`), in-place `+=` (`__iadd__`), and `@functools.total_ordering` (Fluent Python Chapter 16 and Learning Python Chapter 30).</summary>

- **Infix `a + b` and `a @ b`:** Python calls `type(a).__add__(a, b)`. If that method is missing, or returns **`NotImplemented`** while `type(a)` differs from `type(b)`, Python calls `type(b).__radd__(b, a)`. If both return `NotImplemented`, Python raises `TypeError`. For `==` and `!=`, Python instead falls back to comparing `id(a)` with `id(b)`.
- **In-place `a += b` (`__iadd__`):** If `a` defines `__iadd__`, Python calls `a.__iadd__(b)`. That method changes `a` in place and **must return `self`**. If `__iadd__` is not defined, `a += b` falls back to `a = a + b`, which rebinds `a` to a new object.
- **`@functools.total_ordering`:** Given `__eq__` and one ordering method, such as `__lt__`, the decorator generates `__le__`, `__gt__` and `__ge__` for you.
</details>

<details>
<summary>19. Why does `SkipObject('abcdef')` (Learning Python Chapter 30) support nested `for` loops whereas a single-class iterator (`def __iter__(self): return self`) fails on nested loops?</summary>

A class that returns `self` from `__iter__` and keeps its cursor, `self.offset`, on the instance has only one cursor. An outer loop and an inner loop over the same object advance the same `self.offset`, so the first pass exhausts it. `SkipObject.__iter__` avoids this by returning a fresh iterator on each `iter(skipper)` call. That iterator is either a new `SkipIterator(self.wrapped)` or a generator, as in `while offset < len(self.wrapped): yield ...`. Each loop then has its own `offset`, which is why all 9 pairs from `'aa'` to `'ee'` come out.
</details>

<details>
<summary>20. Explain the "Functional Core, Imperative Shell" design pattern and how `StrEnum`, Protocols, and frozen dataclasses work together in infrastructure code.</summary>

Model cluster state as immutable value objects. An example is `@dataclass(frozen=True, slots=True) class Instance` together with `class State(StrEnum): PENDING = "pending"; RUNNING = "running"; STOPPED = "stopped"`. Keep the decision logic in pure functions or methods that do no network or disk I/O. Put the side effects behind small `typing.Protocol` interfaces, such as `class Compute(Protocol):`.

In unit tests, you pass a five-line in-memory `FakeCompute` that satisfies the Protocol without inheriting from it. That lets you test every reconciliation branch quickly and deterministically, without touching cloud APIs.
</details>
