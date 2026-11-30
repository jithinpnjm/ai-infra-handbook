---
id: "ph-py-02"
title: "Classes, dataclasses, typing and modules"
sidebar_label: "2. Classes, typing, modules"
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

### 2. Inheritance, composition and protocols

#### Inheritance and `super()`

Suppose a `GpuNode` must do everything a generic `Resource` does, plus report its GPU count. You do not want to copy the generic code, because two copies of `describe` drift apart the first time someone fixes a bug in one of them. Inheritance lets the subclass reuse the parent's `__init__` and `describe` and extend them.

```python
class Resource:
    def __init__(self, name):
        self.name = name
    def describe(self): return f"{type(self).__name__}({self.name})"

class GpuNode(Resource):
    def __init__(self, name, gpus):
        super().__init__(name)         # cooperative: delegates to the next class in the MRO
        self.gpus = gpus
    def describe(self):                 # override and extend
        return super().describe() + f" gpus={self.gpus}"
```

The `super()` call returns a proxy. The proxy hands work to the next class in the instance's MRO, which is `self.__class__.__mro__` after the class that contains the call. That next class is not always the direct parent, and that surprise is the whole point. This is what makes cooperative multiple inheritance work. It only works when the hierarchy follows three rules.

1. Universal deployment: every class in the MRO that implements the method before the anchor must call `super().method()`. The first class that omits `super()` stops the chain. For example, if `class C(B, A)` calls `super().act()` and `B.act` does not call `super().act()`, then `A.act` is never reached.
2. Call-chain anchors: the chain must end at an anchor class that defines the method without calling `super()` again. For `__init__`, the built-in root `object` serves as the anchor, through `object.__init__(self)`. For a custom method such as `act(self)`, calling `super().act()` in the last class before `object` raises `AttributeError: 'super' object has no attribute 'act'`. A common base class with its own `act` method, such as `class X: def act(self): ...`, must sit before `object` on the MRO to prevent that.
3. Compatible argument signatures: a class's next neighbor on `self.__class__.__mro__` depends on the subclass's inheritance graph, so every cooperative implementation must accept compatible signatures. Each one can also consume its own keyword arguments and forward `**kwargs`. The `object.__init__()` at the end of an `__init__` chain accepts no arguments beyond `self`, so passing one raises `TypeError: object.__init__() takes exactly one argument`.

Python linearizes the class hierarchy with the C3 algorithm. The rule is that children come before parents, parents keep the order you declared them in, and each class appears only once. You can see the result in `Class.__mro__` or `Class.mro()`. In a diamond, the shared base is reached once, after all of its subclasses.

```python
class A: 
    def f(self): return "A"
class B(A): 
    def f(self): return "B>" + super().f()
class C(A): 
    def f(self): return "C>" + super().f()
class D(B, C): 
    def f(self): return "D>" + super().f()
D().f()        # 'D>B>C>A'
D.__mro__      # (D, B, C, A, object)
```

Lutz's Learning Python Chapter 29 (`specialize.py`) names four ways a subclass can interface with a superclass called `Super`. In the first, `Inheritor(Super)` inherits the methods unchanged, using `pass`. In the second, `Replacer(Super)` overrides `method(self)` completely. In the third, `Extender(Super)` overrides `method(self)` and calls back into `Super.method(self)`. Learning Python Chapter 28 shows this with `Manager.giveRaise(self, percent, bonus=.10)`, which calls `Person.giveRaise(self, percent + bonus)` in `person_14.py`. That example can also be stored by key in a `shelve.open('persondb')` DBM database through `makedb.py` and `updatedb.py`. In the fourth, `Provider(Super)` implements the abstract `action(self)` hook that `Super.delegate(self)` expects. This is the Template Method pattern.

A mixin is a small class, usually named `...Mixin`, that adds one independent capability through multiple inheritance. In Learning Python Chapters 28 to 31, `AttrDisplay` in `classtools.py`, `ListInstance`, `ListInherited` and `ListTree` mix a generic `__repr__` or `__str__` display into any application class, as in `class Person(AttrDisplay):`. `ListInstance` inspects `self.__dict__`. `ListInherited` inspects `dir(self)`. `ListTree` climbs `self.__class__` and `__bases__`, as in `classtree.py`. Fluent Python Chapter 14 shows `UpperCaseMixin`. It uppercases string keys with `super().__setitem__(_upper(key), item)`. It must be listed first, as in `class UpperDict(UpperCaseMixin, collections.UserDict): pass`, so that its methods intercept calls before `UserDict` on the MRO. Subclassing a built-in C type such as `dict` or `list` directly is risky, because C methods ignore Python overrides. Subclass `collections.UserDict`, `UserList` or `UserString` instead. Fluent Python's `DoppelDict` and `AnswerDict` examples show why. Fluent Python Chapter 14 also covers `ThreadingMixIn`.

Composition and delegation appear in Learning Python Chapters 28, 31 and 32. Inheritance models "is-a" relationships. A `PizzaRobot` is a `Chef`, and a `Chef` is an `Employee`, as in `employees.py`. Composition models "has-a" relationships instead. A composite controller directs the parts it contains. `Department` gathers `Person` and `Manager` objects to give group raises. `PizzaShop` in `pizzashop.py` contains `Server('Pat')`, `PizzaRobot('Bob')` and `Oven()`, which it uses to process `scene.order('Sue')`. `Processor(reader, writer)` in `streams.py` reads from any file or socket stream, transforms the data with `converter(data)` and writes to any output stream. `Uppercase(Processor)` in `converters.py` is one such converter.

Delegation is a close cousin of composition. A wrapper object holds an embedded object and forwards requests to it. `Manager` embeds `self.person = Person(name, 'mgr', pay)`, and `Set` wraps a list in `setwrapper.py`. The wrapper forwards attribute fetches with `def __getattr__(self, attr): return getattr(self.person, attr)`. In Python 3, special operators such as `__str__` or `__add__` are looked up on the class directly, so they bypass instance-level `__getattr__`.

Use `isinstance(x, Base)` and `issubclass` when you want the check to respect inheritance. `type(x) is T` checks the exact type, which you rarely want. The Liskov substitution principle says a subclass must honor the contract of its base class. It should accept at least what the base accepts, return no less than the base promises, and avoid raising new, surprising exceptions.

#### Composition over inheritance

Inheritance and composition answer different questions. Inheritance describes what something is. A pizza-making robot is a kind of robot, so it inherits the usual robot properties. Those shared properties are written once and reused by every kind of robot. Composition describes what something has. The same robot is also a team of parts, such as arms to roll dough and motors to move it to the oven. Each part can be its own class.

A GUI shows both ideas. A window is built from widgets such as buttons and labels, and drawing the window draws those widgets too. That is composition. A custom button with its own font is a specialized version of a general button, which is inheritance.

For most infrastructure code, "has-a" beats "is-a". Inheritance couples subclasses to the parent's implementation and creates deep, fragile hierarchies. Instead, hold collaborators as attributes and delegate work to them:

```python
class RedfishClient:
    def __init__(self, session, retry_policy, logger):      # dependencies injected
        self._session, self._retry, self._log = session, retry_policy, logger
    def get_power(self, host): return self._retry(lambda: self._session.get(f"https://{host}/redfish/v1/Chassis/1/Power"))
```

The benefits are concrete. Dependencies are explicit and easy to swap, so you can pass a fake session in tests. Classes stay small, and behaviors combine freely. This pattern is called **dependency injection**. It simply means passing collaborators in rather than constructing them inside the class, and it needs no framework.

#### Abstract base classes

An abstract base class, or ABC, is a contract that subclasses must satisfy. Suppose three providers are written, a fourth is on the way, and nobody notices that `find` was never implemented until a user calls it. An ABC moves that discovery to the moment the object is created. Here, `Provider` lists the methods every cloud or on-prem provider must implement:

```python
from abc import ABC, abstractmethod

class Provider(ABC):
    """Contract for cloud/on-prem providers."""
    @abstractmethod
    def create_vm(self, name: str, cpus: int) -> str: ...
    @abstractmethod
    def delete_vm(self, vm_id: str) -> None: ...
    def ensure_vm(self, name: str, cpus: int) -> str:       # concrete template method built on abstract ones
        return self.find(name) or self.create_vm(name, cpus)
    @abstractmethod
    def find(self, name: str) -> str | None: ...

class Gcp(Provider): ...         # must implement all abstract methods or instantiation raises TypeError
```

The ABC enforces its contract at instantiation time. A subclass that misses an abstract method cannot be created, and Python raises `TypeError`. The class also provides `ensure_vm`, a concrete template method built on the abstract ones. ABCs support virtual subclassing through `Provider.register(Third)`. The `collections.abc` module supplies container ABCs such as `Iterable`, `Sequence`, `Mapping` and `Callable` for `isinstance` checks. Alex Martelli calls this style goose typing in Fluent Python Chapter 13.

