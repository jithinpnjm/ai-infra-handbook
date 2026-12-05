---
id: "ph-py-04"
title: "Coding practice set: 40 problems"
sidebar_label: "4. Practice problems"
sidebar_position: 4
description: "Forty practice problems with tested solutions."
---

# Coding practice set: 40 problems

## 20.11 Coding practice set: 40 problems with tested solutions

### What the interviewer is testing

This is a practice set for the moment when the clock is running, the problem has been read to you, and the editor is still empty. Chapter 20.8 covers what to expect in the round and the toolkit. Chapter 20.9 teaches the patterns behind the problems. Chapter 20.10 gives the complexity and latency numbers. Here you only practise.

Nebius states that the technical interviews include "at least one practical coding / algorithms / data-structures task", in any language, and that you should speak your reasoning aloud, ask for hints and review code before submitting. One candidate reported two LeetCode easy or medium problems in one hour. Reports of a string-compression question and of medium to hard problems in some loops are unverified anecdotes; prepare for the hardest version.

A realistic question: "Given a stream of access-log lines, tell me whether we are burning our error budget too fast. Use any language, and talk me through your choices."

All problems are original. Every solution is Python standard library plus pytest, in `code/part20/c11_solutions/`. The value is in the reasoning you practise around each solution, not the code.

### The core ideas

#### 1. Run every problem the same way

Most people start typing at once, and that is where points leak away. Use a fixed five-step routine:

1. Restate the problem in one sentence.
2. Write two examples, one of them empty.
3. Say the brute-force idea and its cost out loud.
4. Look for the pattern that removes the waste.
5. After the code, trace one example by hand and walk through the edge cases.

Brute force gives you a fallback and an oracle: a slow version you trust because it is obviously correct, used to check the fast version. The tests here do the same, checking each solution against a slow version on thousands of random small inputs. **Write the slow version first, in your head or on paper.**

#### 2. How to use the set

Do each problem under its budget, in a plain editor, without hints. If you are stuck at half time, open hint one and note that you did (asking for hints is allowed in the real loop too). Afterwards compare with the reference solution and read the common wrong answer.

Track time to a correct solution and hints used. A problem needing hint three goes back on next week's list. If you are over twice the budget, read the solution, close it, and write it again from memory the next day.

#### 3. The index

A file is `c11_` plus the id and a short name, so E2 is `c11_e02_compress_string.py`. Tests are `test_c11_easy.py`, `test_c11_medium.py`, `test_c11_harder.py` and `test_c11_projects.py`. The pattern column names match chapter 20.9; read it before the problem, since it turns a vague prompt into a short list of candidate tools.

| Easy, 15 min each | Pattern |
|---|---|
| E1 First unique request id | Hash counting |
| E2 Compress a string | Run-length |
| E3 Count status classes in a log | Parsing, counting |
| E4 Balanced brackets | Stack |
| E5 Merge two sorted timestamp lists | Two pointers |
| E6 Top k error messages | Counter, heap |
| E7 Two latencies adding to a budget | Hash lookup |
| E8 Longest run of successes | Single pass |
| E9 Nearest-rank percentile | Sorting, exact arithmetic |
| E10 Moving average | Running sum |
| E11 Missing shard id | Arithmetic identity |
| E12 Duplicate id within k positions | Sliding set |

| Medium | Pattern | Budget (min) |
|---|---|---|
| M1 Longest window, at most k failures | Sliding window | 25 |
| M2 Merge maintenance windows | Interval merge | 25 |
| M3 Peak concurrent jobs | Sweep line | 25 |
| M4 LRU cache | Hash plus order | 25 |
| M5 Kth largest in a stream | Bounded heap | 25 |
| M6 Group log lines by template | Normalise, group | 25 |
| M7 Canonical file path | Stack | 25 |
| M8 Count windows summing to k | Prefix sum, hash | 30 |
| M9 Dependency order, smallest first | Topological sort | 30 |
| M10 Slowest rate that finishes in time | Binary search on answer | 30 |
| M11 Token bucket | Rate limiter | 30 |
| M12 Consistent hash ring | Hashing, bisect | 30 |
| M13 Retry delays with full jitter | Backoff | 25 |
| M14 Shortest span holding all types | Two pointers | 30 |
| M15 Expand nested repeat notation | Stack | 30 |
| M16 Value of a key at time t | Binary search | 25 |

| Harder, 40 min each | Pattern |
|---|---|
| H1 LFU cache | Frequency buckets |
| H2 Sliding window maximum | Monotonic deque |
| H3 Sliding window median | Two heaps, lazy deletion |
| H4 Cheapest route, at most k hops | Layered shortest path |
| H5 Edit distance of two config lines | Dynamic programming |
| H6 Pack models onto one GPU | 0/1 knapsack |
| H7 Online clusters of failed hosts | Union-find |
| H8 Route table with wildcards | Trie, backtracking |

| Mini-project | Pattern | Budget (min) |
|---|---|---|
| P1 SLO burn from a log stream | Parsing, windows | 75 |
| P2 Rate limiter with tests | Bucket, sliding log | 75 |
| P3 Time-series store | Sorted lists, downsampling | 90 |
| P4 Rollout planner | Topological waves | 90 |

Before you start a tier, say aloud which pattern you expect each problem to need. A wrong guess shows which pattern you have not yet learned to recognise.

#### 4. Easy tier: twelve problems, fifteen minutes each

The easy tier is not about cleverness. An optimal approach that misses the empty input still loses points. Keep your version as short as the problem; a long answer to a short problem usually means you added code for a case nobody asked about.

![E1-E4 easy tier: approach and flow](/img/linux-prelims/py-infra-e01-e04.jpg)

*Figure: E1-E4 easy tier: approach and flow. Read this first to see the approach without the code.*

#### E1. First unique request id

Given a list of request ids, return the first id that occurs exactly once, or `None`. Example: `["a","b","a","c","b"]` gives `"c"`. Target: O(n) time.

<details><summary>Hints</summary>

1. Counting and finding are two different jobs.
2. Count everything in one pass first.
3. Walk the original list again and return the first id whose count is one.

</details>

**Insight.** A second pass in original order keeps the "first" meaning without a sort. **Common wrong answer.** Calling `list.count` inside a loop, which is O(n squared). **Follow-up.** "Now the ids arrive as a stream and you cannot store them all." File: `c11_e01_first_unique.py`.

<details><summary>Solution (c11_e01_first_unique.py)</summary>

```python
"""E1: first request id that appears exactly once."""
from collections import Counter


def first_unique(ids):
    """Return the first id that occurs once, or None. O(n) time, O(u) space."""
    counts = Counter(ids)
    for x in ids:
        if counts[x] == 1:
            return x
    return None
```

</details>

#### E2. Compress a string

Compress runs of equal characters: `"aaabcc"` becomes `"a3bc2"`. A run of one keeps no digit. Return the original if the result is not strictly shorter, so `"aabb"` stays `"aabb"`. Input is lowercase letters only. Target: O(n) time. Write the inverse too.

<details><summary>Hints</summary>

1. Track the current character and its run length.
2. Flush the run when the character changes and again after the loop.
3. Build a list of pieces and join once at the end.

</details>

**Insight.** The final run is the one people forget to flush. **Common wrong answer.** Appending with `+=` in a loop, and always emitting the count even for a run of one, which makes `"abc"` longer. **Follow-up.** "Decode it. What breaks if the input can contain digits?" A digit becomes ambiguous, so you need an escape rule or a length prefix. File: `c11_e02_compress_string.py`. The full solution is in the worked scenarios.

<details><summary>Solution (c11_e02_compress_string.py)</summary>

```python
"""E2: run-length compress a lowercase string, only if that is shorter."""


def compress(s):
    """'aaabcc' -> 'a3bc2'. A run of 1 keeps no digit. Return s if not shorter.

    Input is lowercase letters only, so a digit always means a count.
    """
    if not s:
        return s
    out = []
    run_char, run_len = s[0], 1
    for ch in s[1:]:
        if ch == run_char:
            run_len += 1
        else:
            out.append(run_char + (str(run_len) if run_len > 1 else ""))
            run_char, run_len = ch, 1
    out.append(run_char + (str(run_len) if run_len > 1 else ""))
    packed = "".join(out)
    return packed if len(packed) < len(s) else s


def decompress(packed):
    """Inverse of compress for letters-only input."""
    out = []
    i = 0
    while i < len(packed):
        ch = packed[i]
        i += 1
        j = i
        while j < len(packed) and packed[j].isdigit():
            j += 1
        out.append(ch * (int(packed[i:j]) if j > i else 1))
        i = j
    return "".join(out)
```

</details>

#### E3. Count status classes in a log

Each line is `<timestamp> <method> <path> <status> <ms>ms`. Return counts for 1xx to 5xx, one bucket for other three-digit codes, and one for malformed lines. Target: O(n) time, O(1) space.

<details><summary>Hints</summary>

1. Split each line and check there are exactly five fields.
2. The class is the first digit of the status plus "xx".
3. Never let one bad line crash the loop.

</details>

**Insight.** In operations code the bad line is normal input, so count it. **Common wrong answer.** A regex that is wrong on one field and raises on a malformed line. **Follow-up.** "Make it work on a 50 GB file." Stream the lines and keep nothing but the counters. File: `c11_e03_status_classes.py`.

<details><summary>Solution (c11_e03_status_classes.py)</summary>

```python
"""E3: count HTTP status classes in access-log lines."""

KEYS = ("1xx", "2xx", "3xx", "4xx", "5xx", "other", "malformed")


def status_class_counts(lines):
    """Line shape: '<ts> <method> <path> <status> <ms>ms'. O(n) time, O(1) space."""
    counts = dict.fromkeys(KEYS, 0)
    for line in lines:
        parts = line.split()
        if len(parts) != 5 or not parts[3].isdigit() or len(parts[3]) != 3:
            counts["malformed"] += 1
            continue
        key = parts[3][0] + "xx"
        counts[key if key in counts else "other"] += 1
    return counts
```

</details>

#### E4. Balanced brackets

Given a config string containing `()`, `[]` and `{}` among other characters, say whether every bracket closes in the right order. `"a(b[c])"` is true, `"(]"` is false. Target: O(n) time.

<details><summary>Hints</summary>

1. The most recent opener must close first.
2. Push openers, pop on closers.
3. Check for an empty stack on a closer and for a non-empty one at the end.

</details>

**Insight.** Nesting means last in, first out. **Common wrong answer.** Counting each bracket type, which accepts `")("`. **Follow-up.** "Report the index of the first error." Keep indexes on the stack. File: `c11_e04_balanced_brackets.py`.

<details><summary>Solution (c11_e04_balanced_brackets.py)</summary>

