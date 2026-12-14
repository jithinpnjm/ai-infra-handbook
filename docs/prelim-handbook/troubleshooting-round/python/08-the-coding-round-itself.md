---
id: "tr-py-08"
title: "The Coding Round Itself"
sidebar_label: "8. The coding round itself"
sidebar_position: 8
description: "How to perform in the SRE coding round: a 20-minute plan, testing in the console, talking while you code, and twelve timed SRE-flavoured problems with complete solutions and complexity."
---

# The Coding Round Itself

You join the video call. The interviewer shares a blank editor and says, "Here is a log file format. Write a function that tells me the three services with the most errors in the last five minutes. You have about twenty minutes. Please think out loud." Your pulse goes up. Everything you know about Python seems to drain away. This is normal. The fix is not more knowledge. It is a routine you have practised until it runs by itself.

This chapter is about performing, not learning syntax. Chapters 1 to 7 gave you the tools. Here you get a plan for the twenty minutes, habits for testing in a plain console, advice on talking, and twelve timed problems in the style an SRE interviewer picks. Each problem has a target time, a worked solution and its complexity. Do them with a timer, in a bare editor, with no autocomplete and no web.

## What this round is really testing

For a Senior SRE role, the coding round is rarely about hard algorithms. Interviewers use a small, practical problem to see several things at once.

- Can you turn a vague request into a precise one by asking questions?
- Can you choose a sensible data structure?
- Do you write readable code that handles bad input?
- Do you test your work without being asked?
- Can you reason about cost: time, memory, scale?
- Do you stay calm and explain your thinking?
- Do you think like an operator: what if the input is huge, malformed, or arrives late?

A correct but silent answer scores lower than a mostly correct answer with clear reasoning and a test. Treat the interviewer as a teammate at a whiteboard.

## The 20-minute plan

![The 20-minute plan](/img/tr/py-08/01-twenty-minute-plan.jpg)

*Figure 8.1. Clarify, plan, code, test and improve in 20 minutes.*

Divide the time. These numbers are a guide, not a rule.

| Minutes | Phase | What you do |
| --- | --- | --- |
| 0 to 3 | Clarify | Restate the task. Ask about input size, format, bad data, ordering, ties, and what to return. |
| 3 to 6 | Plan | Work one small example by hand. Say the brute force. Name the data structure and the cost. |
| 6 to 15 | Code | Write a small function. Use clear names. Handle the empty case first. |
| 15 to 18 | Test | Run the example. Then an empty input. Then one nasty case. Fix what breaks. |
| 18 to 20 | Improve | State complexity. Say what you would change for scale, such as streaming or a heap. |

### Clarifying questions that score well

Ask two or three, not ten. Good ones:

- "How big can the input be? Does it fit in memory?"
- "Can lines be malformed? Should I skip them or fail?"
- "What should happen on ties?"
- "Are timestamps sorted? In which time zone?"
- "Is it one call, or will it be called millions of times?"
- "What type should I return: a list, a dict, a printed table?"

Write the answers in a comment at the top of the editor. It shows discipline.

### Planning out loud

A sentence template that works:

"I will read the file one line at a time, parse each line into a record, skip bad lines and count them, keep a Counter keyed by service, and at the end return the top three with most_common. That is O(n) time and O(k) memory for k services."

After you say that, you have already earned most of the points. Then the code is only the typing.

### Coding habits

- Start with a function signature and a docstring of one line.
- Handle the edge case at the top: empty input, zero, none.
- Use descriptive names: `error_count`, not `x`.
- Prefer the standard library: `Counter`, `defaultdict`, `deque`, `heapq`, `bisect`.
- Keep functions small. Parse in one, aggregate in another.
- Do not optimise early. Get a correct version first, then improve.
- If you are stuck for two minutes, say so and talk through what you know. "I know the brute force. Let me think about what it repeats."
- If you notice a bug, say "I see a bug here" and fix it calmly. Interviewers like that you check your own work.

## Testing in the console

![Testing in the console and complexity](/img/tr/py-08/02-testing-complexity.jpg)

