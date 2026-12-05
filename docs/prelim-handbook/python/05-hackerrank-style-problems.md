---
id: "ph-py-05"
title: "HackerRank-style easy and medium problems (40)"
sidebar_label: "5. HackerRank-style problems"
sidebar_position: 5
description: "Forty classic easy and medium interview problems with a thinking model, a tested solution, complexity, edge cases and a flow image for each group."
---

# HackerRank-style easy and medium problems: 40 with solutions

## 3.6 Forty classic easy and medium problems, with the thinking model behind each

### What this chapter is for

The practice set in the previous chapter trains you on SRE-flavoured tasks such as log parsing and rate limiters. Online coding screens look different. They hand you a short, clean statement and ask for a function that passes hidden tests. The problems are the classic ones: two sum, parentheses, intervals, islands, coin change. This chapter gives you forty of them, in ten groups of four. Each group opens with one image that shows the flow, the algorithm and the thinking model for all four problems, so you can learn the approach from the picture alone. Each one has the statement, the thinking that gets you from the slow answer to the fast one, a solution you can run, its complexity, and the edge cases that hidden tests love.

Every solution here uses only the Python standard library. I ran each one against its examples, and most against a brute-force check too, before putting it in the chapter. The problem list follows the patterns that coding screens keep reusing (arrays and hashing, two pointers, windows, stacks, heaps, linked lists, trees, graphs, backtracking and dynamic programming), not a ranking of the most-asked questions, because no public source ranks those reliably.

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

## Group D: two pointers, expansion and sets

![Group D: 3Sum, container, palindromes and consecutive sequence](/img/linux-prelims/py-hr-group-d.jpg)

*Figure: the flow and thinking model for problems 13 to 16.*

### Problem 13: 3Sum (medium)

**Statement.** Return all unique triplets in `nums` that add up to zero. The result must not contain duplicate triplets.

**Example.** `[-1, 0, 1, 2, -1, -4]` returns `[[-1, -1, 2], [-1, 0, 1]]`.

**Thinking.** The brute force tries every triple, O(n cubed). Sort the list first. Fix one number `a`, then the problem becomes "find two numbers that sum to `-a`" in the sorted remainder, which two pointers solve in O(n): if the sum is too small move the left pointer right, if too big move the right pointer left. Duplicates are the real trap. Skip a repeated value for `a`, and after you record a triplet skip repeated values on the left. Once `a` is above zero no triple can reach zero, so stop.

```python
def three_sum(nums):
    nums = sorted(nums)
    out = []
    for i, a in enumerate(nums):
        if a > 0:
            break
        if i and a == nums[i - 1]:          # skip duplicate anchors
            continue
        lo, hi = i + 1, len(nums) - 1
        while lo < hi:
            s = a + nums[lo] + nums[hi]
            if s < 0:
                lo += 1
            elif s > 0:
                hi -= 1
            else:
                out.append([a, nums[lo], nums[hi]])
                lo += 1
                while lo < hi and nums[lo] == nums[lo - 1]:
                    lo += 1                 # skip duplicate partners
    return out

print(three_sum([-1, 0, 1, 2, -1, -4]))   # [[-1, -1, 2], [-1, 0, 1]]
print(three_sum([0, 0, 0, 0]))            # [[0, 0, 0]]
```

**Cost.** O(n squared) time, O(1) extra space besides the output. **Edge cases.** All zeros, fewer than three numbers, and many duplicates.

### Problem 14: Container With Most Water (medium)

**Statement.** `heights[i]` is the height of a vertical line at position `i`. Pick two lines that, with the x-axis, hold the most water. Return that area.

**Example.** `[1, 8, 6, 2, 5, 4, 8, 3, 7]` returns `49`.

**Thinking.** The brute force checks every pair, O(n squared). Start with the widest container, lines at both ends. The area is `width * min(height)`. To get a bigger area while the width shrinks, you need a taller short side, so move the pointer at the shorter line inward. Moving the taller one can never help, because the short side still limits the height and the width has dropped. Each step discards one line safely, so it is one pass.

```python
def max_area(heights):
    lo, hi, best = 0, len(heights) - 1, 0
    while lo < hi:
        best = max(best, (hi - lo) * min(heights[lo], heights[hi]))
        if heights[lo] < heights[hi]:
            lo += 1
        else:
            hi -= 1
    return best

print(max_area([1, 8, 6, 2, 5, 4, 8, 3, 7]))   # 49
print(max_area([1, 1]))                         # 1
```

**Cost.** O(n) time, O(1) space. **Edge cases.** Two lines, equal heights, and a tall line at one end only.

### Problem 15: Longest Palindromic Substring (medium)

**Statement.** Return the longest substring of `s` that reads the same forwards and backwards.

**Example.** `"babad"` returns `"bab"` (`"aba"` is also correct). `"cbbd"` returns `"bb"`.

**Thinking.** Checking every substring is O(n cubed). The repeated work is re-checking inner letters. A palindrome mirrors around its centre, so grow outward from each possible centre while both ends match. There are `2n - 1` centres: `n` single letters (odd length) and `n - 1` gaps between letters (even length). Each expansion is at most O(n), which gives O(n squared) with O(1) space.

```python
def longest_palindrome(s):
    if not s:
        return ""
    best = (0, 1)                               # (start, end) of the best

    def expand(l, r):
        while l >= 0 and r < len(s) and s[l] == s[r]:
            l -= 1
            r += 1
        return l + 1, r                         # the last valid window

    for i in range(len(s)):
        for l, r in (expand(i, i), expand(i, i + 1)):   # odd, then even
            if r - l > best[1] - best[0]:
                best = (l, r)
    return s[best[0]:best[1]]

print(longest_palindrome("babad"))   # bab
print(longest_palindrome("cbbd"))    # bb
```

