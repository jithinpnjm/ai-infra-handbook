---
id: "tr-py-07"
title: "Algorithm Patterns for SRE Problems"
sidebar_label: "7. Algorithm patterns"
sidebar_position: 7
description: "Two pointers, sliding window, hash maps, prefix sums, heaps and top-k, intervals, BFS and DFS on dependency graphs, binary search and complexity, with runnable examples and practice problems."
---

# Algorithm Patterns for SRE Problems

The interviewer shows you a list of incident start and end times and asks: "How many incidents overlapped at the worst moment?" You could compare every incident with every other one. That works for ten incidents and fails for a hundred thousand. A person who has seen the pattern sorts the times once and sweeps through them, and the answer takes a dozen lines. Coding rounds for SREs are not about obscure tricks. They test whether you can recognise one of about seven patterns and apply it cleanly.

This chapter teaches those patterns. For each one you will see the idea, a picture of when it applies, runnable code and the cost. A pattern is a reusable shape of solution. Once you recognise the shape, the problem becomes routine.

## How to think about any problem

Use the same routine each time.

1. Restate the problem in your own words and ask about inputs: size, sorted or not, duplicates, empty input, negative numbers.
2. Work a small example by hand.
3. Say the obvious slow solution and its cost. This is the brute force.
4. Find what the slow solution repeats, then pick a pattern to remove the repeat.
5. Code it. Test with the example and an edge case.
6. State time and space complexity.

The brute force is not a waste. It shows you understand the problem, and it gives you a baseline to beat.

### Complexity reminders

| Growth | n = 1,000 | n = 1,000,000 | Typical source |
| --- | --- | --- | --- |
| O(1) | 1 | 1 | dict lookup |
| O(log n) | 10 | 20 | binary search, heap push |
| O(n) | 1,000 | 1,000,000 | one pass |
| O(n log n) | 10,000 | 20,000,000 | sorting |
| O(n squared) | 1,000,000 | 10 to the 12th, far too slow | nested loops |

A rough rule: Python does about ten million simple operations per second. So n squared is acceptable up to a few thousand items, and anything near a million needs O(n) or O(n log n).

## Pattern 1: Hash maps and prefix sums

A hash map answers "have I seen this?" and "how many?" in constant time. It turns many nested loops into one pass. You met dicts and sets in chapter 2. Here are the three shapes they take in problems.

Shape A: seen before. Find two values that add up to a target.

```python
def two_sum(nums, target):
    seen = {}                           # value -> index
    for i, n in enumerate(nums):
        if target - n in seen:
            return seen[target - n], i
        seen[n] = i
    return None

print(two_sum([2, 7, 11, 15], 9))      # (0, 1)
```

Brute force is O(n squared). With a dict it is O(n) time and O(n) space. The question "what do I need to have seen already?" is the heart of the shape.

Shape B: group by a key. Group words that are anagrams of each other.

```python
from collections import defaultdict

def group_anagrams(words):
    groups = defaultdict(list)
    for w in words:
        groups["".join(sorted(w))].append(w)
    return list(groups.values())

print(group_anagrams(["eat", "tea", "tan", "ate", "nat"]))
# [['eat', 'tea', 'ate'], ['tan', 'nat']]
```

Shape C: prefix sums. A prefix sum at position i is the total of everything before it. The sum of any range is then a subtraction of two prefix sums. To count how many contiguous ranges sum to k, combine prefix sums with a dict of how often each prefix has appeared.

```python
def count_subarrays_with_sum(nums, k):
    seen = {0: 1}          # prefix sum -> times seen
    running = 0
    count = 0
    for n in nums:
        running += n
        count += seen.get(running - k, 0)     # a start point exists if (running - k) was seen
        seen[running] = seen.get(running, 0) + 1
    return count

print(count_subarrays_with_sum([1, 2, 3, -1, 2], 3))    # 2
```

For the list 1, 2, 3, -1, 2 and k = 3, two ranges add up to 3: the first two values (1 and 2) and the single value 3. The dict lets us find each range's start in one lookup. Time O(n), space O(n).

SRE flavour: count the number of times an error counter jumped by exactly k in some window, find the minute with the biggest running total, check whether any stretch of deploys sums to a budget.