*Figure 8.2. Console testing, the debugging loop and a complexity cheat sheet.*

You may be asked to run your code in a shared editor or a bare console, with no test framework. Build the habit of three quick checks.

1. The example from the problem. It proves you understood.
2. The empty or minimal input. It proves you did not forget the edge.
3. One tricky case, such as ties, duplicates, malformed data, or a boundary.

Put checks at the bottom of the file with plain `assert`. A failing assert tells you exactly which case broke.

```python
def total(xs):
    return sum(xs)

assert total([1, 2, 3]) == 6
assert total([]) == 0
assert total([-1, 1]) == 0
print("all tests passed")
```

In the interactive console, these commands save time:

- Paste a function, then call it with a few values.
- `python3 -i file.py` loads your file and leaves you in the console to experiment.
- `import pdb; pdb.set_trace()` or `breakpoint()` pauses the program so you can print variables. Inside, `n` runs the next line, `p x` prints `x`, and `c` continues.
- `print(repr(x))` shows hidden whitespace and types.
- `import timeit; timeit.timeit("f()", globals=globals(), number=1000)` measures speed.
- `help(obj)` and `dir(obj)` remind you of method names when you blank.

Quick way to test a function that reads a file: use `io.StringIO` to pretend a string is a file.

```python
import io

def count_lines(f):
    return sum(1 for _ in f)

assert count_lines(io.StringIO("a\nb\nc\n")) == 3
```

For a function that takes time, inject a fake clock, as chapters 5 and 6 showed. For one that calls the network, pass the fetch function in and give it a fake.

### Debugging under pressure

When the output is wrong, resist the urge to change things at random. Do this:

1. Reduce the input until it is tiny and still wrong.
2. Print the values at the point where you think things go wrong.
3. Compare what you expected with what you saw. The first difference points to the bug.
4. Fix one thing and run again.

Say what you are doing. "I expect 3 here, I get 2, so the loop must be skipping the last item."

## Talking while you code

Silence worries interviewers. Narrate decisions, not every keystroke.

- "I will use a dict here because I need constant-time lookups by service name."
- "This is a sliding window, so each item enters and leaves once."
- "I am going to ignore malformed lines for now and count them, and I will mention how to surface that."
- "If this were a billion lines I would stream it and, for top-k, use a heap of size k."

When you do not know a library detail, say "I would check the docs, I think it is `bisect_left`" and move on. It is far better than freezing.

## Complexity cheat sheet

Say complexity at the end of every solution.

| Operation | Cost |
| --- | --- |
| list append, pop from end | O(1) |
| list insert or pop at the front | O(n) |
| `x in list` | O(n) |
| dict or set get, add, `in` | O(1) average |
| deque append and popleft | O(1) |
| sort | O(n log n) |
| heap push and pop | O(log n) |
| heapify | O(n) |
| bisect search | O(log n) |
| string concatenation in a loop | O(n squared) overall, use `join` |

Space counts too. Streaming a file uses O(1) memory. Keeping all lines uses O(n).

## Twelve timed problems

Each problem lists a target time. Set a timer. Read the problem, write your own solution, then compare. All the code runs on Python 3.11 or newer.

### Problem 1: Errors per service from a log (10 minutes)

Lines look like `2026-12-14T10:00:01Z payments ERROR timeout`. Return the services ordered by error count, highest first, with ties broken alphabetically. Ignore malformed lines.

```python
from collections import Counter

def errors_by_service(lines):
    counts = Counter()
    for line in lines:
        parts = line.split(None, 3)
        if len(parts) < 3:
            continue
        _, service, level = parts[0], parts[1], parts[2]
        if level == "ERROR":
            counts[service] += 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

log = [
    "2026-12-14T10:00:01Z payments ERROR timeout",
    "2026-12-14T10:00:02Z orders ERROR db down",
    "2026-12-14T10:00:03Z payments ERROR timeout",
    "2026-12-14T10:00:04Z orders INFO ok",
    "junk",
    "2026-12-14T10:00:05Z auth ERROR bad token",
]
assert errors_by_service(log) == [("payments", 2), ("auth", 1), ("orders", 1)]
assert errors_by_service([]) == []
print(errors_by_service(log))
```