```python
"""E4: are the brackets in a config string balanced and properly nested?"""

PAIRS = {")": "(", "]": "[", "}": "{"}


def balanced(s):
    stack = []
    for ch in s:
        if ch in "([{":
            stack.append(ch)
        elif ch in PAIRS:
            if not stack or stack.pop() != PAIRS[ch]:
                return False
    return not stack
```

</details>

![E5-E8 easy tier: approach and flow](/img/linux-prelims/py-infra-e05-e08.jpg)

*Figure: E5-E8 easy tier: approach and flow. Read this first to see the approach without the code.*

#### E5. Merge two sorted timestamp lists

Two lists of sorted timestamps are given. Return one sorted list. Ties take the first list's value first. Target: O(n+m) time.

<details><summary>Hints</summary>

1. Do not sort the concatenation.
2. Keep one index per list.
3. After one list runs out, extend with the rest of the other.

</details>

**Insight.** Sorted input is information, and a sort throws it away. **Common wrong answer.** `sorted(a + b)`, which is O(n log n). **Follow-up.** "Now merge k lists." Use a heap of the current head of each list. File: `c11_e05_merge_sorted.py`.

<details><summary>Solution (c11_e05_merge_sorted.py)</summary>

```python
"""E5: merge two sorted timestamp lists."""


def merge_sorted(a, b):
    """Two pointers. Ties take from a first. O(n+m) time."""
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        if b[j] < a[i]:
            out.append(b[j])
            j += 1
        else:
            out.append(a[i])
            i += 1
    out.extend(a[i:])
    out.extend(b[j:])
    return out
```

</details>

#### E6. Top k error messages

Return the k most frequent messages with their counts, ties in alphabetical order. `k` may be zero or larger than the number of distinct messages. Target: O(n + u log k) for u distinct messages.

<details><summary>Hints</summary>

1. Count first.
2. Sorting the counts costs O(u log u), which is fine but not best.
3. `heapq.nsmallest` with a key of negative count then message.

</details>

**Insight.** Put the tie-break inside the sort key, not after it. **Common wrong answer.** `Counter.most_common`, whose tie order follows insertion order, so results vary with input order. **Follow-up.** "The messages contain request ids. How do you group them?" That is M6. File: `c11_e06_top_k_errors.py`.

<details><summary>Solution (c11_e06_top_k_errors.py)</summary>

```python
"""E6: the k most frequent error messages, ties broken alphabetically."""
import heapq
from collections import Counter


def top_k_errors(messages, k):
    """Return [(message, count)]. O(n + u log k) time with u distinct messages."""
    if k <= 0:
        return []
    counts = Counter(messages)
    return heapq.nsmallest(k, counts.items(), key=lambda kv: (-kv[1], kv[0]))
```

</details>

#### E7. Two latencies adding to a budget

Given a list of latencies and a budget, return indexes `(i, j)` with `i < j` whose values sum to the budget. Choose the smallest `j`, then the smallest `i`. Return `None` if there is none. Target: O(n) time.

<details><summary>Hints</summary>

1. For each value, the partner is a subtraction away.
2. Remember what you have seen, with its index.
3. Look up the partner before you insert the current value.

</details>

**Insight.** Looking up before inserting stops an element pairing with itself. **Common wrong answer.** Sorting and using two pointers, which loses the original indexes. **Follow-up.** "Count all pairs." Keep counts instead of one index. File: `c11_e07_pair_sum.py`.

<details><summary>Solution (c11_e07_pair_sum.py)</summary>

```python
"""E7: two latencies that add up to a budget."""


def pair_sum(latencies, budget):
    """Return (i, j), i < j, with the smallest j then the smallest i, or None."""
    first_seen = {}
    for j, x in enumerate(latencies):
        i = first_seen.get(budget - x)
        if i is not None:
            return (i, j)
        first_seen.setdefault(x, j)
    return None
```

</details>

#### E8. Longest run of successes

Given a list of status codes, return the longest run of consecutive codes below 500. Target: O(n) time, O(1) space.

<details><summary>Hints</summary>

1. Keep a current run and a best run.
2. Reset the run on a code of 500 or more.
3. Update the best on every step.

</details>

**Insight.** Updating the best inside the loop handles a run that ends at the last element. **Common wrong answer.** Updating the best only on a reset, which misses a final run. **Follow-up.** "Return where the run starts." File: `c11_e08_longest_ok_streak.py`.

<details><summary>Solution (c11_e08_longest_ok_streak.py)</summary>

```python
"""E8: longest run of consecutive successful requests (status below 500)."""


def longest_ok_streak(statuses):
    best = cur = 0
    for s in statuses:
        cur = cur + 1 if s < 500 else 0
        best = max(best, cur)
    return best
```

</details>

![E9-E12 easy tier: approach and flow](/img/linux-prelims/py-infra-e09-e12.jpg)

*Figure: E9-E12 easy tier: approach and flow. Read this first to see the approach without the code.*

#### E9. Nearest-rank percentile

Return the p-th percentile of a list by the nearest-rank rule: the value at position `ceil(p/100 * n)` in sorted order, counting from one. `p` is above 0 and at most 100. Raise on empty input. Target: O(n log n) time.

<details><summary>Hints</summary>

1. Sort first.
2. Rank is a ceiling, not a rounding.
3. `99.9 * 1000 / 100` in floating point may not equal 999 exactly.

</details>

**Insight.** Exact arithmetic matters when a percentile is the pass or fail line of an SLO; the solution uses `Decimal`. **Common wrong answer.** `int(p/100*n)`, which is off by one for most inputs. **Follow-up.** "Do it in O(n) average." Use quickselect. File: `c11_e09_percentile.py`.

<details><summary>Solution (c11_e09_percentile.py)</summary>

```python
"""E9: nearest-rank percentile."""
import math
from decimal import Decimal


def percentile(values, p):
    """Smallest value such that at least p percent of values are <= it.

    rank = ceil(p/100 * n), 1-based. Decimal avoids float surprises such as
    99.9 * 1000 / 100 not being exactly 999. O(n log n).
    """
    if not values:
        raise ValueError("empty input")
    if not 0 < p <= 100:
        raise ValueError("p must be in (0, 100]")
    rank = math.ceil(Decimal(str(p)) * len(values) / 100)
    return sorted(values)[rank - 1]
```

</details>

#### E10. Moving average

Return the average of every full window of `k` samples. If `k` is larger than the list, return an empty list. Reject `k` of zero or less. Target: O(n) time.

<details><summary>Hints</summary>

1. Do not re-sum each window.
2. Add the new sample and subtract the one that left.
3. Integer input keeps the running sum exact.

</details>

**Insight.** An incremental update turns O(nk) into O(n). **Common wrong answer.** `sum(xs[i:i+k])` in a loop. **Follow-up.** "Floating-point samples drift over millions of points. What do you do?" Recompute the sum periodically, or use a compensated sum. File: `c11_e10_moving_average.py`.

<details><summary>Solution (c11_e10_moving_average.py)</summary>

```python
"""E10: moving average over a window of k samples."""


def moving_average(xs, k):
    """Average of every full window. Running sum, O(n) time. Ints keep the sum exact."""
    if k <= 0:
        raise ValueError("k must be positive")
    if k > len(xs):
        return []
    total = sum(xs[:k])
    out = [total / k]
    for i in range(k, len(xs)):
        total += xs[i] - xs[i - k]
        out.append(total / k)
    return out
```

</details>

#### E11. Missing shard id

A cluster has shards `0..n`. You are given `n` distinct ids from that range. Return the missing one. Target: O(n) time, O(1) space.

<details><summary>Hints</summary>

1. The full set has a known total.
2. The sum of `0..n` is `n(n+1)/2`.
3. Subtract the observed sum.

</details>

**Insight.** A known total turns a search into one subtraction. **Common wrong answer.** Building a set and scanning, which is correct but uses O(n) extra space. **Follow-up.** "Two ids are missing." Use the sum and the sum of squares, or split by a pivot. File: `c11_e11_missing_shard.py`.

<details><summary>Solution (c11_e11_missing_shard.py)</summary>

```python
"""E11: one shard id is missing from 0..n."""


def missing_shard(ids, n):
    """ids holds n distinct values from 0..n. Return the one that is absent."""
    return n * (n + 1) // 2 - sum(ids)
```

</details>

#### E12. Duplicate id within k positions

Return true if any id appears twice with at most `k` positions between the two occurrences. `k` of zero or less gives false. Target: O(n) time, O(k) space.

<details><summary>Hints</summary>

1. Only the last k ids matter.
2. Keep them in a set.
3. When the window slides, remove the id that fell out.

</details>

**Insight.** A set that mirrors the window gives O(1) membership and memory that depends on the window, not the stream. **Common wrong answer.** A dict of last-seen index, which works but needs the careful distance check. **Follow-up.** "The window is in seconds, not positions." Evict by timestamp from a deque. File: `c11_e12_duplicate_within_k.py`.

If any of the twelve took more than twenty minutes, repeat it before the medium tier.

<details><summary>Solution (c11_e12_duplicate_within_k.py)</summary>

```python
"""E12: does any request id repeat within k positions?"""


def duplicate_within_k(ids, k):
    """Sliding set of the last k ids. O(n) time, O(k) space."""
    if k <= 0:
        return False
    window = set()
    for i, x in enumerate(ids):
        if x in window:
            return True
        window.add(x)
        if i >= k:
            window.discard(ids[i - k])
    return False
```

</details>

#### 5. Medium tier: sixteen problems, 25 to 30 minutes each

The skill is hearing the structure in the story. "Last used" means ordering. "Overlapping" means sorting by start. "Smallest first among ready" means a heap. Say the structure aloud before you write a line.

![M1-M4 medium tier: approach and flow](/img/linux-prelims/py-infra-m01-m04.jpg)

*Figure: M1-M4 medium tier: approach and flow. Read this first to see the approach without the code.*

#### M1. Longest window with at most k failures

A list of 0 and 1 marks requests as success or failure. Return the length of the longest contiguous stretch with at most `k` ones. Target: O(n) time, O(1) space.

<details><summary>Hints</summary>

1. A window that is too bad can only be fixed by shrinking.
2. Keep two pointers and a failure count.
3. Move the left pointer while the count is above `k`.

</details>

**Insight.** Each pointer moves forward only, so the total work is linear. **Common wrong answer.** Trying every start and end, which is O(n squared). **Follow-up.** "Make `k` a fraction of the window." File: `c11_m01_longest_window.py`.

<details><summary>Solution (c11_m01_longest_window.py)</summary>

