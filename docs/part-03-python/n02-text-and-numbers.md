---
id: "py-02"
title: "Python 2: Text and numbers"
sidebar_label: "Python 2: Text and numbers"
sidebar_position: 2
description: "Strings, slicing, the everyday string methods, f-string formatting, numbers and operators, and how to parse one log line."
---

# Python 2: Text and numbers

**Time:** about 60 minutes. **You need:** Python 1. **You will build:** a parser that turns one log line into named values.

Infrastructure work is mostly text: log lines, hostnames, config files, command output. Numbers come second: counts, temperatures, byte sizes. This chapter gives you the small set of tools that covers most day-to-day work.

## 2.1 Text values (strings)

A piece of text is called a **string** (`str`). Use single or double quotes. They mean the same thing.

```python
a = "gpu-01"
b = 'gpu-01'
print(a == b)
print(len(a))
```

```text
True
6
```

- `a == b` asks "are these equal?" and gives `True` or `False`. Two equal signs compare. One equal sign stores.
- `len(a)` counts the characters: `g`, `p`, `u`, `-`, `0`, `1` is 6.

For text with several lines, use triple quotes:

```python
banner = """line one
line two"""
print(banner)
```

```text
line one
line two
```

Special characters use a backslash: `\n` is a new line, `\t` is a tab. To write a backslash itself, write `\\`. Strings that contain many backslashes (Windows paths, regular expressions) are easier with a **raw string**: `r"C:\temp\new"`.

## 2.2 Indexing and slicing

Each character has a position number, starting at 0. You can also count from the end with negative numbers.

![Diagram: gpu-node-07 with index numbers above and below](./img/py02-slicing.svg)

*Figure 2.1. Positions count from 0 on the left and from -1 on the right. A slice `[a:b]` stops before `b`.*

```python
text = "gpu-node-07"
print(text[0])
print(text[-1])
print(text[4:8])
print(text[:3])
print(text[-2:])
print(text[::2])
```

```text
g
7
node
gpu
07
gund-7
```

- `text[0]` is the first character. `text[-1]` is the last.
- `text[4:8]` starts at position 4 and stops **before** 8, so you get positions 4, 5, 6, 7.
- Leaving a side empty means "from the start" or "to the end": `text[:3]` and `text[-2:]`.
- `text[::2]` takes every second character. The third number is the step.

Strings cannot be changed in place. `text[0] = "x"` is an error. You always build a new string instead.

## 2.3 The methods you will use every day

A **method** is a function that belongs to a value. You call it with a dot: `value.method()`.

![Table of six string methods with examples](./img/py02-methods.svg)

*Figure 2.2. Every string method returns a new string. The original is untouched.*

```python
line = "  GPU-07, 91.5 ,ERROR  "
clean = line.strip()
print(repr(clean))
print(clean.lower())

parts = clean.split(",")
print(parts)

parts = [p.strip() for p in parts]
print(parts)

print("-".join(parts))
print("gpu-07".replace("-", "_"))
print("gpu-07".startswith("gpu"))
print("ERROR" in clean)
print(clean.find("91"))
```

```text
'GPU-07, 91.5 ,ERROR'
gpu-07, 91.5 ,error
['GPU-07', ' 91.5 ', 'ERROR']
['GPU-07', '91.5', 'ERROR']
GPU-07-91.5-ERROR
gpu_07
True
True
8
```

What each part does:

- `line.strip()` removes spaces from both ends. `repr(...)` prints the text with its quotes so you can see the edges.
- `clean.lower()` makes a lowercase copy.
- `clean.split(",")` cuts the text at every comma and gives a **list** of pieces. The pieces still have stray spaces.
- `[p.strip() for p in parts]` makes a new list where each piece is stripped. This is a list comprehension. It reads "for each `p` in `parts`, give `p.strip()`". You will study it in a later chapter. For now, just read it as a loop in one line.
- `"-".join(parts)` is the opposite of split: it glues the list together using `-` between pieces.
- `replace`, `startswith`, `in` and `find` change or test the text. `in` asks "does this text contain that text?". `find` returns the position, or `-1` if not found.

Remember: none of these change `line`. If you want the result, save it: `line = line.strip()`.

## 2.4 Putting values into text (f-strings)

You met f-strings in Python 1. They also control how a value looks.

```python
name = "gpu-07"
temp = 91.456
used = 0.8731
size = 1234567

print(f"{name} is at {temp:.1f} C")
print(f"usage {used:.1%}")
print(f"{size:,} bytes")
print(f"[{name:>10}]")
print(f"[{name:<10}]")
print(f"[{7:03d}]")
```

```text
gpu-07 is at 91.5 C
usage 87.3%
1,234,567 bytes
[    gpu-07]
[gpu-07    ]
[007]
```

After the colon comes a **format code**:

| Code | Meaning | Example result |
|---|---|---|
| `.1f` | one digit after the decimal point | `91.5` |
| `.1%` | multiply by 100, add a percent sign | `87.3%` |
| `,` | thousands separators | `1,234,567` |
| `>10` | right-align in 10 characters | `    gpu-07` |
| `<10` | left-align in 10 characters | `gpu-07    ` |
| `03d` | whole number, pad with zeros to 3 characters | `007` |

## 2.5 Numbers

Python has whole numbers (`int`) and decimal numbers (`float`).

![Table of arithmetic operators with examples](./img/py02-numbers.svg)

*Figure 2.3. The operators you will use. Division with `/` always gives a float.*

```python
print(7 + 3, 7 - 3, 7 * 3)
print(7 / 2)
print(7 // 2)
print(7 % 2)
print(2 ** 10)
print(10 / 5)
```

```text
10 4 21
3.5
3
1
1024
2.0
```

