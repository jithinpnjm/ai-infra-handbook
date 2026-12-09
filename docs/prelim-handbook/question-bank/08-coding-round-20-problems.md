---
id: "qb-08"
title: "Coding round: 20 HackerRank-style problems with how to think"
sidebar_label: "7. Coding: 20 problems"
sidebar_position: 7
description: "Twenty easy and medium problems typical for a 30-minute SRE coding round, each with how to think, a tested Python solution, complexity and edge cases."
---

# Coding round: 20 HackerRank-style problems

These are the shapes of problem a 30-minute SRE coding round uses: log parsing, counting, windows, intervals, rate limiting, graphs. Every solution was run and the output shown is real.

![The 30-minute routine](./img/qb-code-routine.svg)

*Figure C1: the routine and a clock for 30 minutes.*

![Pattern picker](./img/qb-code-patterns.svg)

*Figure C2: the words in the problem tell you the tool.*

![Sliding window and sweep line](./img/qb-code-window-sweep.svg)

*Figure C3: two ideas used by many problems below.*

**How to use each problem:** read the statement, cover the rest, say your approach aloud, then compare.

## Group A: count and look up (hash maps)

### Problem 1: Count status codes
**Task:** given log lines like `GET /a 200`, count how many of each status code.
**How to think:** "count of each" means a dictionary from key to count. One pass, O(n).
```python
from collections import Counter

lines = ["GET /a 200", "GET /b 500", "POST /a 200", "GET /c 404", "GET /a 500"]
counts = Counter(line.split()[-1] for line in lines)
print(dict(counts))
print(counts.most_common(1))
```
```text
{'200': 2, '500': 2, '404': 1}
[('200', 2)]
```
**Cost:** O(n) time, O(k) space (k distinct codes). **Edge cases:** empty list; malformed lines (skip or count as "bad").

### Problem 2: Top 3 client IPs
**Task:** return the three IPs that appear most often.
**How to think:** count (problem 1), then take the top k. `most_common(k)` sorts, O(d log d) for d distinct IPs; a heap (`heapq.nlargest`) is O(d log k). Say both.
```python
import heapq
from collections import Counter

ips = ["1.1.1.1", "2.2.2.2", "1.1.1.1", "3.3.3.3", "2.2.2.2", "1.1.1.1", "4.4.4.4"]
c = Counter(ips)
print(c.most_common(3))
print(heapq.nlargest(3, c.items(), key=lambda kv: kv[1]))
```
```text
[('1.1.1.1', 3), ('2.2.2.2', 2), ('3.3.3.3', 1)]
[('1.1.1.1', 3), ('2.2.2.2', 2), ('3.3.3.3', 1)]
```
**Edge cases:** ties (ask how to break them: alphabetical?), fewer than 3 distinct IPs.

### Problem 3: Two Sum
**Task:** return indices of two numbers that add to a target.
**How to think:** brute force checks all pairs, O(n²). For each number you need to know "have I seen target − x?": that is a lookup, so keep a dict of seen values. One pass.
```python
def two_sum(nums, target):
    seen = {}
    for i, x in enumerate(nums):
        if target - x in seen:
            return [seen[target - x], i]
        seen[x] = i
    return []

print(two_sum([2, 7, 11, 15], 9))
print(two_sum([3, 3], 6))
print(two_sum([1, 2], 10))
```
```text
[0, 1]
[0, 1]
[]
```
**Cost:** O(n) time, O(n) space. **Edge cases:** duplicates (store the index after checking), no answer.

### Problem 4: Valid parentheses
**Task:** are the brackets `()[]{}` balanced and correctly nested?
**How to think:** the most recent opener must be closed first: last-in, first-out means a **stack**.
```python
def valid(s):
    pair = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in s:
        if ch in "([{":
            stack.append(ch)
        elif ch in pair:
            if not stack or stack.pop() != pair[ch]:
                return False
    return not stack

print(valid("{[()]}"), valid("(]"), valid("(("), valid(""))
```
```text
True False False True
```
**Cost:** O(n). **Edge cases:** closer first, leftover openers, empty string.