```python
"""M1: longest stretch of requests with at most k failures."""


def longest_window(flags, k):
    """flags[i] is 1 for a failure, 0 for success. Two pointers, O(n) time, O(1) space."""
    if k < 0:
        raise ValueError("k must be >= 0")
    best = left = bad = 0
    for right, f in enumerate(flags):
        bad += f
        while bad > k:
            bad -= flags[left]
            left += 1
        best = max(best, right - left + 1)
    return best
```

</details>

#### M2. Merge maintenance windows

Windows are half-open `[start, end)`. Merge any that overlap or touch, so `[1,3)` and `[3,5)` become `[1,5)`. Return them sorted. Target: O(n log n) time.

<details><summary>Hints</summary>

1. Sort by start.
2. Compare each window with the last merged one.
3. Merge when the start is at or before the last end, and keep the larger end.

</details>

**Insight.** After sorting, only the last merged window can overlap the next. **Common wrong answer.** Replacing the end instead of taking the maximum, which shrinks a window that contains the next one. **Follow-up.** "Return the gaps instead." The full solution is in the worked scenarios. File: `c11_m02_merge_windows.py`.

<details><summary>Solution (c11_m02_merge_windows.py)</summary>

```python
"""M2: merge maintenance windows. Intervals are half-open [start, end)."""


def merge_windows(intervals):
    """Touching windows merge: [1,3) and [3,5) become [1,5). O(n log n)."""
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return [tuple(x) for x in out]
```

</details>

#### M3. Peak concurrent jobs

Jobs are half-open `[start, end)`. Return the largest number running at the same time. Two jobs that touch do not overlap. Target: O(n log n) time.

<details><summary>Hints</summary>

1. Only starts and ends change the count.
2. Make a list of events with plus one and minus one.
3. Sort so that an end sorts before a start at the same time.

</details>

**Insight.** Tuple sorting `(time, delta)` puts minus one before plus one for free. **Common wrong answer.** Comparing every pair, or letting a touching start count as overlap. **Follow-up.** "Return the time of the peak." File: `c11_m03_peak_concurrency.py`.

<details><summary>Solution (c11_m03_peak_concurrency.py)</summary>

```python
"""M3: peak number of overlapping jobs. Jobs are half-open [start, end)."""


def peak_concurrency(jobs):
    """Sweep line over sorted events. An end at t is processed before a start at t."""
    events = []
    for s, e in jobs:
        events.append((s, 1))
        events.append((e, -1))
    events.sort()  # (t, -1) sorts before (t, 1)
    cur = best = 0
    for _, delta in events:
        cur += delta
        best = max(best, cur)
    return best
```

</details>

#### M4. LRU cache

Build a cache with `get` and `put` in O(1). On overflow, evict the least recently used key. Both `get` and an overwrite count as use.

<details><summary>Hints</summary>

1. You need lookup by key and order by recency.
2. A hash map holds the values. Something else holds the order.
3. `OrderedDict.move_to_end` does it, but be ready to explain a linked list.

</details>

**Insight.** A hash map plus a doubly linked list gives O(1) for both jobs. **Common wrong answer.** A plain list for recency, which makes every touch O(n). **Follow-up.** "Write it without OrderedDict." Fluent Python, chapter 2, explains why a list is a poor queue and where `collections.deque` helps. File: `c11_m04_lru_cache.py`.

<details><summary>Solution (c11_m04_lru_cache.py)</summary>

```python
"""M4: LRU cache with O(1) get and put."""
from collections import OrderedDict


class LRUCache:
    def __init__(self, capacity):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._d = OrderedDict()

    def get(self, key, default=None):
        if key not in self._d:
            return default
        self._d.move_to_end(key)
        return self._d[key]

    def put(self, key, value):
        if key in self._d:
            self._d.move_to_end(key)
        self._d[key] = value
        if len(self._d) > self.capacity:
            self._d.popitem(last=False)

    def __len__(self):
        return len(self._d)

    def keys_oldest_first(self):
        return list(self._d)
```

</details>

![M5-M8 medium tier: approach and flow](/img/linux-prelims/py-infra-m05-m08.jpg)

*Figure: M5-M8 medium tier: approach and flow. Read this first to see the approach without the code.*

#### M5. Kth largest in a stream

Create an object with `add(x)` that returns the kth largest value seen so far, or `None` before `k` values exist. Target: O(log k) per add, O(k) memory.

<details><summary>Hints</summary>

1. You never need the values below the top k.
2. Which heap puts the kth largest at the top?
3. Use a min-heap of size k and replace its root when a larger value arrives.

</details>

**Insight.** The smallest of the top k is the answer. **Common wrong answer.** Sorting after each add. **Follow-up.** "Support removal." Use lazy deletion as in H3. File: `c11_m05_kth_largest_stream.py`.

<details><summary>Solution (c11_m05_kth_largest_stream.py)</summary>

```python
"""M5: kth largest value in a stream."""
import heapq


class KthLargest:
    """Min-heap of the k largest values. add is O(log k), memory O(k)."""

    def __init__(self, k, initial=()):
        if k <= 0:
            raise ValueError("k must be positive")
        self.k = k
        self._h = []
        for x in initial:
            self.add(x)

    def add(self, x):
        """Insert x. Return the kth largest so far, or None if fewer than k values."""
        if len(self._h) < self.k:
            heapq.heappush(self._h, x)
        elif x > self._h[0]:
            heapq.heapreplace(self._h, x)
        return self._h[0] if len(self._h) == self.k else None
```

</details>

#### M6. Group log lines by template

Replace every run of digits in a line with `<N>`, count the lines per template, and return `(template, count)` sorted by count then template. Target: O(total characters).

<details><summary>Hints</summary>

1. Two lines are the same event if they differ only in numbers.
2. A regular expression finds digit runs.
3. Count the normalised lines.

</details>

**Insight.** Normalising before counting turns a clustering problem into a group-by. **Common wrong answer.** Replacing single digits, which gives `<N><N>` for `17`. **Follow-up.** "Hex ids and UUIDs are also noise." Add rules, and test that they do not merge different events. File: `c11_m06_log_templates.py`.

<details><summary>Solution (c11_m06_log_templates.py)</summary>

```python
"""M6: group log lines by template (digit runs replaced by <N>)."""
import re
from collections import Counter

_DIGITS = re.compile(r"\d+")


def log_templates(lines):
    """Return [(template, count)] sorted by count desc, then template. O(total chars)."""
    counts = Counter(_DIGITS.sub("<N>", line) for line in lines)
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
```

</details>

#### M7. Canonical file path

Turn an absolute path like `/a//b/./c/../d/` into `/a/b/d`. Ignore empty parts and `.`. A `..` removes the previous part and does nothing at the root. Target: O(n) time.

<details><summary>Hints</summary>

1. Split on `/`.
2. A stack holds the real components.
3. Join with a leading slash, and return `/` for an empty stack.

</details>

**Insight.** `..` is just a pop that is allowed to fail quietly at the root. **Common wrong answer.** String replace calls for `//` and `/./`, which fail on `/....`; a part named `...` is a normal name. **Follow-up.** "What about symlinks?" Then the filesystem decides, and a string function cannot. File: `c11_m07_simplify_path.py`.

<details><summary>Solution (c11_m07_simplify_path.py)</summary>

```python
"""M7: canonical absolute path."""


def simplify_path(path):
    """'/a//b/./c/../d/' -> '/a/b/d'. '..' at the root stays at the root."""
    stack = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if stack:
                stack.pop()
        else:
            stack.append(part)
    return "/" + "/".join(stack)
```

</details>

#### M8. Count windows summing to k

Count contiguous windows of an integer list whose sum is `k`. Values may be negative. Target: O(n) time.

<details><summary>Hints</summary>

1. A window sum is the difference of two prefix sums.
2. Negative values rule out a sliding window.
3. Keep a hash of how often each prefix sum has appeared.

</details>

**Insight.** At each position you need how many earlier prefixes equal `total - k`. **Common wrong answer.** Two pointers, which only work for non-negative values. **Follow-up.** "Longest window instead of count." Store the first index of each prefix. File: `c11_m08_subarray_sum.py`.

<details><summary>Solution (c11_m08_subarray_sum.py)</summary>

```python
"""M8: count contiguous windows whose values add up to k."""
from collections import defaultdict


def count_subarrays_with_sum(nums, k):
    """Prefix sums plus a hash of how often each prefix was seen. O(n) time. Negatives allowed."""
    seen = defaultdict(int)
    seen[0] = 1
    total = count = 0
    for x in nums:
        total += x
        count += seen[total - k]
        seen[total] += 1
    return count
```

</details>

![M9-M12 medium tier: approach and flow](/img/linux-prelims/py-infra-m09-m12.jpg)

*Figure: M9-M12 medium tier: approach and flow. Read this first to see the approach without the code.*

#### M9. Dependency order, smallest name first

A map says which services each service needs first. Return a start order where every dependency comes first and ties go to the smallest name. If there is a cycle, raise an error naming the stuck services. Services that only appear as a dependency still count. Target: O((V+E) log V).

<details><summary>Hints</summary>

1. Count unmet dependencies per service.
2. Services with zero unmet dependencies are ready.
3. Keep the ready set in a min-heap, and detect a cycle by a short result.

</details>

**Insight.** If the order is shorter than the node set, the leftover nodes contain a cycle. **Common wrong answer.** A plain queue, which gives a valid order but not the smallest one. **Follow-up.** "Report the cycle path, not the stuck set." That is in P4. File: `c11_m09_lexi_toposort.py`.

<details><summary>Solution (c11_m09_lexi_toposort.py)</summary>

```python
"""M9: smallest-name-first dependency order, or a report of what is stuck in a cycle."""
import heapq


class CycleError(ValueError):
    def __init__(self, stuck):
        super().__init__("cycle among: " + ", ".join(sorted(stuck)))
        self.stuck = set(stuck)


def lexi_toposort(deps):
    """deps maps a service to the services it needs first. O((V+E) log V).

    Services that only appear as a dependency are included.
    """
    nodes = set(deps)
    for needs in deps.values():
        nodes.update(needs)
    indegree = {n: 0 for n in nodes}
    dependents = {n: [] for n in nodes}
    for svc, needs in deps.items():
        for d in set(needs):
            indegree[svc] += 1
            dependents[d].append(svc)
    ready = [n for n, d in indegree.items() if d == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        n = heapq.heappop(ready)
        order.append(n)
        for m in dependents[n]:
            indegree[m] -= 1
            if indegree[m] == 0:
                heapq.heappush(ready, m)
    if len(order) != len(nodes):
        raise CycleError(nodes - set(order))
    return order
```

</details>

#### M10. Slowest rate that finishes in time

