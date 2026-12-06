---
id: "py-08"
title: "Python 8: Modules, packages and virtual environments"
sidebar_label: "Python 8: Modules, packages and venvs"
sidebar_position: 8
description: "Split code across files, import it, build a small package, run a script safely with __main__, and install third-party libraries inside a virtual environment."
---

# Python 8: Modules, packages and virtual environments

**Time:** about 60 minutes. **You need:** Python 7 and a terminal. **You will build:** a small package called `tempcheck` and a private environment for it.

One file is fine for a small script. When it grows, you split it into several files and reuse code between projects. This chapter shows how files import each other, how to organise a project, and how to install other people's libraries without breaking your machine.

## 8.1 A module is a file

Any `.py` file is a **module**. `import` loads it and gives you its names.

```python
import math
from math import sqrt
from pathlib import Path as P

print(math.sqrt(16))
print(sqrt(25))
print(P("a/b.txt").name)
```

```text
4.0
5.0
b.txt
```

- `import math` makes the name `math`. You reach inside with a dot: `math.sqrt`.
- `from math import sqrt` brings just that one name, so you write `sqrt(...)` directly.
- `import x as y` or `from x import a as b` gives it a shorter name.
- Never write `from module import *`. It dumps unknown names into your file and causes confusing clashes.

Python comes with a large **standard library**: `json`, `csv`, `pathlib`, `datetime`, `subprocess`, `argparse`, `logging` and many more. Reach for it first, before installing anything.

## 8.2 Where Python looks for modules

![Python looks in your script folder, then the standard library, then installed packages](./img/py08-import.svg)

*Figure 8.1. The first match wins. A file named `json.py` next to your script would hide the real `json`.*

This explains a very common mystery: you name your own file `random.py` or `csv.py`, and then `import random` loads **your** file and everything breaks with odd errors. Pick unique names for your modules.

To see where an import came from:

```python
import json
print(json.__file__.endswith("__init__.py"))
```

```text
True
```

## 8.3 Your own modules and packages

A **package** is a folder of modules with a file called `__init__.py`. Here is a small project:

![Project layout with tempcheck package, main.py, requirements.txt and .venv](./img/py08-layout.svg)

*Figure 8.2. A package holds modules. `main.py` is the entry point you run.*

Create these files.

`tempcheck/parse.py`:

```python
def parse_reading(line):
    """Turn 'gpu-07 91.5' into ('gpu-07', 91.5)."""
    host, temp = line.split()
    return host, float(temp)
```

`tempcheck/report.py`:

```python
from .parse import parse_reading

LIMIT_C = 80.0


def classify(temp, limit=LIMIT_C):
    return "HOT" if temp > limit else "OK"


def report(lines):
    for line in lines:
        host, temp = parse_reading(line)
        print(f"{host}: {temp} {classify(temp)}")
```

`tempcheck/__init__.py`:

```python
from .parse import parse_reading
from .report import classify

__all__ = ["parse_reading", "classify"]
```

`main.py` (in the project folder, next to `tempcheck/`):

```python
import sys

from tempcheck.report import report


def main():
    lines = ["gpu-01 71.5", "gpu-02 91.0"]
    report(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

Run it from the project folder:

```bash
python3 main.py
```

```text
gpu-01: 71.5 OK
gpu-02: 91.0 HOT
```

What each piece does:

- `from .parse import parse_reading` uses a **relative import**. The leading dot means "in this same package". It lets `report.py` find its sibling `parse.py`.
- `__init__.py` runs when the package is imported. Here it re-exports two names so users can write `from tempcheck import classify`. `__all__` lists the public names.
- `from tempcheck.report import report` is an **absolute import**: package, then module, then name.

You can also use the package from the REPL while standing in the project folder:

```bash
python3 -c "import tempcheck; print(tempcheck.classify(90))"
```

```text
HOT
```

### The `__main__` guard

```python
if __name__ == "__main__":
    sys.exit(main())
