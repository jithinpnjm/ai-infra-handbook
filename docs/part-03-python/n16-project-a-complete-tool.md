---
id: "py-16"
title: "Python 16: Project - a complete tool"
sidebar_label: "Python 16: Capstone project"
sidebar_position: 16
description: "Build gpucheck, a complete small command-line tool with a dataclass, tolerant parsing, logging, exit codes, tests and CI, using everything from Python 1 to 15."
---

# Python 16: Project - a complete tool

**Time:** about 90 minutes. **You need:** Python 1 to 15. **You will build:** `gpucheck`, a tested command-line tool.

Time to use everything together. We build one small but complete tool: it reads GPU readings from a text file, tolerates bad lines, summarises temperatures, and exits with a code that a script or CI system can act on. Every file is short, and each one uses ideas from an earlier chapter.

## 16.1 The design

![Diagram of cli.py, report.py, models.py, readings.txt and the tests](./img/py16-design.svg)

*Figure 16.1. Each file has one job. The command-line layer is thin; the logic lives in small, testable pieces.*

| File | Job | Chapters used |
|---|---|---|
| `models.py` | A `Reading` record that knows how to parse itself and classify itself | 5, 7, 9 |
| `report.py` | Load many lines (bad ones become problems), then summarise | 3, 7, 10 |
| `cli.py` | Options, logging, files, exit code | 6, 8, 11 |
| `tests/test_gpucheck.py` | Check all of the above | 14 |

Create this layout:

```text
gpucheck-project/
  gpucheck/
    __init__.py        (empty)
    __main__.py
    models.py
    report.py
    cli.py
  tests/
    test_gpucheck.py
  readings.txt
```

## 16.2 The code

**`gpucheck/models.py`** holds the data and its rules. It is a frozen dataclass (chapter 9), so a reading cannot be changed by accident.

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class Reading:
    host: str
    temp_c: float
    util: float

    @classmethod
    def parse(cls, line):
        """Parse 'gpu-01 71.5 0.92' into a Reading."""
        parts = line.split()
        if len(parts) != 3:
            raise ValueError(f"expected 'host temp util', got {line!r}")
        host, temp, util = parts
        return cls(host, float(temp), float(util))

    def level(self, warn=80.0, crit=90.0):
        if self.temp_c > crit:
            return "CRITICAL"
        if self.temp_c > warn:
            return "WARN"
        return "OK"
```

- `parse` is a `classmethod` alternative constructor. It raises `ValueError` with a message that quotes the bad line (chapter 7), so errors explain themselves.
- `level` has default thresholds, so the caller can override them.

**`gpucheck/report.py`** turns many lines into readings and then into a summary.

```python
import logging
from collections import Counter

from .models import Reading

log = logging.getLogger(__name__)


def load(lines):
    """Return (readings, problems). A bad line is reported, never fatal."""
    readings, problems = [], []
    for number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            readings.append(Reading.parse(line))
        except ValueError as e:
            log.warning("line %d skipped: %s", number, e)
            problems.append(f"line {number}: {e}")
    return readings, problems


def summarise(readings, warn=80.0, crit=90.0):
    counts = Counter(r.level(warn, crit) for r in readings)
    hottest = max(readings, key=lambda r: r.temp_c) if readings else None
    return {"counts": dict(counts), "hottest": hottest}
```

- `load` never crashes on a bad line. It logs a warning, records a problem, and moves on (the "failures become data" idea).
- It skips empty lines and lines that start with `#`, which lets people comment their files.
- `summarise` uses `Counter` and `max(..., key=...)` from chapter 10. It handles an empty list by returning `None` for `hottest`.
- `logging.getLogger(__name__)` creates a logger named after the module. The library only **emits** messages. The program decides where they go.

**`gpucheck/cli.py`** is the thin layer that talks to the user.