Notice that `10 / 5` is `2.0`, not `2`. Division always returns a float. When you want a whole number, use `//` or wrap the result in `int(...)`.

A common use of `%` is "every N-th item", for example `i % 10 == 0` is true when `i` is 0, 10, 20 and so on.

### Decimal numbers are slightly inexact

```python
print(0.1 + 0.2)
print(0.1 + 0.2 == 0.3)
print(round(0.1 + 0.2, 2))
print(abs(0.1 + 0.2 - 0.3) < 1e-9)
```

```text
0.30000000000000004
False
0.3
True
```

Computers store decimals in binary, and 0.1 cannot be stored exactly. This is true in every language, not just Python. Two rules follow:

1. For display, use `round(x, 2)` or an f-string like `{x:.2f}`.
2. Never compare floats with `==`. Check that they are close instead. For money, use whole cents (integers).

### Handy number functions

```python
values = [3, 9, 4]
print(min(values), max(values), sum(values))
print(sum(values) / len(values))
print(round(3.14159, 2))
print(abs(-5))
print(divmod(17, 5))
```

```text
3 9 16
5.333333333333333
3.14
5
(3, 2)
```

`divmod(17, 5)` gives the quotient and the remainder together: 17 is 3 times 5 plus 2.

## 2.6 Converting between text and numbers

Data from files, APIs and the command line arrives as text. Convert it before you do maths.

```python
raw = "91.5"
temp = float(raw)
print(temp + 1)

print(int("42") + 1)
print(str(42) + "!")
```

```text
92.5
43
42!
```

If the text is not a valid number, Python raises a `ValueError`. Chapter 7 shows how to handle that.

## 2.7 Mini-project: parse one log line

Here is a log line:

```text
2026-12-05 10:00:01 ERROR gpu-07 temp=91.5
```

We want separate named values. Create `parse_line.py`:

```python
line = "2026-12-05 10:00:01 ERROR gpu-07 temp=91.5"

date, time, level, host, temp_field = line.split()
temp = float(temp_field.split("=")[1])

print("date:", date)
print("time:", time)
print("level:", level)
print("host:", host)
print("temp:", temp)
print(f"{host} is {'hot' if temp > 80 else 'fine'}")
```

```text
date: 2026-12-05
time: 10:00:01
level: ERROR
host: gpu-07
temp: 91.5
gpu-07 is hot
```

Line by line:

1. `line.split()` with no argument cuts at any run of spaces. It gives five pieces.
2. `date, time, level, host, temp_field = ...` is **unpacking**. Five names on the left take the five pieces on the right, in order. If the counts do not match, Python raises an error.
3. `temp_field` is `"temp=91.5"`. `.split("=")` cuts it into `["temp", "91.5"]`. `[1]` picks the second piece. `float(...)` turns it into a number.
4. The last line uses a short `if/else` inside the f-string. Note the single quotes inside the double-quoted f-string.

This pattern, split the line, unpack, convert, is the core of most log-processing scripts.

## 2.8 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Forgetting to save a string method result | `line.strip()` on its own line does nothing | `line = line.strip()` |
| Slice end is off by one | `text[4:7]` misses the last letter | The end position is not included. |
| Using `/` when you wanted a whole number | `7 / 2` is `3.5` | Use `//`. |
| Comparing floats with `==` | `0.1 + 0.2 == 0.3` is `False` | Use `round` or a tolerance. |
| Unpacking the wrong number of pieces | `ValueError: too many values to unpack` | Print `line.split()` first and count. |

## 2.9 Practice

1. Given `path = "/var/log/syslog"`, print only `syslog` using `split`.
2. Print `12345.678` as `12,345.68`.
3. Given `"cpu=12,mem=48,gpu=96"`, build a number: the sum of the three values.
4. What does `"ab"[5]` do? What does `"ab"[1:5]` do?

<details>
<summary>Answers</summary>

1. `print(path.split("/")[-1])` gives `syslog`.
2. `print(f"{12345.678:,.2f}")` gives `12,345.68`.
3. ```python
   text = "cpu=12,mem=48,gpu=96"
   total = 0
   for item in text.split(","):
       total += int(item.split("=")[1])
   print(total)
   ```
   This prints `156`. (`for` loops are covered in chapter 4.)
4. `"ab"[5]` raises `IndexError`. `"ab"[1:5]` gives `"b"`: slices never raise errors, they just stop at the end.

</details>

## 2.10 Check yourself

1. What is `"gpu-07"[2:5]`?
2. What does `"a,b,c".split(",")` return?
3. Why does `name.strip()` on its own line do nothing useful?
4. What is `9 // 2`, and what is `9 / 2`?
5. Why is `0.1 + 0.2 == 0.3` false?
6. How do you print `0.8731` as `87.3%`?

<details>
<summary>Answers</summary>

1. `"u-0"` (positions 2, 3, 4).
2. `['a', 'b', 'c']`.
3. Strings cannot be changed. The method returns a new string, and you threw it away.
4. `4` and `4.5`.
5. Decimals are stored in binary and 0.1 is not exact. The sum is `0.30000000000000004`.
6. `f"{0.8731:.1%}"`.

</details>

## 2.11 What you learned

- Strings use positions from 0. Slices stop before the end position.
- String methods return new strings: `strip`, `lower`, `split`, `join`, `replace`, `startswith`.
- f-string format codes control how values look: `.1f`, `.1%`, `,`, `>10`.
- `/` gives a float, `//` gives a whole number, `%` gives a remainder.
- Never compare floats with `==`.
- Parse a line with `split`, unpacking and conversion.

**Next:** Python 3 introduces lists, tuples, dictionaries and sets.