Fluent Python Chapter 13, `Examples 13-7` to `13-14`, shows the full pattern. Ramalho's `Tombola(ABC)` defines two `@abstractmethod`s, `.load(iterable)` and `.pick()`. The `.pick()` method raises `LookupError` when the container is empty, and `LookupError` is the parent of `IndexError` and `KeyError`. The class also has two concrete methods built on them, `.loaded()` and `.inspect()`. `BingoCage(Tombola)` and `LottoBlower(Tombola)` implement the abstract methods. `@Tombola.register class TomboList(list):` is a virtual subclass, which you can verify by comparing `TomboList.__mro__` with `Tombola._abc_registry`. Structural ABCs work without any registration. `collections.abc.Sized` checks its `__subclasshook__` for a `"__len__"` entry in the class's `__mro__` dictionaries. So `class Struggle:` with `def __len__(self): return 23` satisfies `isinstance(Struggle(), abc.Sized)` and `issubclass(Struggle, abc.Sized)` automatically, without inheritance or `.register()`. Fluent Python Chapter 13 also contrasts duck typing, goose typing, static nominal typing and static duck typing through `typing.Protocol`. It shows runtime monkey patching too, such as `FrenchDeck.__setitem__ = set_card`, which enables `random.shuffle(deck)`. Use an ABC when you want shared concrete behavior, enforced abstract methods and runtime checks.

#### Protocols (structural typing)

Suppose a refactor splits one storage client into two, and a pile of `isinstance` checks still names the old class. The tests pass for reasons that have nothing to do with what the code actually needs. A **protocol** avoids that trap. It describes an interface by the methods an object has, with no inheritance required. This is the "if it quacks like a duck" idea. Static checkers verify that an object conforms. `@runtime_checkable` allows `isinstance` checks, but those check only that the methods exist.

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class SupportsClose(Protocol):
    def close(self) -> None: ...

class Sink(Protocol):
    def write(self, data: bytes) -> int: ...

def flush_to(sink: Sink, data: bytes) -> int:        # accepts files, sockets, BytesIO, your own classes
    return sink.write(data)
```

Choose a Protocol for interfaces at boundaries, where the implementers are third-party or unrelated to you. That keeps coupling loose and makes test fakes easy. Choose an ABC when you control the hierarchy and want runtime enforcement with shared code.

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

### 4. Type hints and static checking

You change a function so that it takes a node object instead of a node name, and nothing complains until a scheduled job fails at 2 a.m. A type checker would have complained at your desk, before lunch. **Type hints**, defined in PEP 484 and its successors, record what you intend a value to be. CPython ignores them at runtime and stores them in `__annotations__`. Tools do the enforcing. mypy, pyright (through Pylance), pyre, pytype and many IDEs read the hints and report mismatches before your code runs. Libraries such as pydantic and FastAPI also read them at runtime, so the hints do real work in those cases.

The block below shows the common forms. Read the annotations as a list of promises the code makes to its readers and to the checker.

```python
from collections.abc import Iterable, Iterator, Mapping, Sequence, Callable
from typing import Any, Final, Literal, TypedDict, TypeVar, Generic, overload, Self, TypeAlias, NewType, Annotated

def parse_size(s: str) -> int: ...
def first_up(nodes: Iterable[Node]) -> Node | None: ...                  # 3.10+ union syntax (Optional[Node] before)
def group(nodes: Sequence[Node]) -> dict[str, list[Node]]: ...           # builtin generics (3.9+): list[int], dict[str, int], tuple[int, ...]
def retry(fn: Callable[[], T], attempts: int = 3) -> T: ...
Port = NewType("Port", int)                                               # distinct type for the checker
MAX_RETRIES: Final = 5                                                    # constant
Mode = Literal["dry-run", "apply"]
class Event(TypedDict, total=False):                                      # shape of a dict
    type: str
    node: str
JsonScalar: TypeAlias = str | int | float | bool | None
```

A few ideas in this block come back again and again. The sections below take them one at a time.

Parameters should accept general types, and return values should be specific. Follow Postel's Law: accept `Iterable`, `Sequence` or `Mapping` parameters, and return concrete `list` or `dict` values. Fluent Python Chapter 8 gives `def name2hex(name: str, color_map: Mapping[str, int]) -> str:`, which accepts a `dict`, a `defaultdict`, a `ChainMap` or a `UserDict`. It also gives `def columnize(sequence: Sequence[str], num_columns: int = 0) -> list[tuple[str, ...]]:`. Do not annotate a read-only parameter as `dict` or `list` when `Mapping` or `Sequence` or `Iterable` will do.

PEP 484 introduces a gradual type system. Unannotated functions are ignored by default, types are optional at runtime, and static checkers such as mypy catch bugs before the tests run. Fluent Python Chapter 8, `Examples 8-1` to `8-6`, shows this with `show_count(count: int, singular: str, plural: Optional[str] = None) -> str`. The checker catches a call such as `show_count(2, 'child', 'children')` when the plural argument is missing. It also flags `alert_bird(birdie: Bird)` when the code calls `birdie.quack()`, because `quack` is defined on `Duck(Bird)` and not on `Bird`. Keep fixed-length record tuples such as `tuple[str, float, str]` separate from variable-length tuples of one type, such as `tuple[int, ...]`.

`Optional[X]` is the same as `X | None`, and it means the value may be missing. The checker forces you to handle `None`. You narrow the type with `if x is not None:`, with `isinstance`, with `assert x`, or with an early return.

`Any` and `object` are easy to confuse. `Any` is both a subtype and a supertype of every type. That turns off type checking, and the effect spreads when a function returns `Any`, as `json.loads()` does. You can constrain it with a variable annotation such as `whatever: BookDict = json.loads(data)`, check it with `--disallow-any-expr`, or validate it at runtime with Pydantic. `object` accepts any value, but the checker allows only the operations every object supports, such as `==` and `isinstance`, until you narrow the type. Use `typing.cast(Type, val)` or `# type: ignore[code]` sparingly, because each one switches off checking for that line.

Generics let a function keep the type it receives. `TypeVar("T")` works for functions such as `def sample(population: Sequence[T], size: int) -> list[T]:`. A bounded `LT = TypeVar("LT", bound=SupportsLessThan)` restricts `T` to types that support `<`. Fluent Python Chapter 8 applies it in `def top(series: Iterable[LT], length: int) -> list[LT]:`, where `class SupportsLessThan(Protocol): def __lt__(self, other: Any) -> bool: ...` defines the requirement. A restricted `NumberT = TypeVar("NumberT", float, Decimal, Fraction)` limits `mode()` to those three types. Generic classes look like `class LottoBlower(Tombola, Generic[T]):`, which Fluent Python shows and which you instantiate as `LottoBlower[int](range(1, 11))`. Python 3.12 adds the shorter syntax `class Stack[T]:`. `ParamSpec` and `Concatenate` type decorators that keep their signatures, as chapter 3.11 covers. `Self` types fluent methods and classmethods that return their own class.

`@overload` handles signatures where the return type depends on the arguments or the defaults. Fluent Python Chapter 15, `Examples 15-1` to `15-4`, uses it for `sum` and `max`, with or without `key=` and `default=`, and for `mymax`. You write several overloaded signatures, followed by one unannotated implementation.

Callable types follow variance rules. `Callable[[int, str], bool]` is contravariant in its argument types and covariant in its return type. So `Callable[[float], None]` is a subtype of `Callable[[int], None]`. A callback that can handle any `float` can safely handle an `int`. The reverse does not hold. For callables with keyword or variadic arguments, define a `Protocol` with a `def __call__(self, ...):` method.

Variance describes how a generic type's subtypes relate to its parameter's subtypes. Fluent Python Chapter 15, `Examples 15-18` to `15-20`, explains three cases. An invariant type, such as `T = TypeVar('T')`, does not allow `list[Dog]` to be used as `list[Animal]`, because a caller could append a `Cat` to a mutable `list[Animal]`. A covariant type, such as `T_co = TypeVar('T_co', covariant=True)`, applies to read-only producers such as `Sequence[T_co]`, `Iterator[T_co]` and `BeverageDispenser[T_co]`. These types vary in the same direction as `T`, so `BeverageDispenser[OrangeJuice]` is a subtype of `BeverageDispenser[Juice]`. A contravariant type, such as `T_contra = TypeVar('T_contra', contravariant=True)`, applies to write-only consumers such as `TrashCan[T_contra]`. These vary in the opposite direction, so `TrashCan[Refuse]` is a subtype of `TrashCan[Biodegradable]`, because a general refuse bin can safely accept biodegradable trash.

A `TypedDict` gives static type checking to dictionary keys and value types. The Fluent Python Chapter 15 example, `Examples 15-5` to `15-11`, defines `class BookDict(TypedDict): isbn: str; title: str; authors: list[str]; pagecount: int`. It performs zero runtime validation, so a `from_json` function that returns arbitrary JSON passes at runtime unless you validate it with Pydantic.