```python
import argparse
import logging
import sys

from .report import load, summarise


def build_parser():
    p = argparse.ArgumentParser(prog="gpucheck", description="Summarise GPU readings")
    p.add_argument("file", help="text file with lines: host temp util")
    p.add_argument("--warn", type=float, default=80.0)
    p.add_argument("--crit", type=float, default=90.0)
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
        stream=sys.stdout,
    )
    try:
        with open(args.file, encoding="utf-8") as f:
            readings, problems = load(f)
    except FileNotFoundError:
        print(f"error: no such file: {args.file}")
        return 2

    result = summarise(readings, args.warn, args.crit)
    for level in ("OK", "WARN", "CRITICAL"):
        print(f"{level:9}{result['counts'].get(level, 0)}")
    hottest = result["hottest"]
    if hottest:
        print(f"hottest: {hottest.host} at {hottest.temp_c}C")
    return 1 if result["counts"].get("CRITICAL") else 0


if __name__ == "__main__":
    sys.exit(main())
```

- `build_parser` is its own function, so a test could inspect it.
- `main(argv=None)` takes the arguments as a parameter and **returns** an exit code instead of calling `sys.exit` itself. That makes it testable.
- Exit codes: `0` fine, `1` at least one critical reading, `2` the file does not exist.
- By default only warnings and above are logged. `-v` turns on `DEBUG`.

**`gpucheck/__main__.py`** lets you run the package with `python3 -m gpucheck`.

```python
import sys

from .cli import main

sys.exit(main())
```

## 16.3 Run it

Create `readings.txt`:

```text
gpu-01 71.5 0.92
gpu-02 83.0 0.97
# comment
gpu-03 broken
gpu-04 93.1 0.99
```

Run the tool from the project folder:

```bash
python3 -m gpucheck readings.txt
echo "exit code: $?"
```

```text
WARNING line 4 skipped: expected 'host temp util', got 'gpu-03 broken'
OK       1
WARN     1
CRITICAL 1
hottest: gpu-04 at 93.1C
exit code: 1
```

- The bad line was **reported and skipped**, and the other three were counted.
- `CRITICAL 1` makes the exit code `1`, so a cron job or CI step would see a failure.
- `echo "exit code: $?"` prints the exit status of the last command.

Change the limits, or point at a missing file:

```bash
python3 -m gpucheck readings.txt --crit 95
python3 -m gpucheck nope.txt
```

```text
WARNING line 4 skipped: expected 'host temp util', got 'gpu-03 broken'
OK       1
WARN     2
CRITICAL 0
hottest: gpu-04 at 93.1C
error: no such file: nope.txt
```

With `--crit 95`, the 93.1 reading is only a warning, and the exit code is `0`. For the missing file the exit code is `2`.

## 16.4 The tests

**`tests/test_gpucheck.py`**

```python
import pytest

from gpucheck.cli import main
from gpucheck.models import Reading
from gpucheck.report import load, summarise


def test_parse_ok():
    assert Reading.parse("gpu-01 71.5 0.92") == Reading("gpu-01", 71.5, 0.92)


def test_parse_bad():
    with pytest.raises(ValueError):
        Reading.parse("gpu-01 71.5")


@pytest.mark.parametrize("temp, level", [(80, "OK"), (80.1, "WARN"), (90.1, "CRITICAL")])
def test_level(temp, level):
    assert Reading("h", temp, 0.5).level() == level


def test_load_skips_bad_lines():
    readings, problems = load(["gpu-01 70 0.9", "oops", "# note", "", "gpu-02 95 0.99"])
    assert [r.host for r in readings] == ["gpu-01", "gpu-02"]
    assert len(problems) == 1


def test_summarise_empty():
    assert summarise([])["hottest"] is None


def test_cli_exit_codes(tmp_path, capsys):
    f = tmp_path / "r.txt"
    f.write_text("gpu-01 70 0.9\ngpu-02 95 0.99\n")
    assert main([str(f)]) == 1
    out = capsys.readouterr().out
    assert "CRITICAL 1" in out
    assert main([str(tmp_path / "missing.txt")]) == 2
```

What the tests cover:

- `test_parse_ok` and `test_parse_bad` check the happy path and the error.
- `test_level` uses `parametrize` for the boundary values 80, 80.1 and 90.1.
- `test_load_skips_bad_lines` feeds a mix of good, bad, comment and blank lines, and checks that exactly one problem was reported.
- `test_summarise_empty` covers the edge case of no data.
- `test_cli_exit_codes` uses `tmp_path` for a temporary file and `capsys` to capture what the tool printed. It checks both exit codes **and** the output.

Install and run:

```bash
pip install pytest
python3 -m pytest -q
```

