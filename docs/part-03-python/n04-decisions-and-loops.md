---
id: "py-04"
title: "Python 4: Decisions and loops"
sidebar_label: "Python 4: Decisions and loops"
sidebar_position: 4
description: "if/elif/else, comparisons and, or, not, truthiness, for and while loops, break and continue, range, enumerate, zip, and a worked example that classifies GPU temperatures."
---

# Python 4: Decisions and loops

**Time:** about 60 minutes. **You need:** Python 3. **You will build:** a script that classifies many GPU temperatures and stops on the first critical one.

A program that always does the same thing is not very useful. This chapter teaches the two tools that make programs react to data: **decisions** (`if`) and **loops** (`for`, `while`).

## 4.1 Comparisons give True or False

```python
temp = 86
print(temp > 80)
print(temp == 86)
print(temp != 90)
print(temp >= 86)
print(70 < temp < 90)
```

```text
True
True
True
True
True
```

| Symbol | Meaning |
|---|---|
| `==` | equal to |
| `!=` | not equal to |
| `<`, `<=` | less than, less than or equal |
| `>`, `>=` | greater than, greater than or equal |

Python lets you chain: `70 < temp < 90` reads like maths and means `70 < temp and temp < 90`.

## 4.2 if, elif, else

![Flow diagram: temp 86 is tested against 90 then 80 and ends at WARN](./img/py04-ifelse.svg)

*Figure 4.1. Python checks the tests from top to bottom and runs the first one that is true.*

```python
temp = 86

if temp > 90:
    level = "CRITICAL"
elif temp > 80:
    level = "WARN"
else:
    level = "OK"

print(level)
```

```text
WARN
```

Rules to remember:

- Each test line ends with a **colon** `:`.
- The lines that belong to it are **indented** by four spaces. Indentation is how Python knows where a block starts and ends. There are no curly brackets.
- `elif` means "else, if". `else` has no test and catches everything left.
- Only one block runs. Here `temp > 80` is true, so `level` is `"WARN"`, and the `else` is skipped.

Order matters. If you tested `temp > 80` first, a temperature of 95 would be labelled `WARN` and the `CRITICAL` test would never be reached.

## 4.3 Combining tests: and, or, not

```python
temp = 75
fan_ok = True
in_service = False

print(temp < 80 and fan_ok)
print(temp > 90 or not fan_ok)
print(not in_service)
```

```text
True
False
True
```

- `and` is true only if both sides are true.
- `or` is true if at least one side is true.
- `not` flips True and False.

## 4.4 Truthiness: values that count as false

You can use almost any value as a test. These count as **false**: `False`, `None`, `0`, `0.0`, `""` (empty text), `[]` (empty list), `{}` (empty dict), `set()`. Everything else counts as true.

```python
hosts = []

if hosts:
    print("have hosts")
else:
    print("no hosts")

name = "gpu-01"
if name:
    print("name is set")
```

```text
no hosts
name is set
```

`if hosts:` is the usual Python way to ask "is this list non-empty?". One trap: `0` is false, so `if count:` is false when `count` is a valid zero. When zero is a real answer, write `if count is not None:` instead.

### Comparing with None

`None` is Python's "nothing here" value. Compare with `is`, not `==`:

```python
result = None
print(result is None)
print(result is not None)
```

```text
True
False
```

## 4.5 for loops

A `for` loop repeats a block once for each item.

![A list of three hosts feeding a for loop that prints three lines](./img/py04-for.svg)

*Figure 4.2. The loop variable takes each item in turn. The loop ends when the items run out.*

```python
hosts = ["gpu-01", "gpu-02", "gpu-03"]

for host in hosts:
    print("check", host)

print("done")
```

```text
check gpu-01
check gpu-02
check gpu-03
done
```

The last `print` is not indented, so it runs once, after the loop.

### range: loop a number of times

```python
for i in range(3):
    print(i)

print(list(range(2, 8, 2)))
print(list(range(5, 0, -1)))
```

```text
0
1
2
[2, 4, 6]
[5, 4, 3, 2, 1]
```

`range(n)` counts 0 up to `n - 1`. `range(start, stop, step)` gives more control. Like slices, the stop value is not included.

### enumerate: item and position together

```python
for i, host in enumerate(["a", "b", "c"], start=1):
    print(i, host)
```

```text
1 a
2 b
3 c
```

Use `enumerate` instead of manual counters. `start=1` begins the count at 1.

### zip: walk two lists side by side

```python
hosts = ["gpu-01", "gpu-02", "gpu-03"]
temps = [71.5, 83.0, 65.2]

for host, temp in zip(hosts, temps):
    print(f"{host}: {temp}")
```

```text
gpu-01: 71.5
gpu-02: 83.0
gpu-03: 65.2
```

`zip` pairs the first with the first, the second with the second, and so on. It stops at the shorter list.

## 4.6 while loops

A `while` loop repeats as long as its test is true. Use it when you do not know in advance how many rounds you need, for example waiting for a service to come up.

![While loop flow with break and continue](./img/py04-while.svg)

*Figure 4.3. The test runs before every round. `break` leaves at once. `continue` jumps to the next round.*

```python
attempt = 0
while attempt < 3:
    attempt += 1
    print("try", attempt)
print("finished")
```

