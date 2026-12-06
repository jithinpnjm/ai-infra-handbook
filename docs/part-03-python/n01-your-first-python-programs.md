---
id: "py-01"
title: "Python 1: Your first programs"
sidebar_label: "Python 1: Your first programs"
sidebar_position: 1
description: "Run Python, write a script, understand variables, the four basic value types, print, f-strings and command-line arguments. Every line explained."
---

# Python 1: Your first programs

**Time:** about 45 minutes. **You need:** a terminal and Python 3.10 or newer. **You will build:** a small script that checks a GPU server's temperature.

This chapter is the start of a fresh Python path. It assumes you have never programmed. Every code block is followed by an explanation of each line and the exact output you should see. If your output is different, stop and fix that before you move on.

## 1.1 What Python is

Python is a language for giving a computer instructions in plain text. You write the instructions in a file. A program called `python3` reads the file and does what it says.

In infrastructure work you will use Python to read log files, call APIs, check servers, move data, and glue tools together. Anything you do by hand more than twice is a candidate for a script.

![Diagram: hello.py goes into python3, python3 uses the computer, output appears](./img/py01-how-it-runs.svg)

*Figure 1.1. A script is a text file. Python reads it top to bottom, one line at a time.*

## 1.2 Check that Python works

Open a terminal and type:

```bash
python3 --version
```

You should see something like this (the numbers may differ):

```text
Python 3.12.4
```

If you see `command not found`, install Python from python.org or with your package manager, then try again.

## 1.3 The REPL: Python as a calculator

Type `python3` and press Enter. You get a prompt that looks like `>>>`. This is the **REPL** (read, evaluate, print, loop). You type one line, Python runs it and shows the result. It is the fastest way to try an idea.

```python
>>> 2 + 3
5
>>> 7 / 2
3.5
>>> 7 // 2
3
>>> 7 % 2
1
>>> 2 ** 10
1024
>>> "ab" * 3
'ababab'
```

What each line does:

- `2 + 3` adds. The REPL prints `5` for you.
- `7 / 2` is normal division. It always gives a number with a decimal point: `3.5`.
- `7 // 2` is **floor division**. It throws away the remainder: `3`.
- `7 % 2` is the **remainder** (called modulo): 7 divided by 2 is 3 with 1 left over, so `1`.
- `2 ** 10` means "2 to the power of 10": `1024`.
- `"ab" * 3` repeats the text three times. The quotes mean "this is text".

Type `exit()` and press Enter to leave the REPL.

## 1.4 Your first script

The REPL forgets everything when you leave. A **script** is a file you can run again and again. Create a file called `hello.py` with this one line:

```python
print("Hello from the GPU lab")
```

Run it:

```bash
python3 hello.py
```

```text
Hello from the GPU lab
```

What happened: `print(...)` is a **function**. A function is a named action. `print` shows whatever you put between the brackets on the screen. The text is inside double quotes because it is text, not an instruction.

## 1.5 Variables: names for values

A **variable** is a name you give to a value so you can use it later. Create `health.py`:

```python
host = "gpu-01"
gpus = 8
temp_c = 71.5
healthy = True

print("Host:", host)
print(f"{host} has {gpus} GPUs at {temp_c} C")
print("Healthy?", healthy)

gpus = gpus + 1
print(f"After adding one, gpus = {gpus}")
print(type(host), type(gpus), type(temp_c), type(healthy))
```

Run it with `python3 health.py`. The output is:

```text
Host: gpu-01
gpu-01 has 8 GPUs at 71.5 C
Healthy? True
After adding one, gpus = 9
<class 'str'> <class 'int'> <class 'float'> <class 'bool'>
```

What each part does:

