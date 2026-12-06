---
id: "py-05"
title: "Python 5: Functions"
sidebar_label: "Python 5: Functions"
sidebar_position: 5
description: "Defining and calling functions, parameters and return values, defaults, keyword arguments, scope, docstrings, small testing habits and a worked example."
---

# Python 5: Functions

**Time:** about 60 minutes. **You need:** Python 4. **You will build:** a small set of reusable temperature-checking functions.

A **function** is a named block of code you can run whenever you want. Instead of copying the same five lines in ten places, you write them once and call them by name. Functions are how real programs stay readable.

## 5.1 Your first function

![Annotated function definition and two calls](./img/py05-anatomy.svg)

*Figure 5.1. A function has a name, inputs (parameters) and usually a return value.*

```python
def classify(temp, limit=80):
    if temp > limit:
        return "HOT"
    return "OK"

print(classify(86))
print(classify(86, limit=90))
print(classify(60))
```

```text
HOT
OK
OK
```

What each part does:

- `def classify(temp, limit=80):` **defines** the function. Defining does not run it. The names in the brackets are **parameters**: placeholders for the values the caller gives.
- `limit=80` gives the parameter a **default**. If the caller leaves it out, 80 is used.
- The indented lines are the **body**.
- `return "HOT"` sends a value back to the caller and **ends the function immediately**. The `return "OK"` below is only reached when the `if` was false.
- `classify(86)` **calls** it. The value you pass in is an **argument**. Python runs the body with `temp = 86`, and the call becomes the returned value, so `print` shows `HOT`.

## 5.2 print is not return

This is the number one beginner confusion.

```python
def show_double(x):
    print(x * 2)

def get_double(x):
    return x * 2

a = show_double(5)
b = get_double(5)
print(a, b)
```

```text
10
None 10
```

`show_double` only prints. It gives back `None`, so `a` is `None`. `get_double` returns the number, so `b` is `10` and can be used in further calculations. **Return values, print only for the user.** Functions that return are far easier to reuse and to test.

## 5.3 Passing values

![Four ways to pass arguments to a function](./img/py05-calls.svg)

*Figure 5.2. Positional, keyword, default and unpacked arguments.*

```python
def describe(host, gpus=8, rack="R1"):
    return f"{host}: {gpus} GPUs in {rack}"

print(describe("gpu-01"))
print(describe("gpu-02", 4))
print(describe("gpu-03", rack="R7"))
print(describe(rack="R9", host="gpu-04"))

args = ["gpu-05", 2]
opts = {"rack": "R3"}
print(describe(*args, **opts))
```

```text
gpu-01: 8 GPUs in R1
gpu-02: 4 GPUs in R1
gpu-03: 8 GPUs in R7
gpu-04: 8 GPUs in R9
gpu-05: 2 GPUs in R3
```

- **Positional**: values match parameters by order.
- **Keyword**: `rack="R7"` matches by name, so you can skip parameters and use any order. Keyword arguments make calls self-explanatory.
- **Defaults** are used for anything not given. Parameters with defaults must come after those without.
- `*args` spreads a list into positional arguments. `**opts` spreads a dict into keyword arguments.

### Returning several values

```python
def min_max(values):
    return min(values), max(values)

low, high = min_max([4, 9, 2])
print(low, high)
print(min_max([4, 9, 2]))
```

```text
2 9
(2, 9)
```

Returning `a, b` actually returns one **tuple**. The caller unpacks it into two names.

## 5.4 Scope: where names live

Names made inside a function exist only inside it.

![Scope diagram showing global and local names](./img/py05-scope.svg)

*Figure 5.3. A local name disappears when the function returns.*

```python
LIMIT = 80

def check(t):
    result = t > LIMIT
    return result

print(check(90))
try:
    print(result)
except NameError as e:
    print("error:", e)
```

```text
True
error: name 'result' is not defined
```

- `LIMIT` is defined outside, so the function can **read** it.
- `result` is **local**. Outside the function it does not exist, so `print(result)` fails with `NameError`. (The `try`/`except` lines catch that error so the script continues. They are explained in chapter 7.)

Two habits will save you pain:

1. Prefer passing values **in** through parameters and getting results **out** through `return`.
2. Do not assign to a global name inside a function. If you need to keep state, use a dict or, later, a class.

## 5.5 The mutable default trap

Do not use a list or dict as a default value.

```python
def add_host(host, hosts=[]):
    hosts.append(host)
    return hosts

print(add_host("a"))
print(add_host("b"))
```

```text
['a']
['a', 'b']
```

The default list is created **once**, when the function is defined, and then shared by every call. The second call sees the first call's data. The fix is to use `None` and create a fresh list inside:

```python
def add_host(host, hosts=None):
    if hosts is None:
        hosts = []
    hosts.append(host)
    return hosts

print(add_host("a"))
print(add_host("b"))
```

```text
['a']
['b']
```

## 5.6 Docstrings and good names

The first line inside a function can be a string that explains it. This is a **docstring**, and `help(function)` shows it.

```python
def average(values):
    """Return the mean of a non-empty list of numbers."""
    return sum(values) / len(values)

print(average([2, 4, 9]))
print(average.__doc__)
```

```text
5.0
Return the mean of a non-empty list of numbers.
```

Good function habits:

- Name it with a verb: `parse_line`, `check_temp`, `load_hosts`.
- Do one job. If you need "and" to describe it, split it.
- Keep it short enough to read without scrolling.
- Return a value rather than print, unless printing is the job.

## 5.7 Functions are values

A function name is just a name tag, like any variable, so you can pass a function to another function. This is used constantly for sorting.

```python
hosts = [("gpu-01", 71.5), ("gpu-02", 83.0), ("gpu-03", 65.2)]

def by_temp(item):
    return item[1]

print(sorted(hosts, key=by_temp))
print(sorted(hosts, key=lambda item: item[1], reverse=True))
```

```text
[('gpu-03', 65.2), ('gpu-01', 71.5), ('gpu-02', 83.0)]
[('gpu-02', 83.0), ('gpu-01', 71.5), ('gpu-03', 65.2)]
```

- `key=by_temp` tells `sorted` how to rank each item: call `by_temp` on it and sort by the result. Notice there are no brackets after `by_temp`: we pass the function itself, we do not call it.
- `lambda item: item[1]` is a tiny unnamed function written on one line. It means the same as `by_temp`. Use `lambda` only for short one-liners.

## 5.8 Mini-project: temperature toolkit

```python
def parse_reading(line):
    """Turn 'gpu-07 91.5' into ('gpu-07', 91.5)."""
    host, temp = line.split()
    return host, float(temp)

def classify(temp, warn=80, crit=90):
    if temp > crit:
        return "CRITICAL"
    if temp > warn:
        return "WARN"
    return "OK"

def summarize(lines):
    counts = {"OK": 0, "WARN": 0, "CRITICAL": 0}
    for line in lines:
        host, temp = parse_reading(line)
        counts[classify(temp)] += 1
    return counts

data = ["gpu-01 71.5", "gpu-02 83.0", "gpu-03 65.2", "gpu-04 93.1"]
print(summarize(data))
print(classify(85, warn=85))
```

```text
{'OK': 2, 'WARN': 1, 'CRITICAL': 1}
OK
```

Line by line:

1. `parse_reading` does one job: it turns text into a host and a number.
2. `classify` decides the level. It uses two defaults, so callers can change the thresholds by name.
3. `summarize` combines the other two. It never needs to know **how** a line is parsed.
4. The last line shows the benefit of keyword arguments: `classify(85, warn=85)` is `OK` because 85 is not greater than 85.

Small functions that call each other are the basic building block of every larger program.

## 5.9 Testing your function

Write a quick check using `assert`. If the claim is false, Python stops with an `AssertionError`.

```python
def classify(temp, limit=80):
    return "HOT" if temp > limit else "OK"

assert classify(90) == "HOT"
assert classify(80) == "OK"
assert classify(10) == "OK"
print("all checks passed")
```

```text
all checks passed
```

Asserting the edge (exactly 80) catches off-by-one mistakes. Chapter 14 introduces a proper test tool.

## 5.10 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Printing instead of returning | The result is `None` when you use it | `return` the value. |
| Forgetting `()` when calling | You get `<function ...>` instead of a result | `classify(86)`, not `classify`. |
| Mutable default (`hosts=[]`) | Data leaks between calls | Default to `None`. |
| Defining a function after the code that calls it | `NameError` | Define first, call later. |
| Code after `return` | It never runs | Put `return` last. |

## 5.11 Practice

1. Write `is_even(n)` that returns `True` or `False`.
2. Write `count_words(text)` that returns how many words are in `text`.
3. Write `clamp(x, low, high)` that returns `x` limited to the range.
4. Write `top_hot(readings, n=2)` that takes a dict of host to temperature and returns the `n` hottest host names.

<details>
<summary>Answers</summary>

1. ```python
   def is_even(n):
       return n % 2 == 0
   ```
2. ```python
   def count_words(text):
       return len(text.split())
   ```
3. ```python
   def clamp(x, low, high):
       return max(low, min(x, high))
   ```
4. ```python
   def top_hot(readings, n=2):
       ranked = sorted(readings, key=readings.get, reverse=True)
       return ranked[:n]
   ```
   Passing `readings.get` as the key sorts the host names by their temperature.

</details>

## 5.12 Check yourself

1. What is the difference between a parameter and an argument?
2. What does a function return if it has no `return` line?
3. Why is `def f(x, items=[])` dangerous?
4. What does `sorted(items, key=len)` pass to `len`?
5. What is the difference between `f` and `f()`?
6. Which names can a function read without being passed them?

<details>
<summary>Answers</summary>

1. A parameter is the name in the definition. An argument is the value you pass in the call.
2. `None`.
3. The default list is created once and shared across all calls.
4. Each item. `sorted` calls `len(item)` and ranks by the result.
5. `f` is the function itself. `f()` calls it and gives its result.
6. Its own locals and any names defined outside it (globals), but it is better to pass values in.

</details>

## 5.13 What you learned

- `def` defines a function. A call runs its body and returns a value.
- Return values, do not print them (unless printing is the job).
- Arguments can be positional, keyword, defaulted or unpacked.
- Names made inside a function are local.
- Never use a list or dict as a default value.
- Functions can be passed around like any value, for example as `key=` for sorting.
- Build bigger things from small functions that each do one job.

**Next:** Python 6 reads and writes files, JSON and CSV.