### Problem 5: Group anagrams
**Task:** group words that are anagrams of each other.
**How to think:** "group by" means a dict whose key identifies the group. Anagrams share the same sorted letters, so use that as the key.
```python
from collections import defaultdict

def group(words):
    d = defaultdict(list)
    for w in words:
        d["".join(sorted(w))].append(w)
    return list(d.values())

print(group(["eat", "tea", "tan", "ate", "nat", "bat"]))
```
```text
[['eat', 'tea', 'ate'], ['tan', 'nat'], ['bat']]
```
**Cost:** O(n · m log m) for n words of length m.

### Problem 6: First non-repeating character
**Task:** return the index of the first character that appears once, or -1.
**How to think:** two passes: count everything, then scan in order for the first count of 1.
```python
from collections import Counter

def first_unique(s):
    c = Counter(s)
    for i, ch in enumerate(s):
        if c[ch] == 1:
            return i
    return -1

print(first_unique("leetcode"), first_unique("aabb"))
```
```text
0 -1
```
**Cost:** O(n).

## Group B: sorting, percentiles, intervals

### Problem 7: p95 latency
**Task:** given latencies in milliseconds, return the 95th percentile (nearest-rank method).
**How to think:** sort ascending; the nearest-rank percentile is the value at position ceil(0.95 × N) (1-based). Say the method you use: interviewers care that you name it.
```python
import math

def percentile(values, p):
    s = sorted(values)
    rank = math.ceil(p / 100 * len(s))
    return s[rank - 1]

data = [120, 90, 300, 110, 95, 105, 2000, 100, 98, 115,
        102, 99, 101, 97, 130, 140, 125, 92, 93, 94]
print(percentile(data, 50), percentile(data, 95), percentile(data, 99))
```
```text
101 300 2000
```
**Cost:** O(n log n). **Edge cases:** empty input, one value, p = 100. Averages hide the 2000 ms outlier; percentiles show it.

### Problem 8: Merge overlapping downtime windows
**Task:** merge overlapping `[start, end]` intervals.
**How to think:** sort by start. Walk through; if the next start is at or before the current end, extend the end; otherwise start a new interval.
```python
def merge(intervals):
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out

print(merge([[1, 3], [2, 6], [8, 10], [15, 18]]))
print(merge([[1, 4], [4, 5]]))
```
```text
[[1, 6], [8, 10], [15, 18]]
[[1, 5]]
```
**Cost:** O(n log n). **Edge cases:** touching intervals (decide: merge), one interval inside another (use `max`).

### Problem 9: Maximum concurrent connections
**Task:** given `(start, end)` for each session, find the maximum number open at once.
**How to think:** sweep line (Figure C3): +1 at each start, −1 at each end, sort the events, track the running maximum. Decide the rule for equal times: here an end at time t frees the slot for a start at t (so −1 sorts before +1).
```python
def max_concurrent(sessions):
    events = []
    for s, e in sessions:
        events.append((s, 1))
        events.append((e, -1))
    events.sort(key=lambda x: (x[0], x[1]))
    cur = best = 0
    for _, d in events:
        cur += d
        best = max(best, cur)
    return best

print(max_concurrent([(1, 6), (2, 4), (5, 8)]))
print(max_concurrent([(1, 2), (2, 3)]))
```
```text
2
1
```
**Cost:** O(n log n).

### Problem 10: Longest streak of failed health checks
**Task:** given a list of check results (`True` = ok), return the longest run of consecutive failures.
**How to think:** one pass with a running counter that resets on success and a best-so-far.
```python
def longest_failures(checks):
    cur = best = 0
    for ok in checks:
        cur = 0 if ok else cur + 1
        best = max(best, cur)
    return best

print(longest_failures([True, False, False, True, False, False, False, True]))
print(longest_failures([]))
```
```text
3
0
```
**Cost:** O(n), O(1) space.

## Group C: windows and queues

### Problem 11: Longest substring without repeating characters
**Task:** length of the longest substring with all distinct characters.
**How to think:** sliding window (Figure C3). Remember the last index of each character; when the new character is already inside the window, move the left edge just past its previous position.
```python
def longest_unique(s):
    last, left, best = {}, 0, 0
    for right, ch in enumerate(s):
        if ch in last and last[ch] >= left:
            left = last[ch] + 1
        last[ch] = right
        best = max(best, right - left + 1)
    return best

print(longest_unique("abcabcbb"), longest_unique("bbbbb"), longest_unique(""))
```
```text
3 1 0
```
**Cost:** O(n). **Trap:** the `last[ch] >= left` check; without it the window jumps backwards.