The sort key is a tuple, so ties fall back to the name. Complexity: O(n) to count, O(u log u) to sort u services, O(u) memory. For only the top 3 you could use `heapq.nsmallest(3, ..., key=...)` with the same key to avoid a full sort.

### Problem 2: Fixed-window rate limiter per user (12 minutes)

Implement `allow(user, now)` that permits at most `limit` requests per user in each window of `period` seconds, with windows aligned to multiples of `period`. Then say how a sliding or token-bucket design would differ.

```python
class FixedWindowLimiter:
    def __init__(self, limit, period):
        self.limit = limit
        self.period = period
        self._state = {}                       # user -> (window_id, count)

    def allow(self, user, now):
        window = int(now // self.period)
        win, count = self._state.get(user, (window, 0))
        if win != window:
            win, count = window, 0             # a new window starts, reset
        if count >= self.limit:
            self._state[user] = (win, count)
            return False
        self._state[user] = (win, count + 1)
        return True

lim = FixedWindowLimiter(limit=2, period=60)
assert [lim.allow("u1", t) for t in (0, 1, 2)] == [True, True, False]
assert lim.allow("u2", 2) is True              # separate user
assert lim.allow("u1", 61) is True             # new window
print("ok")
```

Complexity: O(1) per call, O(users) memory. Mention the weakness: a client can send `limit` requests at second 59 and `limit` more at second 61, doubling the rate across the boundary. A sliding window log fixes that at O(limit) memory per user. A token bucket allows bursts and a steady average, and needs only a float and a timestamp per user. State that old users should be expired, or the dict grows forever.

### Problem 3: LRU cache without OrderedDict (15 minutes)

Build an LRU cache with O(1) `get` and `put` using a dict and a doubly linked list. This is a frequent senior-level ask.

```python
class _Node:
    __slots__ = ("key", "value", "prev", "next")
    def __init__(self, key=None, value=None):
        self.key, self.value = key, value
        self.prev = self.next = None

class LRUCache:
    def __init__(self, capacity):
        self.capacity = capacity
        self.map = {}
        self.head, self.tail = _Node(), _Node()      # sentinels simplify edge cases
        self.head.next, self.tail.prev = self.tail, self.head

    def _remove(self, node):
        node.prev.next, node.next.prev = node.next, node.prev

    def _add_front(self, node):
        node.next, node.prev = self.head.next, self.head
        self.head.next.prev = node
        self.head.next = node

    def get(self, key):
        node = self.map.get(key)
        if node is None:
            return -1
        self._remove(node)
        self._add_front(node)
        return node.value

    def put(self, key, value):
        node = self.map.get(key)
        if node:
            node.value = value
            self._remove(node)
            self._add_front(node)
            return
        if len(self.map) >= self.capacity:
            lru = self.tail.prev
            self._remove(lru)
            del self.map[lru.key]
        node = _Node(key, value)
        self.map[key] = node
        self._add_front(node)

c = LRUCache(2)
c.put(1, 1); c.put(2, 2)
assert c.get(1) == 1
c.put(3, 3)                  # evicts key 2
assert c.get(2) == -1
c.put(4, 4)                  # evicts key 1
assert (c.get(1), c.get(3), c.get(4)) == (-1, 3, 4)
print("ok")
```

Complexity: O(1) time for both operations, O(capacity) memory. The dict finds a node, and the linked list moves it in constant time, which a plain list cannot do. Two dummy nodes, head and tail, remove most special cases. In a multi-threaded service, add a lock. Also mention `functools.lru_cache` for function results.

### Problem 4: Parse an access log and report the top N (12 minutes)

From nginx-style lines, return the top N paths by number of 5xx responses, and the percent of all requests that were 5xx.

