---
id: "tr-py-02"
title: "Data Structures and the Standard Library Tools SREs Use"
sidebar_label: "2. Data structures and standard library"
sidebar_position: 2
description: "Lists, dicts, sets, deque, Counter, defaultdict, heapq, itertools, sorted with key and bisect explained from zero, with costs, runnable examples, mistakes and practice problems."
---

# Data Structures and the Standard Library Tools SREs Use

A pager fires: error rate on the checkout service is up. You have a file with a million request records. You need the five slowest endpoints, the count of errors per host, and whether any host went silent for more than a minute. Each of those questions has a data structure that answers it in a few lines. Pick the wrong one and the script takes an hour. Pick the right one and it takes a second.

This chapter is a tour of the structures and tools that solve most operations and interview problems. For each tool you will see what it is, how fast it is, and when to reach for it. Everything is in the standard library.

## Why cost matters: a short guide to Big O

Big O notation describes how the work grows when the input grows. Write n for the number of items.

- O(1), constant. The work does not depend on n. Looking up a dict key.
- O(log n), logarithmic. Doubling n adds one step. Binary search.
- O(n), linear. Work grows in step with n. Scanning a list once.
- O(n log n). Sorting.
- O(n squared), quadratic. Comparing every pair. Fine for 100 items, painful for a million.

You do not need to compute it exactly. You need to say it. "This is one pass, so O(n). It stores up to n keys, so O(n) space." That sentence earns trust.

## Lists

A list is an ordered, changeable sequence. Underneath it is a dynamic array, which is a block of memory that grows when it fills up.

```python
xs = [5, 3, 8]
xs.append(1)          # add at the end, O(1) on average
xs.insert(0, 9)       # add at the front, O(n), everything shifts
last = xs.pop()       # remove from the end, O(1)
first = xs.pop(0)     # remove from the front, O(n)
print(xs, last, first)
print(3 in xs)        # membership test, O(n), scans the list
xs.sort()             # in place, O(n log n)
print(xs[::-1])       # reversed copy using a slice
```

The costs to remember: working at the end is cheap, working at the front is expensive, and searching with `in` is a scan. If you do `in` checks in a loop on a big list, you have written an O(n squared) program without noticing. Convert the list to a set first.

Slicing makes a copy. `xs[1:3]` costs O(k) for k items. `xs.copy()` and `list(xs)` copy the list but not the items inside it.

Useful list helpers: `len`, `sum`, `min`, `max`, `sorted`, `reversed`, `xs.index(v)`, `xs.count(v)`, `xs.extend(other)`, `xs.remove(v)`.

## Tuples

A tuple is a fixed ordered group. It is immutable, so it can be a dictionary key or a set member. Use tuples for records with a known shape, such as a coordinate `(host, port)` or `(timestamp, level)`.

```python
endpoint = ("10.0.0.5", 443)
seen = {endpoint}
print(("10.0.0.5", 443) in seen)    # True
host, port = endpoint
```

Tuples compare element by element, which makes them perfect sorting keys, as shown later.

## Dictionaries

![Dictionaries, defaultdict and Counter](/img/tr/py-02/01-dict-defaultdict-counter.jpg)

*Figure 2.1. Hash lookup, safe access, defaultdict, Counter and counting errors per host.*

A dict maps keys to values. It is the most important structure in Python and in most interview answers.

How it works, in simple words: Python runs the key through a hash function, which turns it into a number. The number points to a slot in memory. To read the key later, Python does the same calculation and jumps straight to the slot. It does not search. That is why lookup, insert and delete are O(1) on average.

Two facts to remember. First, keys must be hashable, which in practice means immutable. A list cannot be a key. A tuple of strings can. Second, since Python 3.7 a dict remembers insertion order.