### Problem 12: Moving average of the last k latencies
**Task:** stream of values; after each value print the average of the last k.
**How to think:** keep a running sum and a deque of the last k values: add the new one, drop the oldest when the window is full. O(1) per value instead of re-summing.
```python
from collections import deque

def moving_avg(values, k):
    window, total, out = deque(), 0, []
    for v in values:
        window.append(v)
        total += v
        if len(window) > k:
            total -= window.popleft()
        out.append(round(total / len(window), 2))
    return out

print(moving_avg([10, 20, 30, 40, 50], 3))
```
```text
[10.0, 15.0, 20.0, 30.0, 40.0]
```
**Cost:** O(n). **Edge cases:** k larger than the data (average of what exists), k = 1.

### Problem 13: Maximum in every window of size k
**Task:** for each window of k consecutive values, report its maximum.
**How to think:** brute force is O(n·k). Keep a deque of **indices** whose values are decreasing; the front is always the current maximum. Drop indices that fell out of the window and smaller values from the back. Each index enters and leaves once: O(n).
```python
from collections import deque

def window_max(nums, k):
    dq, out = deque(), []
    for i, x in enumerate(nums):
        while dq and nums[dq[-1]] <= x:
            dq.pop()
        dq.append(i)
        if dq[0] <= i - k:
            dq.popleft()
        if i >= k - 1:
            out.append(nums[dq[0]])
    return out

print(window_max([1, 3, -1, -3, 5, 3, 6, 7], 3))
```
```text
[3, 3, 5, 5, 6, 7]
```

### Problem 14: Rate limiter (N requests per W seconds)
**Task:** implement `allow(timestamp)` that returns True if fewer than N requests were accepted in the last W seconds.
**How to think:** keep a deque of accepted timestamps; drop the ones older than W; if the size is below N, accept and record. (Sliding window log: exact but stores N timestamps.) Mention alternatives: a fixed-window counter is simpler but allows a burst of 2N around the boundary; a token bucket allows controlled bursts.
```python
from collections import deque

class RateLimiter:
    def __init__(self, limit, window):
        self.limit, self.window, self.q = limit, window, deque()

    def allow(self, t):
        while self.q and self.q[0] <= t - self.window:
            self.q.popleft()
        if len(self.q) < self.limit:
            self.q.append(t)
            return True
        return False

rl = RateLimiter(limit=2, window=10)
print([rl.allow(t) for t in (0, 1, 2, 9, 10, 11)])
```
```text
[True, True, False, False, True, True]
```
**Cost:** O(1) amortised per call. **Edge cases:** requests exactly W seconds apart (here `t - window` is allowed again), clock going backwards.

### Problem 15: LRU cache
**Task:** a cache with capacity c; `get` and `put` in O(1); evict the least recently used.
**How to think:** you need O(1) lookup (hash map) and O(1) "move to most recent" and "remove oldest" (linked list). Python's `OrderedDict` is exactly that.
```python
from collections import OrderedDict

class LRU:
    def __init__(self, cap):
        self.cap, self.d = cap, OrderedDict()

    def get(self, k):
        if k not in self.d:
            return -1
        self.d.move_to_end(k)
        return self.d[k]

    def put(self, k, v):
        self.d[k] = v
        self.d.move_to_end(k)
        if len(self.d) > self.cap:
            self.d.popitem(last=False)

c = LRU(2)
c.put("a", 1); c.put("b", 2); c.get("a"); c.put("c", 3)
print(c.get("a"), c.get("b"), c.get("c"))
```
```text
1 -1 3
```
**Note:** if asked to do it without OrderedDict, use a dict plus a doubly linked list; each node must store its key so you can delete it from the dict on eviction.