```python
import re
from collections import Counter

PAT = re.compile(r'"[A-Z]+ (?P<path>\S+) [^"]*" (?P<status>\d{3})')

def top_failing_paths(lines, n=3):
    fails = Counter()
    total = bad = 0
    for line in lines:
        m = PAT.search(line)
        if not m:
            continue
        total += 1
        if m["status"].startswith("5"):
            bad += 1
            fails[m["path"]] += 1
    pct = round(100 * bad / total, 1) if total else 0.0
    return fails.most_common(n), pct

lines = [
    '1.1.1.1 - - [t] "GET /pay HTTP/1.1" 502 10',
    '1.1.1.2 - - [t] "GET /pay HTTP/1.1" 200 10',
    '1.1.1.3 - - [t] "POST /login HTTP/1.1" 500 10',
    '1.1.1.4 - - [t] "GET /pay HTTP/1.1" 503 10',
    'not a log line',
]
top, pct = top_failing_paths(lines, 2)
assert top == [("/pay", 2), ("/login", 1)]
assert pct == 75.0
assert top_failing_paths([]) == ([], 0.0)
print(top, pct)
```

Complexity: O(n) time, O(p) memory for p distinct failing paths. Watch the zero case so you never divide by zero. The query string may make every path unique, for example `/pay?id=123`. Mention normalising paths by cutting at `?`.

### Problem 5: Retry with exponential backoff and jitter (10 minutes)

Write `call_with_retry(fn, attempts, base, cap, sleep)` that retries on `ConnectionError` or `TimeoutError`, waits with exponential backoff capped at `cap` and with full jitter, and raises the last error when attempts run out. Make it testable.

```python
import random

def call_with_retry(fn, attempts=5, base=0.5, cap=8.0, sleep=None, rng=random.random):
    import time
    sleep = sleep or time.sleep
    last = None
    for n in range(attempts):
        try:
            return fn()
        except (ConnectionError, TimeoutError) as exc:
            last = exc
            if n < attempts - 1:
                delay = rng() * min(cap, base * 2 ** n)
                sleep(delay)
    raise last

waits = []
state = {"n": 0}
def flaky():
    state["n"] += 1
    if state["n"] < 3:
        raise TimeoutError("slow")
    return "ok"

assert call_with_retry(flaky, sleep=waits.append, rng=lambda: 1.0) == "ok"
assert waits == [0.5, 1.0]                      # base*2**0 and base*2**1, with jitter factor 1.0

def always_down():
    raise ConnectionError("down")
try:
    call_with_retry(always_down, attempts=3, sleep=lambda s: None)
    raise AssertionError("should have raised")
except ConnectionError:
    print("gave up after 3 attempts")
```

Complexity: constant extra memory, at most `attempts` calls. Points to say: retry only temporary errors, only idempotent operations, cap the wait, add jitter so clients do not retry in step, and give the whole operation an overall deadline. Passing `sleep` and `rng` in makes the test instant and exact.

### Problem 6: Startup order from dependencies, with cycle detection (15 minutes)

Given a map of service to the services it needs, return an order in which to start them. Raise an error that names the services in a cycle if there is one.

```python
from collections import deque, defaultdict

def startup_order(deps):
    needs = {s: set(d) for s, d in deps.items()}
    for ds in list(needs.values()):
        for d in ds:
            needs.setdefault(d, set())
    users = defaultdict(list)
    for s, ds in needs.items():
        for d in ds:
            users[d].append(s)
    ready = deque(sorted(s for s, ds in needs.items() if not ds))
    order = []
    remaining = {s: len(ds) for s, ds in needs.items()}
    while ready:
        s = ready.popleft()
        order.append(s)
        for u in sorted(users[s]):
            remaining[u] -= 1
            if remaining[u] == 0:
                ready.append(u)
    if len(order) != len(needs):
        stuck = sorted(set(needs) - set(order))
        raise ValueError(f"dependency cycle among: {', '.join(stuck)}")
    return order

d = {"api": ["db", "cache"], "worker": ["queue", "db"], "db": [], "cache": [], "queue": []}
order = startup_order(d)
assert order.index("db") < order.index("api")
assert order.index("queue") < order.index("worker")
assert set(order) == set(d)
try:
    startup_order({"a": ["b"], "b": ["c"], "c": ["b"]})
except ValueError as exc:
    assert "b, c" in str(exc)
    print(order, "|", exc)
```