## Pattern 2: Two pointers

![Two pointers and merging intervals](/img/tr/py-07/02-pointers-intervals.jpg)

*Figure 7.2. Two pointers on sorted data and merging incident intervals.*

Two pointers use two positions that move through the data, often from both ends towards the middle or one behind the other. It works when the data is sorted or has some order, and it replaces a nested loop with one pass.

Example: in a sorted list, find a pair that sums to a target.

```python
def pair_with_sum(sorted_nums, target):
    lo, hi = 0, len(sorted_nums) - 1
    while lo < hi:
        s = sorted_nums[lo] + sorted_nums[hi]
        if s == target:
            return sorted_nums[lo], sorted_nums[hi]
        if s < target:
            lo += 1             # need a bigger sum
        else:
            hi -= 1             # need a smaller sum
    return None

print(pair_with_sum([1, 3, 4, 6, 9, 12], 10))    # (1, 9)
```

At each step one pointer moves, so there are at most n steps. Time O(n), space O(1). The logic is that if the sum is too small, the left value can never work with anything smaller than the right one, so it is discarded safely.

Another use is in-place cleanup, such as removing duplicates from a sorted list with a "write" pointer behind a "read" pointer, and a "fast and slow" pair for finding the middle or a cycle in a linked list.

```python
def dedupe_sorted(nums):
    if not nums:
        return 0
    write = 1
    for read in range(1, len(nums)):
        if nums[read] != nums[write - 1]:
            nums[write] = nums[read]
            write += 1
    return write            # the first `write` items are the unique ones

data = [1, 1, 2, 2, 2, 3]
n = dedupe_sorted(data)
print(data[:n])             # [1, 2, 3]
```

Merging two sorted lists is the same pattern: one pointer on each list, always take the smaller front value. This is the core of merging sorted log files from two servers.

```python
def merge_sorted(a, b):
    i = j = 0
    out = []
    while i < len(a) and j < len(b):
        if a[i] <= b[j]:
            out.append(a[i]); i += 1
        else:
            out.append(b[j]); j += 1
    out.extend(a[i:]); out.extend(b[j:])
    return out

print(merge_sorted([1, 4, 9], [2, 3, 10]))    # [1, 2, 3, 4, 9, 10]
```

For many sorted streams at once, `heapq.merge` does the same lazily.

## Pattern 3: Sliding window

![Hash maps, prefix sums and sliding windows](/img/tr/py-07/01-hash-prefix-window.jpg)

*Figure 7.1. Hash maps, prefix sums and fixed and variable sliding windows.*

A sliding window is a range over a sequence that moves forward. You keep a summary of what is inside, add the new item on the right, and remove the old item on the left. You do not recompute from scratch. This turns "for every window, scan the window" at O(n times k) into O(n).

Fixed-size window: the maximum sum of any 3 consecutive values.

```python
def max_window_sum(nums, k):
    if len(nums) < k:
        return None
    window = sum(nums[:k])
    best = window
    for i in range(k, len(nums)):
        window += nums[i] - nums[i - k]      # add the new, drop the old
        best = max(best, window)
    return best

print(max_window_sum([2, 1, 5, 1, 3, 2], 3))    # 9
```

Variable-size window: the longest stretch that satisfies a condition. Grow on the right. When the condition breaks, shrink from the left.

```python
def longest_unique(s):
    last = {}                  # char -> last index seen
    start = best = 0
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= start:
            start = last[ch] + 1       # jump the left edge past the repeat
        last[ch] = i
        best = max(best, i - start + 1)
    return best

print(longest_unique("abcabcbb"))    # 3
```

An SRE example: "find the shortest stretch of log lines that contains all service names" or "find the longest period with at most 2 errors." The template is the same: a counter for the window and two indexes.

```python
def longest_with_at_most_k_errors(flags, k):
    """flags is a list of 0 (ok) or 1 (error) per minute."""
    left = errors = best = 0
    for right, flag in enumerate(flags):
        errors += flag
        while errors > k:
            errors -= flags[left]
            left += 1
        best = max(best, right - left + 1)
    return best

print(longest_with_at_most_k_errors([0, 1, 0, 1, 1, 0, 0, 1], 2))    # 5
```