`if TYPE_CHECKING:` blocks hold imports that are needed only for annotations. `reveal_type(x)` prints the type that mypy infers during checking. With `from __future__ import annotations` (PEP 563 and PEP 649), annotations are stored lazily. Runtime tools read them with `typing.get_type_hints(func)` or `inspect.signature(func)`.

`Annotated[int, Field(ge=0)]` attaches metadata that pydantic and FastAPI use. `typing.Protocol`, `TypedDict`, `NamedTuple` and `dataclass_transform` support framework authors who build their own tools.

For gradual typing, start by annotating the public APIs. Then turn on stricter checking step by step, with `mypy --strict`, per-module overrides, or the basic and strict modes in pyright. Keep the type-check job in CI, as chapter 3.9 describes, and treat new errors as build failures.

```toml
# pyproject.toml
[tool.mypy]
python_version = "3.12"
strict = true
warn_unused_ignores = true
[[tool.mypy.overrides]]
module = ["redfish.*", "paramiko.*"]
ignore_missing_imports = true
```

```bash
mypy src/ ; pyright ; python -m mypy --install-types ; stubgen -p thirdparty   # stubs for untyped libraries (types-requests, types-PyYAML packages)
```

Typing pays off most at boundaries, such as API clients, config models and plugin interfaces. It also helps in code with many `None` or Optional cases. The checker catches wrong argument order, missing awaits and forgotten error paths, so turn it on early for infrastructure code.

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

## 3.2 Modules, packages, virtual environments and packaging

### 1. Modules

Suppose a small ops script grows until it needs a second file. The helpers now live somewhere else, and suddenly you need to know what runs when, and which file can see which name. That question is the whole of the import system, and it starts with the module.

A module is a single Python file. It can also be a built-in or extension module. Either way, it provides a namespace of names. Think of a namespace as a labelled box: every name the module defines goes into that box, and other files reach in by the box's name.

Importing a module runs its top-level code once. Python then caches the module object, so the second import costs almost nothing. Modules are the unit of code reuse, and they keep names separate from one another.

```python
# util.py
import math
PI_APPROX = 3.14159
def circle_area(r): return math.pi * r * r
print("util loaded")       # side effects at import time: avoid in libraries
```

Each of these import forms binds a name in a different way. Read them as five different choices about what your code can see.

```python
import util                       # binds the name util to the module object
from util import circle_area      # binds the function name directly
from util import circle_area as area
import util as u
import os.path as osp
```

The first import runs the module body. Later imports in the same process reuse the entry in `sys.modules["X"]`, which is the table of modules already loaded. That makes a module's global state a process-wide singleton, so every importer shares the same state.

Avoid `from X import *` in most code. It imports every public name, or everything in `__all__` when that list exists. Its main use is re-exporting names from an `__init__` file. Outside that case, it fills the namespace with names you did not ask for, and it makes linters less useful.

A module carries attributes such as `__name__`, `__file__`, `__doc__`, `__package__`, `__spec__` and `__all__`. Run `dir(module)` to list them. For development, `importlib.reload` runs the module again in the same namespace. It is handy while you edit, but it is not a way to update a running production system.

Keep the work done at import time small. Avoid network calls, config file reads, thread starts and heavy imports at the top of a module. In command-line tools, move a heavy import into the function that needs it when startup time matters. You can measure the cost with `python -X importtime`.

#### `import` versus `from`: shared references, cross-file mutation, and `reload()`

When a program grows past one script, you split it. A top-level script such as `a.py` runs the work. Module files such as `b.py` and `c.py` define reusable tools as attributes. Suppose `b.py` defines `def job(tool): print(tool, 'coder')`. If `a.py` runs `import b; b.job('Python')`, it prints `Python coder`.

Module filenames must end in `.py`. Python turns the filename, without `.py`, into a variable name on import. So the name must follow ordinary variable rules: letters, digits and underscores only, with no spaces and no reserved keywords. Writing `import if` raises a `SyntaxError`. Package folder names follow the same rule.

Python also ships with many modules of its own, so a fresh interpreter is never empty. In Python 3.10 and later, `len(sys.stdlib_module_names)` gives roughly 300 standard-library modules. The `sys.builtin_module_names` list holds the modules built into the interpreter. Counting its public entries, `sum(1 for m in sys.builtin_module_names if m[0] != '_')`, gives 11. Frozen startup modules, such as `os` in Python 3.11 and later, come with the interpreter too.

Both `import` and `from` are runtime statements. They are not compile-time declarations like C's `#include`. You can put them inside an `if` branch or a `try` block. Python resolves them only when execution reaches them.

A `from` statement works in steps. The statement `from module import name1, name2` runs `import module`. Then it assigns `name1 = module.name1` and `name2 = module.name2` in the importer's scope. Finally it deletes `module` from that scope.

A `from module import *` statement is allowed only at the top level of a module file. Inside a `def` body it raises a `SyntaxError`. Python must know a function's local names at compile time, and a star import would hide them.

Because `from` copies object references, it does not create a live link to the source module. This matters in four situations. Rebinding a copied name, mutating a shared object, colliding names and reloading each behave differently.

Rebinding changes only your local name. Assigning `x = 99` after `from mod import x` changes only the importer's variable. The module's `mod.x` stays the same. The same holds for `X = 88` in a module `nested.py`, where `printer()` still prints `99`. To change the module's own value, so that other importers see it, go through the module object: `import nested; nested.X = 88`.

Mutation is different. If `y` refers to a list, then `y[0] = 'hack'` changes the one list that both modules share. Both the importer and the source module see the change.

Name collisions can hide a function. Suppose `M.py` and `N.py` both define `def func(): ...`. Then `from M import func` followed by `from N import func` in `O.py` overwrites the first reference. From then on, `func()` calls only `N.func`. To use both, keep the namespaces apart with `import M, N` and call `M.func()` and `N.func()`. Or rename them with `as`, as in `from M import func as mfunc`.

The `as` clause works like this. The statement `import modulename as name` runs `import modulename`, sets `name = modulename`, and then deletes `modulename`. The clause also shortens long package paths, as in `import dir1.dir2.mod as mod`. It can alias a renamed library as well.

Reloading does not fix `from` imports. The function `reload(mod)` takes a module object that is already loaded. It runs the file's top-level statements again, in place. It overwrites `mod.__dict__` without deleting the module object. The function moved from a Python 2 built-in to `imp.reload`, and then to `importlib.reload` in Python 3.

The book's `changer.py` example shows the effect. The first version sets `message = 'First version'` and defines `printer` to print `message`. After you edit the file, the second version sets `message = 'After editing'`. Its `printer` prints `reloaded:` before the message. A second `import changer` does nothing, because `changer` is already in `sys.modules`. Running `from importlib import reload; reload(changer)` updates `changer.printer()` in place. Code that calls `changer.printer()` sees the new version at once. Code that ran `from changer import printer` keeps the old function. It must run that import again to get the new one.

```python
# In the book's init.py, share.py, and changer.py examples:
# init.py: print('hello'); flag = 1 -> runs once on first import; second import init keeps init.flag = 2
# share.py:
# x = 1
# y = [1, 2]

from share import x, y       # copies references into the importer's namespace
x = 'hack'                   # rebinds only the importer's local x; share.x is still 1
y[0] = 'hack'                # mutates the shared list in place; share.y is now ['hack', 2]

import share
share.x = 23                 # mutates the module attribute across files
```

Read the code above as four separate effects. The `from` line copies references. The `x` line changes only the local name. The `y` line changes the shared list. The final `share.x` line changes the module itself.

#### Module namespaces (`__dict__`), lexical scoping, and downward attribute paths

Every top-level assignment in a module creates an attribute, and `def`, `class` and `import` all count. The namespace lives on after the import finishes. Python stores it as a dictionary at `module.__dict__`, which `vars(module)` also returns.

The book's `spaces.py` example makes this concrete. Its body prints `starting to load...`, imports `sys`, sets `var = 23`, defines `func` and `klass`, and prints `done loading.`. After the import, the namespace holds metadata names such as `__name__`, `__doc__`, `__package__`, `__loader__`, `__spec__`, `__file__`, `__cached__` and `__builtins__`. It also holds `'sys'`, `'var'`, `'func'` and `'klass'`.

For any module, `spaces.var` and `spaces.__dict__['var']` return the same value, `23`. The expression `vars(spaces) == spaces.__dict__` is `True`. So is `dir(spaces) == sorted(spaces.__dict__)`.

```python
# Inspecting user-assigned names in a module namespace (LP Ch. 23 spaces.py):
# >>> list(name for name in spaces.__dict__ if not name.startswith('__'))
# ['sys', 'var', 'func', 'klass']
# >>> dir(spaces) == sorted(spaces.__dict__) == sorted(vars(spaces))
# True
```