Jobs have sizes. A worker with rate `r` takes `ceil(size / r)` hours per job, one job at a time. Find the smallest integer `r` so all jobs finish within `hours`. Raise if `hours` is below the number of jobs. Target: O(n log max).

<details><summary>Hints</summary>

1. Bigger rates never make it slower.
2. A monotone yes or no question can be searched.
3. Binary search `r` between 1 and the largest size.

</details>

**Insight.** When checking an answer is easy and monotone, search over answers. **Common wrong answer.** Trying each rate in turn, which is O(max times n). **Follow-up.** "Rates are real numbers." Search to a tolerance. File: `c11_m10_min_rate.py`.

<details><summary>Solution (c11_m10_min_rate.py)</summary>

```python
"""M10: slowest worker rate that still finishes the jobs in time."""


def min_rate(job_sizes, hours):
    """Smallest integer rate r so that sum(ceil(size / r)) <= hours.

    One worker handles one job at a time, one job per hour slot minimum.
    Binary search on the answer: O(n log max). Impossible if hours < number of jobs.
    """
    if not job_sizes:
        return 1
    if hours < len(job_sizes):
        raise ValueError("not enough hours for one slot per job")

    def hours_needed(r):
        return sum(-(-s // r) for s in job_sizes)

    lo, hi = 1, max(job_sizes)
    while lo < hi:
        mid = (lo + hi) // 2
        if hours_needed(mid) <= hours:
            hi = mid
        else:
            lo = mid + 1
    return lo
```

</details>

#### M11. Token bucket

Build a limiter with a rate in tokens per second and a capacity. It starts full. `allow(now, cost)` takes tokens if they exist. The caller passes the time. Handle a clock that moves backwards. Target: O(1) per call.

<details><summary>Hints</summary>

1. Do not run a refill timer. Refill when called.
2. Tokens grow by elapsed time times rate, capped at capacity.
3. Passing `now` in keeps tests free of sleeps.

</details>

**Insight.** Lazy refill needs no background thread. **Common wrong answer.** Reading the wall clock inside the class, which makes tests flaky, and forgetting the capacity cap after a long idle. **Follow-up.** "Return how long to wait." The full solution is in the worked scenarios. File: `c11_m11_token_bucket.py`.

<details><summary>Solution (c11_m11_token_bucket.py)</summary>

```python
"""M11: token bucket with an injected clock."""


class TokenBucket:
    """Starts full. Refill is rate tokens per second, capped at capacity.

    The caller passes `now` so tests need no sleep. A clock that goes backwards
    is clamped: it never removes tokens and never adds them.
    """

    def __init__(self, rate, capacity, now=0.0):
        if rate <= 0 or capacity <= 0:
            raise ValueError("rate and capacity must be positive")
        self.rate = rate
        self.capacity = capacity
        self._tokens = float(capacity)
        self._last = now

    def _refill(self, now):
        if now > self._last:
            self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
            self._last = now

    def allow(self, now, cost=1):
        """Take cost tokens if available. Costs above capacity can never succeed."""
        self._refill(now)
        if cost <= self._tokens:
            self._tokens -= cost
            return True
        return False

    def wait_time(self, now, cost=1):
        """Seconds until cost tokens are available. inf if cost > capacity."""
        if cost > self.capacity:
            return float("inf")
        self._refill(now)
        return max(0.0, (cost - self._tokens) / self.rate)
```

</details>

#### M12. Consistent hash ring

Build a ring with virtual nodes. `get(key)` returns the owner. Removing a node must only move the keys it owned. Use a stable hash. Target: O(log N) per lookup.

<details><summary>Hints</summary>

1. Hash each node to many points on a circle.
2. A key belongs to the first point clockwise.
3. Keep the points sorted and use `bisect`, wrapping at the end.

</details>

**Insight.** Virtual nodes smooth the load, and sorted points make lookups logarithmic. **Common wrong answer.** `hash(key) % n`, which moves almost every key when `n` changes. Python's built-in string `hash` is also randomised per process, so use `hashlib`. **Follow-up.** "A node is twice as big." Give it twice the points. File: `c11_m12_hash_ring.py`.

<details><summary>Solution (c11_m12_hash_ring.py)</summary>

```python
"""M12: consistent hash ring with virtual nodes."""
import bisect
import hashlib


def _h(text):
    return int(hashlib.md5(text.encode()).hexdigest()[:16], 16)


class HashRing:
    """get is O(log(N*vnodes)). add/remove rebuild the sorted point list: O(N*vnodes log)."""

    def __init__(self, nodes=(), vnodes=100):
        self.vnodes = vnodes
        self._nodes = set()
        self._points = []
        self._owner = {}
        for n in nodes:
            self.add(n)

    def add(self, node):
        if node in self._nodes:
            return
        self._nodes.add(node)
        for i in range(self.vnodes):
            self._owner[_h(f"{node}#{i}")] = node
        self._points = sorted(self._owner)

    def remove(self, node):
        if node not in self._nodes:
            return
        self._nodes.discard(node)
        self._owner = {p: n for p, n in self._owner.items() if n != node}
        self._points = sorted(self._owner)

    def get(self, key):
        if not self._points:
            return None
        i = bisect.bisect_right(self._points, _h(key)) % len(self._points)
        return self._owner[self._points[i]]
```

</details>

![M13-M16 medium tier: approach and flow](/img/linux-prelims/py-infra-m13-m16.jpg)

*Figure: M13-M16 medium tier: approach and flow. Read this first to see the approach without the code.*

#### M13. Retry delays with full jitter

Return a list of delays for `attempts` retries. The ceiling is `min(cap, base * 2**i)`. Each delay is uniform between zero and the ceiling. Accept a random generator for tests. Stop early if the total would exceed a budget. Target: O(attempts).

<details><summary>Hints</summary>

1. Compute the ceiling from the attempt number.
2. Pass a seeded `random.Random` for repeatability.
3. Guard the exponent so a large attempt number cannot overflow.

</details>

**Insight.** Jitter spreads retries so clients do not return in step. **Common wrong answer.** Exponential delay with no jitter, which keeps clients synchronised, or no budget, which keeps retrying past the caller's deadline. **Follow-up.** "Why not add jitter on top of the delay?" See chapter 20.9. File: `c11_m13_backoff.py`.

<details><summary>Solution (c11_m13_backoff.py)</summary>

```python
"""M13: retry delays with exponential backoff and full jitter."""
import random


def backoff_ceiling(attempt, base, cap):
    """Upper bound for the delay after attempt number `attempt` (0-based)."""
    return min(cap, base * (2 ** min(attempt, 60)))


def backoff_schedule(attempts, base, cap, rng=None, budget=None):
    """Each delay is uniform in [0, ceiling]. Stop early if the total would pass budget.

    Pass a seeded random.Random for repeatable tests.
    """
    rng = rng or random.Random()
    out = []
    total = 0.0
    for i in range(attempts):
        d = rng.uniform(0, backoff_ceiling(i, base, cap))
        if budget is not None and total + d > budget:
            break
        out.append(d)
        total += d
    return out
```

</details>

#### M14. Shortest span holding all event types

Events are `(timestamp, type)` sorted by time. Return the shortest time span `(start, end)` that contains every required type, or `None`. Target: O(n) time.

<details><summary>Hints</summary>

1. Grow to the right until all types are present.
2. Then shrink from the left while they still are.
3. Track how many required types are still missing.

</details>

**Insight.** Each element enters and leaves once. **Common wrong answer.** Checking every pair of positions, which is O(n squared) or worse. **Follow-up.** "A type must appear at least twice." Compare counts instead of presence. File: `c11_m14_shortest_span.py`.

<details><summary>Solution (c11_m14_shortest_span.py)</summary>

```python
"""M14: shortest time span that contains every required event type."""
from collections import Counter


def shortest_span(events, required):
    """events: list of (timestamp, type) sorted by timestamp.

    Return (start_ts, end_ts) of a shortest span holding all required types, or
    None. Two pointers: O(n) time. Several spans may tie. Any one is correct.
    """
    need = set(required)
    if not need:
        return None
    have = Counter()
    missing = len(need)
    best = None
    left = 0
    for right, (ts_r, typ) in enumerate(events):
        if typ in need:
            have[typ] += 1
            if have[typ] == 1:
                missing -= 1
        while missing == 0:
            ts_l, typ_l = events[left]
            if best is None or ts_r - ts_l < best[1] - best[0]:
                best = (ts_l, ts_r)
            if typ_l in need:
                have[typ_l] -= 1
                if have[typ_l] == 0:
                    missing += 1
            left += 1
    return best
```

</details>

#### M15. Expand nested repeat notation

Expand `3[a2[c]]` to `accaccacc`. Counts can have several digits. Input is valid. Target: O(output length).

<details><summary>Hints</summary>

1. Brackets nest.
2. On `[`, save the text so far and the count.
3. On `]`, repeat the current text and attach it to the saved text.

</details>

**Insight.** The stack saves the outer context while the inner one is built. **Common wrong answer.** Reading one digit for the count, which breaks on `10[x]`. **Follow-up.** "Reject invalid input with a useful message." File: `c11_m15_decode_string.py`.

<details><summary>Solution (c11_m15_decode_string.py)</summary>

```python
"""M15: expand '3[a2[c]]' style repeat notation."""


def decode_string(s):
    """Valid input only: lowercase letters, digits as counts, '[' follows each count.

    Stack of (text so far, repeat count). O(output length).
    """
    stack = []
    cur = []
    num = 0
    for ch in s:
        if ch.isdigit():
            num = num * 10 + int(ch)
        elif ch == "[":
            stack.append(("".join(cur), num))
            cur, num = [], 0
        elif ch == "]":
            prev, n = stack.pop()
            cur = [prev + "".join(cur) * n]
        else:
            cur.append(ch)
    return "".join(cur)
```

</details>

#### M16. Value of a key at time t

Build a store with `set(key, value, ts)` and `get(key, ts)`, where `get` returns the value with the largest timestamp not after `ts`. Timestamps rise per key. Target: O(1) set, O(log n) get.

<details><summary>Hints</summary>

1. Per key, timestamps are already sorted.
2. Keep parallel lists of times and values.
3. `bisect_right` minus one is the answer index.

</details>

**Insight.** Sorted arrivals make binary search free. **Common wrong answer.** Scanning the history on every `get`. **Follow-up.** "Timestamps arrive out of order." Use `insort`, which costs O(n) per insert. File: `c11_m16_time_kv.py`.

<details><summary>Solution (c11_m16_time_kv.py)</summary>