**Cost.** O(n squared) time, O(1) space. Manacher's algorithm reaches O(n) but is rarely expected. **Edge cases.** One character, no repeated letters (any single letter is valid), and a whole-string palindrome.

### Problem 16: Longest Consecutive Sequence (medium)

**Statement.** Given an unsorted list of integers, return the length of the longest run of consecutive values (like `1, 2, 3, 4`). It must run in O(n).

**Example.** `[100, 4, 200, 1, 3, 2]` returns `4`.

**Thinking.** Sorting works but costs O(n log n), and the statement forbids it. Put every number in a set for O(1) lookups. Then count a run only from its start. A number `x` is a start when `x - 1` is not in the set. From each start, walk upward while the next value exists. Every number is visited as part of exactly one run, so the total work is O(n) even though there is a loop inside a loop.

```python
def longest_consecutive(nums):
    values = set(nums)
    best = 0
    for x in values:
        if x - 1 not in values:             # x starts a run
            y = x
            while y + 1 in values:
                y += 1
            best = max(best, y - x + 1)
    return best

print(longest_consecutive([100, 4, 200, 1, 3, 2]))        # 4
print(longest_consecutive([0, 3, 7, 2, 5, 8, 4, 6, 0, 1]))  # 9
```

**Cost.** O(n) time, O(n) space. **Edge cases.** Empty list returns `0`, duplicates (the set removes them), and negative numbers.

## Group E: running best, windows and stacks

![Group E: Kadane, anagram window, monotonic stack and min stack](/img/linux-prelims/py-hr-group-e.jpg)

*Figure: the flow and thinking model for problems 17 to 20.*

### Problem 17: Maximum Subarray (medium)

**Statement.** Return the largest sum of any contiguous, non-empty subarray.

**Example.** `[-2, 1, -3, 4, -1, 2, 1, -5, 4]` returns `6` (`[4, -1, 2, 1]`).

**Thinking.** The brute force sums every subarray, O(n squared). At each element you only decide one thing: extend the best subarray that ends at the previous element, or start fresh here. If the running sum has gone negative it can only hurt, so drop it. This is Kadane's algorithm, a one-line dynamic programming idea: `cur = max(x, cur + x)`.

```python
def max_subarray(nums):
    best = cur = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)       # extend, or restart at x
        best = max(best, cur)
    return best

print(max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]))   # 6
print(max_subarray([-3, -1, -2]))                      # -1
```

**Cost.** O(n) time, O(1) space. **Edge cases.** All negative numbers (the answer is the largest single element, so initialise from `nums[0]`, not from `0`), and a single element.

### Problem 18: Find All Anagrams in a String (medium)

**Statement.** Return the start indices of every substring of `s` that is an anagram of `p`.

**Example.** `s = "cbaebabacd"`, `p = "abc"` returns `[0, 6]`.

**Thinking.** Every anagram of `p` has exactly `len(p)` characters, so the window has a fixed size. Re-counting each window from scratch is O(n times k). The repeated work is the overlap. Slide the window one step: add the new right character, remove the old left character, and compare the letter counts with those of `p`. Delete a count when it reaches zero so the two counters compare equal.

```python
from collections import Counter

def find_anagrams(s, p):
    need = Counter(p)
    window = Counter()
    k = len(p)
    out = []
    for i, ch in enumerate(s):
        window[ch] += 1
        if i >= k:                              # drop the char leaving the window
            old = s[i - k]
            window[old] -= 1
            if window[old] == 0:
                del window[old]
        if window == need:
            out.append(i - k + 1)
    return out

print(find_anagrams("cbaebabacd", "abc"))   # [0, 6]
print(find_anagrams("abab", "ab"))          # [0, 1, 2]
```

**Cost.** O(n) time for a fixed alphabet, O(alphabet) space. **Edge cases.** `p` longer than `s` (returns an empty list), and overlapping matches as in `"abab"`.

### Problem 19: Daily Temperatures (medium)

**Statement.** For each day, return how many days you must wait for a warmer temperature. Use `0` if there is none.

**Example.** `[73, 74, 75, 71, 69, 72, 76, 73]` returns `[1, 1, 4, 2, 1, 1, 0, 0]`.

**Thinking.** The brute force scans forward from each day, O(n squared). The clue is "next greater element". Keep a stack of days that are still waiting for a warmer day. The temperatures on the stack are non-increasing from bottom to top, so this is called a monotonic stack. When today is warmer than the day on top, that day has found its answer, so pop it and record the gap. Then push today. Each day is pushed and popped once.

```python
def daily_temperatures(temps):
    out = [0] * len(temps)
    stack = []                              # indices still waiting
    for i, t in enumerate(temps):
        while stack and temps[stack[-1]] < t:
            j = stack.pop()
            out[j] = i - j
        stack.append(i)
    return out

print(daily_temperatures([73, 74, 75, 71, 69, 72, 76, 73]))
# [1, 1, 4, 2, 1, 1, 0, 0]
```

**Cost.** O(n) time, O(n) space. **Edge cases.** Strictly decreasing input (all zeros), equal temperatures (they do not count as warmer, hence `<` not `<=`), and one day.

### Problem 20: Min Stack (medium)

**Statement.** Design a stack with `push`, `pop`, `top` and `get_min`, all in O(1).

**Thinking.** A normal stack finds the minimum in O(n). The trick is that the minimum at any moment depends only on what is below it. So store, with every element, the minimum of the stack up to and including that element. When an element is popped its record disappears, and the minimum rolls back to the previous record automatically.