Two different rules govern name lookup. An unqualified name, such as `X`, is searched through the current file's scopes. Python checks the local, enclosing, global and built-in scopes, in that order. This is the LEGB rule, and it never leaves the file that holds the name.

Imports never give upward visibility. An imported module cannot see names in the file that imported it. A function's global scope is always the module file where its `def` was written.

The book's `lex1.py` and `lex2.py` examples show this. In `lex1.py`, `X = 88` and `def f(): global X; X = 99`. In `lex2.py`, `X = 11`, then `import lex1`, then `lex1.f()`, then `print(X, lex1.X)`. Running `python3 lex2.py` prints `11 99`. The call to `lex1.f()` changes `lex1.X` to `99`. It leaves `lex2.X` at `11`.

A qualified path, such as `X.Y.Z`, works differently. Python finds the leftmost name, `X`, by the same LEGB rule. Then it reads each attribute from left to right. Because `import` stores a module object as an attribute of the importing module, namespaces nest downward along an import chain.

The book's `nest` files show the downward path. `nest3.py` sets `X = 3`. `nest2.py` sets `X = 2`, imports `nest3`, and prints `X` and `nest3.X`. `nest1.py` sets `X = 1`, imports `nest2`, and prints `X`, `nest2.X` and `nest2.nest3.X`. Running `python3 nest1.py` prints `2 3` from `nest2`, then `1 2 3` from `nest1`.

So `nest1` can reach `nest2.nest3.X`, even though `nest3` cannot see `nest2` or `nest1`. Writing `import nest2.nest3` in `nest1` fails, unless `nest2` is a directory package.

#### How imports work (3 steps) and the 5-component module search path

Here is the failure that starts most packaging arguments. A script imports a library happily in your terminal and fails under cron, and the only thing that changed is where Python looked. The search path is built from the environment, so the environment quietly decides what your code imports.

When a program imports a module for the first time, Python checks `sys.modules` first. For example, `sys.modules['os'] is os` is `True` once `os` has loaded. If the module is not loaded yet, Python runs three steps.

First, Python finds the module. It uses the finders on `sys.meta_path`. These look for a file, a package directory, a C extension (a `.so` or `.pyd` file), a frozen module or a ZIP component. The finders scan the module search path, `sys.path`, from left to right. Before that scan, Python checks the built-in and frozen modules.

Second, Python compiles the module if it needs to. For a source `.py` file, Python checks `__pycache__/` for a usable `.pyc` bytecode file. Three conditions decide whether the cached file can be used. The magic number must match the interpreter. The source check must pass, by timestamp and file size, or by a hash written with `compileall` or `py_compile` and `--check-hash-based-pycs`. The interpreter's implementation and version tag must match the filename.

Those tags let several files sit side by side. For example, `codefile.cpython-312.pyc`, `codefile.cpython-38.pyc` and `codefile.pypy310.pyc` can coexist in one `__pycache__/` folder. Python writes a `.pyc` file only for imported modules. It never writes one for the top-level script you launch directly. The exception is precompiling with `python3 -m compileall -b -l .`, which is done for bytecode-only delivery.

Third, Python runs the bytecode from top to bottom, inside the new module object's namespace.

Python builds `sys.path` at startup from five components. They appear in this order.

1. The home directory of the program. This is the folder that holds the top-level script. In the REPL, and with `-c` or `-m`, the home directory is `''`, the current working directory. Import search paths are separate from `os.getcwd()`, which controls relative file I/O.
2. The `PYTHONPATH` directories. On Unix and macOS they are separated by colons, as in `/Users/me/pycode/utilities:/Volumes/ssd/pycode/package1`. On Windows they are separated by semicolons, as in `C:\Users\me\pycode\utilities;d:\pycode\package1`. Set them with `export PYTHONPATH=...`. Each entry can also be a `.zip` archive.
3. The standard-library directories, including `python312.zip`. `PYTHONHOME` can move them.
4. The `site-packages` directory, where `pip` installs third-party code.
5. The directories listed in `.pth` path files. A `.pth` file, such as `mypath.pth`, is plain text, with one directory per line. The `site` module appends these directories near the end of `sys.path`, for every user of that installation. A `._pth` file overrides the default computation instead.

A program can also change `sys.path` while it runs. It can call `sys.path.append('/Users/me/pycode4')` or `sys.path.insert(0, ...)`. This helps when a restricted service account, such as the web server user `nobody`, cannot depend on shell `PYTHONPATH` settings. The change lasts for that process only.

```bash
python3 -c 'import sys; print("\n".join(sys.path))'
python3 -c 'import json, sys; print(json.__file__)'
python3 -m site        # shows sys.path, user site, and whether a venv is active
PYTHONPATH=/opt/mylib python3 app.py        # extend the path (prefer proper installation)
```

Run these commands to see the search path for yourself. The first prints every entry, in order. The second shows which file `json` actually loads. The third shows whether a virtual environment is active.

**Shadowing trap**: a local file named like a standard or installed module shadows the real one. Imagine a project folder that holds `json.py`, `random.py`, `requests.py` or `test.py`. The script's directory comes first on `sys.path`, so Python imports your file instead. The symptoms are baffling `AttributeError`s or circular import errors, because the traceback names a module you never wrote. Name your files carefully. Never run Python from a folder containing such files when you want the real modules. The same risk applies to untrusted download folders, because Python runs whatever it imports. For isolated mode, use `python -I`.

#### `.pyc` and bytecode caches

Python caches compiled bytecode in `__pycache__/name.cpython-312.pyc`. This is the cache that saves the compile step on a later import. The cache is invalidated when the source's timestamp or hash changes. On a read-only file system, or in a container, you have three options. You can precompile with `python -m compileall`. You can set `PYTHONDONTWRITEBYTECODE=1` to stop writing caches. Or you can use `PYTHONPYCACHEPREFIX` to move the caches somewhere else. Choose one before you deploy, so the cache behaves the same on every machine.

### 2. Packages

A module keeps its names apart from other modules. A package does the same job one level up, for whole folders, so two projects can each keep a `utilities.py` without fighting over the name.

A package is a directory of modules. Python imports it as a hierarchical namespace, which means names that nest, the way folders nest inside folders. Take the dotted path `import dir1.dir2.mod`. The leftmost name, `dir1`, must sit inside a container directory, `dir0`, that is on `sys.path`. The remaining names map to subdirectories. So the code lives in `dir0/dir1/dir2/mod.py` on Unix, or in `dir0\dir1\dir2\mod.py` on Windows.

An `import` statement never takes a file system path. Writing `import C:\dir1` or `import /Users/me/dir1` is invalid. Platform paths belong in `sys.path`, in `PYTHONPATH` or in `.pth` files. Dotted names belong in `import`.

A typical package looks like this.

```text
myops/
├── __init__.py          # makes it a regular package; runs on first import
├── config.py
├── clients/
│   ├── __init__.py
│   ├── redfish.py
│   └── slurm.py
└── cli.py
```

Each import below reaches a different level of this tree. The first loads a module from the top level. The other two go one or two folders deeper.

```python
import myops.config
from myops.clients import redfish
from myops.clients.slurm import submit
```

#### Why packages exist: resolving `system1/utilities.py` vs `system2/utilities.py`

Name collisions are the reason packages exist. Picture two systems in one project. The folder `system1/` holds `utilities.py`, `main.py` and `other.py`. The folder `system2/` holds its own copies of all three names.

If you run `python3 system1/main.py` or `python3 system2/main.py` on its own, each script works. Its own folder is first on `sys.path`, so `import utilities` finds the right file. Each script lives in its own small world, and the small world is enough.

The trouble starts with a third script, `mycode/myfile.py`. Suppose it needs functions from both `utilities.py` files. If you add both folders to `PYTHONPATH`, the scan of `sys.path` always takes the first match. The second `utilities.py` becomes unreachable, because no import name can point at it.

The fix is to put both folders under a common `root/` on `sys.path`. Then each file has its own package path, as in `import system1.utilities; import system2.utilities; system1.utilities.function('hack'); system2.utilities.function('code')`. The standard library works the same way. Imports such as `from email.message import Message`, `from tkinter.filedialog import askopenfilename` and `from http.server import CGIHTTPRequestHandler` each keep their modules inside a package namespace.

#### Dotted package walkthrough (`dir0/dir1/dir2/mod.py`), `__init__.py` roles, and `__main__.py`

The book's nested package gives us a small tree to walk through. Four files matter. `dir0/dir1/mod.py` sets `var = 'hack'` and prints `Loading dir1.mod`. `dir0/dir1/dir2/mod.py` sets `var = 'code'` and prints `Loading dir1.dir2.mod`. `dir1/__init__.py` sets `var = 'Python'` and prints `Running dir1.__init__.py`. And `dir1/dir2/__init__.py` sets `var = 3.12` and prints `Running dir1.dir2.__init__.py`.