| Line | Meaning |
|---|---|
| `host = "gpu-01"` | Make the name `host` and attach it to the text `gpu-01`. The single `=` means "store", not "is equal to". |
| `gpus = 8` | The name `gpus` points to the whole number 8. |
| `temp_c = 71.5` | A number with a decimal point. |
| `healthy = True` | A yes/no value. It is spelled `True` or `False`, with a capital first letter. |
| `print("Host:", host)` | Print several things. Python puts a space between them. |
| `print(f"...{host}...")` | An **f-string**. The `f` before the quote lets you put names inside `{ }`. Python swaps each one for its value. |
| `gpus = gpus + 1` | Work out the right side first (8 + 1 = 9), then store the result under the name `gpus`. |
| `type(x)` | Tells you what kind of value `x` is. |

A good way to picture a variable is a name tag stuck on a value. When you write `gpus = gpus + 1`, Python makes a new value 9 and moves the tag. It does not change the old 8.

![Diagram: count points at 8, then moves to 9](./img/py01-name-tags.svg)

*Figure 1.2. Assigning to a name moves the tag. The old value is not edited.*

### Naming rules

- Use lowercase words joined by underscores: `temp_c`, `gpu_count`. This style is called snake_case.
- A name cannot start with a digit and cannot contain spaces or dashes.
- Pick names that say what the value is. `temp_c` is better than `t`.

## 1.6 The four basic kinds of value

Every value has a **type**. You will use these four all the time.

![Diagram: str, int, float, bool with examples](./img/py01-types.svg)

*Figure 1.3. The four basic types and one example of each.*

Mixing types causes the most common beginner error. Try these in the REPL:

```python
>>> "8" + "1"
'81'
>>> 8 + 1
9
>>> "8" + 1
Traceback (most recent call last):
  ...
TypeError: can only concatenate str (not "int") to str
```

`"8"` in quotes is text, not a number. Adding two pieces of text glues them together. Adding text to a number is an error, because Python will not guess what you meant. To change types, convert on purpose:

```python
>>> int("8") + 1
9
>>> str(8) + "1"
'81'
>>> float("71.5")
71.5
```

`int(...)`, `str(...)` and `float(...)` convert a value to that type. You will use `int` and `float` a lot, because data from files and the command line always arrives as text.

## 1.7 Reading an error message

When Python fails, it prints a **traceback**. Read it from the **bottom up**.

```python
>>> int("abc")
Traceback (most recent call last):
  File "<stdin>", line 1, in <module>
ValueError: invalid literal for int() with base 10: 'abc'
```

- The last line is the answer: the error type (`ValueError`) and the reason (`'abc'` cannot become a whole number).
- The lines above it show where it happened (file and line number).

Do not be afraid of tracebacks. They tell you the file, the line and the reason.

## 1.8 Comments

A line starting with `#` is ignored by Python. Use comments to explain why, not what.

```python
limit_c = 80.0   # GPUs throttle above this temperature
```

## 1.9 Input from the command line

Scripts become useful when they take input. The list `sys.argv` holds what you typed after the script name. Create `args.py`:

```python
import sys

print("Arguments:", sys.argv)
name = sys.argv[1]
print(f"Checking {name}")
```

Run it:

```bash
python3 args.py gpu-02
```

```text
Arguments: ['args.py', 'gpu-02']
Checking gpu-02
```

What each line does:

- `import sys` loads a ready-made toolbox called `sys`. You will meet imports properly in a later chapter.
- `sys.argv` is a **list** (an ordered collection, shown in square brackets). Item 0 is the script name. Item 1 is the first thing you typed after it.
- `sys.argv[1]` picks item 1. Python counts from 0, not 1.

Now run it without an argument:

```bash
python3 args.py
```

```text
Arguments: ['args.py']
Traceback (most recent call last):
  File "args.py", line 4, in <module>
    name = sys.argv[1]
IndexError: list index out of range
```

The list has only one item, so item 1 does not exist. Read from the bottom: `IndexError` means "you asked for a position that is not there". You will learn to handle this cleanly in the errors chapter.

## 1.10 Making a decision