```python
status = {"web1": "up", "web2": "up", "db1": "down"}

status["cache1"] = "up"            # add
status["db1"] = "up"               # update
del status["web2"]                 # remove
print(status.get("nope"))          # None, no error
print(status.get("nope", "?"))     # ?
print(status.pop("cache1", None))  # remove and return, with a default

for host in status:                # iterates keys
    print(host)
for host, state in status.items(): # keys and values
    print(host, state)

print(list(status.keys()), list(status.values()))
print("web1" in status)            # key test, O(1)
```

### Setdefault and merging

```python
groups = {}
for host, zone in [("a", "z1"), ("b", "z2"), ("c", "z1")]:
    groups.setdefault(zone, []).append(host)
print(groups)       # {'z1': ['a', 'c'], 'z2': ['b']}

defaults = {"timeout": 5, "retries": 3}
overrides = {"timeout": 10}
merged = defaults | overrides          # Python 3.9+, later wins
print(merged)       # {'timeout': 10, 'retries': 3}
```

### Counting by hand, and why Counter is better

The long way to count items:

```python
counts = {}
for code in [200, 500, 200, 404, 200]:
    counts[code] = counts.get(code, 0) + 1
print(counts)       # {200: 3, 500: 1, 404: 1}
```

That pattern is so common that the standard library gives you two shortcuts, `Counter` and `defaultdict`, covered shortly.

## Sets

A set holds unique items with no order. Like a dict's keys, it uses hashing, so adding and testing membership are O(1) on average.

```python
a = {"web1", "web2", "db1"}
b = {"web2", "db1", "cache1"}

print(a | b)    # union, everything
print(a & b)    # intersection, in both
print(a - b)    # difference, in a only
print(a ^ b)    # symmetric difference, in exactly one
print({"web1"} <= a)    # subset test, True

a.add("web3")
a.discard("nothing")    # no error if missing
```

Typical uses for an SRE:

- Remove duplicates: `list(set(items))`. Order is lost, so use `dict.fromkeys(items)` if you must keep first-seen order.
- Compare lists of hosts: `expected - actual` is the set of missing hosts.
- Fast membership: turn a big blocklist into a set before checking each line.

An empty set is `set()`. Writing `{}` makes an empty dict.

## Counter

`Counter` is a dict built for counting. Missing keys count as zero.

```python
from collections import Counter

codes = [200, 500, 200, 404, 200, 500]
c = Counter(codes)
print(c)                    # Counter({200: 3, 500: 2, 404: 1})
print(c[200], c[999])       # 3 0, no KeyError for missing
print(c.most_common(2))     # [(200, 3), (500, 2)]

c.update([404, 404])
print(c[404])               # 3

words = Counter("the cat and the dog and the bird".split())
print(words.most_common(1))   # [('the', 3)]
print(sum(words.values()))    # 8, total items

a = Counter("aab")
b = Counter("abb")
print(a - b)                # Counter({'a': 1}), subtraction drops zeros and negatives
```

`most_common(k)` returns the k largest. It uses a heap inside when you give k, so it costs roughly O(n log k). Counting is O(n).

## defaultdict

A `defaultdict` is a dict that creates a missing value for you. You give it a factory, which is a function that makes the starting value.

```python
from collections import defaultdict

by_service = defaultdict(list)
for service, msg in [("api", "slow"), ("db", "down"), ("api", "5xx")]:
    by_service[service].append(msg)
print(dict(by_service))     # {'api': ['slow', '5xx'], 'db': ['down']}

hits = defaultdict(int)     # int() is 0
for ip in ["a", "b", "a"]:
    hits[ip] += 1
print(dict(hits))           # {'a': 2, 'b': 1}

nested = defaultdict(lambda: defaultdict(int))
nested["api"]["500"] += 1
nested["api"]["200"] += 5
print(nested["api"]["500"])   # 1
```

One warning. Merely reading a missing key from a `defaultdict` creates it. `if "x" in d` does not create it, but `d["x"]` does. For lookups where you do not want that, use `d.get("x")`.