Importing a root package does not load its submodules. A folder's module object does not check the file system when you read an attribute. So `import dir1`, followed by `dir1.dir2.mod.var`, raises `AttributeError: module 'dir1' has no attribute 'dir2'`. You need the full dotted import, `import dir1.dir2.mod`. On the first import, that runs `dir1/__init__.py`, then `dir1/dir2/__init__.py`, then `dir1/dir2/mod.py`.

You can also shorten the access. Use `from dir1.dir2.mod import var`, `from dir1.dir2 import mod`, or `import dir1.dir2.mod as mod`. Reloading works the same way. A call to `reload(dir1)` reloads only `dir1/__init__.py`. It leaves `dir1.dir2` and `dir1.dir2.mod` alone, unless you use a transitive reloader such as `reload_all(dir1)`.

Each `__init__.py` plays four roles. First, it runs as an initialization hook the first time Python imports through that directory. Second, it fills the namespace of the directory's module object. That is why `dir1.var == 'Python'` and `dir1.dir2.var == 3.12`. It can also hold `__version__` or re-export public names. Third, its presence marks a regular package. That gives the directory priority over same-named directories later on `sys.path`. Fourth, `__all__ = ['mod']` controls `from package import *`. It names the submodules that a star import should load. Package `__init__.py` files are unrelated to the `__init__` constructor methods of classes.

Adding a `__main__.py` lets users run a folder like an application bundle. The book adds `dir1/__main__.py` with `print('Executing dir1.__main__.py')`, and `dir1/dir2/__main__.py` as well. Run `python3 dir1` or `python3 dir1/dir2` and Python executes `__main__.py` directly. It skips the package's `__init__.py`, and the script's home directory becomes `dir1/`.

Run `python3 -m dir1` or `python3 -m dir1.dir2` instead, and Python uses the full package machinery. It runs `dir1/__init__.py`, and then `dir1/dir2/__init__.py`, before it runs `__main__.py`. A `.zip` archive on `sys.path` can be launched the same way.

What `__main__.py` can import depends on how you launch it, and this is the most confusing corner of packages. Take three versions in turn.

If `dir1/__main__.py` contains a plain `import mod`, then `python3 dir1` and `python3 dir1/__main__.py` both succeed. The home directory is `dir1/`, so `mod` is found. But `python3 -m dir1` fails with `ModuleNotFoundError: No module named 'mod'`. Absolute imports skip the enclosing package.

If `dir1/__main__.py` uses a relative import, `from . import mod`, the outcome flips. `python3 -m dir1` and `python3 -m dir1.__main__` succeed. But `python3 dir1` and `python3 dir1/__main__.py` fail with `ImportError: attempted relative import with no known parent package`. Relative forms include `from . import module`, `from .module import name`, `from .. import module` and `from ..module import name`. They work only inside packages. They search only the enclosing package hierarchy. They skip `sys.path` and the built-in and frozen checks, so an outside module cannot shadow a package's internals. They cannot run as direct scripts.

If `dir1/__main__.py` uses the full package path, `import dir1.mod` or `from dir1 import mod`, and the container directory is on `sys.path` through `export PYTHONPATH=.`, then all four launch commands work. Those are `python3 dir1`, `python3 dir1/__main__.py`, `python3 -m dir1` and `python3 -m dir1.__main__`.

#### Typical project layout (src layout)

The layout below is the one to copy when you start a new tool. It uses the src layout, which puts your package inside a folder called `src/`.

```text
myops/
├── pyproject.toml
├── README.md
├── LICENSE
├── src/
│   └── myops/
│       ├── __init__.py
│       ├── __main__.py
│       └── ...
├── tests/
│   └── test_config.py
├── docs/
└── .github/workflows/ci.yml
```

The src layout puts the package under `src/`. Tests can import `myops` only after you install it with `pip install -e .`. That step catches packaging mistakes, such as missing files or wrong imports. A flat layout hides those mistakes, because the project root is already on `sys.path`. If you want packaging errors to show up during testing, the src layout is the one to use.

### 3. Virtual environments

Picture two projects on one machine. One needs one version of a library, and the other needs a different version. Without a virtual environment, both share the same installed packages, and one of them breaks.

A virtual environment is a directory with its own `site-packages` and its own `python` executable. The `site-packages` folder is where that environment's libraries live. The `python` executable is a symlink or a copy, and it is the interpreter that reads that folder. The environment keeps each project's dependencies apart from the system and from other projects.

Think of it as a private shelf of libraries. Only the interpreter on that shelf can reach them, and nothing outside the shelf can rearrange them.

```bash
python3 -m venv .venv                       # create (needs python3-venv package on Debian/Ubuntu)
source .venv/bin/activate                    # sets PATH and VIRTUAL_ENV; 'deactivate' to leave
python -c 'import sys; print(sys.prefix, sys.base_prefix)'     # differ inside a venv
.venv/bin/python -m pip install requests     # no activation needed: call the interpreter directly (best in scripts, cron, systemd)
python -m pip list ; python -m pip freeze > requirements.txt
rm -rf .venv                                 # envs are disposable; never commit them
```

Run these lines in order to create, use and remove an environment. Notice the fourth line. `.venv/bin/python` works without activation, and that is exactly what a cron job or a service needs.

Several rules keep environments predictable. Use one environment per project or per tool. When one breaks, recreate it rather than repair it. Run `python -m pip`, not bare `pip`, so you know which interpreter receives the install. After you activate an environment, run `which python` to confirm it.

Systemd units, cron jobs and CI should call `/path/to/.venv/bin/python` explicitly. They should not depend on activation. Activation only puts `.venv/bin` at the front of the `PATH` of the shell you are sitting in, and a service never gets that shell.

Never run `sudo pip install`, and avoid installing into the distribution's own Python. Modern distributions mark that interpreter **externally managed** under PEP 668, which means the distribution's package manager owns it and pip should keep its hands off. Pip then refuses with `error: externally-managed-environment`. Use a venv for your project instead. Use pipx for command-line tools, because `pipx install ansible-lint` gives each tool its own isolated environment. For system scripts, install the distribution's package, such as `apt install python3-yaml`.

The `--system-site-packages` option lets a venv see the system packages. Some bindings need that, such as `python3-apt` or GPU vendor packages. The cost is weaker isolation.

An environment is tied to the interpreter that created it, because it borrows that interpreter rather than copying it. Upgrading the base Python can break it, so rebuild the environment after an upgrade. Activation scripts exist for bash, zsh, fish and PowerShell. direnv or `uv run` can activate an environment automatically for each directory.

#### Managing Python versions

Sooner or later a dependency will demand an interpreter you do not have. You can get the interpreter you need in several ways. pyenv builds interpreters under `~/.pyenv`. `uv python install 3.12` downloads standalone builds. The deadsnakes PPA serves Debian and Ubuntu, and conda, mamba and container base images also work. Pin the minor version in `pyproject.toml`, as in `requires-python = ">=3.10,<3.13"`. Repeat the pin in your CI matrix and Dockerfiles.

Your support window is set by the oldest Python that your dependencies still support. NumPy and PyTorch drop old versions every year, so check their policies before you choose a version.

### 4. Installing and managing dependencies

You have an environment, and now something has to go into it. Here is where most of the surprises live. Someone runs `pip install` in a terminal and the package lands in a different Python than the one that runs the job. Or the same command installs a different set of files on two machines, and nobody can say why.

#### pip

Most installs follow a few patterns, and once you know them the rest is detail. The commands below cover the cases you meet most often. Each is one line you can run from a shell or place in a script.

```bash
python -m pip install requests                  # latest compatible
python -m pip install "requests>=2.31,<3"       # version specifiers (PEP 440): ==, !=, >=, <=, ~=2.31 (compatible release), *
python -m pip install -r requirements.txt       # from a file
python -m pip install -e .                      # editable install of the current project (dev)
python -m pip install --upgrade pip setuptools wheel
python -m pip install 'torch==2.4.0' --index-url https://download.pytorch.org/whl/cu121   # alternate index (CUDA wheels)
python -m pip install --extra-index-url https://pypi.example.com/simple internal-lib       # additional index: dependency confusion risk!
python -m pip install --require-hashes -r requirements.txt   # integrity-verified install
python -m pip install --no-cache-dir --no-deps pkg           # container tuning / manual resolution
python -m pip check                              # report broken dependency requirements
python -m pip show -f pkg ; python -m pip download pkg -d wheelhouse/ ; python -m pip wheel . -w dist/
python -m pip uninstall pkg ; python -m pip cache purge
```

Notice that the version specifiers follow PEP 440. The `~=2.31` form means a compatible release. After an install, `python -m pip check` reports any broken requirements, so it makes a useful last step.

The pip resolver has used backtracking since version 20.3. It searches for one set of versions that fit together, and backtracking is simply the habit of trying a combination, backing out when it conflicts, and trying another. When it cannot find one, it prints `ResolutionImpossible` with the conflicting constraints. Two other options shape an install. Extras, such as `pip install "myops[redfish,slurm]"`, add optional dependency groups. A constraints file, passed with `-c constraints.txt`, limits versions without adding any new requirement. Environment markers make a dependency conditional, as in `pywin32; sys_platform == "win32"` or `importlib-metadata; python_version < "3.10"`.