```python
class MinStack:
    def __init__(self):
        self.items = []                     # (value, minimum so far)

    def push(self, x):
        low = x if not self.items else min(x, self.items[-1][1])
        self.items.append((x, low))

    def pop(self):
        return self.items.pop()[0]

    def top(self):
        return self.items[-1][0]

    def get_min(self):
        return self.items[-1][1]

s = MinStack()
for v in (5, 3, 7, 3):
    s.push(v)
print(s.get_min())      # 3
s.pop(); s.pop()
print(s.get_min())      # 3
s.pop()
print(s.get_min())      # 5
```

**Cost.** O(1) per operation, O(n) space. **Edge cases.** Duplicate minimums (the pair record handles them without a counter) and popping the only element.

## Group F: heaps, linked lists and trees

![Group F: heap, two-pointer linked list, level order and BST validation](/img/linux-prelims/py-hr-group-f.jpg)

*Figure: the flow and thinking model for problems 21 to 24.*

### Problem 21: Kth Largest Element in an Array (medium)

**Statement.** Return the `k`-th largest element of `nums` (the `k`-th in sorted order from the top, counting duplicates).

**Example.** `[3, 2, 1, 5, 6, 4]`, `k = 2` returns `5`.

**Thinking.** Sorting is O(n log n). You only need one rank, so keep a min-heap holding the `k` largest values seen so far. The smallest of those `k` sits on top and is the answer. A new value only matters if it beats the top, in which case it replaces it. The heap stays at size `k`, so each step costs O(log k).

```python
import heapq

def kth_largest(nums, k):
    heap = []                               # the k largest so far
    for x in nums:
        if len(heap) < k:
            heapq.heappush(heap, x)
        elif x > heap[0]:
            heapq.heapreplace(heap, x)
    return heap[0]

print(kth_largest([3, 2, 1, 5, 6, 4], 2))             # 5
print(kth_largest([3, 2, 3, 1, 2, 4, 5, 5, 6], 4))    # 4
```

**Cost.** O(n log k) time, O(k) space. Quickselect averages O(n) but is harder to write live. **Edge cases.** `k = 1` (the maximum), `k = n` (the minimum) and duplicate values.

### Problem 22: Remove Nth Node From End of List (medium)

**Statement.** Given the head of a singly linked list, remove the `n`-th node from the end and return the head.

**Example.** `1 -> 2 -> 3 -> 4 -> 5`, `n = 2` becomes `1 -> 2 -> 3 -> 5`.

**Thinking.** The obvious way is two passes: count the length, then walk to the node before the target. You can do it in one pass with two pointers. Move a `fast` pointer `n` steps ahead, then move `fast` and `slow` together. When `fast` reaches the last node, `slow` stands just before the node to delete, because the gap between them is fixed at `n`. A dummy node in front of the head removes the special case where the head itself is deleted.

```python
class ListNode:
    def __init__(self, val=0, next=None):
        self.val, self.next = val, next

def from_list(values):
    head = None
    for v in reversed(values):
        head = ListNode(v, head)
    return head

def to_list(head):
    out = []
    while head:
        out.append(head.val)
        head = head.next
    return out

def remove_nth_from_end(head, n):
    dummy = ListNode(0, head)
    fast = slow = dummy
    for _ in range(n):
        fast = fast.next
    while fast.next:
        fast, slow = fast.next, slow.next
    slow.next = slow.next.next
    return dummy.next

print(to_list(remove_nth_from_end(from_list([1, 2, 3, 4, 5]), 2)))   # [1, 2, 3, 5]
print(to_list(remove_nth_from_end(from_list([1]), 1)))               # []
```

**Cost.** O(n) time, O(1) space. **Edge cases.** Removing the head, a one-node list, and `n` equal to the length.

### Problem 23: Binary Tree Level Order Traversal (medium)

**Statement.** Return the values of a binary tree level by level, from left to right, as a list of lists.

**Example.** A tree with root `3`, children `9` and `20`, and `20` having children `15` and `7`, returns `[[3], [9, 20], [15, 7]]`.

**Thinking.** "Level by level" is the signature of breadth-first search with a queue. The only trick is knowing where one level ends. At the start of each round the queue holds exactly the nodes of one level, so read `len(queue)` first and process exactly that many nodes. Their children form the next level.

```python
from collections import deque

class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val, self.left, self.right = val, left, right

def level_order(root):
    if not root:
        return []
    out, q = [], deque([root])
    while q:
        level = []
        for _ in range(len(q)):             # exactly one level
            node = q.popleft()
            level.append(node.val)
            if node.left:
                q.append(node.left)
            if node.right:
                q.append(node.right)
        out.append(level)
    return out

tree = TreeNode(3, TreeNode(9), TreeNode(20, TreeNode(15), TreeNode(7)))
print(level_order(tree))     # [[3], [9, 20], [15, 7]]
print(level_order(None))     # []
```

**Cost.** O(n) time, O(width) space. **Edge cases.** An empty tree, a single node, and a skewed tree. Zig-zag order and right-side view are small changes to this same loop.

### Problem 24: Validate Binary Search Tree (medium)

**Statement.** Return `True` if a binary tree is a valid binary search tree: every node is greater than all values in its left subtree and smaller than all values in its right subtree.

**Thinking.** The common wrong answer checks only that `left < node < right` for each node. That misses a node deep in the right subtree that is smaller than the root. The rule is about every ancestor, not just the parent. So pass down a valid range. The root may be anything. Going left, the upper bound becomes the parent's value. Going right, the lower bound becomes the parent's value. A node outside its range makes the tree invalid. An in-order traversal that is strictly increasing is an equivalent check.

```python
def is_valid_bst(node, lo=float("-inf"), hi=float("inf")):
    if node is None:
        return True
    if not lo < node.val < hi:
        return False
    return (is_valid_bst(node.left, lo, node.val)
            and is_valid_bst(node.right, node.val, hi))

good = TreeNode(2, TreeNode(1), TreeNode(3))
bad = TreeNode(5, TreeNode(1), TreeNode(4, TreeNode(3), TreeNode(6)))
print(is_valid_bst(good))   # True
print(is_valid_bst(bad))    # False
```