When to pick which: use `Counter` when you only count. Use `defaultdict(list)` when you group items. Use `defaultdict(set)` when you group unique items, such as hosts per error type.

## deque

A `deque` (pronounced "deck", short for double-ended queue) is a sequence that is fast at both ends. A list is slow at the front. A deque is O(1) at both.

```python
from collections import deque

q = deque()
q.append("job1")        # add right
q.append("job2")
q.appendleft("urgent")  # add left
print(q)                # deque(['urgent', 'job1', 'job2'])
print(q.popleft())      # urgent, remove left, O(1)
print(q.pop())          # job2, remove right

recent = deque(maxlen=3)    # a fixed-size window
for n in range(6):
    recent.append(n)
print(recent)               # deque([3, 4, 5], maxlen=3)

q = deque([1, 2, 3, 4])
q.rotate(1)
print(q)                    # deque([4, 1, 2, 3])
```

Use a deque for:

- A queue, as in breadth-first search or a job line. Add on the right, take from the left.
- A sliding window of recent events. With `maxlen`, old items fall off by themselves.
- A stack too, although a plain list works fine as a stack with `append` and `pop`.

Indexing into the middle of a deque is O(n), so do not use it as a random-access array.

## heapq: priority queues

![heapq: priority queues and top-k](/img/tr/py-02/02-heapq.jpg)

*Figure 2.2. Min-heap in a list, top-k with a heap of size k and a priority scheduler.*

A heap is a structure that always lets you take the smallest item quickly. Python's `heapq` module keeps a plain list arranged as a min-heap. The smallest item sits at index 0.

```python
import heapq

h = []
heapq.heappush(h, 5)        # O(log n)
heapq.heappush(h, 1)
heapq.heappush(h, 3)
print(h[0])                 # 1, peek at the smallest, O(1)
print(heapq.heappop(h))     # 1, remove the smallest, O(log n)

data = [9, 4, 7, 1, 8]
heapq.heapify(data)         # turn a list into a heap in place, O(n)
print(heapq.nsmallest(2, data))   # [1, 4]
print(heapq.nlargest(2, data))    # [9, 8]
```

Python has only a min-heap. For a max-heap, push negative numbers. For items with a priority, push tuples. The heap compares the first element, then the second on ties.

```python
tasks = []
heapq.heappush(tasks, (2, "restart cache"))
heapq.heappush(tasks, (1, "page the on-call"))
heapq.heappush(tasks, (3, "write ticket"))
while tasks:
    priority, name = heapq.heappop(tasks)
    print(priority, name)
```

If two tuples tie on the first field and the second field cannot be compared (for example two dicts), Python raises `TypeError`. Add a unique counter as the second element to avoid this.

The top-k pattern keeps a heap of size k. For the k largest of a large stream, keep a min-heap of k items. For each new value, push it and pop the smallest when the heap grows past k. The smallest one in the heap is the k-th largest so far. Cost is O(n log k), better than sorting all n when k is small, and it needs only O(k) memory.

```python
def top_k(stream, k):
    heap = []
    for value in stream:
        heapq.heappush(heap, value)
        if len(heap) > k:
            heapq.heappop(heap)
    return sorted(heap, reverse=True)

print(top_k([5, 1, 9, 3, 7, 8], 3))   # [9, 8, 7]
```

## sorted, sort and the key function

`sorted(iterable)` returns a new sorted list. `list.sort()` sorts in place and returns `None`. Both are O(n log n) and are stable, which means equal items keep their original order.

```python
print(sorted([3, 1, 2]))                   # [1, 2, 3]
print(sorted([3, 1, 2], reverse=True))     # [3, 2, 1]
print(sorted(["bb", "a", "ccc"], key=len)) # ['a', 'bb', 'ccc']
```

The `key` argument is a function that turns each item into the value used for comparing. Items are not changed.