Complexity: O(V + E) time and space. Services that appear only as dependencies are added automatically. The nodes left unprocessed are the cycle and everything that depends on it. In a real answer, add that you could group services into waves that start in parallel, since all nodes ready at the same time are independent.

### Problem 7: Sliding-window error rate with an alert (15 minutes)

Events arrive as `(timestamp_seconds, is_error)` in time order. Return the timestamps at which the error rate over the previous 60 seconds is at least 50 percent, given at least 4 events in the window.

```python
from collections import deque

def alert_times(events, window=60, threshold=0.5, min_events=4):
    win = deque()
    errors = 0
    alerts = []
    for ts, is_err in events:
        win.append((ts, is_err))
        errors += is_err
        while win and win[0][0] <= ts - window:
            _, old = win.popleft()
            errors -= old
        if len(win) >= min_events and errors / len(win) >= threshold:
            alerts.append(ts)
    return alerts

events = [(0, 0), (10, 1), (20, 1), (30, 0), (40, 1), (100, 0), (110, 0), (115, 0), (118, 0)]
assert alert_times(events) == [30, 40]
assert alert_times([]) == []
print(alert_times(events))
```

Complexity: each event is added once and removed once, so O(n) time and O(window events) memory. The running `errors` counter avoids re-counting the window. Be explicit about the boundary: here an event exactly 60 seconds old is outside the window. Also mention that real systems often use fixed one-minute buckets with counters, which cost less but are coarser.

### Problem 8: Merge incident intervals and report total downtime (10 minutes)

Given incidents as `(start, end)` in minutes, merge overlaps and return the merged list and the total minutes of downtime.

```python
def merge_incidents(incidents):
    merged = []
    for start, end in sorted(incidents):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    total = sum(e - s for s, e in merged)
    return [tuple(m) for m in merged], total

inc = [(10, 20), (15, 30), (50, 60), (25, 28), (60, 65)]
assert merge_incidents(inc) == ([(10, 30), (50, 65)], 35)
assert merge_incidents([]) == ([], 0)
print(merge_incidents(inc))
```

Complexity: O(n log n) for the sort and O(n) for the sweep. Adding raw durations would double-count overlaps, which is the usual wrong answer. Decide with the interviewer whether touching intervals, such as 60 and 60, merge. Here they do.

### Problem 9: Find hosts that went silent (10 minutes)

You get heartbeat records `(host, timestamp)`, unsorted. Given the current time and a limit in seconds, return hosts whose most recent heartbeat is older than the limit, plus any expected host that never reported.

```python
def silent_hosts(heartbeats, expected, now, limit):
    last = {}
    for host, ts in heartbeats:
        if ts > last.get(host, float("-inf")):
            last[host] = ts
    silent = {h for h, ts in last.items() if now - ts > limit}
    missing = set(expected) - set(last)
    return sorted(silent | missing)

hb = [("a", 100), ("b", 50), ("a", 190), ("b", 60), ("c", 195)]
assert silent_hosts(hb, ["a", "b", "c", "d"], now=200, limit=30) == ["b", "d"]
assert silent_hosts([], ["x"], 10, 5) == ["x"]
print(silent_hosts(hb, ["a", "b", "c", "d"], 200, 30))
```

Complexity: O(n + h) time, O(h) memory for h hosts. Note the data is unsorted, so we keep the maximum timestamp per host rather than the last one seen. The set difference catches hosts that never reported, which is the easy-to-forget case, and often the real outage.

### Problem 10: Parse durations like 1h30m15s (10 minutes)

Write `parse_duration(text)` that returns seconds. Accept `d`, `h`, `m`, `s` units in any order, reject empty, unknown or malformed text with `ValueError`.