**Cost.** O(n) time, O(h) space for the recursion depth `h`. **Edge cases.** Duplicate values (the strict `<` rejects them, so confirm the rule), an empty tree, and a node equal to `float("inf")` in extreme inputs. On a deep skewed tree, prefer an iterative in-order walk to avoid the recursion limit.

## Group G: trees, grids and weighted graphs

![Group G: lowest common ancestor, rotting oranges, word ladder and Dijkstra](/img/linux-prelims/py-hr-group-g.jpg)

*Figure: the flow and thinking model for problems 25 to 28.*

### Problem 25: Lowest Common Ancestor of a Binary Tree (medium)

**Statement.** Given a binary tree and two nodes `p` and `q` in it, return their lowest common ancestor: the deepest node that has both as descendants (a node counts as its own descendant).

**Thinking.** Ask each subtree "do you contain `p` or `q`?". Recurse into both children. If the current node is `p` or `q`, return it. If the left call and the right call both return something, then `p` and `q` are on different sides, so the current node is the answer. If only one side returns something, pass that result upward. The first node where the two paths meet is found on the way back up.

```python
def lowest_common_ancestor(root, p, q):
    if root is None or root is p or root is q:
        return root
    left = lowest_common_ancestor(root.left, p, q)
    right = lowest_common_ancestor(root.right, p, q)
    if left and right:                      # p and q are on different sides
        return root
    return left or right

n7, n4 = TreeNode(7), TreeNode(4)
n2 = TreeNode(2, n7, n4)
n6 = TreeNode(6)
n5 = TreeNode(5, n6, n2)
n0, n8 = TreeNode(0), TreeNode(8)
n1 = TreeNode(1, n0, n8)
root = TreeNode(3, n5, n1)
print(lowest_common_ancestor(root, n5, n1).val)   # 3
print(lowest_common_ancestor(root, n5, n4).val)   # 5
```

**Cost.** O(n) time, O(h) space. **Edge cases.** One node is the ancestor of the other (the answer is that node), and nodes in the same subtree. For a binary search tree you can instead walk down using the ordering, in O(h).

### Problem 26: Rotting Oranges (medium)

**Statement.** A grid has `0` (empty), `1` (fresh orange) and `2` (rotten orange). Each minute, every fresh orange next to a rotten one (up, down, left, right) becomes rotten. Return the minutes until no fresh orange is left, or `-1` if that is impossible.

**Example.** `[[2, 1, 1], [1, 1, 0], [0, 1, 1]]` returns `4`.

**Thinking.** Rot spreads from many sources at once, one ring per minute. That is multi-source BFS. Put every rotten orange in the queue at time zero. Process the queue one level at a time, and each level is one minute. Count the fresh oranges up front. When the count reaches zero you are done, and if the queue empties first with fresh oranges left, some were unreachable, so return `-1`.

```python
from collections import deque

def oranges_rotting(grid):
    rows, cols = len(grid), len(grid[0])
    q, fresh = deque(), 0
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == 2:
                q.append((r, c))
            elif grid[r][c] == 1:
                fresh += 1
    minutes = 0
    while q and fresh:
        for _ in range(len(q)):             # one minute
            y, x = q.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < rows and 0 <= nx < cols and grid[ny][nx] == 1:
                    grid[ny][nx] = 2
                    fresh -= 1
                    q.append((ny, nx))
        minutes += 1
    return -1 if fresh else minutes

print(oranges_rotting([[2, 1, 1], [1, 1, 0], [0, 1, 1]]))   # 4
print(oranges_rotting([[2, 1, 1], [0, 1, 1], [1, 0, 1]]))   # -1
print(oranges_rotting([[0, 2]]))                            # 0
```

**Cost.** O(rows times cols). **Edge cases.** No fresh oranges (answer `0`), no rotten ones with fresh present (`-1`), and the function changes the grid, so copy it first if the caller needs it intact.

### Problem 27: Word Ladder (medium to hard)

**Statement.** Turn `begin` into `end` by changing one letter at a time, where every intermediate word must be in `words`. Return the number of words in the shortest sequence, or `0` if there is none.

**Example.** `begin = "hit"`, `end = "cog"`, `words = ["hot", "dot", "dog", "lot", "log", "cog"]` returns `5` (`hit, hot, dot, dog, cog`).

**Thinking.** Words are nodes, and two words are joined when they differ by one letter. "Shortest number of steps" on an unweighted graph is BFS. Building edges by comparing every pair is O(n squared). Instead, group words by wildcard patterns: `hot` belongs to `*ot`, `h*t` and `ho*`. Words sharing a pattern are neighbours. BFS then looks up the buckets of the current word, so you never compare unrelated words.

```python
from collections import defaultdict, deque

def ladder_length(begin, end, words):
    words = set(words)
    if end not in words:
        return 0
    buckets = defaultdict(list)
    for w in words | {begin}:
        for i in range(len(w)):
            buckets[w[:i] + "*" + w[i + 1:]].append(w)
    q, seen = deque([(begin, 1)]), {begin}
    while q:
        w, d = q.popleft()
        if w == end:
            return d
        for i in range(len(w)):
            for nxt in buckets[w[:i] + "*" + w[i + 1:]]:
                if nxt not in seen:
                    seen.add(nxt)
                    q.append((nxt, d + 1))
    return 0

print(ladder_length("hit", "cog", ["hot", "dot", "dog", "lot", "log", "cog"]))  # 5
print(ladder_length("hit", "cog", ["hot", "dot", "dog", "lot", "log"]))         # 0
```

