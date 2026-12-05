---
id: "ph-py-05"
title: "HackerRank-style easy and medium problems"
sidebar_label: "5. HackerRank-style problems"
sidebar_position: 5
description: "Twelve classic easy and medium interview problems with a thinking model, a tested solution, complexity and edge cases for each."
---

# HackerRank-style easy and medium problems

## 3.6 Twelve classic easy and medium problems, with the thinking model behind each

### What this chapter is for

The practice set in the previous chapter trains you on SRE-flavoured tasks such as log parsing and rate limiters. Online coding screens look different. They hand you a short, clean statement and ask for a function that passes hidden tests. The problems are the classic ones: two sum, parentheses, intervals, islands, coin change. This chapter gives you twelve of them. Each one has the statement, the thinking that gets you from the slow answer to the fast one, a solution you can run, its complexity, and the edge cases that hidden tests love.

Every solution here uses only the Python standard library. I ran each one against its examples and against a brute-force check before putting it in the chapter.

### The thinking model: one routine for every problem

Most failed screens fail on process, not on knowledge. People start typing before they know what the input can look like. Use the same seven steps every time.

1. **Restate** the problem in one sentence of your own.
2. **Write two examples**: one normal, one empty or tiny. These become your first tests.
3. **Say the brute force** out loud, with its cost. It is fine to be slow here. It proves you understand the problem.
4. **Find the repeated work** in the brute force. Almost every optimisation is "stop recomputing something".
5. **Name the pattern**: hash map, stack, sliding window, sort first, prefix sum, binary search, BFS or DFS, topological order, dynamic programming.
6. **Code it**, then trace one example by hand.
7. **State the cost** in time and space, then list the edge cases you checked.

![The thinking model for easy and medium problems](/img/linux-prelims/py-hr-thinking-model.jpg)

*Figure: the seven-step routine, and how a slow answer becomes a fast one by removing repeated work.*

### The pattern picker

Read the statement for these clues before you think about code.

| If the statement says | Reach for | Typical cost |
| --- | --- | --- |
| "find a pair or complement", "have I seen this" | hash map or set | O(n) |
| "matching brackets", "most recent unmatched" | stack | O(n) |
| "longest or shortest stretch with a property" | sliding window, two pointers | O(n) |
| "overlapping ranges", "closest", "needs order" | sort first | O(n log n) |
| "count subarrays with sum k" | prefix sum plus hash map | O(n) |
| "sorted or rotated sorted, find fast" | binary search | O(log n) |
| "connected regions", "shortest steps in a grid" | BFS or DFS | O(rows times cols) |
| "A must happen before B", "can all finish" | topological order | O(V plus E) |
| "fewest or number of ways", choices repeat | dynamic programming | O(n times m) |

## Group A: hash maps, stacks and windows

![Group A: hash map, stack, grouping and sliding window](/img/linux-prelims/py-hr-group-a.jpg)

*Figure: the flow and thinking model for problems 1 to 4.*

### Problem 1: Two Sum (easy)

**Statement.** Given a list of integers `nums` and an integer `target`, return the indices of the two numbers that add up to `target`. Exactly one answer exists, and you may not use the same element twice.

**Example.** `nums = [2, 7, 11, 15]`, `target = 9` returns `[0, 1]`.

**Thinking.** The brute force checks every pair, which is O(n squared). The repeated work is the search for the partner. For each number `x` you are really asking "have I already seen `target - x`?". A dictionary answers that in O(1), so one pass is enough. Store each value with its index after you check, so an element never pairs with itself.

```python
def two_sum(nums, target):
    seen = {}                       # value -> index
    for i, x in enumerate(nums):
        need = target - x
        if need in seen:
            return [seen[need], i]
        seen[x] = i
    return []

print(two_sum([2, 7, 11, 15], 9))   # [0, 1]
print(two_sum([3, 3], 6))           # [0, 1]
```

**Cost.** O(n) time, O(n) space. **Edge cases.** Duplicate values (`[3, 3]`), negative numbers, and a target made from the same value twice. The check happens before the store, which is what handles the duplicate case.

### Problem 2: Valid Parentheses (easy)