```text
try 1
try 2
try 3
finished
```

`attempt += 1` means `attempt = attempt + 1`. If you forget this line, the test never becomes false and the loop runs forever. Press `Ctrl+C` to stop a runaway script.

## 4.7 break and continue

```python
temps = [70, 82, 91, 60]

for t in temps:
    if t < 75:
        continue
    print("high:", t)
    if t > 90:
        print("critical, stopping")
        break
```

```text
high: 82
high: 91
critical, stopping
```

Walk through it:

1. `70` is below 75, so `continue` skips the rest of this round.
2. `82` prints. It is not above 90, so the loop carries on.
3. `91` prints, then `break` leaves the loop. The value `60` is never looked at.

### for ... else

A loop can have an `else` that runs only if the loop finished **without** `break`. It is useful for "search, and do something if not found":

```python
for h in ["gpu-01", "gpu-02"]:
    if h == "gpu-09":
        print("found")
        break
else:
    print("not found")
```

```text
not found
```

## 4.8 Mini-project: classify temperatures

```python
readings = {"gpu-01": 71.5, "gpu-02": 83.0, "gpu-03": 65.2, "gpu-04": 93.1, "gpu-05": 70.0}

counts = {"OK": 0, "WARN": 0, "CRITICAL": 0}

for host, temp in readings.items():
    if temp > 90:
        level = "CRITICAL"
    elif temp > 80:
        level = "WARN"
    else:
        level = "OK"
    counts[level] += 1
    print(f"{host:8} {temp:5.1f}  {level}")
    if level == "CRITICAL":
        print("stop: page the on-call engineer")
        break

print(counts)
```

```text
gpu-01    71.5  OK
gpu-02    83.0  WARN
gpu-03    65.2  OK
gpu-04    93.1  CRITICAL
stop: page the on-call engineer
{'OK': 2, 'WARN': 1, 'CRITICAL': 1}
```

Line by line:

1. `readings` is a dict from host to temperature. `counts` starts every level at zero.
2. The loop gives a host and its temperature on each round.
3. The `if/elif/else` picks a level.
4. `counts[level] += 1` adds one to that level's counter.
5. `{host:8}` pads the host to 8 characters, and `{temp:5.1f}` shows the temperature in 5 characters with one decimal, so the columns line up.
6. When a critical reading is found, the loop prints a message and uses `break`. `gpu-05` is never checked, which is why `OK` is 2, not 3.

## 4.9 Common mistakes

| Mistake | What you see | Fix |
|---|---|---|
| Missing colon after `if` or `for` | `SyntaxError: expected ':'` | Add `:` at the end of the line. |
| Wrong indentation | `IndentationError` | Use four spaces. Do not mix tabs and spaces. |
| `if x = 5:` | `SyntaxError` | Use `==` to compare. |
| Loop never ends | The script hangs | Make sure something changes the test. |
| `if count:` when 0 is valid | Zero is treated as missing | `if count is not None:` |
| Changing a list while looping over it | Items skipped | Build a new list instead. |

## 4.10 Practice

1. Print the numbers from 1 to 10 that are divisible by 3.
2. Given `[4, 8, 15, 16, 23, 42]`, add up only the even numbers.
3. Loop over `["a", "b", "c"]` and `[1, 2, 3]` together and print `a=1`, `b=2`, `c=3`.
4. Write a loop that doubles a number starting from 1 until it is above 100, and prints how many doublings it took.

<details>
<summary>Answers</summary>

1. ```python
   for n in range(1, 11):
       if n % 3 == 0:
           print(n)
   ```
   This prints 3, 6 and 9.
2. ```python
   total = 0
   for n in [4, 8, 15, 16, 23, 42]:
       if n % 2 == 0:
           total += n
   print(total)
   ```
   This prints `70`.
3. ```python
   for k, v in zip(["a", "b", "c"], [1, 2, 3]):
       print(f"{k}={v}")
   ```
4. ```python
   n = 1
   steps = 0
   while n <= 100:
       n *= 2
       steps += 1
   print(steps)
   ```
   This prints `7` (1 doubles to 128 in seven steps).

</details>

## 4.11 Check yourself

1. Why does the order of `if` and `elif` tests matter?
2. What does `70 < temp < 90` mean?
3. Name three values that count as false.
4. What is the difference between `break` and `continue`?
5. What does `range(2, 8, 2)` produce?
6. When would you use `while` instead of `for`?

<details>
<summary>Answers</summary>

1. Python runs the first block whose test is true and skips the rest, so a broad test placed first hides narrower ones.
2. `temp` is greater than 70 and less than 90.
3. Any of: `False`, `None`, `0`, `""`, `[]`, `{}`.
4. `break` leaves the loop completely. `continue` skips to the next round.
5. `2, 4, 6`.
6. When you do not know how many rounds you need, for example "retry until the service answers".

</details>

## 4.12 What you learned

- Comparisons give `True` or `False`. Combine them with `and`, `or`, `not`.
- `if/elif/else` runs the first matching block. Indentation shows which lines belong to it.
- Empty values are false. Compare with `None` using `is`.
- `for` visits each item. `range`, `enumerate` and `zip` cover the common cases.
- `while` repeats until a test is false. `break` and `continue` change the flow.

**Next:** Python 5 shows how to package code into functions you can reuse.