**Cost.** O(n times L squared) for `n` words of length `L`. **Edge cases.** `end` missing from the list, `begin` equal to `end`, and `begin` not in the list (the code adds it to the buckets itself).

### Problem 28: Network Delay Time (medium)

**Statement.** A network has `n` nodes numbered `1` to `n`. Each entry `[u, v, w]` is a directed link taking `w` time units. A signal starts at node `k`. Return the time for all nodes to receive it, or `-1` if some node never does.

**Example.** `times = [[2, 1, 1], [2, 3, 1], [3, 4, 1]]`, `n = 4`, `k = 2` returns `2`.

**Thinking.** Edges have different weights, so plain BFS is wrong. You need the shortest distance from `k` to every node, which is Dijkstra's algorithm. Keep a min-heap of `(distance, node)`. Pop the closest unfinished node, fix its distance for good, and offer its neighbours the route through it. The answer is the largest of the final distances, because the signal has reached everyone only when the last node is reached. If fewer than `n` nodes are finished, return `-1`.

```python
import heapq
from collections import defaultdict

def network_delay(times, n, k):
    graph = defaultdict(list)
    for u, v, w in times:
        graph[u].append((v, w))
    dist = {}
    heap = [(0, k)]
    while heap:
        d, u = heapq.heappop(heap)
        if u in dist:
            continue                        # already finished with a better path
        dist[u] = d
        for v, w in graph[u]:
            if v not in dist:
                heapq.heappush(heap, (d + w, v))
    return max(dist.values()) if len(dist) == n else -1

print(network_delay([[2, 1, 1], [2, 3, 1], [3, 4, 1]], 4, 2))   # 2
print(network_delay([[1, 2, 1]], 2, 2))                         # -1
```

**Cost.** O(E log V) time. **Edge cases.** Unreachable nodes, `n = 1` (answer `0`), and negative weights (Dijkstra does not allow them; use Bellman-Ford). This is the same idea as the cheapest-route problem in the infra practice set.

## Group H: union-find and backtracking

![Group H: union-find, subsets, permutations and combination sum](/img/linux-prelims/py-hr-group-h.jpg)

*Figure: the flow and thinking model for problems 29 to 32. In the union-find panel the group count goes from 3 to 2 (one real merge, because the matrix is symmetric), not 3 to 3 as the small label says.*

### Problem 29: Number of Provinces (medium)

**Statement.** `is_connected[i][j] = 1` means city `i` and city `j` are directly connected. A province is a group of cities connected directly or indirectly. Return the number of provinces.

**Example.** `[[1, 1, 0], [1, 1, 0], [0, 0, 1]]` returns `2`.

**Thinking.** This is a connected-components count, so BFS or DFS works. The other classic tool is union-find, also called disjoint set. Start with every city in its own group, so the count is `n`. For each connection, find the root of both cities. If the roots differ, merge the groups and reduce the count by one. Path compression keeps the trees flat, so each operation is almost constant time. Union-find shines when connections arrive one by one.

```python
def count_provinces(is_connected):
    n = len(is_connected)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]   # path compression
            x = parent[x]
        return x

    groups = n
    for i in range(n):
        for j in range(i + 1, n):
            if is_connected[i][j]:
                a, b = find(i), find(j)
                if a != b:
                    parent[a] = b
                    groups -= 1
    return groups

print(count_provinces([[1, 1, 0], [1, 1, 0], [0, 0, 1]]))   # 2
print(count_provinces([[1, 0], [0, 1]]))                    # 2
```

**Cost.** O(n squared) to read the matrix, almost O(1) per union. **Edge cases.** No connections (answer `n`), everything connected (answer `1`), and one city.

### Problem 30: Subsets (medium)

**Statement.** Return every subset of a list of distinct integers (the power set), in any order.

**Example.** `[1, 2, 3]` returns eight subsets, from `[]` to `[1, 2, 3]`.

**Thinking.** For each element there are two choices: leave it out or take it. That gives `2^n` subsets, which is also the size of the output, so no algorithm can be faster. Write it as backtracking. At position `i` first explore "skip", then add the element and explore "take", then remove it again to restore the state. When `i` reaches the end, record a copy of the current path.

```python
def subsets(nums):
    out = []

    def go(i, path):
        if i == len(nums):
            out.append(path[:])             # record a copy
            return
        go(i + 1, path)                     # skip nums[i]
        path.append(nums[i])
        go(i + 1, path)                     # take nums[i]
        path.pop()                          # undo

    go(0, [])
    return out

print(subsets([1, 2, 3]))
# [[], [3], [2], [2, 3], [1], [1, 3], [1, 2], [1, 2, 3]]
print(subsets([]))          # [[]]
```

**Cost.** O(n times 2^n) time and output. **Edge cases.** An empty list returns `[[]]`. If duplicates are allowed, sort first and skip equal siblings.

### Problem 31: Permutations (medium)

**Statement.** Return every ordering of a list of distinct integers.

**Example.** `[1, 2, 3]` returns six permutations.

**Thinking.** Build the answer one position at a time. At each position try every number not yet used, mark it used, recurse, then unmark it. When the path has the full length, record it. The marking and unmarking is the heart of backtracking: you change state going down and restore it coming back, so the next sibling starts clean.

```python
def permutations(nums):
    out, path = [], []
    used = [False] * len(nums)

    def go():
        if len(path) == len(nums):
            out.append(path[:])
            return
        for i, x in enumerate(nums):
            if used[i]:
                continue
            used[i] = True
            path.append(x)
            go()
            path.pop()
            used[i] = False

    go()
    return out

print(permutations([1, 2, 3]))
# [[1, 2, 3], [1, 3, 2], [2, 1, 3], [2, 3, 1], [3, 1, 2], [3, 2, 1]]
print(len(permutations([1, 2, 3, 4])))    # 24
```