```text
........                                                                 [100%]
8 passed in 0.04s
```

## 16.5 Continuous integration

A test only helps if it runs every time. **CI** (continuous integration) runs your checks on every push, on a clean machine.

![Pipeline: push, install, lint, test, build, report](./img/py16-ci.svg)

*Figure 16.2. If any step fails, the change is blocked before it reaches production.*

For GitHub, save this as `.github/workflows/test.yml`:

```yaml
name: tests
on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install pytest
      - run: python -m pytest -q
```

Each `run:` line is a shell command. If one returns a non-zero exit code, the job fails and the pull request shows a red cross. (This is exactly why your own tools should return meaningful exit codes.)

## 16.6 Packaging and running it for real

To install your tool as a command, add a `pyproject.toml` (next to the `gpucheck` folder):

```toml
[project]
name = "gpucheck"
version = "0.1.0"
requires-python = ">=3.10"

[project.scripts]
gpucheck = "gpucheck.cli:main"
```

Then `pip install -e .` inside your venv creates a `gpucheck` command, so you can type `gpucheck readings.txt` from anywhere in that environment. (`-e` means "editable": code changes apply immediately.)

To run it on a schedule, a Linux `cron` line such as `*/5 * * * * /path/to/.venv/bin/python -m gpucheck /var/log/gpu.txt` runs it every five minutes. Use the full path to the venv's Python, because cron does not activate your environment.

## 16.7 Ideas to extend it

Each of these uses a chapter you have already read.

1. **Read `nvidia-smi` live.** Use `subprocess.run(["nvidia-smi", "--query-gpu=...", "--format=csv,noheader"], ...)` instead of a file (chapter 11).
2. **Check many hosts at once.** Use a thread pool, one SSH or API call per host (chapter 13).
3. **Output JSON.** Add `--json` and print `json.dumps(...)` so other programs can read the result (chapter 6).
4. **Export Prometheus metrics.** Serve the numbers on `/metrics` with FastAPI (chapter 12).
5. **Add a table.** Load readings with pandas, and group by rack (chapter 15).
6. **More tests.** Add a test for `--warn` and for `-v` (chapter 14).

## 16.8 Checklist: is my script production-ready?

- [ ] Options come from `argparse`, with `--help`.
- [ ] Secrets come from the environment, not the code.
- [ ] Every network or subprocess call has a timeout.
- [ ] Errors are specific, and bad input is reported, not hidden.
- [ ] It logs with `logging`, not `print` (except for results).
- [ ] It returns a meaningful exit code.
- [ ] Logic is in small functions with tests for the edges.
- [ ] Dependencies are pinned in `requirements.txt`, inside a venv.
- [ ] CI runs the tests on every push.

## 16.9 Check yourself

1. Why does `main` return an exit code instead of calling `sys.exit`?
2. What happens to a malformed line in `readings.txt`?
3. How does `capsys` help a test?
4. Why use the full path to the venv Python in a cron job?
5. Which exit code does `gpucheck` return when a reading is critical?
6. What would you change to read live data from `nvidia-smi`?

<details>
<summary>Answers</summary>

1. So tests can call `main(...)` and check the number without ending the test process.
2. It is skipped, a warning is logged, and a message is added to the `problems` list. The rest of the file is still processed.
3. It captures printed output so the test can check the text.
4. Cron does not activate your virtual environment, so it needs the exact interpreter that has your packages.
5. `1`.
6. Replace reading the file with a `subprocess.run` call to `nvidia-smi`, parse its CSV output into `Reading` objects, and keep everything else the same.

</details>

## 16.10 What you learned

- A tool is a few small files, each with one job: data model, logic, command line.
- Failures in input become data (a `problems` list), not crashes.
- `main(argv)` returns an exit code, which makes both scripts and tests easy.
- Tests, CI and packaging are what turn a script into something a team can trust.

## 16.11 Where to go next

![Four next steps: practice, read the reference, use Python in other parts, share and review](./img/py16-next.svg)

*Figure 16.3. Python is learned by writing small tools and getting them reviewed.*

You have finished the Python path. The long chapters after this one, labelled **Reference**, go much deeper into how Python works. Read them only when you hit a specific question, such as "why does this default value keep its data?" or "how do decorators work?".