```python
"""M16: key-value store that answers 'what was the value at time t?'"""
import bisect


class TimeKV:
    """Timestamps per key must increase. set is O(1), get is O(log n)."""

    def __init__(self):
        self._ts = {}
        self._vals = {}

    def set(self, key, value, ts):
        times = self._ts.setdefault(key, [])
        if times and ts <= times[-1]:
            raise ValueError("timestamps must increase per key")
        times.append(ts)
        self._vals.setdefault(key, []).append(value)

    def get(self, key, ts):
        """Value with the largest timestamp <= ts, else None."""
        times = self._ts.get(key)
        if not times:
            return None
        i = bisect.bisect_right(times, ts)
        return self._vals[key][i - 1] if i else None
```

</details>

#### 6. Harder tier: eight problems, 40 minutes each

A harder problem is a medium idea with more bookkeeping. The usual failure is a broken invariant, a rule the data structure must keep true after every step. Before you code, write the invariant in one sentence, then write the test that would catch you breaking it.

![H1-H4 harder tier: approach and flow](/img/linux-prelims/py-infra-h01-h04.jpg)

*Figure: H1-H4 harder tier: approach and flow. Read this first to see the approach without the code.*

#### H1. LFU cache

Like M4, but evict the least frequently used key. Among keys with the same count, evict the least recently used. Both `get` and an overwrite raise the count. Target: O(1) per operation.

<details><summary>Hints</summary>

1. Group keys by use count.
2. Inside a group you need recency order.
3. Track the minimum count, and move it only when its group empties.

</details>

**Insight.** A new key always has count one, so after an insert the minimum resets to one. **Common wrong answer.** A heap, which makes updates O(log n). **Follow-up.** "Why would a cache hit rate drop under LFU after a traffic shift?" Old hot keys keep high counts, so aging is needed. File: `c11_h01_lfu_cache.py`.

<details><summary>Solution (c11_h01_lfu_cache.py)</summary>

```python
"""H1: LFU cache with O(1) get and put. Ties go to the least recently used key."""
from collections import OrderedDict, defaultdict


class LFUCache:
    def __init__(self, capacity):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._val = {}
        self._freq = {}
        self._buckets = defaultdict(OrderedDict)  # freq -> keys, oldest first
        self._min = 0

    def _touch(self, key):
        f = self._freq[key]
        del self._buckets[f][key]
        if not self._buckets[f]:
            del self._buckets[f]
            if self._min == f:
                self._min = f + 1
        self._freq[key] = f + 1
        self._buckets[f + 1][key] = None

    def get(self, key, default=None):
        if key not in self._val:
            return default
        self._touch(key)
        return self._val[key]

    def put(self, key, value):
        if key in self._val:
            self._val[key] = value
            self._touch(key)
            return
        if len(self._val) >= self.capacity:
            victim, _ = self._buckets[self._min].popitem(last=False)
            if not self._buckets[self._min]:
                del self._buckets[self._min]
            del self._val[victim]
            del self._freq[victim]
        self._val[key] = value
        self._freq[key] = 1
        self._buckets[1][key] = None
        self._min = 1

    def __len__(self):
        return len(self._val)
```

</details>

#### H2. Sliding window maximum

Return the maximum of every window of `k` samples. Target: O(n) time.

<details><summary>Hints</summary>

1. A value that is both older and smaller than a new one can never be a maximum again.
2. Keep indexes of decreasing values.
3. Pop the back while it is not larger than the new value, and pop the front when it leaves the window.

</details>

**Insight.** Each index is pushed and popped once. **Common wrong answer.** `max()` per window, which is O(nk). **Follow-up.** "How would this feed a peak-latency panel?" File: `c11_h02_sliding_max.py`.

<details><summary>Solution (c11_h02_sliding_max.py)</summary>

```python
"""H2: maximum of every window of k samples."""
from collections import deque


def sliding_max(xs, k):
    """Monotonic deque of indices whose values decrease. Each index enters and leaves once: O(n)."""
    if k <= 0:
        raise ValueError("k must be positive")
    dq = deque()
    out = []
    for i, x in enumerate(xs):
        while dq and xs[dq[-1]] <= x:
            dq.pop()
        dq.append(i)
        if dq[0] <= i - k:
            dq.popleft()
        if i >= k - 1:
            out.append(xs[dq[0]])
    return out
```

</details>

#### H3. Sliding window median

Return the median of every window of `k` samples. For even `k`, return the mean of the two middle values. Target: O(n log k) time.

<details><summary>Hints</summary>

1. Keep the lower half in a max-heap and the upper half in a min-heap.
2. Python's heap cannot remove from the middle.
3. Mark removed values in a counter, and discard them when they reach a heap top.

</details>

**Insight.** Track live sizes separately from heap sizes, because dead entries still sit in the heaps. **Common wrong answer.** Sorting each window, which is O(nk log k), or using the heap length as the size. **Follow-up.** "What if values are floats?" Lazy deletion by value still works, but equality needs care. The solution is in the worked scenarios. File: `c11_h03_sliding_median.py`.

<details><summary>Solution (c11_h03_sliding_median.py)</summary>

```python
"""H3: median of every window of k samples, two heaps with lazy deletion."""
import heapq
from collections import defaultdict


def sliding_median(nums, k):
    """O(n log k). Even k returns the mean of the two middle values as a float."""
    if k <= 0:
        raise ValueError("k must be positive")
    small, large = [], []  # small: max-heap by negation. large: min-heap
    delayed = defaultdict(int)  # values removed from the window but still inside a heap
    sizes = [0, 0]  # live sizes of small and large

    def prune(heap, negated):
        while heap:
            v = -heap[0] if negated else heap[0]
            if delayed[v] > 0:
                delayed[v] -= 1
                heapq.heappop(heap)
            else:
                break

    def rebalance():
        if sizes[0] > sizes[1] + 1:
            heapq.heappush(large, -heapq.heappop(small))
            sizes[0] -= 1
            sizes[1] += 1
            prune(small, True)
        elif sizes[0] < sizes[1]:
            heapq.heappush(small, -heapq.heappop(large))
            sizes[0] += 1
            sizes[1] -= 1
            prune(large, False)

    def add(x):
        if not small or x <= -small[0]:
            heapq.heappush(small, -x)
            sizes[0] += 1
        else:
            heapq.heappush(large, x)
            sizes[1] += 1
        rebalance()

    def remove(x):
        delayed[x] += 1
        if x <= -small[0]:
            sizes[0] -= 1
            if x == -small[0]:
                prune(small, True)
        else:
            sizes[1] -= 1
            if large and x == large[0]:
                prune(large, False)
        rebalance()

    out = []
    for i, x in enumerate(nums):
        add(x)
        if i >= k:
            remove(nums[i - k])
        if i >= k - 1:
            out.append(-small[0] if k % 2 else (-small[0] + large[0]) / 2)
    return out
```

</details>

#### H4. Cheapest route with at most k hops

Nodes are `0..n-1`. Edges are `(u, v, cost)` with non-negative cost. Return the cheapest cost from `src` to `dst` using at most `k` intermediate nodes, or `-1`. Target: O(k times E).

<details><summary>Hints</summary>

1. A path with at most k+1 edges is a path with at most k+1 relaxation rounds.
2. Dijkstra alone ignores the hop limit.
3. Relax from a copy of the previous round's costs so one round adds only one edge.

</details>

**Insight.** The copy is the whole trick. Without it a round can chain several edges. **Common wrong answer.** Plain Dijkstra, which finds the cheapest path even when it uses too many hops. **Follow-up.** "Do it with Dijkstra." Put `(node, hops used)` in the state. File: `c11_h04_cheapest_route.py`.

<details><summary>Solution (c11_h04_cheapest_route.py)</summary>

```python
"""H4: cheapest route using at most k intermediate hops."""


def cheapest_route(n, edges, src, dst, k):
    """Nodes are 0..n-1, edges are (u, v, cost) with cost >= 0. Return cost or -1.

    Bellman-Ford limited to k+1 edges: O(k * E) time, O(n) space. Each round reads
    the previous round's costs only, so a round never uses two new edges.
    """
    INF = float("inf")
    best = [INF] * n
    best[src] = 0
    for _ in range(k + 1):
        nxt = best[:]
        for u, v, c in edges:
            if best[u] + c < nxt[v]:
                nxt[v] = best[u] + c
        best = nxt
    return best[dst] if best[dst] != INF else -1
```

</details>

![H5-H8 harder tier: approach and flow](/img/linux-prelims/py-infra-h05-h08.jpg)

*Figure: H5-H8 harder tier: approach and flow. Read this first to see the approach without the code.*

#### H5. Edit distance of two config lines

Return the least number of insertions, deletions and replacements that turn one string into another. Target: O(nm) time, O(min) space.

<details><summary>Hints</summary>

1. Compare prefixes. Let the table cell be the answer for two prefixes.
2. A cell depends on three neighbours.
3. Only the previous row is needed.

</details>

**Insight.** If the last characters match, the cost is the cost of the shorter prefixes. **Common wrong answer.** Plain recursion without memory, which is exponential. **Follow-up.** "Recover the edit script." Keep the whole table and walk back. File: `c11_h05_edit_distance.py`.

<details><summary>Solution (c11_h05_edit_distance.py)</summary>

```python
"""H5: edit distance between two config lines (insert, delete, replace cost 1 each)."""


def edit_distance(a, b):
    """Dynamic programming, two rows. O(len(a) * len(b)) time, O(min) space."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
```

</details>

#### H6. Pack models onto one GPU

Each model has a memory size and a value. One GPU has a memory budget. Return the best total value and which models to load. Each model is loaded at most once. Target: O(n times capacity).

<details><summary>Hints</summary>

1. For each model you either load it or you do not.
2. Cell `(i, c)` is the best value from the first `i` models with memory `c`.
3. Walk the table backwards to recover the choice.

</details>

**Insight.** The state is small because memory is a bounded integer. **Common wrong answer.** Greedy by value per gigabyte, which fails on small cases. **Follow-up.** "The capacity is huge." Then the table is too large, and you discuss branch and bound or scaling the sizes. File: `c11_h06_gpu_pack.py`.

<details><summary>Solution (c11_h06_gpu_pack.py)</summary>

```python
"""H6: choose models to load on one GPU to maximise value within a memory budget (0/1 knapsack)."""


def gpu_pack(mem, value, capacity):
    """Return (best_value, chosen_indices). O(n * capacity) time and space."""
    n = len(mem)
    table = [[0] * (capacity + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        m, v = mem[i - 1], value[i - 1]
        for c in range(capacity + 1):
            table[i][c] = table[i - 1][c]
            if m <= c and table[i - 1][c - m] + v > table[i][c]:
                table[i][c] = table[i - 1][c - m] + v
    chosen, c = [], capacity
    for i in range(n, 0, -1):
        if table[i][c] != table[i - 1][c]:
            chosen.append(i - 1)
            c -= mem[i - 1]
    return table[n][capacity], sorted(chosen)
```