**Cost.** O(n times n!) time. **Edge cases.** One element, an empty list (returns `[[]]`), and duplicates (a different problem that needs a sorted list and a skip rule).

### Problem 32: Combination Sum (medium)

**Statement.** Given distinct positive integers `candidates` and a `target`, return every unique combination that sums to `target`. You may reuse a number any number of times.

**Example.** `[2, 3, 6, 7]`, `target = 7` returns `[[2, 2, 3], [7]]`.

**Thinking.** It is backtracking again, with two controls. First, to avoid the same combination in a different order (`[2, 3]` and `[3, 2]`), only ever pick from the current index onward. Second, because a number may be reused, recurse with the same index, not the next one. Sorting the candidates lets you stop the loop as soon as a candidate exceeds what remains, which prunes whole branches.

```python
def combination_sum(candidates, target):
    candidates = sorted(candidates)
    out = []

    def go(start, remain, path):
        if remain == 0:
            out.append(path[:])
            return
        for i in range(start, len(candidates)):
            c = candidates[i]
            if c > remain:
                break                       # sorted, so the rest are too big
            path.append(c)
            go(i, remain - c, path)         # i, not i + 1: reuse allowed
            path.pop()

    go(0, target, [])
    return out

print(combination_sum([2, 3, 6, 7], 7))    # [[2, 2, 3], [7]]
print(combination_sum([2, 3, 5], 8))       # [[2, 2, 2, 2], [2, 3, 3], [3, 5]]
print(combination_sum([2], 1))             # []
```

**Cost.** Exponential in the worst case, bounded by the number of valid combinations and the search tree. **Edge cases.** No combination exists (empty list), a target equal to one candidate, and a target of zero.

## Group I: constrained backtracking and the first dynamic programs

![Group I: generate parentheses, word search, house robber and longest increasing subsequence](/img/linux-prelims/py-hr-group-i.jpg)

*Figure: the flow and thinking model for problems 33 to 36.*

### Problem 33: Generate Parentheses (medium)

**Statement.** Given `n`, return all well-formed strings of `n` pairs of parentheses.

**Example.** `n = 3` returns `["((()))", "(()())", "(())()", "()(())", "()()()"]`.

**Thinking.** Generating all `2^(2n)` strings and filtering them is wasteful. Instead build only valid strings. You may add an opening bracket while fewer than `n` have been used. You may add a closing bracket only while there are more opens than closes, because otherwise the string could never become valid. Those two rules prune every bad branch, and every string that reaches length `2n` is valid.

```python
def generate_parentheses(n):
    out = []

    def go(s, opened, closed):
        if len(s) == 2 * n:
            out.append(s)
            return
        if opened < n:
            go(s + "(", opened + 1, closed)
        if closed < opened:
            go(s + ")", opened, closed + 1)

    go("", 0, 0)
    return out

print(generate_parentheses(3))
# ['((()))', '(()())', '(())()', '()(())', '()()()']
print(generate_parentheses(1))    # ['()']
```

**Cost.** The Catalan number of results, about `4^n / n^1.5`. **Edge cases.** `n = 1`, and `n = 0` returns one empty string.

### Problem 34: Word Search (medium)

**Statement.** Given a grid of letters and a word, return `True` if the word can be traced through adjacent cells (up, down, left, right) without using the same cell twice.

**Example.** Board `[["A","B","C","E"],["S","F","C","S"],["A","D","E","E"]]` contains `"ABCCED"` and does not contain `"ABCB"`.

**Thinking.** Try every cell as a starting point, then follow the word with depth-first search. At each step the current cell must match the next letter. To forbid reusing a cell, mark it (for example with `"#"`) before recursing and restore it afterwards, which is backtracking. Stop as soon as the whole word is matched. This is exponential in the worst case, but pruning on a mismatch keeps real inputs fast.

```python
def word_search(board, word):
    rows, cols = len(board), len(board[0])

    def dfs(r, c, i):
        if i == len(word):
            return True
        if not (0 <= r < rows and 0 <= c < cols) or board[r][c] != word[i]:
            return False
        keep, board[r][c] = board[r][c], "#"        # mark as used
        found = any(dfs(r + dy, c + dx, i + 1)
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        board[r][c] = keep                          # restore
        return found

    return any(dfs(r, c, 0) for r in range(rows) for c in range(cols))

board = [list("ABCE"), list("SFCS"), list("ADEE")]
print(word_search(board, "ABCCED"))    # True
print(word_search(board, "ABCB"))      # False
```

**Cost.** O(cells times 3^L) for word length `L`. **Edge cases.** A word longer than the grid, a one-cell grid, and restoring the cell on every return path.

### Problem 35: House Robber (medium)

**Statement.** Houses in a row hold money, and you cannot rob two adjacent houses. Return the most you can take.

**Example.** `[2, 7, 9, 3, 1]` returns `12` (houses 1, 3 and 5).

**Thinking.** At each house you choose: rob it, which adds its money to the best total up to two houses back, or skip it, which keeps the best total up to the previous house. So `best[i] = max(best[i-1], best[i-2] + nums[i])`. Only the last two values are ever needed, so two variables replace the whole table. This "choose take or skip" recurrence is the most common first dynamic program.

```python
def rob(nums):
    take = skip = 0          # best total ending with / without the last house
    for x in nums:
        take, skip = skip + x, max(take, skip)
    return max(take, skip)

print(rob([2, 7, 9, 3, 1]))    # 12
print(rob([1, 2, 3, 1]))       # 4
print(rob([]))                 # 0
```

**Cost.** O(n) time, O(1) space. **Edge cases.** An empty list, one house, and two houses (take the larger). The circular-street variant runs this twice, once without the first house and once without the last.

### Problem 36: Longest Increasing Subsequence (medium)

