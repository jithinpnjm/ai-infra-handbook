---
id: "py-03"
title: "Python 3: Lists, tuples, dictionaries and sets"
sidebar_label: "Python 3: Lists, dicts and sets"
sidebar_position: 3
description: "The four collection types, when to use each, the everyday operations, and a worked example that counts log levels and unique hosts."
---

# Python 3: Lists, tuples, dictionaries and sets

**Time:** about 75 minutes. **You need:** Python 2. **You will build:** a counter that summarises a list of log lines.

A single value is rarely enough. You have many hosts, many log lines, many metrics. Python gives you four built-in **collections** to hold groups of values. Learning which one to reach for is half of writing good Python.

![Decision chart: list, tuple, dict, set with one-line descriptions](./img/py03-choose.svg)

*Figure 3.1. Pick by the job: an ordered pile, a fixed group, a lookup table, or a bag of unique items.*

## 3.1 Lists

A **list** holds items in order. You can add, remove and change items.

![A list of three hosts with index numbers and common operations](./img/py03-list.svg)

*Figure 3.2. A list and its everyday operations.*

```python
hosts = ["gpu-01", "gpu-02", "gpu-03"]
print(hosts[0])
print(hosts[-1])
print(len(hosts))

hosts.append("gpu-04")
print(hosts)

hosts.remove("gpu-02")
print(hosts)

last = hosts.pop()
print(last, hosts)

hosts[0] = "gpu-00"
print(hosts)
```

```text
gpu-01
gpu-03
3
['gpu-01', 'gpu-02', 'gpu-03', 'gpu-04']
['gpu-01', 'gpu-03', 'gpu-04']
gpu-04 ['gpu-01', 'gpu-03']
['gpu-00', 'gpu-03']
```

What each line does:

- Square brackets with commas make a list. Positions start at 0, and `-1` is the last item, exactly like text.
- `append` adds to the end. `remove` deletes the first item equal to the value you give.
- `pop()` removes the last item **and gives it back**, so you can store it.
- `hosts[0] = "gpu-00"` replaces an item. Unlike text, lists can be changed in place.

More list tools:

```python
nums = [5, 2, 9, 1]
print(sorted(nums))
print(nums)
nums.sort()
print(nums)
print(nums[1:3])
print(9 in nums)
print(nums + [10, 11])
print(list(range(5)))
```

```text
[1, 2, 5, 9]
[5, 2, 9, 1]
[1, 2, 5, 9]
[2, 5]
True
[1, 2, 5, 9, 10, 11]
[0, 1, 2, 3, 4]
```

- `sorted(nums)` returns a **new** sorted list and leaves `nums` alone. `nums.sort()` sorts **in place** and returns nothing. Mixing these up is a classic bug: `nums = nums.sort()` sets `nums` to `None`.
- Slicing works the same as for text: `nums[1:3]` is positions 1 and 2.
- `in` tests for membership. `+` joins two lists into a new one.
- `range(5)` gives the numbers 0 to 4. `list(...)` turns it into a real list.

### Going through a list

To do something with each item, use a `for` loop. The next chapter explains loops fully. For now, learn the shape:

```python
hosts = ["gpu-01", "gpu-02"]
for host in hosts:
    print("checking", host)
```

```text
checking gpu-01
checking gpu-02
```

`for host in hosts:` means "for each item in `hosts`, call it `host`, and run the indented lines". The four spaces of indentation are required. They tell Python which lines belong inside the loop.

## 3.2 Tuples

A **tuple** is like a list that cannot be changed after it is made. Use round brackets.

```python
point = ("gpu-01", 8)
print(point[0], point[1])

name, count = point
print(name, count)

single = ("only",)
print(type(single))
```

```text
gpu-01 8
gpu-01 8
<class 'tuple'>
```

- You read items by position, just like a list.
- `name, count = point` is **unpacking**: each name receives one item.
- A tuple with one item needs a trailing comma: `("only",)`. Without the comma the brackets are just grouping.

Use a tuple for a small fixed group of related values, such as `(host, port)` or `(x, y)`. Functions that return several values return a tuple.

## 3.3 Dictionaries

A **dictionary** (`dict`) stores pairs: a **key** and its **value**. You look values up by key instead of by position.