#### Declaring dependencies: libraries vs applications

Libraries and applications need different kinds of declarations, and swapping them causes trouble in both directions. A library declares abstract, compatible ranges, such as `requests>=2.28,<3`. A range lets the library sit alongside other packages that also depend on requests. An application or deployment needs a concrete lockfile instead. The lockfile lists exact versions of everything, including transitive dependencies, along with hashes. Every machine then installs the same bits.

```bash
# pip-tools: compile abstract requirements into a fully pinned, hashed lock
pip install pip-tools
printf 'requests>=2.31\npyyaml\nprometheus-client\n' > requirements.in
pip-compile --generate-hashes requirements.in -o requirements.txt
pip-sync requirements.txt                       # make the environment match exactly (removes extras)

# uv (Rust, fast pip/pip-tools/venv replacement)
uv venv ; uv pip install -r requirements.txt ; uv pip compile requirements.in -o requirements.txt --generate-hashes
uv init app ; uv add requests ; uv lock ; uv sync ; uv run python main.py ; uv tool install ruff
# Poetry / PDM / Hatch: project managers with lockfiles (poetry.lock, pdm.lock, uv.lock)
poetry init ; poetry add requests ; poetry lock ; poetry install ; poetry run pytest
```

The first block uses pip-tools. Its `pip-compile` step turns the abstract list into a hashed lock, and `pip-sync` makes the environment match that lock exactly. The second block uses uv, a faster replacement for pip, pip-tools and venv. The third block shows project managers that keep lockfiles: Poetry, PDM and Hatch.

Locking matters because an unpinned transitive dependency can change between a CI run and a production rollout. A transitive dependency is one you never asked for, pulled in by a package you did ask for. A compromised or yanked release can also enter without anyone noticing, and a yanked release is one the publisher has withdrawn. Commit your lockfiles, and update them on purpose, through Dependabot or Renovate pull requests that run CI. Use hashes. In production, install from a vetted mirror such as Artifactory, Nexus or devpi. Run pip-audit or safety to find known vulnerabilities, and generate an SBOM with cyclonedx-py or syft. Watch out for dependency confusion, which is covered later in this chapter, and for typosquatting, where a misspelled name catches careless installs.

#### conda / mamba

conda, and the faster mamba and micromamba, manage Python itself and also non-Python libraries. Those include CUDA toolkit pieces, MKL, compilers and ffmpeg. They come from channels such as conda-forge, nvidia and pytorch, and a channel is simply a package server. This is common in data science and on HPC systems, where compiled stacks matter.

Use one tool per environment. That is the rule to remember. Mixing pip and conda installs in the same environment causes subtle breakage. If you must mix them, install the conda packages first, add the pip packages that conda lacks afterwards, and never run pip as root. For reproducibility, export the environment with `conda env export --from-history` or `conda-lock`.

#### Choosing

The table maps common situations to a tool, so start with your situation rather than with a tool you have heard about.

| Situation | Tool |
|---|---|
| Quick script with a few dependencies | `python -m venv` + `pip` (or `uv`) |
| Application, reproducible deployment | `pip-tools` or `uv pip compile`/`uv lock` + hashes; container image |
| Library you publish | `pyproject.toml` + Hatch/Flit/setuptools; ranges not pins |
| Global CLI tools | `pipx` / `uv tool` |
| Heavy native scientific stack, HPC | conda/mamba, or system modules (Lmod) + venv |
| Multi-version testing | `tox` / `nox` / CI matrix |

Notice that a published library gets ranges, while a deployed application gets a lockfile. Match each project to its row before you pick a tool.

### 9. Troubleshooting imports and environments

When your import or install fails, start by matching the error text to a row in the table. Each row tells you the likely cause and the fix. The error text is the most reliable clue you have, so read it before you change anything.

| Symptom | Likely cause | Fix |
|---|---|---|
| `ModuleNotFoundError: No module named 'x'` | Wrong interpreter/venv; package not installed; typo; running from a different directory | `which python`, `python -m pip show x`, activate venv, install, `python -c 'import sys; print(sys.path)'` |
| `ImportError: cannot import name 'y' from 'x'` | Version mismatch or circular import or shadowing | Check `x.__file__` and version; look for local `x.py`; restructure imports |
| `AttributeError: module 'x' has no attribute ...` | Shadowed module (`random.py`, `requests.py`) or old version | Rename file; remove `__pycache__`; check version |
| `attempted relative import with no known parent package` | Running a package file as a script | `python -m pkg.module` |
| `externally-managed-environment` | PEP 668 on system Python | Use venv/pipx/distribution package |
| `ResolutionImpossible` | Conflicting constraints | Read the chain; relax pins; use `pip install -vv`; upgrade the culprit; separate environments |
| Works in shell, fails in cron/systemd | Different PATH/interpreter/env | Use absolute venv python path; set `Environment=`; log `sys.executable` |
| `GLIBC_2.xx not found` / illegal instruction | Wheel built for newer glibc/CPU | Use matching manylinux tag/container; build from source |
| `CUDA driver version is insufficient` | Wheel CUDA runtime newer than driver | Upgrade driver or use older CUDA wheel (`cu118`) |
| `numpy.core.multiarray failed to import` / ABI error | NumPy 1/2 mismatch | Align versions; rebuild extensions |
| Slow imports / startup | Heavy top-level imports, network filesystem | `-X importtime`, lazy imports, local copy, container |
| Different behaviour on two nodes | Unpinned dependency drift | Lockfile, hashes, image digests, `pip freeze` diff |

The table is a starting point, not a full diagnosis. If you are stuck, read the error line first, and then find the matching row. The commands below help you look deeper.

Several commands show what is installed and where it came from. `python -m pip debug --verbose` lists the supported tags. `python -c 'import platform; print(platform.platform(), platform.machine())'` shows the platform and the machine type. The `ldd` command checks which shared libraries `torch` loads. `pipdeptree` prints the dependency tree, and `pip index versions pkg` lists the available versions. `python -m trace --listfuncs` traces which functions run. To see where an import comes from, run `strace -f -e trace=openat python -c 'import x' 2>&1 | grep -v ENOENT`.

### 11. Common mistakes

Many environment problems begin with the install itself. Running `sudo pip install` is a mistake, and so is installing into the system Python. Bare `pip` is risky when you do not know which interpreter it targets.

Two habits cause trouble at deploy time. Committing `.venv` is a mistake, and so is skipping lockfiles. Relying on "latest" at deploy time gives you a different build each time.

Naming files after standard modules causes shadowing, and so does running scripts from a directory with stray `.py` files. Heavy work at import time is another common mistake. So is global state set up in `__init__.py`.

Pinning libraries too tightly breaks their downstream users. Pinning applications too loosely makes them non-reproducible. Mixing conda and pip installs carelessly causes breakage, and so does mixing system CUDA with wheel CUDA.

Using `--extra-index-url` with private package names invites dependency confusion. Downloading and running unpinned packages on production hosts is risky too. Installing at runtime, in containers and jobs, brings network flakiness, drift and security risk. Forgetting aarch64 and glibc compatibility also leads to failures.

### 12. Interview angles

Use these questions to test yourself before an interview. Each one touches a part of the chapter you should be able to explain out loud. Answer them aloud, because the interview will not happen inside your head.

- "What happens when you `import x`? Where does Python look?"
- "Difference between a module, a package and a namespace package?"
- "Why use virtual environments? How do you make an environment reproducible?"
- "What is a wheel versus an sdist? What do the tags mean?"
- "How would you deliver a Python tool to 500 servers? To an air-gapped cluster?"
- "A job works on one node and fails on another with the same code. What do you check?" (interpreter, packages, lockfile, CUDA/driver, glibc, CPU, env vars.)
- "How do you avoid dependency confusion and supply-chain risks?"
- "`pip install` of an ML package broke PyTorch in the container; why and how do you prevent it?"
- "How do console scripts and entry points work?"

### Checkpoint questions (20)

<details>
<summary>1. What is a module, and how do `from mod import x` and `import mod` differ when rebinding `x`, mutating a shared list `y`, or calling `importlib.reload(mod)` (*Learning Python*, chapters 23 and 25)?</summary>

A module is a file, or a built-in or extension module, that provides a namespace. Python runs its top-level code once, on first import, and caches the result in `sys.modules`. The statement `from share import x, y` works like `import share`, then `x = share.x`, then `y = share.y`, and finally `del share`.