**Statement.** Return the length of the longest strictly increasing subsequence of `nums`. The elements need not be adjacent.

**Example.** `[10, 9, 2, 5, 3, 7, 101, 18]` returns `4` (for example `2, 3, 7, 18`).

**Thinking.** The standard dynamic program is `dp[i] = 1 + max(dp[j])` over earlier smaller values, which is O(n squared). A faster idea keeps `tails`, where `tails[k]` is the smallest possible last value of an increasing subsequence of length `k + 1`. This list is always sorted. For each number, binary search for its place. If it is bigger than everything, it extends the longest subsequence. Otherwise it replaces the first tail that is not smaller, which makes that length easier to extend later. The length of `tails` is the answer. Note that `tails` itself is not necessarily a valid subsequence.

```python
from bisect import bisect_left

def length_of_lis(nums):
    tails = []
    for x in nums:
        i = bisect_left(tails, x)           # first tail >= x
        if i == len(tails):
            tails.append(x)
        else:
            tails[i] = x
    return len(tails)

print(length_of_lis([10, 9, 2, 5, 3, 7, 101, 18]))   # 4
print(length_of_lis([0, 1, 0, 3, 2, 3]))             # 4
print(length_of_lis([7, 7, 7]))                      # 1
```

**Cost.** O(n log n) time, O(n) space. **Edge cases.** An empty list, all equal values (strictly increasing means the answer is `1`, so use `bisect_left`), and a fully decreasing list.

## Group J: two-sequence DP, knapsack and boundary search

![Group J: longest common subsequence, word break, partition subset sum and first-last position](/img/linux-prelims/py-hr-group-j.jpg)

*Figure: the flow and thinking model for problems 37 to 40. In the partition panel the last step (adding the second 5) also makes 10, 15, 21 and 22 reachable; the picture shows only the sums that matter for the target 11.*

### Problem 37: Longest Common Subsequence (medium)

**Statement.** Return the length of the longest subsequence common to strings `a` and `b`.

**Example.** `"abcde"` and `"ace"` returns `3` (`"ace"`).

**Thinking.** Let `dp[i][j]` be the answer for the first `i` characters of `a` and the first `j` of `b`. If the last characters match, they extend the best of the shorter prefixes, so `dp[i][j] = dp[i-1][j-1] + 1`. If they do not match, drop one character from either string and take the better result, so `dp[i][j] = max(dp[i-1][j], dp[i][j-1])`. The brute force of trying all subsequences is exponential, and this table removes the repeated sub-problems.

```python
def lcs_length(a, b):
    dp = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
            else:
                dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])
    return dp[-1][-1]

print(lcs_length("abcde", "ace"))    # 3
print(lcs_length("abc", "def"))      # 0
```

**Cost.** O(len(a) times len(b)) time and space (two rows reduce the space). **Edge cases.** An empty string (answer `0`) and identical strings. Edit distance, the harder problem in the infra set, uses the same table shape.

### Problem 38: Word Break (medium)

**Statement.** Given a string `s` and a list of words, return `True` if `s` can be split into a sequence of dictionary words (words may be reused).

**Example.** `"leetcode"` with `["leet", "code"]` returns `True`. `"catsandog"` with `["cats", "dog", "sand", "and", "cat"]` returns `False`.

**Thinking.** Trying every split recursively repeats the same suffixes many times. Define `ok[i]` as "the first `i` characters can be split". It is true at `0` (the empty prefix). `ok[i]` is true if some earlier `j` has `ok[j]` true and `s[j:i]` is a word. Fill from left to right, and the answer is `ok[len(s)]`. Put the words in a set so each membership check is O(1) on average.

```python
def word_break(s, words):
    words = set(words)
    ok = [True] + [False] * len(s)
    for i in range(1, len(s) + 1):
        for j in range(i):
            if ok[j] and s[j:i] in words:
                ok[i] = True
                break
    return ok[-1]

print(word_break("leetcode", ["leet", "code"]))                          # True
print(word_break("catsandog", ["cats", "dog", "sand", "and", "cat"]))    # False
print(word_break("", ["a"]))                                             # True
```

**Cost.** O(n squared) checks, each a slice, so O(n cubed) in the worst case for long strings. **Edge cases.** An empty string, a word that is a prefix of another (`"a"` and `"aa"`), and reuse of words.

### Problem 39: Partition Equal Subset Sum (medium)

**Statement.** Return `True` if `nums` can be split into two subsets with equal sums.

**Example.** `[1, 5, 11, 5]` returns `True` (`[1, 5, 5]` and `[11]`). `[1, 2, 3, 5]` returns `False`.

**Thinking.** If the total is odd, the answer is no. Otherwise the problem becomes "can some subset reach `total / 2`?", which is the 0/1 knapsack idea. Keep the set of sums you can reach. For each number, every old reachable sum also yields that sum plus the number. A compact trick stores the reachable sums as the bits of one integer. Shifting left by `x` adds `x` to every reachable sum at once, and OR keeps the old ones.

```python
def can_partition(nums):
    total = sum(nums)
    if total % 2:
        return False
    half = total // 2
    bits = 1                                # bit s is set when sum s is reachable
    for x in nums:
        bits |= bits << x
    return bool(bits >> half & 1)

print(can_partition([1, 5, 11, 5]))    # True
print(can_partition([1, 2, 3, 5]))     # False
print(can_partition([]))               # True
```

**Cost.** O(n times total) bit work, O(total) space. **Edge cases.** An odd total, a single element, and an empty list. Using a normal `set` of sums works too, and is easier to explain.

### Problem 40: Find First and Last Position of an Element (medium)

**Statement.** `nums` is sorted. Return `[first, last]`, the first and last index of `target`, or `[-1, -1]` if it is absent. It must run in O(log n).