**Statement.** A string contains the characters `()[]{}` and possibly others. Return `True` if every opening bracket is closed by the same type, in the right order.

**Example.** `"{[()]}"` is balanced. `"([)]"` is not. `""` is balanced.

**Thinking.** Whenever you see a closing bracket, it must match the most recent opening bracket that is still open. "Most recent unmatched" is exactly what a stack gives you. Push openers, pop on closers, and at the end the stack must be empty.

```python
def is_balanced(s):
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in s:
        if ch in pairs:                       # a closer
            if not stack or stack.pop() != pairs[ch]:
                return False
        elif ch in "([{":                     # an opener
            stack.append(ch)
    return not stack

print(is_balanced("{[()]}"))   # True
print(is_balanced("([)]"))     # False
print(is_balanced("(("))       # False
```

**Cost.** O(n) time, O(n) space. **Edge cases.** A closer with an empty stack (`")("`), leftover openers at the end (`"(("`), and the empty string.

### Problem 3: Group Anagrams (medium)

**Statement.** Given a list of words, group the words that are anagrams of each other. Keep groups in order of first appearance.

**Example.** `["eat", "tea", "tan", "ate", "nat", "bat"]` returns `[["eat", "tea", "ate"], ["tan", "nat"], ["bat"]]`.

**Thinking.** Comparing every pair of words is slow. The repeated work is the question "are these two the same letters?". Instead, give each word a canonical key that is identical for all anagrams. Sorting the letters does that: `eat`, `tea` and `ate` all become `aet`. Then one dictionary groups everything in a single pass.

```python
from collections import defaultdict

def group_anagrams(words):
    groups = defaultdict(list)
    for w in words:
        groups["".join(sorted(w))].append(w)
    return list(groups.values())

print(group_anagrams(["eat", "tea", "tan", "ate", "nat", "bat"]))
# [['eat', 'tea', 'ate'], ['tan', 'nat'], ['bat']]
```

**Cost.** O(n times k log k) time for n words of length k, O(n times k) space. A tuple of 26 letter counts as the key brings the per-word cost down to O(k). **Edge cases.** Empty strings (they all group together), a single word, and repeated words.

### Problem 4: Longest Substring Without Repeating Characters (medium)

**Statement.** Return the length of the longest substring of `s` that has no repeated character.

**Example.** `"abcabcbb"` returns `3` (`abc`). `"bbbbb"` returns `1`. `""` returns `0`.

**Thinking.** The brute force checks every substring, which is O(n cubed) done naively. The repeated work is re-scanning characters you already know are unique. Keep a window `[start, i]` that always has no repeats. When the new character was last seen inside the window, you jump `start` to just after that earlier position. The window never moves left, so the whole thing is one pass. Storing the last index of each character is what lets you jump instead of shrinking one step at a time.

```python
def longest_unique(s):
    last = {}                  # char -> last index seen
    start = best = 0
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= start:
            start = last[ch] + 1       # jump past the earlier copy
        last[ch] = i
        best = max(best, i - start + 1)
    return best

print(longest_unique("abcabcbb"))   # 3
print(longest_unique("pwwkew"))     # 3
print(longest_unique(""))           # 0
```

**Cost.** O(n) time, O(alphabet) space. **Edge cases.** The condition `last[ch] >= start` matters. Without it, a repeat from before the window would wrongly pull `start` backwards. Test `"abba"`, which should return `2`.

## Group B: sorting, counting and prefix sums

![Group B: intervals, top K, prefix sum and prefix-suffix products](/img/linux-prelims/py-hr-group-b.jpg)

*Figure: the flow and thinking model for problems 5 to 8.*

### Problem 5: Merge Intervals (medium)

**Statement.** Given a list of `[start, end]` intervals, merge all that overlap and return the result sorted by start.

**Example.** `[[1, 3], [2, 6], [8, 10], [15, 18]]` returns `[[1, 6], [8, 10], [15, 18]]`.

**Thinking.** If the intervals are in random order, any interval could overlap any other. Sorting by start removes that problem: after sorting, an interval can only overlap the one just before it in the output. So walk once, and either extend the last merged interval or start a new one. The key line is `start <= last_end`, which says "touching counts as overlapping". Confirm that rule with the interviewer, because `[1, 2]` and `[2, 3]` may or may not merge in the version you are given.