Each index moves forward at most n times, so the loop is O(n) overall even with a `while` inside. Say this, because beginners think nested loops are always quadratic.

A time-based window, such as "errors in the last 60 seconds", uses a deque of timestamps.

```python
from collections import deque

class RecentCounter:
    def __init__(self, window):
        self.window = window
        self.times = deque()
    def hit(self, t):
        self.times.append(t)
        while self.times[0] <= t - self.window:
            self.times.popleft()
        return len(self.times)

r = RecentCounter(60)
print([r.hit(t) for t in (1, 30, 61, 100)])    # [1, 2, 2, 2]
```

## Pattern 4: Heaps and top-k

When a question says "the k largest", "the k most frequent", "the next smallest" or "merge k sorted lists", think heap. Chapter 2 showed `heapq`. The key idea is that you rarely need a full sort. A heap of size k is enough.

```python
import heapq
from collections import Counter

def top_k_frequent(items, k):
    counts = Counter(items)
    return heapq.nlargest(k, counts, key=counts.get)

print(top_k_frequent(["a", "b", "a", "c", "a", "b"], 2))    # ['a', 'b']
```

Counting takes O(n). `nlargest` with a heap takes O(u log k) for u unique items. Sorting all would be O(u log u). For k small and u large, the heap wins.

A streaming median uses two heaps: a max-heap for the lower half and a min-heap for the upper half. The median is read from the tops.

```python
class RunningMedian:
    def __init__(self):
        self.low = []      # max-heap by negation
        self.high = []     # min-heap
    def add(self, x):
        heapq.heappush(self.low, -x)
        heapq.heappush(self.high, -heapq.heappop(self.low))   # balance through the top
        if len(self.high) > len(self.low):
            heapq.heappush(self.low, -heapq.heappop(self.high))
    def median(self):
        if len(self.low) > len(self.high):
            return float(-self.low[0])
        return (-self.low[0] + self.high[0]) / 2

m = RunningMedian()
for x in [5, 2, 8, 1]:
    m.add(x)
print(m.median())    # 3.5
```

Each add is O(log n) and each median read is O(1). SRE use: a rolling p50 of latency, or the job scheduler that always takes the earliest deadline.

## Pattern 5: Intervals

Incidents, maintenance windows and on-call shifts all have a start and an end. Three questions come up again and again: merge overlaps, find free gaps, and count the maximum number overlapping at once.

Merge overlapping intervals. Sort by start. Walk through. If the next interval starts before or at the current end, extend the end. Otherwise begin a new one.

```python
def merge_intervals(intervals):
    out = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out

print(merge_intervals([(1, 3), (8, 10), (2, 6), (15, 18), (17, 20)]))
# [[1, 6], [8, 10], [15, 20]]
```

Sorting costs O(n log n) and the sweep is O(n). Note `max` for the end, because a later interval may sit entirely inside the current one.

Maximum overlap, such as the greatest number of simultaneous incidents. Turn each interval into two events: +1 at the start and -1 at the end. Sort the events and keep a running count.

```python
def max_overlap(intervals):
    events = []
    for start, end in intervals:
        events.append((start, 1))
        events.append((end, -1))      # at equal times, -1 sorts first, so touching intervals do not count
    events.sort()
    current = best = 0
    for _, delta in events:
        current += delta
        best = max(best, current)
    return best

print(max_overlap([(1, 5), (2, 6), (4, 8), (7, 9)]))    # 3
```

Free time between merged intervals is the gap from one end to the next start. Finding whether a new interval conflicts with a sorted list can use binary search.

The mental trick: sort by start time, then think of a line sweeping from left to right, and ask what changes at each point.

## Pattern 6: Graphs, BFS and DFS

![Graphs: BFS, DFS and start order](/img/tr/py-07/03-graphs.jpg)

*Figure 7.3. Dependency graph, BFS, DFS and topological sort.*

A graph is a set of nodes joined by edges. Service dependencies are a natural graph: `api` needs `db` and `cache`. A graph with directed edges and no loops is a DAG, a directed acyclic graph. A common way to store a graph is a dict from node to a list of neighbours, called an adjacency list.

```python
deps = {
    "api": ["db", "cache"],
    "worker": ["db", "queue"],
    "db": [],
    "cache": [],
    "queue": [],
}
```