</details>

#### H7. Online clusters of failed hosts

Hosts fail and links between failed hosts appear one at a time. After each event, report the number of clusters and the largest cluster size. Target: near-constant time per event.

<details><summary>Hints</summary>

1. Each failed host belongs to one group.
2. A link merges two groups.
3. Use union by size and path compression.

</details>

**Insight.** Only merges change cluster counts, so keep the largest size updated at merge time. **Common wrong answer.** A fresh graph search after every event, which is O(events times hosts). **Follow-up.** "Hosts recover." Union-find cannot split, so you discuss offline processing in reverse. File: `c11_h07_failure_clusters.py`.

<details><summary>Solution (c11_h07_failure_clusters.py)</summary>

```python
"""H7: online clusters of failed hosts (union-find with size and path compression)."""


class FailureClusters:
    def __init__(self):
        self._parent = {}
        self._size = {}
        self._largest = 0
        self._count = 0

    def _find(self, x):
        root = x
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[x] != root:  # compress the path
            self._parent[x], x = root, self._parent[x]
        return root

    def add(self, x):
        if x not in self._parent:
            self._parent[x] = x
            self._size[x] = 1
            self._count += 1
            self._largest = max(self._largest, 1)

    def link(self, a, b):
        """Mark a and b failed and in the same cluster. Return True if two clusters merged."""
        self.add(a)
        self.add(b)
        ra, rb = self._find(a), self._find(b)
        if ra == rb:
            return False
        if self._size[ra] < self._size[rb]:
            ra, rb = rb, ra
        self._parent[rb] = ra
        self._size[ra] += self._size[rb]
        self._count -= 1
        self._largest = max(self._largest, self._size[ra])
        return True

    def size_of(self, x):
        return self._size[self._find(x)] if x in self._parent else 0

    @property
    def clusters(self):
        return self._count

    @property
    def largest(self):
        return self._largest
```

</details>

#### H8. Route table with wildcards

Routes are paths like `/v1/models/*/infer`. A star matches exactly one segment. When several routes match, prefer static segments over a star at the earliest differing position. Ignore empty segments. Target: O(path length) per match, plus backtracking.

<details><summary>Hints</summary>

1. Store routes in a trie keyed by segment.
2. At each level try the static child first.
3. If that branch dead-ends, go back and try the star child.

</details>

**Insight.** Preferring static at each level gives the same winner as comparing whole routes. **Common wrong answer.** Not backtracking, which makes `/a/b/d` fail when `/a/b/c` and `/a/*/d` both exist. **Follow-up.** "Add `**` for the rest of the path." File: `c11_h08_path_router.py`.

<details><summary>Solution (c11_h08_path_router.py)</summary>

```python
"""H8: route table with '*' single-segment wildcards, static segments win."""


class Router:
    """Trie keyed by path segment. match tries the static child first, then '*', backtracking."""

    def __init__(self):
        self._root = {}

    @staticmethod
    def _segments(path):
        return [s for s in path.split("/") if s]

    def add(self, pattern, handler):
        node = self._root
        for seg in self._segments(pattern):
            node = node.setdefault(seg, {})
        node[None] = handler  # None key marks the end of a route

    def match(self, path):
        return self._walk(self._root, self._segments(path), 0)

    def _walk(self, node, segs, i):
        if i == len(segs):
            return node.get(None)
        seg = segs[i]
        if seg != "*" and seg in node:
            hit = self._walk(node[seg], segs, i + 1)
            if hit is not None:
                return hit
        if "*" in node:
            return self._walk(node["*"], segs, i + 1)
        return None
```

</details>

#### 7. Mini-projects: four SRE tasks

These are longer, closer to a take-home or the late part of a round (an hour to an hour and a half). The goal is a small, tested module with a clear interface, and an explanation of what the numbers mean for an operator. Nebius has not published a coding task of this kind; these reflect the work the posting describes: SLOs and alert design, routing and retry logic, telemetry at large volume, and automation.

![P1-P4 mini-projects: approach and flow](/img/linux-prelims/py-infra-p01-p04.jpg)

*Figure: P1-P4 mini-projects: approach and flow. Read this first to see the approach without the code.*

#### P1. SLO burn from a log stream

Lines look like `<ISO time> <method> <path> <status> <latency_ms>`. A request is bad when the status is 500 or more, or latency is above a limit. Report the burn rate over several windows, where burn rate is the bad fraction divided by the error budget. Alert only when a long window and a short window both exceed a threshold. Memory must stay bounded. Count malformed lines. Target: O(1) per line.

<details><summary>Hints</summary>

1. An error budget of 0.1 percent means a target of 99.9 percent.
2. Bucket counts per minute instead of storing lines.
3. A long window shows size. A short window shows the burn is still happening.

</details>

**Insight.** A burn rate of one spends the budget exactly at the pace that would use it up by the end of the period. **Common wrong answer.** Storing every line, or alerting on the long window alone, which keeps paging long after recovery.

**Follow-up.** "Which thresholds?" They are inputs. The Google SRE Workbook chapter on alerting on SLOs recommends, for a 99.9 percent SLO, three multiwindow alerts:

- Burn rate 14.4 over 1 hour (5-minute short window): consumes 2 percent of the budget, pages.
- Burn rate 6 over 6 hours (30-minute short window): consumes 5 percent, pages.
- Burn rate 1 over 3 days (6-hour short window): consumes 10 percent, opens a ticket.

The short window is one twelfth of the long window. Multiply each burn rate by 0.001 for the error ratio, so 14.4 means a 1.44 percent error rate. Chapter 20.19 covers the reasoning. File: `c11_p1_slo_burn.py`.

<details><summary>Solution (c11_p1_slo_burn.py)</summary>

```python
"""P1: read an access-log stream and report SLO burn rate over several windows.

Line shape: '<ISO-8601 UTC ts> <method> <path> <status> <latency_ms>'.
A request is bad if status >= 500 or latency is above the SLO latency limit.
Burn rate = (bad / total) / (1 - target). A burn rate of 1 spends the error
budget exactly at the pace that would use it all by the end of the SLO period.

Memory is bounded: counts live in per-minute buckets and old buckets are evicted.
Windows are bucket-aligned: a window of W seconds ending at `now` covers the
W/bucket buckets that end with the bucket holding `now`.
"""
from datetime import datetime, timezone


def parse_line(line):
    """Return (epoch_seconds, is_5xx, latency_ms) or None for a malformed line."""
    parts = line.split()
    if len(parts) != 5:
        return None
    try:
        ts = datetime.fromisoformat(parts[0].replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        status, ms = int(parts[3]), float(parts[4])
    except ValueError:
        return None
    return ts.timestamp(), status >= 500, ms


class SloTracker:
    def __init__(self, target=0.999, latency_ms=2000.0, bucket_s=60, retention_s=6 * 3600):
        if not 0 < target < 1:
            raise ValueError("target must be between 0 and 1")
        self.budget = 1 - target
        self.latency_ms = latency_ms
        self.bucket_s = bucket_s
        self.retention_s = retention_s
        self._buckets = {}  # bucket id -> [bad, total]
        self._newest = None
        self.malformed = 0

    def ingest(self, line):
        parsed = parse_line(line)
        if parsed is None:
            self.malformed += 1
            return False
        epoch, is_5xx, ms = parsed
        bad = is_5xx or ms > self.latency_ms
        b = int(epoch // self.bucket_s)
        cell = self._buckets.setdefault(b, [0, 0])
        cell[0] += bad
        cell[1] += 1
        if self._newest is None or b > self._newest:
            self._newest = b
            horizon = b - self.retention_s // self.bucket_s
            for old in [k for k in self._buckets if k <= horizon]:
                del self._buckets[old]
        return True

    def ingest_all(self, lines):
        for line in lines:
            self.ingest(line)

    def counts(self, now, window_s):
        end = int(now // self.bucket_s)
        start = end - window_s // self.bucket_s
        bad = total = 0
        for b, (x, t) in self._buckets.items():
            if start < b <= end:
                bad += x
                total += t
        return bad, total

    def burn_rate(self, now, window_s):
        """Return the burn rate, or 0.0 when the window saw no traffic."""
        bad, total = self.counts(now, window_s)
        return 0.0 if total == 0 else (bad / total) / self.budget

    def alerts(self, now, rules):
        """rules: [(name, long_window_s, short_window_s, threshold)].

        An alert fires only when BOTH windows are at or above the threshold. The long
        window proves the burn is large, the short one proves it is still happening.
        """
        fired = []
        for name, long_w, short_w, threshold in rules:
            if self.burn_rate(now, long_w) >= threshold and self.burn_rate(now, short_w) >= threshold:
                fired.append(name)
        return fired
```

</details>

#### P2. Rate limiter with tests

Build a per-key limiter with two algorithms: a token bucket and an exact sliding-window log. Each call returns whether it is allowed and a retry-after in seconds. Bound memory by evicting idle keys. Make it safe for threads. Target: O(1) per call for the bucket, amortised O(1) for the log.

<details><summary>Hints</summary>

1. Share one interface between both algorithms.
2. The log removes timestamps that are a full window old before counting.
3. Retry-after for the log is the oldest timestamp plus the window, minus now.

</details>

**Insight.** An event at exactly one window ago has left the window, and a test should pin that boundary. **Common wrong answer.** A fixed-window counter, which allows twice the limit across a boundary. **Follow-up.** "Now run it on ten gateway replicas." Distributed questions begin here: a shared store, local approximations and the cost of a network hop on every request. Distributed AI Systems, chapter 9, names rate limiting as a gateway duty and a bounded queue with fast 503 as backpressure. Files: `c11_p2_rate_limiter.py`, reusing `c11_m11_token_bucket.py`.

<details><summary>Solution (c11_p2_rate_limiter.py)</summary>