```python
def merge_intervals(intervals):
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)    # extend, never shrink
        else:
            out.append([s, e])
    return out

print(merge_intervals([[1, 3], [2, 6], [8, 10], [15, 18]]))
# [[1, 6], [8, 10], [15, 18]]
print(merge_intervals([[1, 4], [2, 3]]))   # [[1, 4]]
```

**Cost.** O(n log n) time because of the sort, O(n) space. **Edge cases.** One interval fully inside another (`[1, 4]` and `[2, 3]`), which is why you take `max` of the ends, an empty list, and touching intervals.

### Problem 6: Top K Frequent Elements (medium)

**Statement.** Given a list `nums` and an integer `k`, return the `k` most frequent values. The answer is unique.

**Example.** `[1, 1, 1, 2, 2, 3]`, `k = 2` returns `[1, 2]`.

**Thinking.** Sorting all values by frequency works at O(n log n). The repeated work is ordering everything when you only want the top `k`. First count with a `Counter`. Then keep only the best `k`: `heapq.nlargest` does that with a heap of size `k`, which costs O(n log k).

```python
from collections import Counter
import heapq

def top_k_frequent(nums, k):
    count = Counter(nums)
    return heapq.nlargest(k, count, key=count.get)

print(top_k_frequent([1, 1, 1, 2, 2, 3], 2))   # [1, 2]
print(top_k_frequent([4], 1))                  # [4]
```

**Cost.** O(n log k) time, O(n) space. Bucket sort by frequency gives O(n). **Edge cases.** `k` equal to the number of distinct values, a single element, and negative numbers. Ask what happens on ties if the statement does not promise a unique answer.

### Problem 7: Subarray Sum Equals K (medium)

**Statement.** Count the contiguous subarrays of `nums` whose sum equals `k`. Values may be negative.

**Example.** `[1, 1, 1]`, `k = 2` returns `2`. `[1, 2, 3]`, `k = 3` returns `2` (`[1, 2]` and `[3]`).

**Thinking.** The brute force sums every subarray, O(n squared). A sliding window does not work here, because negative values mean the sum can go down as the window grows. Use prefix sums. Let `total` be the sum up to the current index. A subarray ending here sums to `k` exactly when some earlier prefix equals `total - k`. So keep a dictionary that counts how many times each prefix sum has occurred, and add `seen[total - k]` at every step. Start with `{0: 1}` so that a subarray beginning at index 0 is counted.

```python
def subarray_sum(nums, k):
    seen = {0: 1}              # prefix sum -> how many times
    total = count = 0
    for x in nums:
        total += x
        count += seen.get(total - k, 0)
        seen[total] = seen.get(total, 0) + 1
    return count

print(subarray_sum([1, 1, 1], 2))      # 2
print(subarray_sum([1, 2, 3], 3))      # 2
print(subarray_sum([1, -1, 0], 0))     # 3
```

**Cost.** O(n) time, O(n) space. **Edge cases.** Negative numbers and zeros, which create several matching prefixes, and the seed `{0: 1}`. Forgetting that seed is the most common bug.

### Problem 8: Product of Array Except Self (medium)

**Statement.** Return a list where element `i` is the product of every element of `nums` except `nums[i]`. Do not use division, and aim for O(n) time.

**Example.** `[1, 2, 3, 4]` returns `[24, 12, 8, 6]`.

**Thinking.** Division would be easy, but it fails when the list contains zero, and the statement bans it. The product except `i` is "everything to the left of `i`" times "everything to the right of `i`". Compute left products in one pass and right products in a second pass, and multiply them. You can reuse the output list to hold the left products, so the extra space is O(1) beyond the answer.

```python
def product_except_self(nums):
    n = len(nums)
    out = [1] * n
    left = 1
    for i in range(n):              # out[i] = product of everything left of i
        out[i] = left
        left *= nums[i]
    right = 1
    for i in range(n - 1, -1, -1):  # multiply in everything right of i
        out[i] *= right
        right *= nums[i]
    return out

print(product_except_self([1, 2, 3, 4]))    # [24, 12, 8, 6]
print(product_except_self([1, 0, 3, 4]))    # [0, 12, 0, 0]
```