```python
hosts = [
    {"name": "db1", "cpu": 40, "zone": "b"},
    {"name": "web1", "cpu": 90, "zone": "a"},
    {"name": "web2", "cpu": 90, "zone": "b"},
]

# busiest first, then by name
ordered = sorted(hosts, key=lambda h: (-h["cpu"], h["name"]))
print([h["name"] for h in ordered])    # ['web1', 'web2', 'db1']
```

Returning a tuple sorts by several fields at once. A minus sign flips the order of a number field. For strings that you want descending, sort twice thanks to stability: first by the secondary key, then by the main key.

`operator.itemgetter("cpu")` and `operator.attrgetter("cpu")` are tidy replacements for simple lambdas.

Sorting a dict by value is a favourite question.

```python
counts = {"a": 3, "b": 9, "c": 1}
by_value = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
print(by_value)          # [('b', 9), ('a', 3), ('c', 1)]
```

`min` and `max` accept `key` too: `max(counts, key=counts.get)` returns the key with the largest value.

## bisect: searching sorted data

![Choosing a data structure](/img/tr/py-02/03-choosing-structure.jpg)

*Figure 2.3. Which data structure to pick by the operation you repeat most.*

Binary search finds a value in a sorted list by looking at the middle, then discarding half, again and again. It is O(log n). A million items need about 20 steps. The `bisect` module does this for you.

```python
import bisect

sorted_times = [10, 20, 20, 30, 50]
print(bisect.bisect_left(sorted_times, 20))    # 1, first position for 20
print(bisect.bisect_right(sorted_times, 20))   # 3, after the last 20
print(bisect.bisect_left(sorted_times, 25))    # 3, where 25 would go

bisect.insort(sorted_times, 25)                # insert and stay sorted
print(sorted_times)                            # [10, 20, 20, 25, 30, 50]

# how many events fall in [20, 30] ?
left = bisect.bisect_left(sorted_times, 20)
right = bisect.bisect_right(sorted_times, 30)
print(right - left)                            # 4
```

`bisect_left` returns the position of the first item that is not smaller than the target. `bisect_right` returns the position after the last item equal to the target. Their difference counts how many equal items exist.

`insort` costs O(n) because the list must shift, even though finding the spot is O(log n). The sorted list must stay sorted. If you sort first, then bisect many times, you win.

A classic use is bucketing a value into a range, such as latency into labels.

```python
bounds = [100, 250, 500, 1000]
labels = ["fast", "ok", "slow", "bad", "terrible"]
def label_for(ms):
    return labels[bisect.bisect_right(bounds, ms)]

print(label_for(50), label_for(250), label_for(5000))   # fast slow terrible
```

## itertools and friends

`itertools` is a toolbox of fast loop helpers. Most return iterators, which produce values lazily. Wrap in `list()` to see them.

```python
import itertools

print(list(itertools.islice(range(100), 3)))        # [0, 1, 2], first three
print(list(itertools.chain([1, 2], [3], [4, 5])))   # [1, 2, 3, 4, 5]
print(list(itertools.accumulate([1, 2, 3, 4])))     # [1, 3, 6, 10], running total
print(list(itertools.combinations("abc", 2)))       # pairs, no repeats
print(list(itertools.permutations([1, 2, 3], 2)))
print(list(itertools.product([0, 1], repeat=2)))    # all pairs from both

# groupby groups consecutive items with the same key
data = sorted(["api:1", "db:2", "api:3"], key=lambda s: s.split(":")[0])
for key, group in itertools.groupby(data, key=lambda s: s.split(":")[0]):
    print(key, list(group))
```

Remember that `groupby` only groups neighbours, so you must sort by the same key first. Forgetting this is a classic mistake. For unsorted grouping use `defaultdict(list)`.

`accumulate` is the quickest way to build prefix sums, which let you get the sum of any range in O(1) after one O(n) pass.

```python
prefix = [0] + list(itertools.accumulate([3, 1, 4, 1, 5]))
# sum of items at positions 1..3 inclusive
print(prefix[4] - prefix[1])      # 6
```