- **Rebinding:** `x = 'hack'`, or `X = 88` in `nested.py`, changes only the importer's local name. `share.x` stays `1`, and `nested.X` stays `99`. To change a value across files, go through the module, as in `import share; share.x = 23`.
- **Mutation:** `y[0] = 'hack'` changes the list that both modules share, so `share.y` becomes `['hack', 2]`.
- **Reloading:** `importlib.reload(changer)` runs the file again in place, inside the existing `changer.__dict__`. Code that calls `changer.printer()` sees the new function at once. Code that ran `from changer import printer` keeps the old function until it runs that import again.
</details>

<details>
<summary>2. What are the three runtime steps of an `import` operation, and what five components make up `sys.path` (*Learning Python*, chapter 22)?</summary>

If a module is not already in `sys.modules`, and it is not listed in `sys.builtin_module_names` or a frozen module such as `os`, Python does three things. First, it finds the file by scanning `sys.path` from left to right. Second, it compiles the `.py` source to `.pyc` bytecode in `__pycache__/`, unless a current `.pyc` already exists. A usable `.pyc` needs a matching magic number, a matching timestamp and size, or a hash checked with `--check-hash-based-pycs`, and an interpreter tag such as `cpython-312`. Top-level scripts do not save `.pyc` files unless you run `python3 -m compileall -b -l .`. Third, it runs the top-level statements from top to bottom to fill the namespace.

The five components of `sys.path`, in order, are these. The home directory of the top-level script, or `''` for the current directory in the REPL, `-c` and `-m`. This is separate from `os.getcwd()`. Next come the `PYTHONPATH` directories, then the standard-library directories, which `PYTHONHOME` can move. Then comes `site-packages`. Last are the directories listed in `.pth` files, which the `site` module adds. A `._pth` file can override this, and a program can change `sys.path` at runtime with `sys.path.append`.
</details>

<details>
<summary>3. How are module namespaces stored internally, and how does lexical scoping (`lex1.py`/`lex2.py`) differ from downward attribute qualification (`nest1..3.py`) (*Learning Python*, chapter 23)?</summary>

Each module's namespace lives in a dictionary, `module.__dict__`. `vars(module)` returns that same dictionary, so `dir(module)`, `sorted(module.__dict__)` and `sorted(vars(module))` all match.

Lexical scoping (LEGB) searches only the file where a `def` was written. Imports give no upward visibility. In `lex2.py`, calling `lex1.f()` changes `lex1.X` to `99`, and `lex2.X` stays at `11`.

Downward qualification, as in `X.Y.Z`, works the other way. Python finds the leftmost name by LEGB, then reads attributes from left to right. For example, in the `nest` example, `nest1` imports `nest2`, which imports `nest3`. So `nest1` can read `nest2.nest3.X` and print `1 2 3`. But `nest3` cannot see `nest2` or `nest1`.
</details>

<details>
<summary>4. What is the shadowing trap, and when must you use `import` (or `as`) instead of `from`?</summary>

Python puts the script's home directory first on `sys.path`, as `sys.path[0]`. So a local file named `json.py`, `random.py`, `requests.py` or `test.py` hides the standard or installed module with the same name. You then get an `AttributeError` or a circular import failure.

When two modules define the same name, you should use `import M, N` and call `M.func()` and `N.func()`. Or use `as`, as in `from M import func as mfunc`. Otherwise, `from M import func` followed by `from N import func` silently overwrites `func`.
</details>

<details>
<summary>5. What are the four roles of `__init__.py` in a package, and why does `import dir1` followed by `dir1.dir2.mod.var` fail (*Learning Python*, chapter 24)?</summary>

A package's `__init__.py` does four jobs. It runs package initialization code on the first import through that directory. It fills the module namespace of the directory object, so `dir1.var` works. It marks the directory as a regular package, which gives it priority over bare directories and modules later on `sys.path`. And through `__all__ = ['mod']`, it controls which submodules `from package import *` loads.

`import dir1` loads only `dir1/__init__.py`. Directory module objects do not check the file system when you read an attribute. So `dir1.dir2.mod.var` raises `AttributeError` until you run `import dir1.dir2.mod`, or `from dir1.dir2 import mod`.
</details>

<details>
<summary>6. How does launching a package via `python3 dir1` differ from `python3 -m dir1`, and how do `import mod`, `from . import mod`, and `import dir1.mod` behave in `dir1/__main__.py` (*Learning Python*, chapter 24)?</summary>

`python3 dir1` runs `__main__.py` as a plain script. It skips `dir1/__init__.py`, and `sys.path[0]` becomes `dir1/`. `python3 -m dir1` runs the full package machinery. It executes `dir1/__init__.py` first, and then `__main__.py` inside the package.

So, inside `__main__.py`:

1. `import mod` works with `python3 dir1`, but fails under `python3 -m dir1` with `ModuleNotFoundError`.
2. `from . import mod` works with `python3 -m dir1`, but fails with `python3 dir1`, with `ImportError: attempted relative import with no known parent package`.
3. `import dir1.mod` works in both modes, as long as the container directory is on `sys.path` (`export PYTHONPATH=.`).
</details>

<details>
<summary>7. Walk through Python's 4-step import search algorithm and explain how PEP 420 namespace packages (`__path__`) work (*Learning Python*, chapter 24).</summary>

For each candidate directory `d` on `sys.path`, or on a parent package's `__path__`, Python checks four things in order. If `d/name/__init__.py` exists, it returns a regular package. If `d/name` with a module suffix exists, such as `.py`, `.pyc` or `.so`, it returns a simple module. If `d/name` is a directory without `__init__.py`, it records that directory and keeps scanning. Otherwise it moves on to the next directory.

If the scan ends without a match in steps 1 or 2, and at least one directory was recorded, Python returns a PEP 420 namespace package. Its `__path__` is a `_NamespacePath` that joins all the recorded directories, such as `ns/part1/sub` and `ns/part2/sub`. The namespace package has no `__file__`.
</details>

<details>
<summary>8. How do `_X`, `__all__`, `__getattr__`, and `__dir__` control module attribute access and exports (*Learning Python*, chapter 25)?</summary>

- **`_X`:** When `__all__` is missing, `from module import *` skips names that begin with a single underscore, as in `unders.py`.
- **`__all__`:** When you set `__all__ = ['a', '_c']`, star imports copy only those names. This overrides the underscore rule, as in `alls.py`. Neither rule blocks an explicit import such as `from module import _d`.
- **`__getattr__(name)` and `__dir__()`, in `gamod.py` (Python 3.7+):** Lookups of undefined attributes, such as `gamod.test`, `gamod.hack` or `from gamod import code`, call `__getattr__`. Calls to `dir(gamod)` run `__dir__`. Bare global names inside the file do not call `__getattr__`. An outside assignment, such as `gamod.hack = 'real'`, creates a real attribute.
</details>

<details>
<summary>9. How do `exec`, `__import__`, and `importlib.import_module` differ when importing a module by runtime string name (*Learning Python*, chapter 25)?</summary>

`import 'string'` raises a `SyntaxError`. Also, `x = 'string'; import x` looks for `x.py`, not for the module the string names. So a name that arrives at runtime needs one of these tools.

- `exec('import ' + modname)` compiles and runs the import in the current scope. It is slow, and it is unsafe on untrusted input.
- `__import__('email.message')` returns the leftmost top-level package, `<module 'email'>`.
- `importlib.import_module('email.message')` is the preferred call. It returns the target module, `<module 'email.message'>`, and it handles relative imports when you pass `package=`.
</details>

<details>
<summary>10. Why does `importlib.reload(ra)` fail to reload nested imports `rb` and `rc`, and how do `reloadall.py`, `reloadall2.py`, and `reloadall3.py` reload transitively (*Learning Python*, chapter 25)?</summary>

`reload(ra)` runs only `ra.py` again. When that file runs `import rb`, Python finds `rb` in `sys.modules` and reuses the old copy. For example, `rb` and `rc` keep their old values. A transitive reloader fixes this. It walks `module.__dict__.values()`, keeps the entries whose `type(obj) == types.ModuleType`, and calls `reload` inside `tryreload`, a `try / except` wrapper. The wrapper stops crashes on modules that cannot be reloaded, such as `sys.monitoring`. The walker records the modules it has visited, so cycles and diamond imports are reloaded once. `reloadall.py` tracks them in a `visited` dictionary. `reloadall2.py` recurses with a `visited = set()`. `reloadall3.py` uses an explicit stack, with `objects.pop()` and `objects.extend()`.
</details>

<details>
<summary>11. In *Learning Python*'s chapter 25 circular import example (`recur1.py`: `X = 1; import recur2; Y = 2` and `recur2.py`: `from recur1 import X; from recur1 import Y`), why does `import recur1` fail while `import recur2` and `python3 recur1.py` succeed?</summary>

Python adds a module to `sys.modules` before it runs the module body. When you run `import recur1`, it executes `X = 1`, then enters `import recur2` before `Y = 2` runs. Then `recur2`'s `from recur1 import Y` finds a partly built `recur1`, and raises `ImportError: cannot import name 'Y' from partially initialized module 'recur1'`.