**Cost.** O(n) time, O(1) extra space. **Edge cases.** One zero, two zeros (every answer becomes zero), and a list of length 1 or 2.

## Group C: search, graphs and dynamic programming

![Group C: binary search, grid BFS, topological order and coin change DP](/img/linux-prelims/py-hr-group-c.jpg)

*Figure: the flow and thinking model for problems 9 to 12.*

### Problem 9: Search in Rotated Sorted Array (medium)

**Statement.** A sorted list of distinct integers was rotated at an unknown point, for example `[4, 5, 6, 7, 0, 1, 2]`. Return the index of `target`, or `-1`. It must run in O(log n).

**Thinking.** The O(log n) requirement is the signal for binary search, but the list is not fully sorted. The trick is that after you pick `mid`, at least one half is always sorted. Check which half is sorted, then check whether the target lies inside that sorted half. If it does, search there. If not, search the other half. Each step discards half the list.

```python
def search_rotated(nums, target):
    lo, hi = 0, len(nums) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if nums[mid] == target:
            return mid
        if nums[lo] <= nums[mid]:               # left half is sorted
            if nums[lo] <= target < nums[mid]:
                hi = mid - 1
            else:
                lo = mid + 1
        else:                                   # right half is sorted
            if nums[mid] < target <= nums[hi]:
                lo = mid + 1
            else:
                hi = mid - 1
    return -1

print(search_rotated([4, 5, 6, 7, 0, 1, 2], 0))   # 4
print(search_rotated([4, 5, 6, 7, 0, 1, 2], 3))   # -1
```

**Cost.** O(log n) time, O(1) space. **Edge cases.** A list that was not rotated, a single element, and the `<=` in `nums[lo] <= nums[mid]`, which handles the two-element window where `lo == mid`.

### Problem 10: Number of Islands (medium)

**Statement.** A grid of `"1"` (land) and `"0"` (water) is given as a list of strings. Count the islands. An island is a group of land cells connected up, down, left or right.

**Example.** `["11000", "11000", "00100", "00011"]` returns `3`.

**Thinking.** The question is "how many connected regions", which is the signature of a graph search. Scan the grid. When you find land you have not visited, you have found a new island, so add one and flood that whole island with BFS, marking every land cell you touch as seen. The flood ensures each island is counted once. BFS uses a queue and avoids the recursion limit that DFS can hit on a large grid.

```python
from collections import deque

def num_islands(grid):
    if not grid:
        return 0
    rows, cols = len(grid), len(grid[0])
    seen = set()

    def flood(r, c):
        q = deque([(r, c)])
        seen.add((r, c))
        while q:
            y, x = q.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if (0 <= ny < rows and 0 <= nx < cols
                        and grid[ny][nx] == "1" and (ny, nx) not in seen):
                    seen.add((ny, nx))
                    q.append((ny, nx))

    count = 0
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "1" and (r, c) not in seen:
                flood(r, c)
                count += 1
    return count

print(num_islands(["11000", "11000", "00100", "00011"]))   # 3
print(num_islands([]))                                     # 0
```

**Cost.** O(rows times cols) time and space. **Edge cases.** An empty grid, all water, all land, and marking a cell as seen when you enqueue it, not when you pop it. Marking late makes cells enter the queue twice.

### Problem 11: Course Schedule (medium)

**Statement.** There are `n` courses numbered `0` to `n - 1`. Each pair `[a, b]` means you must take `b` before `a`. Return `True` if you can finish all courses.

**Example.** `n = 2`, `[[1, 0]]` returns `True`. `n = 2`, `[[1, 0], [0, 1]]` returns `False`.

**Thinking.** This is "does the dependency graph have a cycle". A cycle means two courses wait on each other forever. Use Kahn's algorithm. Count each node's incoming edges. Courses with zero incoming edges can be taken now, so put them in a queue. Taking a course removes its outgoing edges, which may free other courses. If you manage to take all `n`, there was no cycle. If some are left, they sit on a cycle.