**Example.** `[5, 7, 7, 8, 8, 10]`, target `8` returns `[3, 4]`.

**Thinking.** O(log n) on a sorted list means binary search, but a plain search finds any one match, not the boundaries. You need two searches. `bisect_left` returns the first index where `target` could go, which is the first occurrence if it exists. `bisect_right` returns the index just after the last occurrence. So the last index is `bisect_right - 1`. Check that the value really is there before trusting the left boundary.

```python
from bisect import bisect_left, bisect_right

def search_range(nums, target):
    lo = bisect_left(nums, target)
    if lo == len(nums) or nums[lo] != target:
        return [-1, -1]
    return [lo, bisect_right(nums, target) - 1]

print(search_range([5, 7, 7, 8, 8, 10], 8))    # [3, 4]
print(search_range([5, 7, 7, 8, 8, 10], 6))    # [-1, -1]
print(search_range([], 0))                     # [-1, -1]
```

**Cost.** O(log n) time, O(1) space. **Edge cases.** An empty list, a target below or above every value, and a single occurrence (both indexes equal). This "find the boundary" idea is also how you solve "slowest rate that finishes in time" in the infra set.

![Pattern recap 2: backtracking, monotonic stack, Dijkstra, union-find, trees and DP](/img/linux-prelims/py-hr-patterns-recap-2.jpg)

*Figure: the second recap, covering the patterns added in problems 13 to 40.*

### Second pattern picker

| If the statement says | Reach for | Typical cost |
| --- | --- | --- |
| "find triples or pairs that sum to a value", sorted input | sort plus two pointers | O(n squared) or O(n) |
| "widest or best pair of positions" | two pointers moving the weaker side | O(n) |
| "longest palindrome", "mirror" | expand around each centre | O(n squared) |
| "consecutive values", "unsorted, no sort allowed" | set, count only from run starts | O(n) |
| "best contiguous sum" | Kadane (extend or restart) | O(n) |
| "fixed-size window equals a pattern" | sliding window with counters | O(n) |
| "next greater or smaller element" | monotonic stack | O(n) |
| "O(1) minimum or maximum on a stack" | store the running minimum with each item | O(1) per op |
| "k-th largest", "top k" | heap of size k | O(n log k) |
| "from the end of a list", "middle of a list" | fast and slow pointers, dummy head | O(n) |
| "level by level" | BFS with a level-size loop | O(n) |
| "valid BST", "every ancestor" | pass a lower and upper bound down | O(n) |
| "ancestor", "paths in a tree" | recursion returning information upward | O(n) |
| "spreads from many sources" | multi-source BFS | O(rows times cols) |
| "shortest sequence of one-step changes" | BFS over wildcard buckets | O(n times L squared) |
| "shortest weighted path" | Dijkstra with a heap | O(E log V) |
| "groups that merge", "connected components" | union-find | almost O(1) per op |
| "all subsets, orderings, combinations" | backtracking: choose, explore, undo | exponential |
| "take or skip", "no two adjacent" | one-dimensional DP | O(n) |
| "subsequence of two strings" | two-dimensional DP table | O(n times m) |
| "can the target be reached from parts" | subset-sum DP or bitset | O(n times total) |
| "first or last position in sorted data" | bisect left and right | O(log n) |


### Common mistakes across all forty

- Writing code before stating the brute force. The brute force is your safety net and your starting example.
- Forgetting the empty input, the single element and the all-duplicates input.
- Using a sliding window when the values can be negative (problem 7).
- Marking a node visited when you pop it instead of when you push it (problems 10 and 11).
- Trusting greedy where the problem needs dynamic programming (problem 12).
- Mutating the input list when the caller did not expect it. Sort a copy if you are unsure.
- Quoting a complexity without saying what `n` is.
- Skipping duplicates incorrectly in 3Sum, subsets and combination problems (problems 13, 30, 32).
- Starting Kadane from `0` instead of the first element, which breaks all-negative input (problem 17).
- Checking a BST only against the parent instead of every ancestor (problem 24).
- Forgetting to undo a choice in backtracking: the `pop`, the `used` flag, the restored grid cell (problems 31, 34).
- Using BFS on a weighted graph where Dijkstra is needed (problem 28).

### Summary

- One routine beats cleverness: restate, examples, brute force, repeated work, pattern, code, cost.
- Most speed-ups remove repeated work: a dictionary replaces a search, a prefix sum replaces a re-sum, a window replaces a re-scan, a table replaces a re-computation.
- Sorting first is often the cheapest way to make a hard problem simple.
- Graph words (connected, before, shortest steps) mean BFS, DFS or topological order.
- "Fewest" or "number of ways" with repeating sub-problems means dynamic programming.
- Two pointers need sorted data or a monotonic rule for which side to move.
- "Next greater element" is a monotonic stack. "Top k" is a heap of size k.
- "All subsets, orderings or combinations" is backtracking: choose, explore, undo.
- Weighted shortest path is Dijkstra, unweighted is BFS, groups that merge are union-find.
- Two-sequence questions (common subsequence, word break, knapsack) fill a table from smaller prefixes.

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
11. Why does 3Sum sort first, and where exactly are duplicates skipped?
12. Why do you move the shorter side in Container With Most Water?
13. What does each pass of Kadane's algorithm decide, and why initialise from the first element?
14. Why is a monotonic stack linear even though it has a loop inside a loop?
15. Why must the BST check carry a lower and an upper bound?
16. When is BFS correct for shortest path, and when do you need Dijkstra?
17. What are the two moves of backtracking, and what goes wrong if you forget the undo?
18. Write the recurrence for the longest common subsequence and explain each branch.
19. Why does `bisect_left` plus `bisect_right` give the first and last position?
20. For each of the 40 problems, say the pattern name and the cost before looking at the solution.