![A dictionary with keys host, temp and ok pointing at their values](./img/py03-dict.svg)

*Figure 3.3. Keys on the left find values on the right.*

```python
gpu = {"host": "gpu-07", "temp": 91.5, "ok": False}
print(gpu["temp"])

gpu["temp"] = 70.2
gpu["rack"] = "R12"
print(gpu)

print(gpu.get("fan", "unknown"))
print("host" in gpu)
print(list(gpu.keys()))
print(list(gpu.values()))

del gpu["ok"]
print(len(gpu))
```

```text
91.5
{'host': 'gpu-07', 'temp': 70.2, 'ok': False, 'rack': 'R12'}
unknown
True
['host', 'temp', 'ok', 'rack']
['gpu-07', 70.2, False, 'R12']
3
```

Key points:

- `gpu["temp"]` reads a value. If the key is missing you get a `KeyError`.
- `gpu["rack"] = "R12"` adds a key if it is new, or replaces the value if it exists.
- `gpu.get("fan", "unknown")` is the safe read: it returns the default instead of an error.
- `"host" in gpu` checks keys, not values.
- `.keys()`, `.values()` and `.items()` give the keys, the values, and the (key, value) pairs.
- Dicts remember the order in which keys were added.

### Looping over a dictionary

```python
temps = {"gpu-01": 71.5, "gpu-02": 83.0, "gpu-03": 65.2}
for host, temp in temps.items():
    print(f"{host}: {temp}")
```

```text
gpu-01: 71.5
gpu-02: 83.0
gpu-03: 65.2
```

`.items()` gives pairs, and the loop unpacks each pair into `host` and `temp`.

### Nested data

Real data nests: a dict inside a list, a list inside a dict. This is exactly what JSON from an API looks like.

```python
cluster = {
    "name": "train-a",
    "nodes": [
        {"host": "gpu-01", "gpus": 8},
        {"host": "gpu-02", "gpus": 4},
    ],
}
print(cluster["nodes"][1]["host"])
total = 0
for node in cluster["nodes"]:
    total += node["gpus"]
print(total)
```

```text
gpu-02
12
```

Read `cluster["nodes"][1]["host"]` from left to right: the dict, then the key `nodes` (a list), then position 1 (a dict), then the key `host`. `total += node["gpus"]` is a short way to write `total = total + node["gpus"]`.

## 3.4 Sets

A **set** holds unique items with no order. Its main jobs are removing duplicates and asking "is this in the group?" quickly.

```python
seen = {"gpu-01", "gpu-02", "gpu-01"}
print(len(seen))

seen.add("gpu-03")
print("gpu-02" in seen)

a = {"gpu-01", "gpu-02", "gpu-03"}
b = {"gpu-02", "gpu-03", "gpu-04"}
print(sorted(a & b))
print(sorted(a | b))
print(sorted(a - b))
print(sorted(set([3, 1, 3, 2, 1])))
```

```text
2
True
['gpu-02', 'gpu-03']
['gpu-01', 'gpu-02', 'gpu-03', 'gpu-04']
['gpu-01']
[1, 2, 3]
```

- Curly brackets with items (no colons) make a set. Duplicates vanish, so the first set has 2 items.
- `a & b` is the items in **both**. `a | b` is the items in **either**. `a - b` is the items in `a` but **not** in `b`. This is how you compare "hosts in the inventory" with "hosts that reported in".
- `set(list)` removes duplicates from a list. We wrap it in `sorted(...)` because a set has no order, and printing a sorted list makes the output predictable.
- An empty set is `set()`. The brackets `{}` make an empty dict, not an empty set.

## 3.5 Copies and sharing

Two names can point at the same list. This surprises everyone once.

```python
a = [1, 2, 3]
b = a
b.append(4)
print(a)

c = a.copy()
c.append(5)
print(a, c)
```

```text
[1, 2, 3, 4]
[1, 2, 3, 4] [1, 2, 3, 4, 5]
```

`b = a` does not copy the list. It sticks a second name tag on the same list, so changing it through `b` changes what `a` sees. `a.copy()` makes a separate list. Use `copy()` whenever you want your own version. (This follows from the name-tag picture in Python 1.)

## 3.6 Mini-project: summarise log lines