### BFS: breadth-first search

BFS explores in layers: all nodes one step away, then two steps, and so on. It uses a queue. It finds the shortest path in an unweighted graph.

```python
from collections import deque

def shortest_hops(graph, start, goal):
    seen = {start}
    q = deque([(start, 0)])
    while q:
        node, dist = q.popleft()
        if node == goal:
            return dist
        for nxt in graph.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, dist + 1))
    return -1

print(shortest_hops(deps, "api", "db"))    # 1
```

The `seen` set stops you from visiting a node twice, and from looping forever in a graph with cycles. Time is O(V + E), where V is nodes and E is edges.

### DFS: depth-first search

DFS follows one path as deep as it goes, then backs up. It uses a stack, or recursion, which is a stack in disguise. Use it to find everything reachable, to detect cycles, and to build orderings.

```python
def reachable(graph, start):
    seen = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, []))
    return seen

print(sorted(reachable(deps, "worker")))    # ['db', 'queue', 'worker']
```

This answers an operational question: "if `db` fails, which services are affected?" Reverse the edges and run the same search from `db`.

### Topological sort: a valid start order

A topological order puts every node after the nodes it depends on. Kahn's algorithm builds it: count how many unmet dependencies each node has, start with those that have none, and as each node is handled, reduce the count of the nodes that depend on it.

```python
from collections import deque, defaultdict

def start_order(deps):
    """deps: node -> list of nodes it needs first. Return an order, or raise on a cycle."""
    needs = {n: len(ds) for n, ds in deps.items()}
    users = defaultdict(list)                 # who depends on me
    for n, ds in deps.items():
        for d in ds:
            users[d].append(n)
            needs.setdefault(d, 0)
    ready = deque(sorted(n for n, c in needs.items() if c == 0))
    order = []
    while ready:
        n = ready.popleft()
        order.append(n)
        for u in sorted(users[n]):
            needs[u] -= 1
            if needs[u] == 0:
                ready.append(u)
    if len(order) != len(needs):
        raise ValueError("cycle detected")
    return order

print(start_order(deps))    # ['cache', 'db', 'queue', 'api', 'worker']

try:
    start_order({"a": ["b"], "b": ["a"]})
except ValueError as exc:
    print(exc)              # cycle detected
```

If the order is shorter than the number of nodes, the leftover nodes are stuck in a cycle. This is also how build systems, Terraform and Kubernetes controllers decide what to do first. Time O(V + E).

Grids are graphs too. A map of cells, with moves up, down, left and right, solves "count the connected failing regions" using the same search with `(row, col)` as the node.

## Pattern 7: Binary search

![Binary search and picking the pattern](/img/tr/py-07/04-binary-search-patterns.jpg)

*Figure 7.4. Binary search on a list and on the answer, and clue words that pick a pattern.*

Binary search finds a target in sorted data by halving the range each step: O(log n). Chapter 2 used `bisect`. Know how to write it by hand, because interviewers ask.

```python
def binary_search(nums, target):
    lo, hi = 0, len(nums) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if nums[mid] == target:
            return mid
        if nums[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1

print(binary_search([1, 3, 5, 7, 9, 11], 7))    # 3
print(binary_search([1, 3, 5, 7, 9, 11], 4))    # -1
```

The classic mistakes are `hi = len(nums)` with the wrong loop condition, and infinite loops from forgetting the `+ 1` or `- 1`. Pick one style and stick to it.

The stronger idea is binary search on the answer. If you can test "is value x enough?" quickly, and the answer flips from no to yes at one point, you can search for that point. Example: jobs run in a fixed order and are split into one contiguous group per worker. What is the smallest deadline that lets a given number of workers finish everything?

```python
def min_deadline(jobs, workers):
    """Jobs run in the given order, split into contiguous groups, one group per worker.
    Return the smallest deadline that lets `workers` workers finish everything."""
    def workers_needed(limit):
        groups, current = 1, 0
        for j in jobs:
            if current + j > limit:
                groups += 1
                current = 0
            current += j
        return groups

    lo, hi = max(jobs), sum(jobs)       # at least the longest job, at most everything on one worker
    while lo < hi:
        mid = (lo + hi) // 2
        if workers_needed(mid) <= workers:
            hi = mid                    # mid is enough, try a smaller deadline
        else:
            lo = mid + 1                # mid is too tight
    return lo

print(min_deadline([4, 3, 5, 2, 6], 3))    # 7
```