```python
import re

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
TOKEN = re.compile(r"(\d+)([dhms])")

def parse_duration(text):
    text = text.strip().lower()
    if not text:
        raise ValueError("empty duration")
    pos = 0
    total = 0
    for m in TOKEN.finditer(text):
        if m.start() != pos:
            raise ValueError(f"bad duration: {text!r}")
        total += int(m.group(1)) * UNITS[m.group(2)]
        pos = m.end()
    if pos != len(text):
        raise ValueError(f"bad duration: {text!r}")
    return total

assert parse_duration("1h30m15s") == 5415
assert parse_duration("45s") == 45
assert parse_duration("2d") == 172800
for bad in ("", "10", "5x", "1h xx", "h1"):
    try:
        parse_duration(bad)
        raise AssertionError(bad)
    except ValueError:
        pass
print("ok")
```

Complexity: O(length of the text). The `pos` check makes sure no stray characters sit between the matches. This sort of strict parsing is what separates a careful candidate from one who matches the happy path only.

### Problem 11: Alert deduplication with a cooldown (12 minutes)

Alerts arrive as `(timestamp, key)`. Send an alert for a key only if none was sent for that key in the last `cooldown` seconds. Return the alerts that go out.

```python
def dedupe_alerts(alerts, cooldown):
    last_sent = {}
    sent = []
    for ts, key in alerts:
        if key not in last_sent or ts - last_sent[key] >= cooldown:
            last_sent[key] = ts
            sent.append((ts, key))
    return sent

stream = [(0, "disk"), (10, "disk"), (20, "cpu"), (301, "disk"), (302, "cpu"), (310, "disk")]
assert dedupe_alerts(stream, 300) == [(0, "disk"), (20, "cpu"), (301, "disk")]
assert dedupe_alerts([], 60) == []
print(dedupe_alerts(stream, 300))
```

Complexity: O(n) time and O(k) memory for k keys. The timestamp is updated only when an alert is sent, not when it is suppressed. If you updated it on every sighting, a constantly firing alert would never be sent again. Say that out loud, since it is the typical bug. For unbounded keys, expire old entries.

### Problem 12: First bad release and p95 latency (15 minutes)

Part A. Releases 1 to n are good and then bad from some release on. You can call `is_bad(version)`. Find the first bad release with the fewest calls. Part B. Given latency samples, return the p95 using the nearest-rank method.

```python
import math

def first_bad_release(n, is_bad):
    lo, hi = 1, n
    calls = 0
    while lo < hi:
        mid = (lo + hi) // 2
        calls += 1
        if is_bad(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo, calls

def p95(samples):
    if not samples:
        return None
    ordered = sorted(samples)
    rank = math.ceil(0.95 * len(ordered))
    return ordered[rank - 1]

version, calls = first_bad_release(1000, lambda v: v >= 637)
assert version == 637 and calls <= 10
assert p95(list(range(1, 101))) == 95
assert p95([5]) == 5 and p95([]) is None
print(version, calls, p95([120, 90, 300, 110, 95, 105, 98, 101, 99, 1000]))
```

Complexity: Part A is O(log n) calls, which is 10 calls for 1000 releases, the same idea as `git bisect`. It assumes a clean switch from good to bad. Part B is O(n log n) for the sort. For a stream with a huge volume, say you would use a histogram of fixed buckets or a sketch such as t-digest rather than keeping every sample, and that percentiles cannot be averaged across hosts.

## After the problem: the last two minutes

When your code passes, do not stop. Use the time to show seniority.

- State time and space complexity.
- Name one improvement for scale: streaming, a heap, buckets, sharding.
- Name one operational concern: logging bad lines, metrics for rejects, timeouts, idempotency.
- Say what you would test next: a very large input, unicode, duplicate keys, out-of-order events.

## Common mistakes

1. Starting to type in the first minute without asking a single question.
2. Staying silent for long periods.
3. Writing one huge function instead of small ones.
4. Ignoring empty input, a single item, ties and malformed lines.
5. Never running the code, or only running the happy example.
6. Optimising too early and getting stuck, instead of finishing a correct version.
7. Using `list.pop(0)`, `x in list` in loops, or string `+=` in a loop on large data.
8. Not stating the complexity.
9. Reaching for a library you do not know, such as pandas, when the standard library is enough.
10. Hiding errors with a bare `except`.
11. Getting defensive when the interviewer hints at a bug. Treat hints as help.
12. Panicking when stuck rather than falling back to the brute force and improving it.