```python
"""P2: per-key rate limiters with retry-after hints, ready for tests.

Two algorithms behind one small interface: check(key, now) -> Decision.
- TokenBucket (from c11_m11): allows bursts up to capacity, then a steady rate.
- SlidingWindowLog: at most `limit` events in any window of `window` seconds. Exact, O(limit) memory per key.
KeyedLimiter keeps one limiter per key, evicts idle keys (LRU) so memory stays bounded, and is safe to call from threads.
"""
import threading
from collections import OrderedDict, deque
from dataclasses import dataclass

from c11_m11_token_bucket import TokenBucket


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: float  # seconds to wait before the same request could pass, 0 if allowed


class SlidingWindowLog:
    def __init__(self, limit, window):
        if limit <= 0 or window <= 0:
            raise ValueError("limit and window must be positive")
        self.limit = limit
        self.window = window
        self._times = deque()

    def check(self, now):
        # an event at time t counts while now - t < window
        while self._times and now - self._times[0] >= self.window:
            self._times.popleft()
        if len(self._times) < self.limit:
            self._times.append(now)
            return Decision(True, 0.0)
        return Decision(False, self._times[0] + self.window - now)


class BucketAdapter:
    def __init__(self, rate, capacity):
        self._b = TokenBucket(rate, capacity)
        self._started = False

    def check(self, now):
        if not self._started:  # the bucket starts full at the first call
            self._b = TokenBucket(self._b.rate, self._b.capacity, now=now)
            self._started = True
        if self._b.allow(now):
            return Decision(True, 0.0)
        return Decision(False, self._b.wait_time(now))


class KeyedLimiter:
    def __init__(self, factory, max_keys=10_000):
        self._factory = factory
        self._max = max_keys
        self._by_key = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key, now):
        with self._lock:
            lim = self._by_key.pop(key, None)
            if lim is None:
                lim = self._factory()
            self._by_key[key] = lim  # most recently used goes last
            while len(self._by_key) > self._max:
                self._by_key.popitem(last=False)
            return lim.check(now)

    def __len__(self):
        return len(self._by_key)
```

</details>

#### P3. Time-series store

Store named series of `(timestamp, value)`. Support insert with out-of-order and duplicate timestamps, a range query over `[start, end)`, downsampling into fixed steps with `avg`, `sum`, `min`, `max`, `count` or `last`, and a retention call that drops old points. Skip empty buckets. Target: O(log n + k) per range query.

<details><summary>Hints</summary>

1. Keep sorted timestamp and value lists side by side.
2. `bisect` finds both ends of a range.
3. Align buckets to the query start, so the bucket of `t` is `start + (t - start) // step * step`.

</details>

**Insight.** Sorted storage makes ranges cheap and downsampling a single pass. **Common wrong answer.** A dict from timestamp to value, which makes every range query a full scan. **Follow-up.** "Multiple label sets, and ten million series." Chapter 20.15 covers high-volume telemetry and series cardinality. File: `c11_p3_tsdb.py`.

<details><summary>Solution (c11_p3_tsdb.py)</summary>

```python
"""P3: in-memory time-series store with range queries, downsampling and retention.

Each series is a name mapped to two parallel sorted lists (timestamps, values).
Insert is O(log n) to find the place, O(n) worst case to shift (append is O(1)).
Range query is O(log n + k). Ranges are half-open: start <= t < end.
"""
import bisect

AGGS = {
    "sum": sum,
    "min": min,
    "max": max,
    "count": len,
    "avg": lambda xs: sum(xs) / len(xs),
    "last": lambda xs: xs[-1],
}


class TimeSeriesStore:
    def __init__(self):
        self._ts = {}
        self._vals = {}

    def insert(self, name, ts, value):
        """Out-of-order points are placed correctly. The same timestamp overwrites."""
        times = self._ts.setdefault(name, [])
        vals = self._vals.setdefault(name, [])
        i = bisect.bisect_left(times, ts)
        if i < len(times) and times[i] == ts:
            vals[i] = value
        else:
            times.insert(i, ts)
            vals.insert(i, value)

    def query(self, name, start, end):
        times = self._ts.get(name)
        if not times:
            return []
        lo = bisect.bisect_left(times, start)
        hi = bisect.bisect_left(times, end)
        return list(zip(times[lo:hi], self._vals[name][lo:hi]))

    def downsample(self, name, start, end, step, agg="avg"):
        """Return [(bucket_start, aggregate)] for non-empty buckets.

        Buckets are aligned to start: [start, start+step), ... Empty buckets are skipped.
        """
        if step <= 0:
            raise ValueError("step must be positive")
        fn = AGGS[agg]
        buckets = {}
        for ts, v in self.query(name, start, end):
            buckets.setdefault(start + ((ts - start) // step) * step, []).append(v)
        return [(b, fn(vs)) for b, vs in sorted(buckets.items())]

    def drop_before(self, name, cutoff):
        """Retention: delete points older than cutoff. Return how many were removed."""
        times = self._ts.get(name)
        if not times:
            return 0
        i = bisect.bisect_left(times, cutoff)
        del times[:i]
        del self._vals[name][:i]
        return i
```

</details>

#### P4. Rollout planner

Given which services must be rolled out before which, produce waves where each wave can go out at the same time. Detect cycles and print one cycle path. Support a cap on parallel services. After a failure, list every service that is now blocked. Target: O(V+E) for planning without a cap.

<details><summary>Hints</summary>

1. The wave of a service is one more than the largest wave among its needs.
2. A depth-first search with a path set finds a cycle.
3. With a cap, start the services that unblock the longest chain.

</details>

**Insight.** The number of waves without a cap equals the longest dependency chain. **Common wrong answer.** Claiming the capped plan is optimal. Optimal scheduling with a cap is hard in general, so say it is a heuristic. **Follow-up.** "Canary first, and roll back dependants if a service fails." Chapter 20.14 covers safe model rollout. File: `c11_p4_rollout_planner.py`.

<details><summary>Solution (c11_p4_rollout_planner.py)</summary>

```python
"""P4: plan a dependency-ordered rollout in waves, and see what a failure blocks.

deps maps a service to the services that must be rolled out before it.
A wave is a set of services that can go out at the same time.
"""
import heapq


class CycleError(ValueError):
    def __init__(self, cycle):
        super().__init__("dependency cycle: " + " -> ".join(cycle))
        self.cycle = cycle


def _graph(deps):
    nodes = set(deps)
    for needs in deps.values():
        nodes.update(needs)
    needs = {n: set(deps.get(n, ())) for n in nodes}
    users = {n: set() for n in nodes}
    for n, ds in needs.items():
        for d in ds:
            users[d].add(n)
    return nodes, needs, users


def find_cycle(deps):
    """Return one cycle as a list [a, b, ..., a], or None. Iterative DFS, O(V+E)."""
    nodes, needs, _ = _graph(deps)
    state = {}  # absent = new, 1 = on the current path, 2 = done
    for root in sorted(nodes):
        if root in state:
            continue
        path = [root]
        iters = {root: iter(sorted(needs[root]))}
        state[root] = 1
        while path:
            n = path[-1]
            nxt = next(iters[n], None)
            if nxt is None:
                state[n] = 2
                path.pop()
            elif state.get(nxt) == 1:
                return path[path.index(nxt):] + [nxt]
            elif nxt not in state:
                state[nxt] = 1
                path.append(nxt)
                iters[nxt] = iter(sorted(needs[nxt]))
    return None


def plan_waves(deps, max_parallel=None):
    """Return a list of waves. Raise CycleError if the graph has a cycle.

    With max_parallel=None each wave is everything that is ready, so the number of
    waves is the longest dependency chain. With a cap, services whose dependants
    form the longest chain go first. That greedy rule is a heuristic: the cap
    makes optimal scheduling hard in general.
    """
    cycle = find_cycle(deps)
    if cycle:
        raise CycleError(cycle)
    nodes, needs, users = _graph(deps)
    # height = length of the longest chain of dependants above a service
    height = {}
    for n in _reverse_topo(nodes, needs, users):
        height[n] = 1 + max((height[u] for u in users[n]), default=0)
    remaining = {n: len(needs[n]) for n in nodes}
    ready = [(-height[n], n) for n, c in remaining.items() if c == 0]
    heapq.heapify(ready)
    waves = []
    while ready:
        take = len(ready) if max_parallel is None else min(max_parallel, len(ready))
        wave = [heapq.heappop(ready)[1] for _ in range(take)]
        waves.append(sorted(wave))
        for n in wave:
            for u in users[n]:
                remaining[u] -= 1
                if remaining[u] == 0:
                    heapq.heappush(ready, (-height[u], u))
    return waves


def _reverse_topo(nodes, needs, users):
    left = {n: len(users[n]) for n in nodes}
    stack = [n for n, c in left.items() if c == 0]
    while stack:
        n = stack.pop()
        yield n
        for d in needs[n]:
            left[d] -= 1
            if left[d] == 0:
                stack.append(d)


def blocked_by(deps, failed):
    """Every service that cannot roll out because it needs a failed one, directly or not."""
    _, _, users = _graph(deps)
    blocked, stack = set(), list(failed)
    while stack:
        n = stack.pop()
        for u in users.get(n, ()):
            if u not in blocked:
                blocked.add(u)
                stack.append(u)
    return blocked - set(failed)
```

</details>

#### 8. A four-week schedule

This assumes about five 90-minute sessions a week, one rest day, and that you have read chapters 20.8 to 20.10. If the loop is sooner, drop week 3.

| Week | Work |
|---|---|
| 1 | E1 to E12 under the clock. Redo any that took over 20 minutes. Write the test list by hand before running the reference tests. |
| 2 | M1 to M16, four per session. Open hint one only after half the budget. Two mock rounds of two problems in an hour. |
| 3 | H1 to H8, two per session, with the invariant said aloud before coding. P2 on the weekend. |
| 4 | P1, P3 and P4, one every two days. Redo the six problems that cost you most hints. Finish with two timed mock rounds. |

In week 4, record yourself once. Most people go silent exactly when they are stuck, which is when the interviewer most wants to hear you. **Move up a tier when most problems in the current one go clean, not when the calendar says so.**

### How to answer out loud

The five prompts below are the ones you are most likely to meet. For each, the order in which to speak, so your first words are a plan and not a guess.

**"Compress a string."** Restate: runs become letter plus count. Ask whether digits can appear and whether a run of one keeps its count. State that you keep the original if the result is not shorter. Say O(n) time and space, trace `"aaabcc"`, then test empty, one character and a run over nine. Expect "now decode it".

**"Design a rate limiter."** Name both classic algorithms first. A token bucket allows bursts and a steady rate and needs two numbers per key. A sliding log is exact but stores every event. Pick the bucket for an API that tolerates bursts and say why. Expect "now ten replicas", and name the trade-off between a shared store and local approximations.

**"Plan a rollout order."** Say it is a graph problem and name topological order at O(V+E). A cycle is an error to report, not to hide. Offer waves for parallelism. Expect "one service fails", and answer with the transitive set of dependants.

**"How do you know it is right?"** Say you would write a brute-force version, compare on random small inputs, and test empty, one element, equal values and window boundaries.

**"What is the complexity?"** Give time and space, say what n is, and name the dominant part. Chapter 20.10 has the numbers.

### Worked scenarios

Four cases and one outline show the path from a prompt to a tested answer: what the interviewer says, the reasoning you would speak, the code, then the check that proves it. The reasoning is what the interviewer hears, so read it before the code.