Here the check is monotone: a larger deadline never needs more workers. We never search the list itself. We search the range of possible deadlines, so the cost is O(n log(sum of jobs)). Another well-known case is finding the first bad version in a deploy history: the first commit where a test fails, with a "good, good, good, bad, bad" pattern. That is exactly what `git bisect` does.

```python
def first_bad(is_bad, n):
    """Versions 1..n. Return the first version for which is_bad(version) is True."""
    lo, hi = 1, n
    while lo < hi:
        mid = (lo + hi) // 2
        if is_bad(mid):
            hi = mid          # mid could be the first bad one
        else:
            lo = mid + 1
    return lo

print(first_bad(lambda v: v >= 37, 100))    # 37
```

## Pattern 8: Stacks and monotonic stacks

A stack suits "most recent unmatched thing." A monotonic stack keeps its values in sorted order and finds the next bigger or smaller value in O(n).

```python
def days_until_warmer(temps):
    answer = [0] * len(temps)
    stack = []                         # indexes still waiting for a warmer day
    for i, t in enumerate(temps):
        while stack and temps[stack[-1]] < t:
            j = stack.pop()
            answer[j] = i - j
        stack.append(i)
    return answer

print(days_until_warmer([73, 74, 75, 71, 69, 72, 76, 73]))
# [1, 1, 4, 2, 1, 1, 0, 0]
```

SRE use: "for each spike, how long until the metric exceeds it again?" Each index is pushed once and popped once, so the total is O(n).

## Picking the pattern: a cheat sheet

| Clue in the question | Likely pattern |
| --- | --- |
| "have I seen", "count each", "pair that adds up" | hash map or set |
| "sum of a range", "subarray with sum" | prefix sums |
| sorted input, pair or triple | two pointers |
| "contiguous", "longest", "shortest", "at most k" | sliding window |
| "top k", "kth largest", "merge k sorted" | heap |
| start and end times, overlaps, gaps | sort and sweep intervals |
| dependencies, order of operations, reachability | graph: topological sort, BFS or DFS |
| sorted data, "smallest x such that" | binary search |
| "next greater", matching brackets, undo | stack |

## Common mistakes

1. Jumping to code before restating the problem and checking edge cases.
2. Writing the O(n squared) solution and stopping, without looking for the repeated work.
3. Forgetting empty input, one element, all equal elements, or negative numbers.
4. Off-by-one errors in window edges and binary search bounds.
5. In interval merging, forgetting to sort first or using the new end instead of `max` of the ends.
6. In BFS and DFS, not tracking visited nodes, which causes infinite loops on cycles.
7. Using `list.pop(0)` for a BFS queue. Use `deque`.
8. Using recursion on a very deep graph and hitting Python's recursion limit of about 1000. Use an explicit stack.
9. Sliding window code that recomputes the window sum each time.
10. Using a heap as a max-heap without negating values.
11. Not saying the complexity out loud.
12. Mutating the input without saying so, when the caller may need it unchanged.
13. Prefix sums with an off-by-one: remember the leading 0.

## What interviewers look for

- You find the pattern from the clue words, then tell the interviewer which one you chose and why.
- You can state brute force first, then improve it.
- You handle edge cases without prompting.
- Your code is short, with clear names, and you test it with a quick example.
- You state time and space complexity, including the cost of sorting.
- For graphs, you ask whether it is directed, whether cycles are possible, and what to do about them.
- You talk about trade-offs, such as using more memory to save time.
- You connect the pattern to real SRE work: dependency order for rollouts, merging incident windows, rolling error rates, top talkers.

## Practice problems

### Problem 1: First time the error rate crosses a limit

Given per-minute error counts that are not sorted by anything, but a cumulative sum that only grows, find the first minute at which the total reaches a budget. Then do the same with binary search on the cumulative list.