```

Every module has a built-in name `__name__`. When you **run** a file (`python3 main.py`) its `__name__` is `"__main__"`. When another file **imports** it, `__name__` is the module's own name. The guard means: "only start the program when this file is run directly, not when it is imported". Without it, importing `main` would immediately run your program, and tests could not import your functions safely.

`sys.exit(main())` ends the process with the exit code that `main()` returned. Exit code `0` means success. Any other number means failure, and shell scripts and CI systems check it.

## 8.4 Packages from the internet

The **Python Package Index** (PyPI) hosts hundreds of thousands of libraries. `pip` downloads and installs them. For example, `requests` makes web calls easy.

You must **not** install them into your system Python. Different projects need different versions, and mixing them causes conflicts. The solution is a **virtual environment**.

![Two projects each with its own venv, leaving the system Python alone](./img/py08-venv.svg)

*Figure 8.3. A virtual environment is a private copy of Python plus packages, for one project.*

```bash
python3 -m venv .venv
source .venv/bin/activate
```

- `python3 -m venv .venv` creates a folder `.venv` with its own Python and an empty library folder.
- `source .venv/bin/activate` turns it on **for this terminal**. Your prompt usually gains `(.venv)`. On Windows the command is `.venv\Scripts\activate`.

Now install and inspect:

```bash
which python
pip install requests
pip freeze
```

```text
/path/to/project/.venv/bin/python
...
certifi==2026.11.20
charset-normalizer==3.5.3
idna==3.20
requests==2.32.3
urllib3==2.2.3
```

(Your version numbers will be newer. That is fine.)

- `which python` confirms that you are using the project's Python, not the system one.
- `pip install requests` installs `requests` and everything it needs **into `.venv` only**.
- `pip freeze` lists every installed package with its exact version.

Save that list so anyone (or any server) can rebuild the same environment:

```bash
pip freeze > requirements.txt
pip install -r requirements.txt
deactivate
```

- `> requirements.txt` writes the list to a file. Commit this file to git.
- `pip install -r requirements.txt` installs exactly those versions in a fresh venv.
- `deactivate` leaves the environment.

Add `.venv/` to your `.gitignore`. The environment is rebuilt from `requirements.txt`, so it never belongs in git.

### Using a package

```python
import requests
print(requests.__name__)
```

```text
requests
```

If you forget to activate the venv, the same line fails with `ModuleNotFoundError: No module named 'requests'`. That error almost always means "wrong Python" or "not installed in this environment".

## 8.5 Checklist for every new project

1. `mkdir project && cd project`
2. `python3 -m venv .venv && source .venv/bin/activate`
3. `pip install` what you need.
4. `pip freeze > requirements.txt`
5. Add `.venv/` to `.gitignore`.
6. Keep code in a package folder and an entry point such as `main.py`.

## 8.6 Common mistakes

| Mistake | What you see | Fix |
|---|---|---|
| Naming your file after a standard module (`json.py`) | Odd errors, wrong behaviour | Rename it. |
| Installing with the system `pip` | "externally managed environment" or version clashes | Activate a venv first. |
| `ModuleNotFoundError` | Python cannot find the module | Activate the venv, check the spelling, check you installed it. |
| Circular imports (`a` imports `b`, `b` imports `a`) | `ImportError` at start | Move shared code to a third module. |
| No `__main__` guard | Program runs on import | Add the guard. |
| Committing `.venv` | Huge repo | Add it to `.gitignore`. |

## 8.7 Practice

1. Create a module `shapes.py` with `area_square(side)`. Import it from a second file and print `area_square(4)`.
2. Why does `python3 shapes.py` not print anything if `shapes.py` only defines functions?
3. What is the difference between `pip install requests` inside and outside a venv?
4. Rebuild your environment on a fresh machine: which two commands do you need?

<details>
<summary>Answers</summary>

1. `shapes.py`: `def area_square(side): return side * side`. `use.py`: `from shapes import area_square` then `print(area_square(4))`, which prints `16`.
2. Defining a function does not run it. Nothing calls it, so nothing prints.
3. Inside a venv it installs only for that project. Outside it installs into the system Python, which can break other tools.
4. `python3 -m venv .venv && source .venv/bin/activate`, then `pip install -r requirements.txt`.

</details>

## 8.8 Check yourself

1. What is the difference between a module and a package?
2. What does `if __name__ == "__main__":` protect against?
3. Why must you not name your file `random.py`?
4. What does `pip freeze > requirements.txt` do?
5. How do you know the venv is active?
6. What does a leading dot mean in `from .parse import x`?

<details>
<summary>Answers</summary>

1. A module is one `.py` file. A package is a folder of modules with an `__init__.py`.
2. Running the program as a side effect of merely importing the file.
3. `import random` would load your file instead of the standard library one.
4. Writes every installed package with its exact version into a file for rebuilding the environment.
5. The prompt shows `(.venv)` and `which python` points into `.venv`.
6. "From this same package", a relative import.

</details>

## 8.9 What you learned

- A module is a file. `import` finds it by searching your folder, the standard library, then installed packages.
- A package is a folder with `__init__.py`. Use relative imports inside it.
- Guard your entry point with `if __name__ == "__main__":` and exit with a status code.
- Always work in a virtual environment. Record versions with `pip freeze > requirements.txt`.

**Next:** Python 9 introduces classes and dataclasses for modelling things like hosts and jobs.
