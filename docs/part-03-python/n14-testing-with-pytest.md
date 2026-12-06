---
id: "py-14"
title: "Python 14: Testing with pytest"
sidebar_label: "Python 14: Testing with pytest"
sidebar_position: 14
description: "Write and run tests with pytest: asserts, edge cases, expected errors, parametrize, fixtures, temporary files, and how to design code so it is easy to test."
---

# Python 14: Testing with pytest

**Time:** about 60 minutes. **You need:** Python 13. **You will build:** a test suite for the `tempcheck` package.

A **test** is a small program that checks that another piece of code does what you think. Tests let you change code with confidence: if something breaks, a test fails the same minute, not in production at 3 a.m. For infrastructure scripts that touch real systems, tests are a safety net you will be glad of.

## 14.1 Setup

Inside your project's virtual environment (chapter 8):

```bash
pip install pytest
```

Use this layout. The code under test is in a package. The tests sit in a separate `tests/` folder.

```text
project/
  tempcheck/
    __init__.py
    core.py
  tests/
    test_core.py
```

`tempcheck/core.py`:

```python
def parse_reading(line):
    """Turn 'gpu-07 91.5' into ('gpu-07', 91.5)."""
    parts = line.split()
    if len(parts) != 2:
        raise ValueError(f"expected 'host temp', got {line!r}")
    return parts[0], float(parts[1])


def classify(temp, warn=80, crit=90):
    if temp > crit:
        return "CRITICAL"
    if temp > warn:
        return "WARN"
    return "OK"
```

(`__init__.py` can be an empty file.)

## 14.2 Your first tests

![A test with arrange, act and assert sections labelled](./img/py14-anatomy.svg)

*Figure 14.1. A test sets up input, calls the code, and asserts what must be true.*

`tests/test_core.py`:

```python
import pytest

from tempcheck.core import classify, parse_reading


def test_parse_reading():
    assert parse_reading("gpu-07 91.5") == ("gpu-07", 91.5)


def test_parse_reading_rejects_bad_line():
    with pytest.raises(ValueError):
        parse_reading("only-one-word")
```

Run it from the project folder:

```bash
python3 -m pytest -v
```

```text
tests/test_core.py::test_parse_reading PASSED                            [ 50%]
tests/test_core.py::test_parse_reading_rejects_bad_line PASSED           [100%]

============================== 2 passed in 0.02s ===============================
```

How it works:

- pytest finds files named `test_*.py` and runs every function whose name starts with `test_`.
- `assert condition` is the whole checking mechanism. If the condition is false, the test fails and pytest explains why.
- `with pytest.raises(ValueError):` says "the code inside **must** raise this error". If it does not raise, the test fails. This is how you test error handling.
- Each test is independent. A failure in one does not stop the others.

## 14.3 Edges and parametrize

Most bugs hide at the edges of a rule, so test the edges.

![Number line showing boundary values 70, 80, 80.1, 90 and 90.1](./img/py14-edges.svg)

*Figure 14.2. A comparison such as `>` versus `>=` is wrong exactly at the boundary. Test both sides of it.*

Instead of five nearly identical tests, use `parametrize`. Add this to `tests/test_core.py`:

```python
@pytest.mark.parametrize(
    "temp, expected",
    [(70, "OK"), (80, "OK"), (80.1, "WARN"), (90, "WARN"), (90.1, "CRITICAL")],
)
def test_classify(temp, expected):
    assert classify(temp) == expected
```

pytest runs the test once for each pair and reports each separately:

```text
tests/test_core.py::test_classify[70-OK] PASSED                          [ 33%]
tests/test_core.py::test_classify[80-OK] PASSED                          [ 44%]
tests/test_core.py::test_classify[80.1-WARN] PASSED                      [ 55%]
tests/test_core.py::test_classify[90-WARN] PASSED                        [ 66%]
tests/test_core.py::test_classify[90.1-CRITICAL] PASSED                  [ 77%]
```

Adding a new case is one new tuple.

## 14.4 When a test fails

Suppose someone decides that exactly 90 should be `CRITICAL`, and changes only the test:

```python
[(70, "OK"), (80, "OK"), (80.1, "WARN"), (90, "CRITICAL"), (90.1, "CRITICAL")]
```

pytest reports the problem precisely:

```text
_______________________ test_classify[90-CRITICAL] ________________________

temp = 90, expected = 'CRITICAL'

    def test_classify(temp, expected):
>       assert classify(temp) == expected
E       AssertionError: assert 'WARN' == 'CRITICAL'

tests/test_core.py:20: AssertionError
=========================== short test summary info ============================
FAILED tests/test_core.py::test_classify[90-CRITICAL] - AssertionError: asser...
1 failed, 8 passed in 0.02s
```

Read it like a traceback:

1. The header names the failing test and the inputs (`temp = 90`).
2. The line with `>` is the exact line that failed.
3. The `E` lines show **both sides** of the comparison: the code returned `'WARN'` but the test expected `'CRITICAL'`.

You then decide which is right: fix the code (change `>` to `>=`) or fix the test. Either way, the test has told you precisely where the behaviour disagrees with the rule.

## 14.5 Fixtures: shared setup

A **fixture** is a function that prepares something a test needs. A test receives it by listing its name as a parameter.