#### Scenario 1: compress a string, live

The interviewer says, "Compress runs of equal letters, but only if it helps." Restate, ask about digits, agree the input is lowercase. Go straight to one pass: keep the current character and its length, and flush a run whenever the character changes.

```python
# code/part20/c11_solutions/c11_e02_compress_string.py
"""E2: run-length compress a lowercase string, only if that is shorter."""

def compress(s):
    """'aaabcc' -> 'a3bc2'. A run of 1 keeps no digit. Return s if not shorter.

    Input is lowercase letters only, so a digit always means a count.
    """
    if not s:
        return s
    out = []
    run_char, run_len = s[0], 1
    for ch in s[1:]:
        if ch == run_char:
            run_len += 1
        else:
            out.append(run_char + (str(run_len) if run_len > 1 else ""))
            run_char, run_len = ch, 1
    out.append(run_char + (str(run_len) if run_len > 1 else ""))
    packed = "".join(out)
    return packed if len(packed) < len(s) else s

def decompress(packed):
    """Inverse of compress for letters-only input."""
    out = []
    i = 0
    while i < len(packed):
        ch = packed[i]
        i += 1
        j = i
        while j < len(packed) and packed[j].isdigit():
            j += 1
        out.append(ch * (int(packed[i:j]) if j > i else 1))
        i = j
    return "".join(out)
```

Trace `"aaabcc"`: runs `a3`, `b`, `c2` give `a3bc2`, five characters against six, so it is returned. Trace `"aabb"`: `a2b2` is as long as the input, so the original returns. The test file also checks `decompress(compress(s)) == s` on random strings. O(n) time and space.

#### Scenario 2: the token bucket and its clock

The interviewer says, "Write a limiter that allows 2 requests per second with bursts up to 4." The tempting design is a timer thread that adds tokens, but a missed tick loses tokens and the thread must be managed. Compute the refill when `allow` is called instead; this also survives a clock that moves backwards.

```python
# code/part20/c11_solutions/c11_m11_token_bucket.py
"""M11: token bucket with an injected clock."""

class TokenBucket:
    """Starts full. Refill is rate tokens per second, capped at capacity.

    The caller passes `now` so tests need no sleep. A clock that goes backwards
    is clamped: it never removes tokens and never adds them.
    """

    def __init__(self, rate, capacity, now=0.0):
        if rate <= 0 or capacity <= 0:
            raise ValueError("rate and capacity must be positive")
        self.rate = rate
        self.capacity = capacity
        self._tokens = float(capacity)
        self._last = now

    def _refill(self, now):
        if now > self._last:
            self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
            self._last = now

    def allow(self, now, cost=1):
        """Take cost tokens if available. Costs above capacity can never succeed."""
        self._refill(now)
        if cost <= self._tokens:
            self._tokens -= cost
            return True
        return False

    def wait_time(self, now, cost=1):
        """Seconds until cost tokens are available. inf if cost > capacity."""
        if cost > self.capacity:
            return float("inf")
        self._refill(now)
        return max(0.0, (cost - self._tokens) / self.rate)
```

The test drives the clock by hand. At time zero four calls pass and the fifth fails. At 0.5 seconds exactly one token has returned. A property test runs random call sequences and checks that tokens given out never exceed `capacity + rate * elapsed`, the bucket's contract, which does not depend on the implementation. The follow-up is P2.

#### Scenario 3: merge windows and the off-by-one

The interviewer says, "Merge overlapping maintenance windows." Decide aloud whether `[1,3)` and `[3,5)` overlap: say they touch, that touching windows are usually merged for planning, and ask whether that is what they want. Then sort and merge.

```python
# code/part20/c11_solutions/c11_m02_merge_windows.py
"""M2: merge maintenance windows. Intervals are half-open [start, end)."""

def merge_windows(intervals):
    """Touching windows merge: [1,3) and [3,5) become [1,5). O(n log n)."""
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return [tuple(x) for x in out]
```

The test compares against a brute force that marks every covered integer cell and groups adjacent cells; for integer endpoints that is exactly "touching merges", so a mismatch shows a boundary bug. The trap is the maximum line: without it, `[1,10)` followed by `[2,3)` would return `[1,3)`.

#### Scenario 4: the sliding median that only passes small tests

The two-heap solution passes the example, then the interviewer adds `[2,2,2,2]` with `k=2` and the answer goes wrong. Using heap length as the size gives wrong medians once dead entries remain in a heap. Track live sizes separately, and prune dead entries only when they reach a heap top.

```python
# code/part20/c11_solutions/c11_h03_sliding_median.py
"""H3: median of every window of k samples, two heaps with lazy deletion."""
import heapq
from collections import defaultdict

def sliding_median(nums, k):
    """O(n log k). Even k returns the mean of the two middle values as a float."""
    if k <= 0:
        raise ValueError("k must be positive")
    small, large = [], []  # small: max-heap by negation. large: min-heap
    delayed = defaultdict(int)  # values removed from the window but still inside a heap
    sizes = [0, 0]  # live sizes of small and large

    def prune(heap, negated):
        while heap:
            v = -heap[0] if negated else heap[0]
            if delayed[v] > 0:
                delayed[v] -= 1
                heapq.heappop(heap)
            else:
                break

    def rebalance():
        if sizes[0] > sizes[1] + 1:
            heapq.heappush(large, -heapq.heappop(small))
            sizes[0] -= 1
            sizes[1] += 1
            prune(small, True)
        elif sizes[0] < sizes[1]:
            heapq.heappush(small, -heapq.heappop(large))
            sizes[0] += 1
            sizes[1] -= 1
            prune(large, False)

    def add(x):
        if not small or x <= -small[0]:
            heapq.heappush(small, -x)
            sizes[0] += 1
        else:
            heapq.heappush(large, x)
            sizes[1] += 1
        rebalance()

    def remove(x):
        delayed[x] += 1
        if x <= -small[0]:
            sizes[0] -= 1
            if x == -small[0]:
                prune(small, True)
        else:
            sizes[1] -= 1
            if large and x == large[0]:
                prune(large, False)
        rebalance()

    out = []
    for i, x in enumerate(nums):
        add(x)
        if i >= k:
            remove(nums[i - k])
        if i >= k - 1:
            out.append(-small[0] if k % 2 else (-small[0] + large[0]) / 2)
    return out
```

The test compares against sorting each window on 1,500 random inputs with a tiny value range. The tiny range forces many duplicates, which is where lazy deletion breaks. If you write your own, make small value ranges your first test.

#### Scenario 5: the SLO burn tracker, in outline

The interviewer asks, "Are we burning budget too fast?" The file holds parsing and bucket eviction, but the interview answer hangs on the burn and alert rules.

```python
# excerpt: the burn and alert rules in code/part20/c11_solutions/c11_p1_slo_burn.py
    def burn_rate(self, now, window_s):
        """Return the burn rate, or 0.0 when the window saw no traffic."""
        bad, total = self.counts(now, window_s)
        return 0.0 if total == 0 else (bad / total) / self.budget

    def alerts(self, now, rules):
        """rules: [(name, long_window_s, short_window_s, threshold)].

        An alert fires only when BOTH windows are at or above the threshold. The long
        window proves the burn is large, the short one proves it is still happening.
        """
        fired = []
        for name, long_w, short_w, threshold in rules:
            if self.burn_rate(now, long_w) >= threshold and self.burn_rate(now, short_w) >= threshold:
                fired.append(name)
        return fired
```

With a 99 percent target the budget is 0.01. Ten bad requests in 105 give a bad fraction of about 0.095 and a burn rate of about 9.5. The test asserts that figure, checks that an alert with both windows over the threshold fires while one with a recovered short window does not, and asserts that after 100,000 seconds of traffic at most eleven one-minute buckets remain with a ten-minute retention, proving memory is bounded.

### Drill questions

Answer each one out loud before you open the answer, and notice which ones you could only answer by looking.

1. Why does E9 use `Decimal`?

<details><summary>Answer</summary>

Floating point can give a rank slightly above the exact value, so the ceiling lands one place too high. `Decimal` built from the text of `p` is exact.

</details>

2. In M3, why must an end event sort before a start at the same time?

<details><summary>Answer</summary>

Windows are half-open, so touching jobs do not overlap. Sorting tuples of time and delta puts minus one before plus one.

</details>

3. A fixed-window counter allows 100 requests per minute. What is the worst case across a boundary?

<details><summary>Answer</summary>

One hundred in the last second of a window and one hundred in the first second of the next, so 200 in two seconds.

</details>

4. Why can two pointers not solve M8 with negative values?

<details><summary>Answer</summary>

Moving a pointer no longer moves the sum in a known direction. Prefix sums with a hash do not need that.

</details>

5. In H4, what breaks if you relax edges in the array you are updating?

<details><summary>Answer</summary>

One round can chain several edges, so a path over the hop limit is accepted. Reading a copy of the previous round limits each round to one edge.

</details>

6. In H3, why track live sizes apart from heap lengths?

<details><summary>Answer</summary>

Removed values stay in a heap until they reach the top, so heap length counts dead entries and the median position is wrong.

</details>

7. What costs more per key, a token bucket or a sliding log?

<details><summary>Answer</summary>

The log. The bucket stores two numbers. The log stores up to `limit` timestamps.

</details>

8. Why is `hash(key) % n` a poor placement rule?

<details><summary>Answer</summary>

Changing `n` moves most keys. A hash ring moves only the keys of the changed node.

</details>

9. Why does M13 cap the exponent before computing `2**i`?

<details><summary>Answer</summary>

With a float base a huge `i` overflows. The delay is limited by the cap anyway.

</details>

10. Why is the capped schedule in P4 not optimal?

<details><summary>Answer</summary>

Minimising waves under a parallelism cap is hard in general. Starting the longest chain first is a heuristic.

</details>

### Common mistakes and weak answers

The same few weak habits appear on most candidates' pages, and each has a short fix you can rehearse.

- **Typing before restating the problem** loses more points than a wrong line. Say the problem back and write two examples first.
- **Ignoring empty input** is the cheapest loss of all. Say "empty returns empty" as you write the loop, so the interviewer hears you handle it.
- **Giving only the clever solution** leaves no fallback if you get stuck. Describe the brute force and its cost first.
- **Going quiet** is a failure, because the official page says to speak aloud and ask for hints. Say what you tried and what you suspect, even when the suspicion is weak.
- **Treating malformed input as impossible** is an SRE-specific error. In E3 and P1 the bad line is counted and the loop goes on, which is what an operations interviewer listens for.
- **Calling a heuristic optimal**, as with the capped plan in P4, looks worse than saying "greedy, and here is when it fails". Naming the limit of your method signals experience.