Starting from `import recur2`, or running `python3 recur1.py` as a script, reverses the order. `recur2` then imports `recur1` from top to bottom. `recur1` finishes both `X = 1` and `Y = 2`. The `import recur2` inside it does nothing, since `recur2` is already loaded, so the later `from recur1 import Y` succeeds. To fix a cycle, move the shared code into a separate module. Or use `import recur1` and qualify names, such as `recur1.Y`, inside functions. You can also defer the `from` import, or use `typing.TYPE_CHECKING`.
</details>

<details>
<summary>12. Why use the `src/` layout (`src/myops/__init__.py`) and `importlib.resources` for package data files?</summary>

In a flat layout, running `pytest` from the project root puts `''` on `sys.path[0]`. Python then imports the local source folder directly, which hides broken packaging and missing files in `pyproject.toml`. The `src/` layout forces you to install the package first, with `python -m pip install -e .`, before `myops` can be imported. So packaging defects show up in CI right away. For bundled data, use `importlib.resources.files("myops") / "templates/x.j2"` rather than `__file__` paths. That works with wheels, zipimports and editable installs.
</details>

<details>
<summary>13. How does a virtual environment (`python3 -m venv .venv`) work, how do you run it in systemd/cron without `activate`, and what are PEP 668 and `pipx`?</summary>

A virtual environment is an isolated directory. It has its own interpreter link, `.venv/bin/python`, which makes `sys.prefix` differ from `sys.base_prefix`. It also has a private `site-packages`. Activation with `source .venv/bin/activate` only puts `.venv/bin` at the front of `PATH`. In systemd units, cron jobs and CI, call `/path/to/.venv/bin/python` directly, or `/path/to/.venv/bin/python -m pip`, without activation.

PEP 668 produces `error: externally-managed-environment`. It stops pip from changing system Python packages that `apt` or `dnf` manage. Use a project `.venv` for apps and libraries. Use pipx or `uv tool` for standalone command-line tools, such as `ansible-lint` or `ruff`, so that each one gets its own environment.
</details>

<details>
<summary>14. Contrast declaring dependencies for a reusable library versus a deployed application, and explain `pip-compile --generate-hashes`, `pip-sync`, and `uv`.</summary>

A library declares abstract version ranges in `pyproject.toml`, such as `dependencies = ["requests>=2.28,<3"]`. That lets consumers resolve compatible versions alongside other libraries. An application or deployment commits a concrete, hash-pinned lockfile, such as `requirements.txt` or `uv.lock`. The lockfile pins every direct and transitive dependency to an exact version and SHA-256 digest, and it installs with `--require-hashes`.

`pip-compile --generate-hashes requirements.in -o requirements.txt` turns abstract requirements into the hashed lockfile. `pip-sync requirements.txt` installs what is missing, fixes mismatched versions, and removes any package that is not in the lockfile. And `uv` is a fast replacement, written in Rust, for `venv`, `pip`, pip-tools and pipx.
</details>

<details>
<summary>15. Why shouldn't you carelessly mix `conda` and `pip` in the same environment, and what is a dependency confusion attack?</summary>

conda and mamba resolve both Python packages and native C and CUDA libraries, from channels such as conda-forge and nvidia. pip sees only Python package metadata, in `dist-info`. Running pip and conda back and forth can overwrite shared libraries and leave the environment inconsistent. If you must combine them, install all the conda packages first, run pip last, and export the result with `conda-lock`.

In a dependency confusion attack, you install a private package, such as `internal-lib`, with `--extra-index-url https://internal.example.com/simple`. An attacker then publishes a package with the same name and a higher version on public PyPI. pip checks both indexes and picks the highest version, so it installs the attacker's package. The fix is to point `--index-url` only at a private mirror or proxy, such as Artifactory, Nexus or devpi, that namespaces or blocks internal names.
</details>

<details>
<summary>16. What does `pyproject.toml` define, and how do console-script entry points (`[project.scripts]`) and plugin entry points (`[project.entry-points]`) work?</summary>

PEPs 517, 518 and 621 define `pyproject.toml`. It declares the `[build-system]` backend, such as `hatchling`, `setuptools`, `flit` or `maturin`. It also holds the `[project]` metadata, such as `name`, `version`, `requires-python`, `dependencies` and `[project.optional-dependencies]`. Its `[tool.*]` tables configure tools like `ruff`, `pytest` and `mypy`.

- **`[project.scripts]`** maps a command name to a `module:function`, as in `myops = "myops.cli:main"`. The installer then creates a wrapper, such as `.venv/bin/myops`. The wrapper imports `myops.cli` and passes the return value of `main()` to `sys.exit()`.
- **`[project.entry-points."myops.plugins"]`** registers plugins, as in `gpu = "myops.plugins.gpu:Plugin"`. Code finds them at runtime with `importlib.metadata.entry_points(group="myops.plugins")`, and loads each one lazily with `ep.load()`.
</details>

<details>
<summary>17. Contrast a Wheel (`.whl`) and a Source Distribution (`sdist`), and decode the tags in `numpy-1.26.4-cp311-cp311-manylinux_2_17_x86_64.whl` and `2.4.0+cu121`.</summary>

An sdist (`.tar.gz`) holds the raw source and `pyproject.toml`. Pip must run a build backend on the target machine. If the package has native extensions, it also needs C, C++, Rust or CUDA compilers. A wheel (`.whl`, PEP 427) is a prebuilt zip. It unpacks straight into `site-packages`, with no compilation.

In the NumPy filename, the first `cp311` is the interpreter tag for CPython 3.11. The second `cp311` is the C ABI tag. Other ABI tags include `abi3`, for the stable ABI, and `none`, for pure Python wheels such as `py3-none-any`. The tag `manylinux_2_17_x86_64` means the wheel works on any x86_64 Linux distribution with `glibc >= 2.17`. Alpine uses `musllinux` instead. In `torch==2.4.0+cu121`, `+cu121` is a PEP 440 local version label that marks a build linked against CUDA 12.1.
</details>

<details>
<summary>18. How do CUDA driver forward compatibility, `LD_LIBRARY_PATH`, NGC containers, and NumPy 2.x ABI changes affect ML/GPU Python packaging?</summary>

- **Driver and runtime:** The host's NVIDIA driver, shown by `nvidia-smi`, is forward compatible with older CUDA runtimes. A CUDA 12.4 driver can run a `+cu121` wheel. A wheel built for a newer CUDA runtime than the driver fails with `CUDA driver version is insufficient`.
- **`LD_LIBRARY_PATH` and NGC containers:** Pointing `LD_LIBRARY_PATH` at a mismatched `/usr/local/cuda` can load the wrong `libcudart`, `libcublas` or `libnccl`. On an NGC PyTorch container, such as `nvcr.io/nvidia/pytorch:24.xx-py3`, export a constraints file with `pip freeze > constraints.txt`, and install extras with `pip install -c constraints.txt ...`. Pip then never replaces the container's tuned `torch` with a generic wheel.
- **NumPy 2.x ABI:** C extensions built against NumPy 1.x headers fail on NumPy 2.x, unless you rebuild them or constrain the versions.
</details>

<details>
<summary>19. Why should you never run `pip install` at Slurm/Kubernetes job startup or import massive venvs directly off Lustre/NFS at scale?</summary>

Installing at job start adds an external network dependency. It can hit PyPI rate limits, slow compilation and version drift between nodes. For offline or air-gapped clusters, build a wheelhouse with `pip download -r requirements.txt -d wheelhouse/`, then install with `pip install --no-index --find-links wheelhouse/`. Or bake the hashed dependencies into a container image pinned by its sha256 digest.

Importing a large venv from shared Lustre or NFS is also a problem at scale. On Slurm jobs with 1,000+ GPUs, importing `torch` triggers millions of small `stat()` and `openat()` calls. That is an import storm. Stage the environment on node-local NVMe, or pack it into a SquashFS or container image. Use `python3 -X importtime` to find the slow imports.
</details>

<details>
<summary>20. What are the best practices for packaging Python applications into production Docker containers?</summary>

1. Use a multi-stage build. Start the build stage from a `-slim`, glibc-based image, such as `FROM python:3.12-slim AS build`, rather than Alpine with musl, so manylinux wheels install without compiling. Build `/opt/venv` with `pip install --require-hashes -r requirements.txt`. Copy `requirements.txt` before `src/` to maximize Docker layer caching. Then copy `/opt/venv` into a clean runtime stage without compilers, using `COPY --from=build /opt/venv /opt/venv`.
2. Set `PYTHONDONTWRITEBYTECODE=1`, `PIP_NO_CACHE_DIR=1` and `PYTHONUNBUFFERED=1`. The last one makes logs flush to container logs at once. Set `PYTHONFAULTHANDLER=1` to dump tracebacks after a C-level segfault.
3. Run as a non-root `USER`, such as `USER 10001`, and pin base images by digest.
</details>