```python
from collections import deque

def can_finish(n, prereqs):
    graph = [[] for _ in range(n)]
    indeg = [0] * n
    for a, b in prereqs:               # b must come before a
        graph[b].append(a)
        indeg[a] += 1
    q = deque(i for i in range(n) if indeg[i] == 0)
    done = 0
    while q:
        u = q.popleft()
        done += 1
        for v in graph[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    return done == n

print(can_finish(2, [[1, 0]]))            # True
print(can_finish(2, [[1, 0], [0, 1]]))    # False
```

**Cost.** O(V plus E) time and space. **Edge cases.** No prerequisites, a course that requires itself (`[0, 0]`, which is a cycle), and separate disconnected components. The same idea gives you a valid build or deploy order, which is why SRE interviewers like it.

### Problem 12: Coin Change (medium)

**Statement.** Given coin values `coins` and an `amount`, return the fewest coins needed to make that amount, or `-1` if it cannot be made. You have unlimited coins of each value.

**Example.** `coins = [1, 2, 5]`, `amount = 11` returns `3` (5 + 5 + 1). `coins = [2]`, `amount = 3` returns `-1`.

**Thinking.** The greedy idea "always take the biggest coin" fails: for coins `[1, 3, 4]` and amount `6`, greedy gives `4 + 1 + 1` (three coins) but the best is `3 + 3` (two). So you must try choices, and trying them naively repeats the same sub-amounts many times. That repetition is the signal for dynamic programming. Define `dp[a]` as the fewest coins for amount `a`. Then `dp[a]` is one coin plus the best of `dp[a - c]` over every coin `c` that fits. Fill the table from 0 upward. Use "infinity" as `amount + 1`, a value no real answer can reach.

```python
def coin_change(coins, amount):
    INF = amount + 1
    dp = [0] + [INF] * amount
    for a in range(1, amount + 1):
        for c in coins:
            if c <= a:
                dp[a] = min(dp[a], dp[a - c] + 1)
    return dp[amount] if dp[amount] != INF else -1

print(coin_change([1, 2, 5], 11))    # 3
print(coin_change([2], 3))           # -1
print(coin_change([1, 3, 4], 6))     # 2
```

**Cost.** O(amount times number of coins) time, O(amount) space. **Edge cases.** `amount = 0` returns `0`, a coin larger than the amount, and an amount that cannot be formed.

![Pattern recap: which tool for which question](/img/linux-prelims/py-hr-patterns-recap.jpg)

*Figure: a one-page recap that maps each statement shape to the pattern and the cost.*

### Common mistakes across all twelve

- Writing code before stating the brute force. The brute force is your safety net and your starting example.
- Forgetting the empty input, the single element and the all-duplicates input.
- Using a sliding window when the values can be negative (problem 7).
- Marking a node visited when you pop it instead of when you push it (problems 10 and 11).
- Trusting greedy where the problem needs dynamic programming (problem 12).
- Mutating the input list when the caller did not expect it. Sort a copy if you are unsure.
- Quoting a complexity without saying what `n` is.

### Summary

- One routine beats cleverness: restate, examples, brute force, repeated work, pattern, code, cost.
- Most speed-ups remove repeated work: a dictionary replaces a search, a prefix sum replaces a re-sum, a window replaces a re-scan, a table replaces a re-computation.
- Sorting first is often the cheapest way to make a hard problem simple.
- Graph words (connected, before, shortest steps) mean BFS, DFS or topological order.
- "Fewest" or "number of ways" with repeating sub-problems means dynamic programming.

### Checkpoint questions

1. Why does Two Sum store the value after checking for the partner instead of before?
2. In Valid Parentheses, what does the stack hold at any moment, and what does an empty stack at the end prove?
3. Why does the sliding window in problem 4 need the condition `last[ch] >= start`?
4. Why can you not use a sliding window for Subarray Sum Equals K when values may be negative?
5. What is the role of the seed `{0: 1}` in problem 7?
6. Why does Product of Array Except Self avoid division, and what goes wrong with a zero?
7. In rotated-array search, how do you decide which half is sorted, and why does that half always exist?
8. Why mark a cell as seen when you enqueue it in the island search?
9. What does it mean in Kahn's algorithm when `done` is smaller than `n`?
10. Give a coin set and amount where greedy gives the wrong answer for Coin Change.