Two more helpers live in the standard library. `functools.lru_cache` stores the results of a function so repeated calls with the same arguments are instant.

```python
from functools import lru_cache

@lru_cache(maxsize=None)
def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)

print(fib(80))     # instant, thanks to the cache
```

And `collections.namedtuple` gives you a light record with named fields.

```python
from collections import namedtuple
Event = namedtuple("Event", ["ts", "level", "msg"])
e = Event(100, "ERROR", "boom")
print(e.level, e[0])
```

## Stacks, queues and matching pairs

A stack is a pile where the last item in is the first item out. A list does this well with `append` and `pop`, both O(1) at the end. Stacks answer the question "what was the most recent unfinished thing?" That makes them the natural tool for matching brackets, undoing steps and walking nested structures such as a config with blocks inside blocks.

```python
def balanced(text):
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in text:
        if ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack

print(balanced("{[()]}"), balanced("(]"), balanced("(("))   # True False False
```

A queue is the opposite pile: first in, first out. Use a deque. Queues model work waiting to be done, and they drive breadth-first search in chapter 7.

Two more small tools are worth knowing. `collections.ChainMap` looks up a key in several dicts in order, which is a neat way to layer command-line options over environment values over defaults without copying anything. `dict.fromkeys(items)` builds a dict whose keys are the items, which removes duplicates while keeping the first-seen order.

```python
from collections import ChainMap

defaults = {"region": "eu", "retries": 3}
env = {"retries": 5}
cli = {}
config = ChainMap(cli, env, defaults)
print(config["retries"], config["region"])   # 5 eu

print(list(dict.fromkeys(["b", "a", "b", "c", "a"])))   # ['b', 'a', 'c']
```

Finally, remember the difference between copying a container and copying what is inside it. `copy.copy` makes a shallow copy. The new outer list holds the same inner objects. `copy.deepcopy` copies everything all the way down. In an interview, say which one you need before you reach for either.

## Choosing the right structure

| You need to | Use | Cost |
| --- | --- | --- |
| Look up by key | dict | O(1) |
| Test "have I seen this?" | set | O(1) |
| Count items | Counter | O(n) to build |
| Group items by key | defaultdict(list) | O(n) |
| Process in arrival order | deque | O(1) at ends |
| Always take the smallest or largest | heapq | O(log n) |
| Keep sorted order, search by value | sorted list + bisect | O(log n) search |
| Keep last N items | deque with maxlen | O(1) |
| Prefix totals | itertools.accumulate | O(n) once |

## Common mistakes

1. Using `x in some_list` inside a loop over a large input. Build a set first.
2. Using `list.pop(0)` as a queue. Use `deque.popleft()`.
3. Using a list as a dict key. Convert to a tuple.
4. Writing `{}` and expecting an empty set.
5. Reading `d[key]` for a missing key and getting `KeyError`. Use `get`, `setdefault` or `defaultdict`.
6. Reading from a `defaultdict` and accidentally creating keys.
7. Calling `groupby` on unsorted data.
8. Expecting `list.sort()` to return the list. It returns `None`.
9. Changing a dict's size while iterating over it. Iterate over `list(d)` instead.
10. Using `heapq` as a max-heap without negating values.
11. Pushing tuples onto a heap whose later fields cannot be compared.
12. Forgetting that `bisect` needs sorted input. On unsorted data it gives nonsense and no error.
13. Sharing one inner list by writing `[[]] * 3`. All three entries are the same list. Use `[[] for _ in range(3)]`.

## What interviewers look for

- You reach for a dict or set before nested loops.
- You state the cost of each step. "Counter is O(n), most_common(k) is about O(n log k)."
- You know when a list is the wrong tool, for example as a queue.
- You can implement top-k with a heap and explain why it beats a full sort.
- You use `key=` and tuples to sort by several fields, and know sorting is stable.
- You handle ties and missing keys deliberately.
- You know that dict order is insertion order, and do not rely on set order.
- You can explain a hash table in two sentences, including why keys must be hashable.