## What interviewers look for

- Structure: clarify, plan, code, test, improve, in that order.
- Clear communication, including when you are stuck.
- Correct and readable code with sensible names and small functions.
- Careful edge-case handling and some thought about bad input.
- The right standard library tool for each job.
- Complexity stated without being asked, and a sensible scaling story.
- Testing habits: asserts, an empty case, a tricky case.
- An operator's mindset: logging, timeouts, idempotency, what happens when the input is ten thousand times bigger.
- Calm behaviour and a willingness to take hints.

## Practice plan for the final week

- Day 1 to 2: redo problems 1, 4, 9 and 11 from a blank file in 10 minutes each.
- Day 3 to 4: redo problems 3, 6 and 7. Explain each aloud as if teaching a teammate.
- Day 5: problems 2, 5 and 12, plus one concurrency example from chapter 6.
- Day 6: a full mock. Pick two unseen problems from chapter 7's practice sets and give yourself 20 minutes each, talking aloud and recording yourself.
- Day 7: rest, and skim the common-mistakes lists in each chapter.

Quality of practice beats quantity. Twenty problems done carefully, with the tests written and the complexity said, teach more than a hundred problems skimmed.

## Practice problems for you to try (with solutions)

These extra problems use the same skills. Try them with a 10-minute timer each.

### Extra 1: Count distinct users per minute

Lines are `(timestamp_seconds, user)`. Return a dict from minute number to the count of distinct users.

```python
from collections import defaultdict

def distinct_users_per_minute(events):
    seen = defaultdict(set)
    for ts, user in events:
        seen[int(ts // 60)].add(user)
    return {minute: len(users) for minute, users in sorted(seen.items())}

ev = [(5, "a"), (20, "b"), (30, "a"), (65, "a"), (70, "c"), (119, "c")]
assert distinct_users_per_minute(ev) == {0: 2, 1: 2}
print(distinct_users_per_minute(ev))
```

O(n) time. Memory is O(n) in the worst case, since each set may hold many users. For very large counts, mention approximate counters such as HyperLogLog.

### Extra 2: Validate a Kubernetes-style label string

Accept `key=value` pairs separated by commas. Keys and values may contain letters, digits, dashes, underscores and dots. Return a dict or raise `ValueError`.

```python
import re

PAIR = re.compile(r"^[A-Za-z0-9_.-]+=[A-Za-z0-9_.-]*$")

def parse_labels(text):
    labels = {}
    if not text.strip():
        return labels
    for part in text.split(","):
        part = part.strip()
        if not PAIR.match(part):
            raise ValueError(f"bad label: {part!r}")
        key, _, value = part.partition("=")
        if key in labels:
            raise ValueError(f"duplicate key: {key}")
        labels[key] = value
    return labels

assert parse_labels("app=api, tier=web") == {"app": "api", "tier": "web"}
assert parse_labels("") == {}
for bad in ("app", "a=b,a=c", "x y=z"):
    try:
        parse_labels(bad)
        raise AssertionError(bad)
    except ValueError:
        pass
print("ok")
```

O(length) time. The pattern is anchored with `^` and `$`, so partial matches cannot slip through.

### Extra 3: Rolling average that ignores outliers

Return the average of the last k values after dropping the single highest and lowest value.

```python
from collections import deque

class TrimmedRolling:
    def __init__(self, k):
        self.window = deque(maxlen=k)

    def add(self, x):
        self.window.append(x)
        vals = sorted(self.window)
        if len(vals) > 2:
            vals = vals[1:-1]
        return sum(vals) / len(vals)

r = TrimmedRolling(4)
out = [r.add(x) for x in (10, 12, 11, 500)]
assert out[0] == 10 and out[3] == 11.5
print(out)
```

Each `add` costs O(k log k) because of the sort. That is fine for small k. For a large k, use two heaps or a sorted list with `bisect` to bring updates to O(k) or O(log k) for the search.