```python
from itertools import accumulate
import bisect

def first_minute_over(errors_per_minute, budget):
    totals = list(accumulate(errors_per_minute))
    i = bisect.bisect_left(totals, budget)
    return i if i < len(totals) else -1

print(first_minute_over([2, 0, 5, 1, 4, 3], 8))    # 3, the running totals are 2, 2, 7, 8, ...
```

Cumulative sums of non-negative numbers are non-decreasing, so binary search applies. Building them costs O(n) and the search costs O(log n).

### Problem 2: Longest period with all services healthy

Given a list of booleans (True means healthy), return the longest run of consecutive True values and the start index of that run.

```python
def longest_healthy_run(flags):
    best_len = best_start = 0
    run_len = 0
    for i, ok in enumerate(flags):
        if ok:
            run_len += 1
            if run_len > best_len:
                best_len, best_start = run_len, i - run_len + 1
        else:
            run_len = 0
    return best_len, best_start

print(longest_healthy_run([True, True, False, True, True, True, False]))    # (3, 3)
```

This is a window that resets on a failure. One pass, O(n) time and O(1) space.

### Problem 3: Merge two sorted log streams

Given two lists of `(timestamp, message)` already sorted by time, return one merged list. Use constant extra work per item.

```python
import heapq

def merge_logs(a, b):
    return list(heapq.merge(a, b, key=lambda rec: rec[0]))

a = [(1, "a1"), (4, "a2"), (9, "a3")]
b = [(2, "b1"), (3, "b2"), (10, "b3")]
print([m for _, m in merge_logs(a, b)])    # ['a1', 'b1', 'b2', 'a2', 'a3', 'b3']
```

`heapq.merge` is lazy and takes O(n log k) for k streams. With two streams you may also write the two-pointer merge shown earlier. State both.

### Problem 4: Which services need restarting

If a service restarts, every service that depends on it (directly or not) must restart too. Given a deps map of service to what it needs, return the set that must restart when a given service restarts.

```python
from collections import defaultdict

def affected(deps, failed):
    users = defaultdict(list)
    for svc, needs in deps.items():
        for d in needs:
            users[d].append(svc)
    seen, stack = set(), [failed]
    while stack:
        node = stack.pop()
        for u in users[node]:
            if u not in seen:
                seen.add(u)
                stack.append(u)
    return seen

deps = {"api": ["db", "cache"], "worker": ["db", "queue"], "web": ["api"], "db": [], "cache": [], "queue": []}
print(sorted(affected(deps, "db")))    # ['api', 'web', 'worker']
```

We reverse the edges to get "who uses me", then run DFS. Time O(V + E).

### Problem 5: Shortest escalation chain

An escalation map says who each person escalates to. Return the shortest chain of hops from a person to a target, or `None`.

```python
from collections import deque

def escalation_path(graph, start, target):
    parents = {start: None}
    q = deque([start])
    while q:
        node = q.popleft()
        if node == target:
            path = []
            while node is not None:
                path.append(node)
                node = parents[node]
            return path[::-1]
        for nxt in graph.get(node, []):
            if nxt not in parents:
                parents[nxt] = node
                q.append(nxt)
    return None

g = {"alice": ["bob", "carol"], "bob": ["dave"], "carol": ["dave", "erin"], "dave": ["frank"], "erin": ["frank"]}
print(escalation_path(g, "alice", "frank"))    # ['alice', 'bob', 'dave', 'frank']
```

Storing a parent for each visited node lets you rebuild the path by walking back from the target. BFS guarantees the fewest hops. Time O(V + E).

### Problem 6: Minimum meeting rooms (or on-call engineers)

Given shifts as `(start, end)`, return the smallest number of people needed so that no one has two overlapping shifts.

```python
import heapq

def min_people(shifts):
    heap = []                                 # end times of people currently busy
    for start, end in sorted(shifts):
        if heap and heap[0] <= start:
            heapq.heapreplace(heap, end)      # reuse the person who finishes earliest
        else:
            heapq.heappush(heap, end)         # need a new person
    return len(heap)

print(min_people([(0, 30), (5, 10), (15, 20)]))    # 2
```

The heap holds the end time of each busy person, and its smallest value tells whether anybody is free. Sorting is O(n log n) and each heap step is O(log n). The answer equals the maximum overlap found with the event sweep earlier.