The mini-project uses an `if` test. The next chapter covers decisions in depth, so here is just the shape. Create `report.py`:

```python
import sys

host = sys.argv[1]
gpus = int(sys.argv[2])
temp_c = float(sys.argv[3])

limit_c = 80.0
status = "OK" if temp_c < limit_c else "TOO HOT"

print(f"host={host} gpus={gpus} temp={temp_c}C limit={limit_c}C status={status}")
```

Run it twice:

```bash
python3 report.py gpu-03 8 86.5
python3 report.py gpu-04 8 70
```

```text
host=gpu-03 gpus=8 temp=86.5C limit=80.0C status=TOO HOT
host=gpu-04 gpus=8 temp=70.0C limit=80.0C status=OK
```

Line by line:

1. `host = sys.argv[1]` takes the first argument. It stays text.
2. `gpus = int(sys.argv[2])` converts the second argument from text to a whole number.
3. `temp_c = float(sys.argv[3])` converts the third to a decimal number. That is why `70` is printed as `70.0`.
4. `status = "OK" if temp_c < limit_c else "TOO HOT"` reads like English: use `"OK"` if the temperature is below the limit, otherwise `"TOO HOT"`. `<` means "is less than".
5. The last line prints everything with an f-string.

You have now written a real, if small, health checker.

## 1.11 Common mistakes

| Mistake | What you see | Fix |
|---|---|---|
| Using `=` where you meant "is equal to" | `SyntaxError` inside an `if` | Use `==` to compare. `=` only stores. |
| Forgetting quotes around text | `NameError: name 'gpu' is not defined` | Text needs quotes: `"gpu"`. |
| Adding text and a number | `TypeError` | Convert: `int(...)`, `str(...)`. |
| Typing `true` or `false` | `NameError` | Use `True` and `False`. |
| Forgetting that counting starts at 0 | Wrong item or `IndexError` | The first item is `[0]`. |

## 1.12 Practice

Try each yourself before you open the answer.

1. In the REPL, work out how many seconds are in a day.
2. Write `calc.py` that stores `price = 12.5` and `qty = 4` and prints `Total: 50.0`.
3. What does `"gpu" + str(3)` give? What does `"gpu" * 2` give?
4. Change `report.py` so the limit is the fourth command-line argument.

<details>
<summary>Answers</summary>

1. `60 * 60 * 24` gives `86400`.
2. ```python
   price = 12.5
   qty = 4
   print(f"Total: {price * qty}")
   ```
3. `"gpu3"` and `"gpugpu"`.
4. Add `limit_c = float(sys.argv[4])` in place of `limit_c = 80.0`. Run it as `python3 report.py gpu-03 8 86.5 90`. The status becomes `OK` because 86.5 is below 90.

</details>

## 1.13 Check yourself

1. What does `python3 hello.py` do?
2. Which type is `"71.5"` (with quotes)? Which type is `71.5`?
3. What is `7 // 2`? What is `7 % 2`?
4. In `gpus = gpus + 1`, which side does Python work out first?
5. What is the first item of a list: `[0]` or `[1]`?
6. Which line of a traceback tells you the reason for the error?

<details>
<summary>Answers</summary>

1. It starts Python, which reads `hello.py` from top to bottom and runs each line.
2. `"71.5"` is a `str` (text). `71.5` is a `float`.
3. `3` and `1`.
4. The right side: 8 + 1 = 9. Then the result is stored under the name.
5. `[0]`.
6. The last line.

</details>

## 1.14 What you learned

- A script is a text file. Python runs it top to bottom.
- A variable is a name tag on a value. `=` stores a value.
- The four basic types are `str`, `int`, `float` and `bool`. Convert on purpose with `int()`, `float()` and `str()`.
- f-strings put values into text: `f"{host} has {gpus}"`.
- Read tracebacks from the bottom up.
- `sys.argv` gives you what the user typed after the script name.

**Next:** Python 2 covers text and numbers in depth, then lists and dictionaries.