## Practice problems

### Problem 1: Hosts missing from an inventory

You have `expected` hosts and the hosts that `reported` in. Return the missing ones and the unexpected ones, both sorted.

```python
def compare_hosts(expected, reported):
    exp, rep = set(expected), set(reported)
    return sorted(exp - rep), sorted(rep - exp)

missing, extra = compare_hosts(["a", "b", "c"], ["b", "c", "d", "e"])
print(missing, extra)    # ['a'] ['d', 'e']
```

Set difference makes this O(n + m) plus the sort of the answers.

### Problem 2: Top N most common words

Return the N most frequent words in a text, case-insensitive. On ties, sort alphabetically.

```python
from collections import Counter

def top_words(text, n):
    counts = Counter(text.lower().split())
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked[:n]

print(top_words("b a B c a b", 2))   # [('b', 3), ('a', 2)]
```

`most_common` does not promise a tie order you control, so a full sort with a tuple key is safer when ties matter. Time is O(n + u log u) for u unique words.

### Problem 3: Group hosts by zone

Given `(host, zone)` pairs, return a dict from zone to the sorted list of hosts.

```python
from collections import defaultdict

def by_zone(pairs):
    groups = defaultdict(list)
    for host, zone in pairs:
        groups[zone].append(host)
    return {zone: sorted(hosts) for zone, hosts in groups.items()}

print(by_zone([("web2", "z1"), ("db1", "z2"), ("web1", "z1")]))
# {'z1': ['web1', 'web2'], 'z2': ['db1']}
```

Grouping is O(n). Sorting each group adds O(n log n) in total in the worst case.

### Problem 4: K slowest requests from a stream

Given `(path, ms)` pairs, return the k slowest without sorting everything.

```python
import heapq

def k_slowest(requests, k):
    heap = []                          # min-heap of (ms, path)
    for path, ms in requests:
        heapq.heappush(heap, (ms, path))
        if len(heap) > k:
            heapq.heappop(heap)
    return [(path, ms) for ms, path in sorted(heap, reverse=True)]

data = [("/a", 120), ("/b", 900), ("/c", 40), ("/d", 450), ("/e", 700)]
print(k_slowest(data, 3))   # [('/b', 900), ('/e', 700), ('/d', 450)]
```

The heap never holds more than k+1 items. Time is O(n log k) and space is O(k). With `heapq.nlargest(k, data, key=lambda r: r[1])` the same result takes one line, and it is fine to use it if you explain what it does.

### Problem 5: Moving window of the last 3 values

Return a list that has, for every position, the average of the last 3 values seen so far (fewer at the start).

```python
from collections import deque

def moving_avg(values, size=3):
    window = deque(maxlen=size)
    out = []
    for v in values:
        window.append(v)
        out.append(round(sum(window) / len(window), 2))
    return out

print(moving_avg([10, 20, 30, 40, 50]))   # [10.0, 15.0, 20.0, 30.0, 40.0]
```

Each step sums at most `size` items, so the total is O(n times size). To reach O(n), keep a running total: add the new value, subtract the value that falls off. That is the better answer to give if asked for a faster version.

### Problem 6: Count events in a time range

Given a sorted list of event timestamps and many queries `(lo, hi)`, return how many events fall in each inclusive range.

```python
import bisect

def count_in_ranges(times, queries):
    result = []
    for lo, hi in queries:
        left = bisect.bisect_left(times, lo)
        right = bisect.bisect_right(times, hi)
        result.append(right - left)
    return result

times = [1, 3, 3, 7, 10, 15]
print(count_in_ranges(times, [(3, 7), (0, 2), (11, 20)]))   # [3, 1, 1]
```

Each query is O(log n), so q queries cost O(q log n), compared with O(q times n) for a scan.