### Problem 16: Top K frequent words
**Task:** the k most frequent words; ties broken alphabetically.
**How to think:** count, then sort by (−count, word). For huge data use a heap of size k.
```python
from collections import Counter

def top_k(words, k):
    c = Counter(words)
    return sorted(c, key=lambda w: (-c[w], w))[:k]

print(top_k("the day is sunny the the sunny is is".split(), 3))
```
```text
['is', 'the', 'sunny']
```
**Cost:** O(d log d), or O(d log k) with a heap.

## Group D: search, graphs, prefix sums

### Problem 17: First bad deployment (binary search)
**Task:** versions 1..n; once a version is bad, all later ones are bad. Find the first bad one with the fewest `is_bad` calls.
**How to think:** "sorted / monotonic, find the boundary" means binary search on the answer. Keep the invariant that the answer is in `[lo, hi]`.
```python
def first_bad(n, is_bad):
    lo, hi = 1, n
    while lo < hi:
        mid = (lo + hi) // 2
        if is_bad(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo

print(first_bad(10, lambda v: v >= 7))
```
```text
7
```
**Cost:** O(log n) calls. **Trap:** `mid = lo + (hi - lo) // 2` avoids overflow in other languages; use `hi = mid`, not `mid - 1`, here.

### Problem 18: Service start order with cycle detection (topological sort)
**Task:** services depend on others; return a valid start order, or report a cycle.
**How to think:** graph problem. Kahn's algorithm: count incoming edges (dependencies), start with those that have none, remove them and release their dependents. If fewer than all services are produced, there is a cycle.
```python
from collections import deque, defaultdict

def start_order(deps):
    indeg = defaultdict(int)
    users = defaultdict(list)
    nodes = set(deps)
    for svc, needs in deps.items():
        for n in needs:
            nodes.add(n)
            users[n].append(svc)
            indeg[svc] += 1
    q = deque(sorted(n for n in nodes if indeg[n] == 0))
    order = []
    while q:
        n = q.popleft()
        order.append(n)
        for u in sorted(users[n]):
            indeg[u] -= 1
            if indeg[u] == 0:
                q.append(u)
    return order if len(order) == len(nodes) else None

print(start_order({"web": ["api", "cache"], "api": ["db"], "cache": [], "db": []}))
print(start_order({"a": ["b"], "b": ["a"]}))
```
```text
['cache', 'db', 'api', 'web']
None
```
**Cost:** O(V + E).

### Problem 19: Fewest hops between two servers (BFS)
**Task:** an unweighted network as an adjacency dict; find the minimum number of hops from `src` to `dst`, or -1.
**How to think:** "shortest path with equal edges" means breadth-first search with a queue and a `visited` set (mark when you enqueue).
```python
from collections import deque

def hops(graph, src, dst):
    q, seen = deque([(src, 0)]), {src}
    while q:
        node, d = q.popleft()
        if node == dst:
            return d
        for nxt in graph.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, d + 1))
    return -1

g = {"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": ["e"], "e": []}
print(hops(g, "a", "e"), hops(g, "e", "a"))
```
```text
3 -1
```
**Cost:** O(V + E). Use Dijkstra (`heapq`) when edges have weights.

### Problem 20: Count windows with exactly K errors (prefix sums)
**Task:** given per-minute error counts, how many contiguous periods sum to exactly K?
**How to think:** brute force over all start/end pairs is O(n²). With prefix sums, a period ending here sums to K if some earlier prefix equals `current − K`. Keep a dict of prefix-sum counts.
```python
from collections import defaultdict

def count_windows(errors, k):
    seen = defaultdict(int)
    seen[0] = 1
    total = count = 0
    for e in errors:
        total += e
        count += seen[total - k]
        seen[total] += 1
    return count

print(count_windows([1, 1, 1], 2))
print(count_windows([1, 2, 3, 0, 3], 3))
```
```text
2
5
```
**Cost:** O(n). **Edge cases:** zeros and negative numbers (why a plain sliding window fails here, but prefix sums work).

## Final checklist before you start typing

1. Repeat the problem and ask two clarifying questions.
2. Write one normal and one edge example with the expected answer.
3. Say the brute force and its cost, then the improvement and which pattern it is.
4. Code in small steps and talk while you type.
5. Trace your example through the code; test the edge case.
6. State time and space with named variables. Offer one alternative.