```python
@pytest.fixture
def sample_lines():
    return ["gpu-01 71.5", "gpu-02 83.0"]


def test_with_fixture(sample_lines):
    levels = [classify(parse_reading(line)[1]) for line in sample_lines]
    assert levels == ["OK", "WARN"]


def test_tmp_file(tmp_path):
    p = tmp_path / "hosts.txt"
    p.write_text("gpu-01 71.5\n")
    assert parse_reading(p.read_text().strip())[0] == "gpu-01"
```

- `@pytest.fixture` marks the helper. pytest calls it and passes the result into every test that names it.
- `tmp_path` is a **built-in** fixture: a brand-new empty folder that pytest creates for the test and deletes later. Use it for any test that writes files, so tests never touch real data.

## 14.6 Make code easy to test

Hard-to-test code usually mixes decisions with side effects (network, files, clocks). Separate them.

![A real function and a fake function both feeding the same logic](./img/py14-fakes.svg)

*Figure 14.3. Pass dependencies in as arguments. Tests pass a fake, production passes the real one.*

```python
def alert_if_hot(get_temp, host, limit=80):
    """Return an alert message, or None. get_temp is any function host -> temp."""
    temp = get_temp(host)
    if temp > limit:
        return f"{host} is hot: {temp}"
    return None


def test_alert_if_hot():
    fake = lambda host: 91.0
    assert alert_if_hot(fake, "gpu-01") == "gpu-01 is hot: 91.0"


def test_no_alert_when_cool():
    assert alert_if_hot(lambda host: 60.0, "gpu-01") is None
```

In production you call `alert_if_hot(get_temp_from_api, "gpu-01")`. In tests you pass a one-line fake. No network, no waiting, no flaky results. The same idea works for the clock (pass `now` as an argument) and for subprocess output (pass the text in, not the command).

## 14.7 A short testing routine

1. Write the small function first. Keep it pure: input in, result out.
2. Add tests for the normal case, each edge, and each error.
3. Run `python3 -m pytest -q` after every change. It takes seconds.
4. When you find a bug, **first write a test that fails because of it**, then fix the code, then watch the test pass. The bug can never quietly return.
5. Run the tests in CI (chapter 16 mentions this) so every commit is checked.

Useful options:

| Command | Meaning |
|---|---|
| `python3 -m pytest -q` | Quiet: dots and a summary |
| `python3 -m pytest -v` | One line per test |
| `python3 -m pytest -x` | Stop at the first failure |
| `python3 -m pytest -k classify` | Run only tests with "classify" in the name |
| `python3 -m pytest tests/test_core.py::test_classify` | Run one test |

## 14.8 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Tests that call real APIs | Slow and flaky | Pass fakes. |
| Tests that depend on each other | Fail when run alone or in another order | Make each test independent. |
| Only testing the happy path | Bugs at the edges ship | Test boundaries and errors. |
| `assert x == 0.3` on floats | Fails on rounding | `assert x == pytest.approx(0.3)`. |
| Tests with no `test_` prefix | pytest never runs them | Name files and functions `test_...`. |
| Writing to real folders | Tests damage data | Use `tmp_path`. |

## 14.9 Practice

1. Write a function `is_even(n)` and tests for `0`, `1`, `2` and `-3`.
2. Write a test that checks `int("abc")` raises `ValueError`.
3. Use `parametrize` to test `str.upper` on three inputs.
4. A test `assert 0.1 + 0.2 == 0.3` fails. What should you write instead?

<details>
<summary>Answers</summary>

1. ```python
   def is_even(n):
       return n % 2 == 0

   import pytest

   @pytest.mark.parametrize("n, expected", [(0, True), (1, False), (2, True), (-3, False)])
   def test_is_even(n, expected):
       assert is_even(n) is expected
   ```
2. ```python
   def test_int_rejects_text():
       with pytest.raises(ValueError):
           int("abc")
   ```
3. ```python
   @pytest.mark.parametrize("text, expected", [("a", "A"), ("ab", "AB"), ("", "")])
   def test_upper(text, expected):
       assert text.upper() == expected
   ```
4. `assert 0.1 + 0.2 == pytest.approx(0.3)`.

</details>

## 14.10 Check yourself

1. What makes pytest pick up a function as a test?
2. What does `pytest.raises` check?
3. When is `parametrize` useful?
4. What is a fixture?
5. Why do tests use `tmp_path` instead of real folders?
6. What should you do first when you find a bug?

<details>
<summary>Answers</summary>

1. It lives in a `test_*.py` file and its name starts with `test_`.
2. That the code inside raises the named error.
3. When the same check applies to many input/output pairs.
4. A function that prepares something (data, a folder) and is passed to tests that ask for it by name.
5. It is a clean temporary folder, so tests cannot damage or depend on real files.
6. Write a test that fails because of the bug, then fix the code.

</details>

## 14.11 What you learned

- pytest runs `test_*` functions. `assert` is the check. `pytest.raises` checks errors.
- Test the boundaries of each rule. `parametrize` makes that cheap.
- Failure output shows both sides of the comparison and the exact line.
- Fixtures and `tmp_path` give tests clean setup.
- Design code to take its dependencies as arguments, so tests can pass fakes.

**Next:** Python 15 introduces numpy and pandas for working with numbers and tables.