```python
lines = [
    "10:00 INFO gpu-01 started",
    "10:01 ERROR gpu-02 ecc error",
    "10:02 INFO gpu-01 heartbeat",
    "10:03 ERROR gpu-02 ecc error",
    "10:04 WARN gpu-03 hot",
]

counts = {}
hosts = set()

for line in lines:
    parts = line.split()
    level = parts[1]
    host = parts[2]
    counts[level] = counts.get(level, 0) + 1
    hosts.add(host)

print(counts)
print(sorted(hosts))
```

```text
{'INFO': 2, 'ERROR': 2, 'WARN': 1}
['gpu-01', 'gpu-02', 'gpu-03']
```

Line by line:

1. `counts = {}` starts an empty dict. `hosts = set()` starts an empty set.
2. The loop takes each line and splits it into words. Position 1 is the level, position 2 is the host.
3. `counts.get(level, 0) + 1` is the key line. It reads the current count (or 0 if we have not seen this level yet), adds one, and stores it back. This "count with a dict" pattern appears everywhere.
4. `hosts.add(host)` records the host. Duplicates are ignored automatically.

## 3.7 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| `nums = nums.sort()` | `nums` becomes `None` | `.sort()` returns nothing. Use `nums.sort()` alone, or `sorted(nums)`. |
| `b = a` to copy a list | Both names change together | `b = a.copy()` |
| Reading a missing key with `d["x"]` | `KeyError` | `d.get("x", default)` |
| `{}` for an empty set | You get a dict | `set()` |
| Changing a list while looping over it | Items are skipped | Loop over a copy, or build a new list. |
| Expecting a set to keep order | Order looks random | Use `sorted(...)` when printing. |

## 3.8 Practice

1. Given `nums = [4, 8, 15, 16, 23, 42]`, print the largest, the smallest, and the sum.
2. Make a dict that maps each name in `["a", "b", "c"]` to its position (`a` to 0, `b` to 1, `c` to 2) using a loop.
3. Two sets of hosts: `inventory = {"a", "b", "c", "d"}` and `reported = {"a", "c"}`. Print which hosts are missing.
4. Remove duplicates from `[3, 1, 3, 2, 1]` and keep the original order of first appearance.

<details>
<summary>Answers</summary>

1. `print(max(nums), min(nums), sum(nums))` prints `42 4 108`.
2. ```python
   result = {}
   for i, h in enumerate(["a", "b", "c"]):
       result[h] = i
   print(result)
   ```
   This prints `{'a': 0, 'b': 1, 'c': 2}`. `enumerate` gives a counter and the item together.
3. `print(sorted(inventory - reported))` prints `['b', 'd']`.
4. ```python
   seen = set()
   out = []
   for x in [3, 1, 3, 2, 1]:
       if x not in seen:
           seen.add(x)
           out.append(x)
   print(out)
   ```
   This prints `[3, 1, 2]`. (`if` is covered in the next chapter.)

</details>

## 3.9 Check yourself

1. What is the difference between a list and a tuple?
2. What does `d.get("x", 0)` do that `d["x"]` does not?
3. What is the difference between `sorted(nums)` and `nums.sort()`?
4. What does `{1, 2, 2, 3}` contain?
5. How do you write an empty set?
6. Why does `b = a` followed by `b.append(1)` change `a`?

<details>
<summary>Answers</summary>

1. A list can be changed after it is made. A tuple cannot.
2. It returns the default (0) instead of raising `KeyError` when the key is missing.
3. `sorted` returns a new list. `.sort()` changes the list in place and returns `None`.
4. `{1, 2, 3}`: duplicates are removed.
5. `set()`.
6. Both names point at the same list. Use `a.copy()` for a separate list.

</details>

## 3.10 What you learned

- Lists are ordered and changeable. Tuples are ordered and fixed.
- Dicts look up values by key. `get` is the safe read.
- Sets hold unique items and support `&`, `|` and `-`.
- A `for` loop visits each item of a collection.
- Assignment shares objects. `copy()` makes your own version.
- Counting with a dict (`counts[k] = counts.get(k, 0) + 1`) is a pattern you will use constantly.

**Next:** Python 4 covers decisions (`if`) and loops (`for`, `while`) in depth.
