---
id: "ph-n20-05"
title: "The coding round: patterns and complexity"
sidebar_label: "5. The coding round"
sidebar_position: 5
description: "What to expect in the coding round, algorithm patterns for SRE-flavoured problems, and complexity."
---

# The coding round: patterns and complexity

## 20.8 The coding round: what to expect and how to perform

![The coding round cheat sheet: five-step routine, time budget, Big-O, patterns, stuck checklist](/img/linux-prelims/nb-208-coding-round.jpg)

*Figure: The coding round: the five-step routine, a 45-minute budget, Big-O guide, pattern cheat sheet and what to do when stuck.*

### What the interviewer is testing

You get a problem statement and an empty editor. The interviewer says: "Take your time, talk me through it." Picture the first few seconds. Your hands want to start typing, and your mind wants to find the trick that makes the problem easy. Nothing is hidden about the format, but a lot is hidden inside it. This chapter serves the coding part of the first technical interview. Nebius's interview page says the technical interviews include "at least one practical coding / algorithms / data-structures task". That is the plan's wording, taken from the official page.

The same page says you must write working, testable code in a language of your choice, with Python or Go named as examples. It lists classical algorithms and data structures as the topic. It also lists the behaviours that are graded. You should say your thinking aloud, ask for hints, review your code for errors before you submit, offer alternatives, and adapt when the parameters change. Read that list as a description of a good colleague. The interviewer is checking how you work as much as what you produce.

Candidate reports are anecdotes, and they vary. One candidate reported two LeetCode easy or medium problems in one hour. A secondary source reported medium to hard problems, sometimes in a plain editor and without running the code. A report from a Senior SRE software-engineer interview mentions a string compression question. Nebius has not published its problem list. So prepare for the harder version and treat an easy round as a gift. Preparing for the harder version also makes the easier one feel calm.

A realistic question in the interviewer's voice: "Given a stream of request logs, return the k endpoints with the most errors. Write it so I can run it, and tell me what changes if the logs no longer fit in memory."

### The core ideas

#### 1. The coding round grades a process, and the code is only the last step

Picture two candidates. One goes silent for six minutes and types a correct solution. The other talks for six minutes, asks two questions, writes a slower solution, and fixes a bug before the interviewer sees it. The second candidate usually scores higher, because the interviewer cannot grade thinking they never heard. The interviewer sees a finished program from the first candidate and a working conversation from the second, and only the conversation gives them evidence about the next problem.

What the interviewer hears in those six minutes matters as much as what they see on the screen. Silence leaves them guessing whether you are stuck, lost or bored. Narration tells them where your thinking is, and that makes every later decision easier for them to score fairly.

Nebius states what it wants: say your reasoning aloud, ask for hints, review the code before submitting, offer alternatives and adapt if parameters change. That is a list of behaviours, not a list of algorithms. Each behaviour is cheap to practise, and each one is visible to the interviewer. A candidate who does all five and writes a slightly clumsy solution beats one who writes an elegant solution in silence. Treat the five behaviours as the rubric, and the algorithm as the material you work with.

A useful way to check yourself is to ask which of the five you did in the last few minutes. If the honest answer is only the code, you have a clear next move, which is to say the next decision out loud before you type it.

As an SRE you already do this in incidents. You state a hypothesis, test it, and say what you ruled out. The Systems Performance book, chapter 2, calls the weak alternative the streetlight anti-method. You try the tool you already know, not the one the problem needs. In a coding round the same trap is reaching for the first pattern you remember. A quick self-check helps. Ask yourself whether the pattern is the one the problem needs or the one your hands know. **Treat the interview as a short incident: state the problem, form a hypothesis, test it, and narrate.**

#### 2. The 60-minute structure

An hour with one or two problems leaves little slack. If there are two problems, you have about 25 minutes each plus a buffer. If there is one problem, the interviewer will probably add a follow-up. Use the same seven steps every time, so you never wonder what to do next. A fixed sequence also gives you something to glance at when your mind goes blank, which happens to almost everyone once or twice in a round.

Clarify means asking about input size, input type, duplicates, empty input, and what to return when there is no answer. Think of it as the questions a careful engineer asks before opening a ticket. Examples means writing two small cases and one edge case on the screen, with the expected output. Brute force means saying the obvious solution and its cost, even if you will not code it. Optimise means asking what the brute force repeats, then removing that repetition with a hash map, a sort, a heap or a window.

For a log problem, a clarifying question might be whether lines are guaranteed to have all fields, or whether a missing status means a failure or just bad data. Those answers change the parser, so asking them first is cheaper than rewriting the parser later.

Code, test and complexity come last. The times above are my planning figures for a 25-minute problem, not Nebius requirements. If you spend 15 minutes before the first line of code, you will be rushed. If you spend none, you will rewrite. The time you put into the first three steps is the time that keeps the coding step short. **Say the brute force out loud before you try to be clever, because it proves you can solve the problem and gives you a baseline to improve.**

#### 3. Clarify and use examples as a specification

An interviewer says: "Compress a string." That is not a specification yet. Does "aabcccccaaa" become "a2b1c5a3" or "a2bc5a3"? What if the result is longer than the input? Is the input only lowercase letters? These questions are not stalling. They are the work. The string compression question reported by one candidate has at least three valid readings, and each one gives a different function, so a candidate who codes the first reading they imagine may solve a problem nobody asked for.

Ask three kinds of question. Ask about the input: size, type, range, sorted or not, duplicates, can it be empty. Ask about the output: what to return when nothing matches, whether order matters, whether ties need a rule. Ask about the environment: does it fit in memory, is it called once or many times, can I use the standard library. Each answer changes which solution is acceptable, so each question earns its place.

Then write the examples as the interviewer's contract. In the harness later in this chapter, an example is a pair of arguments and expected value, so your examples become tests with no extra typing. If you wrote "aaa goes to a3" and "abc stays abc", you have also settled the rule for results that are not shorter. **State your assumptions as examples, and let the interviewer correct them in the first three minutes instead of the last three.**

#### 4. How to think aloud without rambling

Thinking aloud is a skill with a shape. Use short, structured sentences with a fixed vocabulary. "My first idea is a double loop, which is quadratic. The repeated work is looking up a complement, so a dictionary should make that constant time. I will check with the example." That takes a few seconds to say, and it gives the interviewer three things to react to: the idea, the cost and the check. Practise the shape until it comes out without effort.

Here is the same skill applied to a top-k question. You might say, "I need the three endpoints with the most errors. The brute force is to count everything and sort, which is fine for small logs. What repeats is the sort over all keys, and I only need the top three, so a heap of size three should do." Each sentence gives the interviewer one thing to check, and none of them requires a keystroke.

Avoid two failure modes. The first is silence. The second is narrating every keystroke, which buries the useful parts under noise. Speak at decisions: choosing a structure, choosing a loop bound, handling an edge case. While you type routine lines such as a loop header, silence is fine. A useful test is to ask whether the interviewer could learn something from your next sentence. If yes, say it. If not, keep typing.

Use these sentence starters until they feel natural. "The input could be..." for clarifying. "The brute force is..., which costs..." for the baseline. "What repeats here is..." for optimising. "I will name this because..." for code. "Let me trace the example." for testing. "If the input no longer fits in memory, then..." for follow-ups. Having the starters ready means you spend your attention on the problem, not on the sentence.

Try saying the starters aloud while you cook or walk. The goal is to make them sound like your own words, so that in the round they come out without a search.

**Narrate decisions, not keystrokes.**

#### 5. Recovering when you are stuck

Every candidate gets stuck, including people who have done this many times. The interviewer is watching what you do next, and that is the part that counts. Nebius's page tells you to ask for hints, which means asking is expected and not a failure. A good request is specific: "I have the sliding window idea but I am not sure when to move the left pointer. Can you confirm the window must contain no repeats?" A vague request like "I am stuck" gives the interviewer very little to work with.

It also helps to say what you already know before you ask. "I know the counting part, and I am stuck on the tie rule" is a request the interviewer can answer in one line. It shows you have done the work and only need a nudge on one point.

Use a fixed checklist when your mind goes blank. First, go back to your smallest example and trace it by hand, writing the state of each variable. Second, say the brute force and its cost, then ask what it recomputes. Third, ask whether sorting the input or using a hash map removes the repeated work. Fourth, solve a smaller version: a shorter input, one fewer constraint. Fifth, ask for a hint, saying what you tried. Each step is small enough to do under pressure.

The checklist works because each step produces something you can see on the screen. A traced example gives you values to read, a smaller input gives you a shorter problem, and a named brute force gives you a sentence to build on. Your mind may stay blank, but the screen still gives you something to work from.

If time is nearly gone, deliver something correct and say what is missing. A working brute force with a clear statement of "this is quadratic, and here is the improvement I would make" scores better than half a clever solution that does not run. Switching to the brute force is not giving up. It is the same decision you make in an incident when you roll back instead of debugging live. A rollback buys time, and so does a correct slow answer.

A useful sentence to have ready is "I have a correct version of the slow approach, and this is the change I would make next." It tells the interviewer that the solution is real, and that you know where the next gain would come from.

**When stuck, shrink the example, never the silence.**

#### 6. Writing code that runs first time in a plain editor

A secondary source says some rounds use a plain editor and do not let you run the code. Assume the worst. Picture a shared document with no run button, and an interviewer watching you type. In that case the main danger is not the algorithm. It is a typo, an off-by-one error, or a variable that was never defined. The defence is writing in a style that is easy to read back, because you will be reading it back in your head.

Picture a dull but common case. You have a function half written, and the typo in its first line stops the whole thing from running. In a round like that, reading your own code slowly and naming each variable is worth more than a clever idea you cannot check.

Four habits do most of the work. Use names that say what the thing is: `last_seen`, not `d`; `run_len`, not `c`. Write small functions, each doing one job, so you can test them in your head. Prefer a plain loop over a clever one-liner, because a loop can be traced line by line. Handle the empty input first, with an early return, because that is where most bugs live. None of these habits is advanced. They are what makes code readable under pressure.

Avoid tricks you cannot explain. A nested comprehension with a conditional and two function calls will take you longer to check than three plain lines. Avoid reusing one variable for two meanings, because the second meaning quietly breaks the first. Avoid mutating the input unless the interviewer asks for it. Also write the function signature and a one-line docstring first, because the docstring is a written contract you can test against.

A practical test is to read each line of your code aloud and say what it does in plain words. If a line needs a pause, rewrite it into two lines. Plain lines are easier to check and easier for the interviewer to follow.

Here is the string compression function from the practice code. Read it as a model of the style: one pass, named state, early return for empty input, and a documented assumption. Notice that the docstring states the example and the open question together, so a reader sees both at once.

Read the function in order. The first two lines handle the empty input and return early. The loop walks the string once, keeping the current character and a count. The line after the loop closes the last run, which is the line most candidates forget. The final line compares the packed form with the original, so the function never returns something longer than it received.

```python
def compress(s):
    """'aabcccccaaa' -> 'a2b1c5a3'. Return s if the result is not shorter.

    Ask first: should a single letter keep its '1'? Here it does.
    """
    if not s:
        return s
    parts = []
    run_char, run_len = s[0], 1
    for ch in s[1:]:
        if ch == run_char:
            run_len += 1
        else:
            parts.append(run_char + str(run_len))
            run_char, run_len = ch, 1
    parts.append(run_char + str(run_len))
    packed = "".join(parts)
    return packed if len(packed) < len(s) else s
```

The line after the loop is the classic bug. The last run is never closed inside the loop, so you must append it after. Many first attempts forget this, and the output looks almost right, which makes the bug harder to find. Building a list and joining at the end also matters. Python strings cannot change, so repeated `+=` can copy the string each time. The Python 3.12 FAQ says the total cost of concatenating many strings is quadratic in the total length in the general case, and recommends a list and `str.join`. CPython sometimes grows a plain local variable in place, so the slowdown does not always show. In a test on 2026-11-09, 200,000 appends took 0.007 s in a plain local loop but about 0.37 s once a second name referred to the string. The list and join version took 0.0035 s. Do not rely on the in-place shortcut in an interview.

**Write the plain version, trace it once, and only then consider whether it needs to be shorter.**

#### 7. Testing by hand with edge-case checklists

The interviewer asked you to "review code for errors before submitting", in the official page's words. Do it in a fixed order, so the review does not depend on your mood. Trace the example you wrote at the start. Then trace the smallest input. Then trace one input that hits the special branch, such as a repeat at the end of the string. Say the values of the variables as you go, because a spoken value is easier for the interviewer to follow than a silent check.

An edge-case checklist saves you from inventing cases under pressure. Keep one per input type and run through it every time. The idea is that the same kinds of input cause the same kinds of bug, so a list of those inputs catches most of them. The practice code stores them in `EDGE_CHECKLISTS`.

| Input type | Probes to try |
|---|---|
| String | empty, one character, two equal characters, all same, mixed case, spaces |
| List | empty, one item, duplicates, all equal, negatives, already sorted, reverse sorted |
| Two lists | both empty, one empty, same length, different lengths |
| Intervals | empty, one, touching ends, one inside another, out of order |
| Number | 0, 1, -1, a very large value, a float such as 0.1 + 0.2 |

For anything with state, add three more probes: first call, repeat call, and call after reset. For anything with a window, probe a window larger than the input. For anything with a limit, probe exactly the limit, one under and one over.

Two further techniques help. A **stress test** compares your fast solution with an obvious slow one on many small random inputs. You can run it only when code runs, but it catches the bugs that hand tracing misses, so use it in your practice. The other technique is to deep-copy the input before each call, so that a function that changes its input cannot hide a bug in the next case. Both are in the harness below.

**Run the checklist for the input type before you say "I think it works".**

#### 8. A reusable harness for practice

Practice should feel like the interview. This harness is small enough to retype from memory in a plain editor. It takes a function and a list of cases, runs each case on a deep copy of the arguments, catches exceptions, compares in exact, unordered or tolerance mode, and prints a line per case with the time. `stress` compares a fast and a brute solution on random inputs. Read the code once for the shape, then close it and type it yourself.

```python
# code/part20/c08_check.py
"""A tiny testing harness for the coding round (chapter 20.8).

Paste the part you need into a plain editor. It uses only the standard library.
"""
import copy
import math
import random
import time

def _same(got, want, unordered, tol):
    if unordered:
        try:
            got, want = sorted(got), sorted(want)
        except TypeError:
            pass
    if tol is not None and isinstance(got, float) and isinstance(want, float):
        return math.isclose(got, want, rel_tol=tol, abs_tol=tol)
    return got == want

def check(fn, cases, unordered=False, tol=None, verbose=True):
    """Run fn on (args, expected) pairs. Return the list of failures.

    Each call gets a deep copy of args, so a function that changes its
    input cannot hide a bug in the next case. An exception counts as a failure.
    """
    failures = []
    for i, (args, want) in enumerate(cases):
        if not isinstance(args, tuple):
            args = (args,)
        start = time.perf_counter()
        try:
            got = fn(*copy.deepcopy(args))
        except Exception as exc:  # report, do not stop
            got = "raised %s: %s" % (type(exc).__name__, exc)
            ok = False
        else:
            ok = _same(got, want, unordered, tol)
        ms = (time.perf_counter() - start) * 1000
        if verbose:
            print("%-4s case %d args=%r got=%r want=%r (%.2f ms)"
                  % ("ok" if ok else "FAIL", i, args, got, want, ms))
        if not ok:
            failures.append((i, args, got, want))
    if verbose:
        print("%d of %d passed" % (len(cases) - len(failures), len(cases)))
    return failures

def stress(fast, brute, make_input, runs=300, seed=0):
    """Compare a fast solution with a slow obvious one on random small input.

    Returns the first input where they differ, or None.
    """
    rng = random.Random(seed)
    for _ in range(runs):
        args = make_input(rng)
        if fast(*copy.deepcopy(args)) != brute(*copy.deepcopy(args)):
            return args
    return None
```

Use it like this. Each case is a pair of arguments and the expected result. Pass a tuple for several arguments. The call below checks three cases at once, including the empty string, which is the one most candidates forget.

```python
from c08_check import check
from c08_edge_cases import compress

check(compress, [("", ""), ("aaa", "a3"), ("abc", "abc")])
```

The file `code/part20/c08_edge_cases.py` holds six solved problems with the checklists as a dictionary. Its tests in `test_c08_edge_cases.py` run each function against its edge cases. Reading the tests is the fastest way to see what a good checklist looks like, because each test is a probe you can copy into your own practice. The functions are `compress`, `two_sum`, `top_k_frequent`, `merge_intervals`, `valid_brackets` and `longest_unique_window`. Their patterns, such as windows and heaps, are taught in c20-09 and the larger set of problems is in c20-11.

The tests in `test_c08_check.py` check the harness itself, including the case where a function mutates its input and the case where a faulty fast solution is caught by `stress`. A harness you do not trust is worse than none, because a silent bug in the checker gives you false confidence in your solutions.

**Retype the harness once a week until you can write it in five minutes.**

#### 9. Python tools that save time

You are strong in Python, so the point here is to know exact behaviours, because the interviewer will ask "what does that return?" Every result below was produced by running `code/part20/c08_stdlib_tour.py` under Python 3.12.7 on 2026-11-09. The Fluent Python book, chapter 3, says that dict keeps insertion order since Python 3.6, which matters later. A tool you know by name is not enough. You need to know what it returns on the edge cases.

| Tool | Exact behaviour verified |
|---|---|
| `Counter("abracadabra").most_common(2)` | `[('a', 5), ('b', 2)]` |
| `Counter()["z"]` for a missing key | `0`, and the key is not added |
| `Counter("ab") + Counter("bc")` | `Counter({'b': 2, 'a': 1, 'c': 1})` |
| `defaultdict(list)` after only reading `d["missing"]` | the key now exists with `[]` |
| `deque([1,2,3], maxlen=3)` then `append(4)` then `appendleft(0)` | `[0, 2, 3]`, items fall off the other end |
| `heapq.heapify` then `heappop` on `[5,1,4]` | pops `1`, so it is a min-heap |
| `heapq.nlargest(2, [5,1,4,9])` | `[9, 5]` |
| `bisect_left` and `bisect_right` for 2 in `[1,2,2,2,5]` | `1` and `4` |
| `bisect_left` for 3 in the same list | `4`, the insertion point |
| `accumulate([1,2,3,4])` | `[1, 3, 6, 10]` |
| `pairwise("abcd")` | `[('a','b'), ('b','c'), ('c','d')]` |
| `groupby("aabbbc")` run lengths | `[('a',2), ('b',3), ('c',1)]` |
| `len(list(product("ab", repeat=3)))` | `8` |
| `fib(30)` with `lru_cache`, then `cache_info().misses` | `832040` and `31` |
| `statistics.median([1,2,3,4])` | `2.5` |
| `statistics.quantiles([1,2,3,4,100], n=4)` | `[1.5, 3.0, 52.0]` |
| `statistics.mean([1,2,3,4,100])` against `median` | `22` against `3` |

Several of these are answers to follow-up questions. A max-heap does not exist in `heapq`, so negate the values on the way in and out. `bisect_left` finds the first position where you could insert and keep order, so it is the lower bound. `groupby` only groups neighbouring equal keys, so you must sort first, as the pitfalls below show. `pairwise` needs Python 3.10 or newer. When an interviewer asks about one of these, you can answer from memory instead of guessing.

A dataclass with `order=True` compares fields in order, and `field(compare=False)` removes a field from comparison. In the tour, `Job(1, "x") == Job(1, "y")` is `True` for that reason. This is useful for putting jobs on a heap. A regular expression with named groups gives readable log parsing, and the tour parses `10.0.0.7 - GET /v1/chat 503 12ms` into the address, status and latency. The mean of 22 against the median of 3 is the one-line reason that SREs quote percentiles and not averages.

The Learning Python book, chapter 16 onwards, and Fluent Python give the language-level background. The handbook's own Python chapters cover it in depth: idiomatic Python, the data model, comprehensions and generators and functions, scopes and arguments. Do not re-read them for the round. Use them to fill the gaps the harness shows you, and only the gaps.

**Know the five or six tools by exact behaviour, and say which one you chose and why.**

#### 10. Go equivalents, briefly

Nebius names Go as an acceptable language. If you are weaker in Go than Python, use Python, because the interview grades problem solving and not language choice. If you do use Go, know that it has no built-in counter, no heap function and no ordered-set type. The standard library gives you `map`, `container/heap`, `sort.Slice`, `sort.SliceStable` and `sort.SearchInts`. Each of these needs a small adjustment from what you know in Python, and the adjustments are the part to practise.

The file below was run with Go 1.23.2. `go vet` and `go test` both passed. The Go test file has to end in `_test.go`, which is why it does not follow the `test_c08_` prefix. Read the file for the shape of each helper. The comments say which Python tool each Go function stands in for.

```go
# code/part20/c08_go/c08_toolkit.go
// code/part20/c08_go/c08_toolkit.go
// Go equivalents of the Python toolkit in chapter 20.8.
package c08toolkit

import (
	"container/heap"
	"sort"
)

// Count is Counter: a map with a zero default for missing keys.
func Count(s string) map[rune]int {
	m := map[rune]int{}
	for _, r := range s {
		m[r]++
	}
	return m
}

// intHeap is a min-heap of ints, the shape heapq gives you for free in Python.
type intHeap []int

func (h intHeap) Len() int           { return len(h) }
func (h intHeap) Less(i, j int) bool { return h[i] < h[j] }
func (h intHeap) Swap(i, j int)      { h[i], h[j] = h[j], h[i] }
func (h *intHeap) Push(x any)        { *h = append(*h, x.(int)) }
func (h *intHeap) Pop() any {
	old := *h
	n := len(old)
	x := old[n-1]
	*h = old[:n-1]
	return x
}

// TopK returns the k largest values, largest first, using a size-k min-heap.
func TopK(nums []int, k int) []int {
	h := &intHeap{}
	for _, v := range nums {
		heap.Push(h, v)
		if h.Len() > k {
			heap.Pop(h)
		}
	}
	out := make([]int, h.Len())
	for i := len(out) - 1; i >= 0; i-- {
		out[i] = heap.Pop(h).(int)
	}
	return out
}

// LowerBound is bisect_left: first index whose value is >= x.
func LowerBound(a []int, x int) int { return sort.SearchInts(a, x) }

// Pair is a row used to show that SliceStable keeps equal keys in input order.
type Pair struct {
	Name string
	Rank int
}

func SortByRank(p []Pair) []Pair {
	out := append([]Pair(nil), p...)
	sort.SliceStable(out, func(i, j int) bool { return out[i].Rank < out[j].Rank })
	return out
}

// MergeIntervals merges closed intervals; touching intervals merge.
func MergeIntervals(in [][2]int) [][2]int {
	a := append([][2]int(nil), in...)
	sort.Slice(a, func(i, j int) bool { return a[i][0] < a[j][0] })
	var out [][2]int
	for _, iv := range a {
		if n := len(out); n > 0 && iv[0] <= out[n-1][1] {
			if iv[1] > out[n-1][1] {
				out[n-1][1] = iv[1]
			}
		} else {
			out = append(out, iv)
		}
	}
	return out
}
```

The differences to remember are these. A missing map key returns the zero value, so `m[r]++` works without a default dictionary. A heap needs five methods because it is an interface, and that surprises people who expect a single call. `sort.Slice` is not stable, so use `sort.SliceStable` if equal keys must keep their order. A string is a byte sequence, and ranging over it yields runes. This costs a candidate who treats a string as an array of characters, because the characters and the bytes do not always line up.

**Pick the language you can write without looking things up, and say why.**

#### 11. Pitfalls that cost points

These are the errors that wreck a correct idea. All of them are in `code/part20/c08_pitfalls.py`, with tests. The outputs below were run on Python 3.12.7. Each one is small, and each one has cost someone a round, so they are worth a slow read now.

A mutable default is shared between calls. Picture a function that collects items into a list, where the list is the default argument. The first call fills it, and the second call sees the first call's items too. Fluent Python, chapter 6, shows it with a bus class and says the fix is `None` as the default. Learning Python, chapter 18, warns the same way. Calling `append_bad(1)` and then `append_bad(2)` returns the same list object both times, holding `[1, 2]`. The good version, which creates the list inside the function, returns `[1]` then `[2]`.

Integer division differs from float division. Python gives `7 / 2` as `3.5` and `7 // 2` as `3`. Floor division rounds toward minus infinity, so `-7 // 2` is `-4`, and `-7 % 3` is `2`. This matters in binary search midpoints and in modular arithmetic on negative numbers. A midpoint calculation that works for positive numbers can quietly go wrong when the range is shifted below zero.

Multiplying a list copies references. The grid `[[0] * 2] * 2` holds the same row twice, so setting one cell changes both rows: `[[1, 0], [1, 0]]`. Build the grid with a comprehension instead, and each row is separate, which gives `[[1, 0], [0, 0]]`. The bug is easy to miss in a plain editor, because the code looks tidy and the output looks almost right.

Slicing makes a copy. `data[1:4]` is a new list, and changing it does not change `data`. On a list of one million items, `a[1:]` takes about 2.7 ms on a Mac. So a loop that slices on every step, such as `s[1:]` in a recursion, turns a linear algorithm into a quadratic one. Pass indexes instead. Similarly `list.pop(0)` moves every other item. On a 100,000-item list, `pop(0)` with `append` costs about 14 microseconds, against about 0.05 for a `deque` doing `popleft` and `append`. These are single measurements on one machine, so trust the ratio and not the digits. Systems Performance, chapter 2, gives a time-scale table that is the right mental model: a copy goes through memory, so cost scales with size.

A good mental model is to think of a slice as a photocopy. Copying a short page is quick, and copying a long book every time you need one line is slow. The loop that slices at each step is the one that keeps photocopying the book.

The recursion limit is 1000 by default. `sys.getrecursionlimit()` returned `1000`, and recursing 5000 deep raised `RecursionError`. For a depth that large, write the loop or use an explicit stack. Raising the limit is a risky answer. The Python 3.12 documentation for `sys.setrecursionlimit` says a too-high limit can lead to a crash, because the limit exists to protect the C stack. In my test on Python 3.12.7, a pure Python function recursed 5,000,000 deep after raising the limit without crashing, so the risk depends on the version and on recursion through C code. Treat the crash as a documented risk and not as something you can reproduce on demand.

The safest answer in an interview is to rewrite the recursion as a loop or an explicit stack, and to say why. Raising the limit is the answer to avoid, because it moves the failure point rather than removing it.

Dictionary order is insertion order, and Fluent Python, chapter 3, confirms it. In the run, adding `z` then `a` gave the key list `['z', 'a']`. Two dicts with the same items but different insertion order still compare equal. So you can rely on order for output, but not for equality. Keep the two ideas separate when you answer, because mixing them up is a common slip.

This also helps with output that must look stable. If you print counts from a dict, the insertion order is predictable, and that predictability is what makes a test easy to write. Do not build your correctness on it when a sort gives you a rule you can state.

Sorting is stable. Sorting `[("b",1),("a",1),("c",0)]` by the second field gave `[('c',0),('b',1),('a',1)]`, and the two items with rank 1 kept their input order. A stable sort keeps the original order of equal keys, which matters when you sort by one field after another. In Go, use `SliceStable` for the same promise.

Floats do not compare exactly. `0.1 + 0.2 == 0.3` is `False` and `math.isclose(0.1 + 0.2, 0.3)` is `True`. The reason is that binary floating point cannot store 0.1 or 0.2 exactly, so the sum drifts a little. Use integers for money and counts, and use a tolerance for measurements.

A tolerance is a rule you choose, not a fact about the data. State the tolerance you used, and say why it fits the measurement. An interviewer who asks about money will expect integers, because cents can be stored exactly.

Changing a list while looping over it skips items. Removing the even numbers from `[2, 4, 6, 8]` inside a `for` loop left `[4, 8]`. The loop moves forward while the list shrinks under it, so it steps over the item that slid into the gap. Build a new list, or loop over a copy.

`itertools.groupby` groups only neighbours. Running it on the unsorted string "aabaa" gave `[('a', 2), ('b', 1), ('a', 2)]`, so `a` appears twice. Sort first, or use a `Counter`. The mistake looks harmless until a count comes out wrong in the middle of a round.

**Before you submit, scan your code for each of these ten, and say that you did.** Saying the scan out loud is itself evidence that you know where the traps are, and it gives the interviewer a reason to trust the answer.

#### 12. Follow-ups: when the parameters change

Nebius lists "adapt if parameters change". Expect the interviewer to say: "Now the input has a billion lines." Or: "Now it must be thread-safe." Or: "Now the list is sorted." These are not traps. They test whether you understand why your solution works, and a solution you understand bends without breaking.

Prepare standard answers. If the data does not fit in memory, process it as a stream and keep only counters, or use a bounded heap of size k. If it must be thread-safe, say which operations need a lock and where. If the input is already sorted, say what you can now skip, such as the sort or the hash map. If the time limit is tight, say what you would trade, such as memory for speed. Having these ready means the follow-up becomes a short conversation.

For the top-k errors question at the start, the answer has three layers. The simple version counts with a `Counter` and takes `most_common(k)`. The memory-bounded version keeps a heap of size k over the counts. When the number of distinct endpoints is itself too large, you split the input by a hash of the endpoint so each worker holds only its share of keys, then merge the per-worker top-k lists. The last step is my reasoning and not a Nebius answer.

**When the parameters change, say what assumption in your solution just broke.**

#### 13. A four-week practice routine

The plan fits a person with a job. It is my suggestion and not a Nebius requirement. Budget about five hours a week, and treat the weeks as a sequence where each one builds on the last. The problem set is in c20-11 and the patterns are in c20-09.

Each week should end with a small test of the skill for that week. Week one ends when the harness runs cleanly, week two when you narrate a full problem, and so on. The test tells you whether to move on or repeat the week.

| Week | Focus | Time budget |
|---|---|---|
| 1 | Language basics: dicts, counters, sorting, strings, the harness. Do 6 easy problems in plain-editor mode with no running code, then run the harness. | 5 sessions of 1 hour |
| 2 | Core patterns: hash maps, two pointers, sliding window, stacks. Do 8 problems, each 25 minutes, narrating aloud. | 4 sessions of 75 minutes |
| 3 | Heaps, intervals, binary search, graphs. Do 6 problems, plus the stress test for each. Add one Go solution per session if you plan to use Go. | 4 sessions of 75 minutes |
| 4 | Full mock rounds: two problems in 60 minutes, once with a friend who changes the parameters at the end, once recorded. Review pitfalls and complexity. | 3 mocks of 90 minutes, plus review |

Keep a log with the problem, minutes taken, bugs found by hand, bugs found by the harness, and the one thing you would do differently. The harness-found bugs are what to practise on, because they are the blind spots you cannot see by reading your own code. When the number of harness-found bugs falls to zero for three problems in a row, you are ready for the plain-editor round.

A simple log can be a plain text file with one line per problem and a short note after it. The format matters less than the habit of writing down the bug you missed, because the same bug tends to come back under pressure.

Review the log once a week. The pattern in the bugs is more useful than any single problem, because it tells you which habit to fix first.

**Practise the process under time pressure, because knowing the answer is not the skill being graded.**

### How to answer out loud

#### The first two minutes of any problem

The interviewer has just given you a problem, and the clock has started. Say: "Let me restate the problem to check I understand it." Restate it in one sentence. Then ask three questions: size of the input, what to return on empty or impossible input, and whether I can use the standard library. Write two examples and one edge example. Then say: "Is that what you meant?"

Expect the interviewer to refine the problem here. Do not take it as a sign that you did something wrong. Refinement is the normal shape of a good answer, and it often shows that the interviewer is engaged. If they say "use your judgment", write the assumption down on the screen and move on.

If the refinement changes the whole problem, that is still a good sign. It means the interviewer is testing your judgement about which parts of your plan survive the change.

#### Presenting brute force and the improvement

You have a brute force solution in mind, and the interviewer is waiting for the next move. Say: "The brute force is this, and it costs this much. What it repeats is this. So I will use this structure, and the cost becomes this." Always give cost in both time and extra memory. A sample: "Two nested loops is quadratic time with constant memory. The repeated work is searching for the complement. A dictionary makes that lookup constant on average, so the total is linear time with linear extra memory."

The follow-up to expect is "can you do it in constant memory?" Have a sentence ready on the trade-off, even if you cannot solve it. Saying what you would give up to get less memory shows you understand the cost, and that is the thing the follow-up tests.

#### Before running or submitting

You have written the code, and the interviewer wants to see it work. Say: "I will trace the first example, then an empty input, then the case where the pattern is at the end." Do it aloud with variable values. When you find a bug, say what it was and why. This is a point-scoring moment, not an embarrassing one, because it shows the interviewer your checking habit.

The follow-up to expect is "what is the complexity?" Give time and space, name the dominant term, and say which step dominates. For `top_k_frequent`, counting is linear in n and the heap step is about n log k in the worst case. Name the term that dominates, because that is the part that matters for large inputs.

#### When the interviewer changes the problem

The interviewer has changed the problem in the middle. Say: "That breaks my assumption that the input is small. Let me think about what stays valid." Then name the part of the solution that survives and the part that needs to change. Do not start again from nothing, because most of the earlier work still holds.

#### When you do not know

You are asked for a function you cannot recall. Say: "I do not remember the exact function name. I would look it up, and here is what it does." Then describe the behaviour and write a short version yourself. This is fine in an SRE interview, since the job does not require memorising an API. Guessing a name and presenting it as certain is not fine, because a wrong name in a confident voice costs more than an honest gap.

### Worked scenarios

#### Scenario 1: string compression, start to finish

A teammate hands you a small utility and asks for a compression step that is fast and safe. Problem: "Compress a string: replace each run of equal characters with the character and the run length."

Clarify. Ask about single characters and results that are longer. Say the assumption: a single letter keeps its 1, and the function returns the original if the result is not shorter. Saying the assumption aloud gives the interviewer a chance to change it before you have written a line.

The single-character rule matters because it changes the output length. A one-letter run that keeps its count gives a longer string, so the comparison with the original decides whether the packed form is used. Stating the rule early keeps the examples and the code in agreement.

Examples. `"aabcccccaaa"` gives `"a2b1c5a3"`. `"abc"` gives `"abc"`, because `"a1b1c1"` is longer. `""` gives `""`. Each example teaches a rule, and the three together settle the rules the interviewer cares about.

Brute force. Count runs with nested loops, which is quadratic if you rescan. The improvement: one pass with a counter for the current run, and a list of pieces joined at the end. That is linear time and linear extra memory. Say the brute force first, because the interviewer can then see the improvement as a change and not as a magic trick.

Code. The `compress` function earlier. Test by hand. Trace `"aaa"`: `run_char` is `a`, `run_len` becomes 3, the loop ends, the last run is appended, giving `"a3"`, which is shorter than `"aaa"`, so it returns `"a3"`. Trace `"aa"`: the packed form is `"a2"`, which has length 2, not shorter than 2, so it returns `"aa"`. That check is why the comparison is `<` and not `<=`. The unit tests cover these cases and pass.

Read the trace as a story. Each step names one variable and one change. If the story ends with the output the example promised, the code has passed that example. If it does not, the trace shows you exactly which line to fix.

Follow-up: "What if I want the output in place, in a list of characters?" That needs two pointers, a reader and a writer, and a rule for writing counts above 9 as several characters. This variant has no implementation in the code folder. Say it is a different function with the same pattern, and offer to sketch it on the board rather than claiming it is done.

#### Scenario 2: top error endpoints from a log

A log is full of lines from a busy gateway, and the on-call engineer wants the worst endpoints by name. Problem: given lines like `10.0.0.7 - GET /v1/chat 503 12ms`, return the three endpoints with the most 5xx responses.

This is the kind of question an on-call engineer asks at a bad moment. The answer has to be right, and it has to be explainable in a sentence to a manager who is waiting. A clean counter and a clear tie rule make both possible.

Clarify. Ask whether ties need a rule and what a malformed line should do. Assume ties go to the alphabetically smaller endpoint, and skip malformed lines. State both, because the interviewer may want a different tie rule and it is easier to change it now.

Approach. Parse with a regular expression that has named groups, as in the tour. Count 5xx by endpoint with a `Counter`. Take the top k with `heapq.nsmallest` and a key of negative count then name, which is how `top_k_frequent` gets a deterministic tie-break. Python's `most_common` gives equal counts in first-seen order, which is stable but is not the rule you stated. Name that difference out loud, since it shows you read the requirement and did not just reach for the convenient call.

Edge cases. An empty log. A line with no status code. All counts equal. `k` larger than the number of endpoints, which `top_k_frequent("ab", 5)` handles by returning both. Test these with the harness, and say which one you consider most likely to appear in production logs.

Follow-up: memory. If the endpoint set is bounded, a `Counter` is fine at any log size, because memory depends on distinct endpoints and not lines. Say that. If the distinct set is huge, shard by hash as described before. The point to make is that memory tracks the number of keys, not the number of lines, and that is the fact the interviewer is checking for.

#### Scenario 3: you are stuck on merge intervals

A scheduling tool has produced overlapping bookings, and you need to merge them before the report goes out. Problem: merge overlapping intervals. You have drawn two examples and cannot see the algorithm yet.

A useful first question is whether the intervals arrive in order. If they do, the problem is simpler. If they do not, the sort is the first move, and the interviewer will expect you to say so.

Step one: write the brute force aloud. "For each interval, compare with every other and merge if they overlap, repeat until nothing changes." That is at least quadratic, and saying it out loud gives you a baseline and a starting point for the next step.

Step two: ask what makes the comparison hard. Intervals are in any order, so any pair might overlap. What if they were sorted by start? Then an interval can only overlap the one right before it, since the previous merged interval has the largest end so far. This is the moment the problem clicks, so say the idea in one plain sentence before you write code.

A useful habit is to write the sorted example on the screen and trace the merge by hand before you write the loop. Seeing the previous interval shrink or grow in the trace is the fastest way to trust the logic.

Step three: write it. Sort, keep a merged list, and for each interval either extend the last merged interval or append. The key line is `start <= merged[-1][1]`, and the `<=` encodes the rule that touching intervals merge. Ask the interviewer if touching intervals should merge, because that is the common ambiguity.

Step four: test. `[(1,2),(2,3)]` gives `[(1,3)]`. `[(1,5),(2,3)]` gives `[(1,5)]`, which tests the `max`. `[(3,4),(1,2)]` tests the sort. The complexity is dominated by the sort, so it is n log n. The Go version in the toolkit passes the same cases, which shows the idea does not depend on the language.

A good closing sentence is "The example passes, the single interval passes, and the case where one interval sits inside another passes." Each claim names a case, so the interviewer can see what was actually checked.

### Drill questions

<details><summary>1. What does Nebius say it wants to see in the coding task?</summary>

Working, testable code in a language of your choice, with Python or Go named as examples. Also that you say your thinking aloud, ask for hints, review the code before submitting, offer alternatives and adapt if parameters change. The topic is classical algorithms and data structures.
</details>

<details><summary>2. What are the seven steps for a problem?</summary>

Clarify, examples, brute force, optimise, code, test by hand, and state the complexity. If testing finds a bug you go back to code, and if you are stuck you go back to the brute force.
</details>

<details><summary>3. Why say the brute force aloud?</summary>

It shows you can solve the problem, it gives a baseline cost, and it shows what repeats, which is where the improvement comes from. It is also a safe answer if time runs out.
</details>

<details><summary>4. You are stuck. What do you do, in order?</summary>

Trace the smallest example by hand. Say the brute force and what it recomputes. Ask whether a sort or a hash map removes that work. Solve a smaller version. Ask for a specific hint and say what you already tried.
</details>

<details><summary>5. What does `heapq.heapify` build, and how do you get a max-heap?</summary>

A min-heap in place, so `heappop` returns the smallest. For a max-heap, push negated values and negate again when you pop.
</details>

<details><summary>6. What do `bisect_left` and `bisect_right` return for 2 in `[1,2,2,2,5]`?</summary>

`1` and `4`. The left one is the first position where 2 could go, and the right one is after the last 2.
</details>

<details><summary>7. Why does `groupby("aabaa")` give three groups?</summary>

It groups only neighbouring equal keys. The two `a` runs are separated by `b`, so you get `a` twice. Sort first or use a `Counter`.
</details>

<details><summary>8. What is wrong with `def f(x, bucket=[])`?</summary>

The default list is created once when the function is defined and is shared by every call that omits it. Use `None` as the default and create the list inside the function.
</details>

<details><summary>9. Why is `s[1:]` inside a recursion a problem?</summary>

Slicing copies, so each step costs time proportional to the remaining length, and the total becomes quadratic. Pass indexes instead. One slice of a million-item list takes about 2.7 ms on a laptop.
</details>

<details><summary>10. The interviewer says the log no longer fits in memory. What do you say?</summary>

Process it as a stream. Keep counters for distinct keys, or a heap of size k if you want only the top k. If the distinct keys are too many, shard them by hash across workers and merge the top-k lists. Name the assumption that broke.
</details>

### Common mistakes and weak answers

- Silence for several minutes. Say what you are considering, even if it is only the brute force.
- Coding before examples. Write two examples first. They are your tests, and they settle ambiguity before it can cost you.
- A clever one-liner you cannot trace. Say "I will write the plain version first" and then write it.
- Forgetting empty input. Say "empty input returns X" before the loop, so the edge is handled in the first lines.
- Saying "I think it works" without a trace. Trace an example, an empty input and an end-of-input case aloud.
- Treating a hint as a failure. The official page tells you to ask for hints, so ask a specific one.
- Claiming a complexity you did not work out. Count the loops and the sort, then say time and space.
- Presenting a guessed API name as certain. Say what the function does and write it yourself.
- Over-optimising a problem the interviewer did not ask to optimise. Get a correct solution first, then ask whether to improve it.

## 20.9 Algorithm patterns for SRE-flavoured problems

![SRE coding patterns](/img/linux-prelims/nb-209-algorithms.jpg)

*Figure: Seven algorithm patterns with when to use them, code and complexity.*

### What the interviewer is testing

The interviewer pastes a link to a shared editor and says: "Here is a log file with a few million lines. Tell me which endpoints are slowest, and which ones have been failing in the last five minutes." Picture the cursor blinking in an empty file. The log is too big to open in an editor, the clock is running, and you need a method before you need a line of code. This chapter serves the coding round. Nebius states that the process includes at least one practical coding, algorithms or data-structures task. It also says you may use any language, should say your reasoning aloud, ask for hints and review your code before submitting.

One candidate reported two LeetCode easy-to-medium problems in a one-hour round. Nebius has not published its problems, so this chapter does not guess a list. It teaches the patterns behind most easy and medium problems, framed as SRE situations. The point is not to memorise every answer. The point is to recognise the shape of a problem quickly and to know the template that fits it.

A realistic question in the interviewer's voice: "Implement a rate limiter that allows 100 requests per minute per API key. Then tell me what happens at the window boundary, and how you would change it to allow bursts."

### The core ideas

Every section below has the same parts. First the situation, then the idea in plain words, then a template you can type from memory. After the template come its cost, the SRE setting, the follow-up an interviewer adds, and the bug that most often sinks the answer. Read the situation first, because it tells you which question the interviewer is really asking. All code is in `code/part20/` with the prefix `c09_`, and the blocks here are exact copies of the files. The tests carry the prefix `test_c09_`.

| Pattern | Typical cost | SRE setting |
|---|---|---|
| Hash-map aggregation | O(n) time, O(distinct keys) memory | Log analysis, cardinality |
| Sliding window with deque | O(n) time, O(window) memory | Rolling error rate, peak in window |
| Two pointers | O(n) time, O(1) memory | Merging sorted logs, pairing values |
| Heap top-k | O(n log k) time, O(k) memory | Slowest endpoints, merging streams |
| Interval merge and sweep | O(n log n) time | Maintenance windows, GPU reservations |
| Rate limiters | O(1) per request for three of four | API quotas |
| LRU cache | O(1) per operation | Prefix and metadata caches |
| Consistent hashing | O(log N) lookup with N ring points | Sticky routing, sharding |
| Backoff with jitter | O(1) per retry | Client resilience |
| Topological sort | O(V + E) | Start order, Terraform-like plans |
| BFS and DFS | O(V + E) | Blast radius, network paths |
| Union-find | near O(1) per operation, amortised | Clusters of failing nodes |
| Binary search on the answer | O(log range) checks | Capacity and timeout tuning |
| Streaming percentiles | O(1) or O(buckets) memory | Latency SLIs |

#### 1. Log parsing and aggregation with hash maps

A service writes one line per request. Your manager wants error rate and total time per endpoint from a file too large to load. The idea is a single pass. Read one line at a time, update a dictionary keyed by endpoint, and never keep the lines. Learning Python, chapter 14, explains why: iterating over a file object reads one line at a time and avoids the memory problem of loading everything with `readlines`. The file stays on disk, and only the running totals stay in memory.

Walk through the first pass in your head. The loop takes one line, asks the parser for a record, and either counts it as bad or adds it to the running totals for its endpoint. Then the loop moves on, and the earlier line is gone from memory. The only thing that grows is the dictionary, and it grows with endpoints, which is the number you want to stay small.

Two details matter. Real logs contain garbage, so the parser returns `None` for a bad line and the caller counts it instead of crashing. A crash in the middle of a large file loses the work already done, while a counted bad line costs one increment. And counts need a default, which `defaultdict` or `Counter` supplies, as Fluent Python, chapter 3, shows. Without the default, the first time you see a new endpoint the code would fail, and that failure would only show up on the busy path.

```python
"""Log parsing and aggregation with hash maps."""
from collections import Counter, defaultdict

def parse_line(line):
    """Parse 'ts method path status latency_ms'. Return a dict or None if malformed."""
    parts = line.split()
    if len(parts) != 5:
        return None
    ts, method, path, status, ms = parts
    try:
        return {"ts": int(ts), "method": method, "path": path,
                "status": int(status), "ms": float(ms)}
    except ValueError:
        return None

def aggregate(lines):
    """One pass. Return (stats per path, number of malformed lines)."""
    stats = defaultdict(lambda: {"n": 0, "errors": 0, "ms_total": 0.0})
    bad = 0
    for line in lines:
        rec = parse_line(line)
        if rec is None:
            bad += 1
            continue
        s = stats[rec["path"]]
        s["n"] += 1
        s["errors"] += rec["status"] >= 500
        s["ms_total"] += rec["ms"]
    return dict(stats), bad

def error_rate(stat):
    return stat["errors"] / stat["n"] if stat["n"] else 0.0

def top_paths(lines, k):
    """The k most frequent paths, ties broken by path name so output is stable."""
    counts = Counter(rec["path"] for rec in map(parse_line, lines) if rec)
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:k]

def first_duplicate_request_id(ids):
    """Return the first id that was already seen, else None. O(n) with a set."""
    seen = set()
    for i in ids:
        if i in seen:
            return i
        seen.add(i)
    return None
```

The cost is O(n) time and memory proportional to the number of distinct paths, not lines. That second part is where the SRE angle lives. If you key by raw URL and the URL contains a user id, the dictionary grows without bound. Each new user adds a new key, and memory grows with the user base instead of with the handful of routes your service really has. Chapter 20.15 covers the same problem as metric cardinality. The helper `collapse_ids` in the strings section shows the usual fix, which is to replace the ids with a placeholder before you use the path as a key.

A concrete case makes the risk clear. Suppose the service puts a customer id in the path, and every customer makes a few requests a day. After a month the dictionary holds one entry per customer, not one per route, and every report has to scan all of them. Collapsing the ids keeps the dictionary the size the product actually needs.

Decide: if the question says "per" something, reach for a dictionary first and say what the key is. The key is the answer to "per what", and naming it out loud shows the interviewer you understood the question before you wrote any code.

#### 2. Sliding windows: rolling error rate and the maximum in a window

An alert should fire when the error rate over the last five minutes exceeds one percent. Events arrive in time order, and the alert runs all day. The naive approach recounts the window on every event, which is wasteful when most events are the same as the last check. The better idea is to keep the events in a queue, add the new one on the right, and drop the old ones from the left, adjusting a running total as you go. The window slides along the stream, which is where the name comes from.

Use `collections.deque` for the queue. Fluent Python, chapter 2, says a deque is the more efficient first-in first-out structure than a list, because popping from the front of a list shifts every element. A deque removes from either end without moving the rest, so the eviction step stays cheap no matter how long the window grows.

The reason the deque matters is easy to see with a small picture. A list stores its items side by side, so removing the first one means sliding every other item one place along. A deque is built so that both ends are cheap, and the sliding never happens.

```python
"""Sliding windows: rolling error rate and max in a window, both with a deque."""
from collections import deque

class RollingErrorRate:
    """Error rate over the last `window_s` seconds. Events must arrive in time order."""

    def __init__(self, window_s):
        self.window_s = window_s
        self.events = deque()   # (timestamp, is_error)
        self.errors = 0

    def _evict(self, now):
        # Keep events with now - window_s < ts, so the window is half-open.
        while self.events and self.events[0][0] <= now - self.window_s:
            _, was_error = self.events.popleft()
            self.errors -= was_error

    def add(self, ts, is_error):
        self.events.append((ts, bool(is_error)))
        self.errors += bool(is_error)
        self._evict(ts)

    def rate(self, now):
        self._evict(now)
        return self.errors / len(self.events) if self.events else 0.0

def sliding_max(values, k):
    """Maximum of every window of k values. The deque holds indexes of decreasing values."""
    if k <= 0:
        raise ValueError("k must be positive")
    dq, out = deque(), []
    for i, v in enumerate(values):
        while dq and values[dq[-1]] <= v:
            dq.pop()                    # smaller older values can never be a max again
        dq.append(i)
        if dq[0] <= i - k:
            dq.popleft()                # front index fell out of the window
        if i >= k - 1:
            out.append(values[dq[0]])
    return out

def sliding_max_naive(values, k):
    return [max(values[i:i + k]) for i in range(len(values) - k + 1)]

def longest_run_below(values, limit):
    """Longest stretch whose sum stays <= limit (all values >= 0). Variable window."""
    best = left = total = 0
    for right, v in enumerate(values):
        total += v
        while total > limit:
            total -= values[left]
            left += 1
        best = max(best, right - left + 1)
    return best
```

The second function is the classic follow-up: the maximum of every window of k values. The deque stores indexes of values in decreasing order. When a new value arrives, every smaller value at the back can never be the maximum again, so you pop them. Each index enters and leaves once, so the work is O(n) even though there is a loop inside a loop. Picture a line of people waiting for a lift, where anyone shorter than a newcomer will never be the tallest while the newcomer stays in the window.

A timing on a Mac with Python 3.12.7 and window size 1,000 shows the claim. The deque version took 0.0012, 0.0028 and 0.0052 seconds for 10,000, 20,000 and 40,000 values. The naive version took 0.0567, 0.1184 and 0.2495 seconds. Doubling n doubles both, as it should for fixed k, but the naive one pays a factor of about k. That is a timing on one machine, not a guarantee, and the ratio is the part worth remembering.

When you read a timing like this, look for the ratio and the trend, and forget the exact digits. The trend says the naive method slows down in step with the window size, while the deque method does not. That is the claim the interviewer will care about, and a timing on your own machine will show the same shape with different digits.

The common bugs are off-by-one on the boundary and the empty window. In the test file the event exactly ten seconds old is out of a ten-second window, and the rate of an empty window is zero. Say your boundary choice aloud: "I treat the window as half-open, so an event exactly W seconds old is dropped." A half-open window includes its start and excludes its end, and that one sentence tells the interviewer you have thought about the edge.

Decide: if the question is about "the last N items" or "the last T seconds", it is a window, and your first sentence is whether it is half-open. Half-open or closed is the first question a careful engineer asks about any time range.

#### 3. Two pointers

Two sorted lists of timestamps come from two servers, and you want one merged timeline. Or you want two values in a sorted list of latencies that sum to a budget. The idea is to put one pointer at each relevant position and move the one that the comparison tells you to move. Sortedness is what makes the move safe, because it tells you which pointer can never help again. Picture two people walking up a staircase from opposite ends, each stepping only when the step they stand on is the wrong one.

```python
"""Two pointers on sorted data."""

def two_sum_sorted(a, target):
    """Indexes (i, j), i < j, with a[i] + a[j] == target in sorted a, else None."""
    i, j = 0, len(a) - 1
    while i < j:
        s = a[i] + a[j]
        if s == target:
            return i, j
        if s < target:
            i += 1
        else:
            j -= 1
    return None

def merge_sorted(a, b):
    """Merge two sorted lists, stable: on ties the element from a goes first."""
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        if a[i] <= b[j]:
            out.append(a[i]); i += 1
        else:
            out.append(b[j]); j += 1
    out.extend(a[i:])
    out.extend(b[j:])
    return out

def dedupe_in_place(a):
    """Remove duplicates from sorted list a in place. Return the new length."""
    if not a:
        return 0
    write = 1
    for read in range(1, len(a)):
        if a[read] != a[write - 1]:
            a[write] = a[read]
            write += 1
    del a[write:]
    return write

def common_sorted(a, b):
    """Sorted list of values present in both sorted lists, each value once."""
    i = j = 0
    out = []
    while i < len(a) and j < len(b):
        if a[i] < b[j]:
            i += 1
        elif a[i] > b[j]:
            j += 1
        else:
            if not out or out[-1] != a[i]:
                out.append(a[i])
            i += 1
            j += 1
    return out
```

Every function is O(n) time and O(1) extra memory, apart from the output. The in-place dedupe uses a read pointer and a write pointer and finishes with a `del` of the tail. The pattern shows up in SRE work whenever data is already sorted and you want to avoid building a second copy of it.

Decide: if the input is sorted and you are about to write a nested loop, stop and ask whether two pointers remove the inner loop. A nested loop over sorted data is usually the first sign that the sort is being wasted.

#### 4. Heaps and top-k

The question is "which ten endpoints are slowest" over ten million samples. Sorting everything costs O(n log n) and holds everything in memory. The idea is a min-heap of size k. The root is the weakest member of the current top k. A new sample either beats the root and replaces it, or is ignored. The heap never holds more than k items, however long the stream runs.

Picture the heap during a run. The first ten samples fill it, and the root holds the fastest of them. Each later sample is compared with the root. A slow sample pushes out the fastest one in the heap, and a fast sample is dropped at once. At the end, the heap holds the ten slowest, and sorting those ten is cheap.

```python
"""Heaps: top-k and merging k sorted streams."""
import heapq

def top_k_slowest(samples, k):
    """samples: iterable of (endpoint, ms). Return the k slowest, slowest first.

    Keeps a min-heap of size k, so memory is O(k) and time is O(n log k).
    """
    if k <= 0:
        return []
    heap = []  # (ms, endpoint): the root is the fastest of the current top k
    for endpoint, ms in samples:
        item = (ms, endpoint)
        if len(heap) < k:
            heapq.heappush(heap, item)
        elif item > heap[0]:
            heapq.heapreplace(heap, item)
    return [(e, ms) for ms, e in sorted(heap, reverse=True)]

def merge_k_sorted(streams):
    """Merge k sorted iterables lazily. Heap entries carry the stream index as tiebreak."""
    heap = []
    iters = [iter(s) for s in streams]
    for idx, it in enumerate(iters):
        for first in it:
            heap.append((first, idx))
            break
    heapq.heapify(heap)
    while heap:
        value, idx = heap[0]
        yield value
        nxt = next(iters[idx], heap)     # sentinel: the heap itself
        if nxt is heap:
            heapq.heappop(heap)
        else:
            heapq.heapreplace(heap, (nxt, idx))

class RunningMedian:
    """Median of a stream with two heaps. O(log n) add, O(1) read."""

    def __init__(self):
        self.low = []    # max-heap by negation
        self.high = []   # min-heap

    def add(self, x):
        heapq.heappush(self.low, -x)
        heapq.heappush(self.high, -heapq.heappop(self.low))
        if len(self.high) > len(self.low):
            heapq.heappush(self.low, -heapq.heappop(self.high))

    def median(self):
        if not self.low:
            raise ValueError("empty")
        if len(self.low) > len(self.high):
            return float(-self.low[0])
        return (-self.low[0] + self.high[0]) / 2
```

Time is O(n log k) and memory O(k). A measurement with k equal to 10 gives this. The heap took 0.0045 seconds for 100,000 samples and 0.0185 for 400,000. Sorting and slicing took 0.0154 and 0.0735. So the heap was three to four times faster here, but both grew linearly with n. Do not claim a dramatic speedup. The honest claim is the memory: the heap never holds more than k items, which matters on a stream that never ends.

The second function merges k sorted streams, such as the logs from k servers, lazily. The heap holds one head per stream. Pop the smallest, refill from the same stream. The stream index in the tuple is the tiebreaker, because Python compares tuples element by element and would otherwise try to compare two payloads that may not be comparable. The test proves laziness with an endless generator, because an eager merge would never return. Lazy means the function hands back one value at a time, so the merged log never has to fit in memory.

Decide: "best k" or "merge sorted inputs" means a heap, and you must say which end of the heap holds what. In a min-heap the root is the smallest value, and for a top-k problem that root is the one to compare against and replace.

#### 5. Interval merging and scheduling

Platform teams book maintenance windows and GPU reservations. Two questions follow. Which windows overlap, and how many nodes do we need if each reservation needs a whole node? The idea is to sort by start time and sweep once, keeping only what you must remember about the past. Think of a single list of bookings on a shared whiteboard, read from the top, with a note of which rooms are still in use.

A useful way to say the sweep is "I walk the timeline from left to right, and at each point I know how many things are running." That sentence is short, it names the state you keep, and it describes the sweep without any code.

```python
"""Interval merging and scheduling."""
import heapq

def merge_intervals(intervals):
    """Merge overlapping or touching [start, end] intervals."""
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)   # max: the new one may sit inside the old one
        else:
            out.append([s, e])
    return [tuple(x) for x in out]

def free_slots(busy, day_start, day_end):
    """Gaps inside [day_start, day_end] not covered by any busy interval."""
    gaps, cursor = [], day_start
    for s, e in merge_intervals(busy):
        if s > cursor:
            gaps.append((cursor, min(s, day_end)))
        cursor = max(cursor, e)
        if cursor >= day_end:
            break
    if cursor < day_end:
        gaps.append((cursor, day_end))
    return [g for g in gaps if g[0] < g[1]]

def min_gpu_nodes(reservations):
    """Fewest nodes so that no two overlapping reservations share one.

    Half-open [start, end): a job ending at 10 frees its node for one starting at 10.
    """
    ends = []  # min-heap of end times of reservations currently holding a node
    for s, e in sorted(reservations):
        if ends and ends[0] <= s:
            heapq.heapreplace(ends, e)
        else:
            heapq.heappush(ends, e)
    return len(ends)

def max_overlap_sweep(reservations):
    """Same answer with an event sweep. Ends sort before starts at the same time."""
    events = []
    for s, e in reservations:
        events.append((s, 1))
        events.append((e, -1))
    events.sort()                 # (t, -1) < (t, +1)
    cur = best = 0
    for _, d in events:
        cur += d
        best = max(best, cur)
    return best

def fits_window(existing, new):
    """True if the half-open interval `new` overlaps none of `existing`."""
    ns, ne = new
    return all(ne <= s or e <= ns for s, e in existing)
```

Merging is O(n log n) for the sort and O(n) for the sweep. The bug that fails most candidates is writing `out[-1][1] = e` instead of `max(out[-1][1], e)`. An interval fully inside the previous one would then shrink it. The test `merge_intervals([(1, 10), (2, 3)])` is there for that. The example is small, and that is the point: the bug only shows when one interval sits inside another.

The node-count function uses a min-heap of end times. If the earliest end is at or before the next start, that node is free, so reuse it. Otherwise open a new node. The sweep version reaches the same answer by turning each interval into a plus event and a minus event, and sorting so that minus comes before plus at the same instant. The test cross-checks both against a brute-force count of overlaps at every integer time, which gives you two independent answers that must agree.

Say your boundary convention before you code. Are intervals closed or half-open? A reservation that ends at 10:00 and one that starts at 10:00 can share a node under the half-open reading. Under the closed reading they conflict. The code above merges touching intervals and treats reservations as half-open, and the docstrings say so. That is a decision you should state, not hide, because the interviewer may have a different rule in mind for their system.

Decide: if time ranges appear, sort by start, then say whether the ends are inclusive. The inclusive question is the one that decides whether two touching ranges collide.

#### 6. Rate limiters: four algorithms and their trade-offs

An API key should get 100 requests a minute. An attacker or a buggy client sends 1,000. The limiter must say yes or no in microseconds, using little memory per key. There are four standard answers, and each one trades accuracy, memory and burst behaviour differently. The question is not which algorithm is best in general. The question is which one fits the promise you made to the customer.

The fixed window counts requests per clock minute and resets at the boundary. The sliding log stores a timestamp for every accepted request. The token bucket holds tokens that refill at a steady rate up to a cap. The leaky bucket is a queue that drains at a fixed rate. A fifth, the sliding window counter, is the usual compromise between accuracy and memory. Picture each one as a different kind of ticket office: one counts sales per hour, one keeps every receipt, one hands out tokens that accumulate, and one lines people up and lets them through at a fixed pace.

The fixed window is the easiest to build and the easiest to explain, which is why it appears in so many first answers. Its weakness is the boundary, and the boundary is what the interviewer will test. Knowing the weakness by heart is worth more than knowing the code by heart.

```python
"""Four rate limiters. The clock is always passed in, so tests never sleep.

Each allow(now) returns True or False. Callers must pass non-decreasing times.
For a token bucket that counts LLM tokens and keeps per-tenant state, see
gw13_token_bucket.py in chapter 20.13.
"""
from collections import deque

class FixedWindow:
    """Count requests per window of `window_s`. Cheapest, but allows a 2x burst at the edge."""

    def __init__(self, limit, window_s):
        self.limit, self.window_s = limit, window_s
        self.window_id, self.count = None, 0

    def allow(self, now):
        wid = int(now // self.window_s)
        if wid != self.window_id:
            self.window_id, self.count = wid, 0
        if self.count < self.limit:
            self.count += 1
            return True
        return False

class SlidingLog:
    """Remember every accepted timestamp. Exact, but memory is O(limit) per key."""

    def __init__(self, limit, window_s):
        self.limit, self.window_s = limit, window_s
        self.log = deque()

    def allow(self, now):
        while self.log and self.log[0] <= now - self.window_s:
            self.log.popleft()
        if len(self.log) < self.limit:
            self.log.append(now)
            return True
        return False

class SlidingCounter:
    """Two fixed windows blended by overlap. O(1) memory, approximate."""

    def __init__(self, limit, window_s):
        self.limit, self.window_s = limit, window_s
        self.wid, self.cur, self.prev = None, 0, 0

    def allow(self, now):
        wid = int(now // self.window_s)
        if self.wid is None:
            self.wid = wid
        elif wid == self.wid + 1:
            self.prev, self.cur, self.wid = self.cur, 0, wid
        elif wid > self.wid + 1:
            self.prev, self.cur, self.wid = 0, 0, wid
        frac_prev = 1 - (now % self.window_s) / self.window_s
        if self.prev * frac_prev + self.cur + 1 <= self.limit:
            self.cur += 1
            return True
        return False

class TokenBucket:
    """Refill at `rate` per second up to `burst`. Allows bursts, enforces the long-run rate."""

    def __init__(self, rate, burst):
        self.rate, self.burst = rate, burst
        self.level, self.last = float(burst), None

    def allow(self, now, cost=1):
        if self.last is not None:
            self.level = min(self.burst, self.level + (now - self.last) * self.rate)
        self.last = now
        if self.level >= cost:
            self.level -= cost
            return True
        return False

class LeakyBucket:
    """Meter version: a queue that drains at `rate`; a request is refused if it would overflow.

    Output is smooth, so unlike the token bucket it does not let a burst through.
    """

    def __init__(self, rate, capacity):
        self.rate, self.capacity = rate, capacity
        self.water, self.last = 0.0, None

    def allow(self, now):
        if self.last is not None:
            self.water = max(0.0, self.water - (now - self.last) * self.rate)
        self.last = now
        if self.water + 1 <= self.capacity:
            self.water += 1
            return True
        return False
```

Chapter 20.13 already contains a production-flavoured token bucket in `gw13_token_bucket.py` that counts LLM tokens and tracks tenants. The versions here are the interview-sized ones. The clock is an argument, so tests never sleep, and that keeps the tests fast and repeatable. If you move the code into a service, the clock should still come from the caller.

| Algorithm | Memory per key | Burst behaviour | Weakness |
|---|---|---|---|
| Fixed window | One counter | Up to 2x the limit across a boundary | The boundary burst |
| Sliding log | One timestamp per accepted request | Exact | Memory grows with the limit |
| Sliding window counter | Two counters | Approximate, close to exact | Assumes even spread in the previous window |
| Token bucket | Level and last time | Allows a burst up to the bucket size | Burst may hurt a weak backend |
| Leaky bucket | Level and last time | None, output is smooth | Rejects short bursts a backend could take |

The tests demonstrate the numbers. With a limit of 10 per second, 10 requests at 0.99 and 10 at 1.0 all pass the fixed window, so 20 requests arrive within 10 milliseconds. The sliding log lets exactly 10 through. The sliding counter lets at most 11 through in the test. The table below sums up the trade-offs, and the boundary burst is the one to be ready to explain.

The token bucket is the answer to say first for an API, because it enforces the long-run rate and permits a burst. The test offers 100 requests a second for 60 seconds to a bucket with rate 5 and burst 10 and checks that between 300 and 310 pass. Refill is computed lazily from the elapsed time on each call, so no background thread is needed. A bucket that refills while nobody is calling costs nothing, which is why it suits many keys at once.

Think of the bucket as a savings account for requests. Each second adds a few tokens, up to a cap. A client can spend the saved tokens in one quick burst, and then it can only send as fast as the account refills. That is exactly the behaviour a healthy API wants, and it is why the token bucket is the usual first answer.

Decide: say "token bucket" for APIs and name the boundary burst of the fixed window as the reason not to use it. The short version is that the fixed window lets a client send the full limit twice in a row across the boundary.

#### 7. LRU cache

A router caches which replica holds a prompt prefix, and the table must not grow forever. When it is full, throw away the entry used longest ago. Systems Performance, chapter 2, defines LRU as an eviction policy that removes the least recently used object when space is needed. Picture a small desk with room for only a few open files. When a new file arrives, you put away the one you have not touched for the longest time.

The idea needs two things at once. Lookup by key in constant time needs a hash map. Finding and moving the oldest or newest entry in constant time needs an ordered list. The interview version asks you to write it, first with `OrderedDict`, which does both, and then from scratch with a doubly linked list. Knowing why each structure is there is worth more than typing either one from memory.

```python
"""LRU cache two ways: OrderedDict, and a hash map plus a doubly linked list."""
from collections import OrderedDict

class LRUOrdered:
    def __init__(self, capacity):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self.d = OrderedDict()

    def get(self, key, default=None):
        if key not in self.d:
            return default
        self.d.move_to_end(key)          # most recent goes to the right end
        return self.d[key]

    def put(self, key, value):
        if key in self.d:
            self.d.move_to_end(key)
        self.d[key] = value
        if len(self.d) > self.capacity:
            self.d.popitem(last=False)   # evict from the left: least recently used

    def keys_oldest_first(self):
        return list(self.d)

class _Node:
    __slots__ = ("key", "value", "prev", "next")

    def __init__(self, key=None, value=None):
        self.key, self.value, self.prev, self.next = key, value, None, None

class LRUList:
    """Head side is most recent, tail side is least recent. Sentinels remove edge cases."""

    def __init__(self, capacity):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self.map = {}
        self.head, self.tail = _Node(), _Node()
        self.head.next, self.tail.prev = self.tail, self.head

    def _unlink(self, n):
        n.prev.next, n.next.prev = n.next, n.prev

    def _push_front(self, n):
        n.next, n.prev = self.head.next, self.head
        self.head.next.prev = n
        self.head.next = n

    def get(self, key, default=None):
        n = self.map.get(key)
        if n is None:
            return default
        self._unlink(n)
        self._push_front(n)
        return n.value

    def put(self, key, value):
        n = self.map.get(key)
        if n is not None:
            n.value = value
            self._unlink(n)
            self._push_front(n)
            return
        if len(self.map) >= self.capacity:
            lru = self.tail.prev
            self._unlink(lru)
            del self.map[lru.key]       # the node must remember its key for this line
        n = _Node(key, value)
        self.map[key] = n
        self._push_front(n)

    def keys_oldest_first(self):
        out, n = [], self.tail.prev
        while n is not self.head:
            out.append(n.key)
            n = n.prev
        return out
```

In `LRUOrdered`, `move_to_end` marks a key as most recent and `popitem(last=False)` drops the oldest. Fluent Python, chapter 3, lists both methods. In `LRUList`, the map goes from key to node. The sentinels at each end remove every special case for an empty list, so the code does not need an if statement before each change. Each node stores its key, and that is not decoration. When you evict the tail node, you must know which dictionary key to delete.

Every operation is O(1). A timing of 200,000 get-or-put operations with capacity 1,000 shows this. The `OrderedDict` took 0.030 seconds and the hand-built list 0.053. Both are constant per operation. The built-in structure is simply written in C, which is why it is a little faster, and that is a fact about the implementation and not about the algorithm.

The test runs both caches against a reference model through 2,000 random operations, comparing the full recency order after every step. It also stores a value of 0, since the classic bug is treating a falsy value as a miss. A cache that returns "not found" for a stored zero is correct in the sense of never crashing, and wrong in the sense of quietly losing data.

Decide: start with `OrderedDict`, say it is enough in production, and then offer to build the linked list if the interviewer wants the mechanism. The order of those three moves shows you know both the tool and the reason for it.

#### 8. Consistent hashing with virtual nodes

You want requests with the same session to land on the same replica, so its cache is warm. Taking the hash modulo the number of replicas works until you add one replica, and then almost every key moves. Distributed AI Systems, chapter 9, applies consistent hashing of the user id to give the same user the same model variant. This is the generic mechanism. Nebius has not published its router algorithm, so do not describe it as theirs.

The idea: put both nodes and keys on a circle by hashing them. A key belongs to the first node clockwise from it. Adding a node steals only the arc just before it, so roughly one in N keys moves. With few points the arcs have very uneven lengths, so each node gets many virtual points spread around the circle. Picture a clock face with a few hands, where each hand covers a slice, and where a slice is split into many thin pieces so that no single hand covers much more than its share.

```python
"""Consistent hashing with virtual nodes, plus the balance and movement measurements."""
import bisect
import hashlib
from collections import Counter

def h(s):
    """Stable 64-bit hash. Python's built-in hash() changes between processes, so never use it."""
    return int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big")

class Ring:
    def __init__(self, nodes=(), vnodes=100):
        self.vnodes = vnodes
        self.points = []     # sorted hashes
        self.owner = {}      # hash -> node
        for n in nodes:
            self.add(n)

    def add(self, node):
        for i in range(self.vnodes):
            p = h(f"{node}#{i}")
            if p not in self.owner:
                bisect.insort(self.points, p)
                self.owner[p] = node

    def remove(self, node):
        keep = [p for p in self.points if self.owner[p] != node]
        self.owner = {p: self.owner[p] for p in keep}
        self.points = keep

    def lookup(self, key):
        if not self.points:
            raise LookupError("empty ring")
        i = bisect.bisect_right(self.points, h(key))
        return self.owner[self.points[i % len(self.points)]]   # wrap around the circle

def balance(ring, keys):
    """Return (max load / mean load, counts per node)."""
    counts = Counter(ring.lookup(k) for k in keys)
    mean = len(keys) / len(counts)
    return max(counts.values()) / mean, counts

def moved_fraction(before, after, keys):
    return sum(before.lookup(k) != after.lookup(k) for k in keys) / len(keys)

def modulo_moved_fraction(n_before, n_after, keys):
    return sum(h(k) % n_before != h(k) % n_after for k in keys) / len(keys)
```

The built-in `hash` for strings changes between Python processes, so the ring uses a SHA-256 prefix. That is the first thing to say when asked why you did not just call `hash()`. A router that restarts with a different hash would send every session to a different replica, and the caches would go cold all at once.

Lookup is a binary search on the sorted points, and the modulo wraps the circle. Balance here is the highest node load divided by the mean, for 10 nodes and 100,000 keys. With 1 point per node the ratio was 1.935. With 10 points it was 1.573, with 100 it was 1.106 and with 1,000 it was 1.035. The lookup cost rose only from 0.054 to 0.074 seconds per 100,000 lookups when the number of ring points went from 200 to 20,000, which fits O(log N). More points cost a little memory and a little lookup time, and they buy a much flatter load.

A simple way to explain the ring to a colleague is to picture a list of hash values in sorted order, with a wrap at the end. To find the owner of a key, you find where the key's hash would sit in the list, then take the next point. If the key is past the last point, you wrap to the first one. The binary search makes that lookup take a few steps even with thousands of points.

The tests check the movement claim. Adding an eleventh node to ten moved between 5 and 15 percent of 20,000 keys on the ring, against over 85 percent for modulo hashing. Removing a node moved only that node's keys. That last property is the one that matters in an outage, because the keys that stayed put keep their warm caches.

Decide: always quote the balance number you measured as the reason for virtual nodes, not a remembered rule of thumb. A number from your own run is evidence, and a rule of thumb is only a guess.

#### 9. Retry with exponential backoff and jitter

A dependency returns 503 for ten seconds. Ten thousand clients retry immediately, again and again, and the dependency cannot recover. Picture a shop with a closed door, where every customer knocks at the same moment, every second, and nobody can get in while the door is shut. The idea is to wait longer after each failure, and to randomise the wait so that clients do not retry in lockstep.

Full jitter means the delay is a uniform random number between zero and the current ceiling. The ceiling doubles each attempt and is capped. The randomness is what spreads the retries across time, so a thousand clients that failed together do not all come back together.

Without jitter, a thousand clients that all failed at the same moment would wait the same amount and retry at the same moment, and the dependency would see the same spike again. With full jitter, the retries spread out across the whole wait window, and the load arrives as a smooth slope instead of a wall.

```python
"""Retry with exponential backoff and jitter. Sleep and randomness are injected.

The herd simulation and the retry-budget maths live in c21_backoff_math.py (chapter 20.21).
"""
import random

def backoff_delay(attempt, base=0.1, cap=5.0, rng=random.random):
    """Full jitter: uniform between 0 and min(cap, base * 2**attempt). attempt starts at 0."""
    ceiling = min(cap, base * (2 ** attempt))
    return rng() * ceiling

class RetryableError(Exception):
    pass

def call_with_retry(fn, max_attempts=5, base=0.1, cap=5.0, deadline_s=None,
                    sleep=None, rng=random.random, clock=None):
    """Call fn(); retry RetryableError with full jitter. Other exceptions propagate at once.

    deadline_s bounds the total time. We never sleep past it.
    """
    import time
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    start = clock()
    for attempt in range(max_attempts):
        try:
            return fn()
        except RetryableError:
            if attempt == max_attempts - 1:
                raise
            delay = backoff_delay(attempt, base, cap, rng)
            if deadline_s is not None and clock() - start + delay >= deadline_s:
                raise
            sleep(delay)
```

The herd simulation and the retry-budget arithmetic are in `c21_backoff_math.py` and chapter 20.21. Here you need only the template and the discipline around it. Randomness and sleep are injected, so the tests assert exact delays without waiting: with the random value fixed at 1, attempts 0 and 3 wait 0.1 and 0.8 seconds, and attempt 30 is capped at 5. Injecting the sleep and the randomness is what makes a retry loop testable at all.

Three rules make the answer senior. Retry only errors that are safe to retry, which in the code is a dedicated exception type, and let everything else propagate at once. Bound the total time with a deadline and never sleep past it. And only retry operations that are idempotent, or carry an idempotency key. An idempotent operation gives the same result when it runs twice, so a retry cannot charge a customer twice.

A common way to present the three rules is to name them in order, safe errors first, then the deadline, then idempotence. Each rule closes a different way that a retry can make an outage worse, so naming all three shows you have thought about the failure, not only the timing.

Decide: say "capped exponential backoff with full jitter, a deadline and a retry budget" as one phrase. The phrase names every part of the answer, so the interviewer hears the whole design in one breath.

#### 10. Topological sort and cycle detection

You must start services in an order where each service's dependencies are up first. Or a Terraform-like tool must apply resources in dependency order. The graph has an edge from each service to the things it needs. A valid order exists exactly when there is no cycle. Picture a set of building blocks where each one rests on others, and you must place the base pieces before the pieces that rest on them.

Kahn's algorithm: count how many unmet dependencies each node has, start with those at zero, and each time you finish a node, reduce the count of the nodes that waited on it. If nodes remain at the end, they are on a cycle or blocked by one. The method is a queue of ready work, and each finished item unlocks the items that were waiting for it.

Here is the method in plain steps. Count the open dependencies of each service. Put every service with no open dependencies into a queue. Take one from the queue and write it to the output. For each service that was waiting on it, subtract one open dependency, and queue it if the count reaches zero. Repeat until the queue is empty.

```python
"""Dependency graphs: topological order, cycle detection, BFS shortest path."""
from collections import deque

def topo_order(deps):
    """deps maps node -> list of nodes it depends on (they must come first).

    Kahn's algorithm. Returns (order, cycle_nodes). cycle_nodes is empty when the
    graph is acyclic. Otherwise it holds every node that is on a cycle or blocked by one.
    Ties are broken alphabetically so the order is deterministic.
    """
    nodes = set(deps)
    for ds in deps.values():
        nodes.update(ds)
    indeg = {n: 0 for n in nodes}
    dependents = {n: [] for n in nodes}
    for n, ds in deps.items():
        for d in set(ds):
            indeg[n] += 1
            dependents[d].append(n)
    ready = sorted(n for n in nodes if indeg[n] == 0)
    queue, order = deque(ready), []
    while queue:
        n = queue.popleft()
        order.append(n)
        newly = []
        for m in dependents[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                newly.append(m)
        queue.extend(sorted(newly))
    stuck = sorted(nodes - set(order))
    return order, stuck

def find_cycle(deps):
    """Return one cycle as a list [a, b, ..., a] following dependency edges, or None. DFS colours."""
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {}
    stack_path = []

    def visit(n):
        colour[n] = GREY
        stack_path.append(n)
        for d in sorted(set(deps.get(n, ()))):
            c = colour.get(d, WHITE)
            if c == GREY:
                return stack_path[stack_path.index(d):] + [d]
            if c == WHITE:
                found = visit(d)
                if found:
                    return found
        stack_path.pop()
        colour[n] = BLACK
        return None

    for n in sorted(deps):
        if colour.get(n, WHITE) == WHITE:
            found = visit(n)
            if found:
                return found
    return None

def shortest_path(graph, src, dst):
    """BFS on an unweighted graph. Return the node list or None. Mark nodes when enqueued."""
    if src == dst:
        return [src]
    parent = {src: None}
    queue = deque([src])
    while queue:
        n = queue.popleft()
        for m in graph.get(n, ()):
            if m not in parent:
                parent[m] = n
                if m == dst:
                    path = [m]
                    while parent[path[-1]] is not None:
                        path.append(parent[path[-1]])
                    return path[::-1]
                queue.append(m)
    return None

def reachable(graph, src):
    """Iterative DFS. Recursion would hit Python's limit on a long chain of services."""
    seen, stack = {src}, [src]
    while stack:
        n = stack.pop()
        for m in graph.get(n, ()):
            if m not in seen:
                seen.add(m)
                stack.append(m)
    return seen

def blast_radius(deps, failed):
    """Services that transitively depend on `failed`."""
    rev = {}
    for n, ds in deps.items():
        for d in ds:
            rev.setdefault(d, []).append(n)
    return reachable(rev, failed) - {failed}
```

Cost is O(V + E). The function returns the order plus the stuck nodes, which gives cycle detection for free. For a precise report, `find_cycle` walks depth-first with three colours and returns the actual loop. A grey node found again means you came back to something on the current path. The test cross-checks the two methods against each other on random graphs, so the two answers must match.

Chapter 20.24 shows a plan ordering resources. This is the general algorithm, not a description of Terraform internals. If the interviewer asks how a real tool orders its work, say that the algorithm is the general idea and that you would check the tool's documentation for its details.

Decide: ask "what should happen on a cycle", because the answer is an error naming the cycle, not an empty result. An empty result looks like success, and a silent success is the worst outcome for a deploy.

#### 11. BFS, DFS and shortest path on a service graph

A database fails. Which services are affected? Or: what is the fewest hops between two network devices? Breadth-first search explores in rings of increasing distance, so the first time it reaches the target is the shortest route when every edge costs the same. Depth-first search follows one path as far as it goes and is the natural tool for "what is reachable". Both answers matter during an incident, and the question you are asked tells you which search to reach for.

During an incident, the two questions often come one after another. First, what breaks. Second, what is the fastest safe route back. The first is a reachability question, and the second is an ordering question. Saying so out loud helps the interviewer see that you are solving the right problem at each moment.

The code above has all three. `shortest_path` marks a node as seen when it is added to the queue, not when it is removed. Marking late lets the same node enter the queue many times and can make the search exponential on dense graphs. `reachable` is iterative with a stack, and the test builds a chain of 50,000 services to show that a recursive version would hit Python's recursion limit. `blast_radius` reverses the edges and reuses `reachable`, so one function answers the question "who depends on this" by walking the graph backwards.

The cost is O(V + E). Each node is visited once and each edge is looked at once, so the total work grows with the size of the map of services. That is why the same code handles a small dependency graph and a large one without changing shape.

Decide: if edges are unweighted and you want the fewest hops, say BFS. If they have costs, say Dijkstra. The question about costs is the one that decides which algorithm you need.

#### 12. Union-find

Fifty nodes report errors. Some pairs are linked, for example by sharing a switch. How many separate failure clusters are there? Union-find answers "are these two in the same group" and "merge these two groups" in near-constant time. Each group has a root, `find` follows parents up to the root, and `union` points one root at the other. Think of it as a set of small teams, where each team has a leader and a merge means one leader reports to the other.

Picture a small map of racks, where a line between two racks means they share a switch. If both racks are failing and they share a switch, they probably belong to one incident. Union-find lets you walk the list of links once and collect the racks into clusters, without building the full map first.

```python
"""Union-find with path compression and union by size."""

class UnionFind:
    def __init__(self, items=()):
        self.parent, self.size = {}, {}
        self.components = 0
        for x in items:
            self.add(x)

    def add(self, x):
        if x not in self.parent:
            self.parent[x], self.size[x] = x, 1
            self.components += 1

    def find(self, x):
        self.add(x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:       # path compression, iterative
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if self.size[ra] < self.size[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]
        self.components -= 1
        return True

    def groups(self):
        out = {}
        for x in self.parent:
            out.setdefault(self.find(x), set()).add(x)
        return list(out.values())

def failing_clusters(failing_nodes, links):
    """Groups of failing nodes that are connected by links between failing nodes."""
    bad = set(failing_nodes)
    uf = UnionFind(bad)
    for a, b in links:
        if a in bad and b in bad:
            uf.union(a, b)
    return sorted(sorted(g) for g in uf.groups())
```

Two optimisations make it fast. Path compression flattens the tree during `find`, so the next lookup goes straight to the root. Union by size attaches the smaller tree under the larger, which keeps the trees shallow in the first place. Together they give an amortised cost treated as constant. Amortised means that a single slow call can happen, but the average over many calls stays small.

The test compares the component count against a brute-force merge of sets on random edge lists. The `failing_clusters` function is the SRE form: only links between two failing nodes count, so a healthy switch does not join clusters. In the interview, ask whether a shared healthy switch should connect them, because the answer depends on whether the switch is a real path for the fault.

Decide: for a stream of "these two are connected" facts, use union-find. For a one-time traversal of a graph you already hold, BFS is fine. Union-find is for facts that arrive over time, and BFS is for a graph that is already in memory.

#### 13. Binary search on the answer

You do not know the right timeout. You do have a yes-or-no test: with this timeout, do at least 99 percent of requests succeed? Because a larger timeout can only help, the answers go no, no, no, yes, yes, yes. Binary search finds the flip point in a handful of checks, even if each check is expensive. The search does not need to know the shape of the curve, only that the answer flips once.

Picture a team that must choose a timeout for a client library. Too short, and healthy requests fail. Too long, and a stuck request holds a connection for a long time. The search asks only one question at each step: at this timeout, is the target met? Each answer narrows the range by half.

```python
"""Binary search on the answer: find the smallest value for which a monotonic check passes."""
import math

def first_true(lo, hi, ok):
    """Smallest x in [lo, hi] with ok(x) True, assuming ok is False...False True...True.

    Returns hi + 1 if ok is never True. Integer search, so it always terminates.
    """
    while lo <= hi:
        mid = (lo + hi) // 2
        if ok(mid):
            hi = mid - 1
        else:
            lo = mid + 1
    return lo

def min_replicas(peak_rps, per_replica_rps_fn, max_replicas=10_000):
    """Fewest replicas whose total capacity covers peak_rps, when per-replica
    capacity falls as replicas are added (shared-state overhead). Monotonic in n.
    """
    def ok(n):
        return n * per_replica_rps_fn(n) >= peak_rps
    n = first_true(1, max_replicas, ok)
    return None if n > max_replicas else n

def min_timeout_ms(latencies_ms, target_success):
    """Smallest integer timeout that lets at least target_success of requests finish."""
    n = len(latencies_ms)
    ok = lambda t: sum(x <= t for x in latencies_ms) >= math.ceil(target_success * n)
    return first_true(0, int(max(latencies_ms)) + 1, ok)

def min_window_hours(job_hours, nodes):
    """Smallest maintenance window (hours per node) so that jobs, run in the given order
    and split into at most `nodes` contiguous groups, each fit in the window.
    This is the classic 'split array largest sum' form of the pattern.
    """
    def ok(cap):
        groups, load = 1, 0
        for j in job_hours:
            if load + j > cap:
                groups += 1
                load = 0
            load += j
        return groups <= nodes

    return first_true(max(job_hours), sum(job_hours), ok)

def float_search(lo, hi, ok, iterations=60):
    """Binary search on reals: fixed iteration count, never `while lo != hi`."""
    for _ in range(iterations):
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    return hi
```

The template `first_true` is the one to memorise. It returns `hi + 1` when nothing passes, so the caller must test for that. Forgetting that last check is the most common bug in this pattern, and the function's docstring says it on purpose.

The examples are the SRE forms. `min_replicas` finds the fewest replicas that cover peak traffic when per-replica capacity falls as replicas are added, so you cannot just divide. The test compares it to a linear scan. `min_timeout_ms` returns the smallest integer timeout that lets a target fraction finish. `min_window_hours` is the classic split-array problem, framed as the shortest maintenance window that lets a fixed job order run on a given number of nodes. The test compares it to brute force on 100 random inputs. `float_search` uses a fixed number of iterations because a real-valued loop that tests equality may never end.

The cost is O(log range) calls to the check, so the total is that times the cost of one check. State both, because a cheap check that runs many times and an expensive check that runs a few times can have very different bills.

Decide: whenever a problem asks for "the minimum X such that something holds", and bigger X never makes it worse, search on X. The phrase "bigger never hurts" is the test that tells you the pattern applies.

#### 14. Streaming percentiles, and why you never average percentiles

The latency SLI is p99. Servers handle millions of requests, so you cannot store every latency. Systems Performance, chapter 2, lists latency as an average or a percentile, and the percentile is the one that reveals the tail users feel. Three ideas follow, and each one answers a different part of the problem: what the percentile means, how to keep a sample of it, and how to keep a histogram of it.

First, the exact definition. The nearest-rank percentile is the smallest value with at least p percent of the samples at or below it. That is what `percentile` computes, and the tests include a single-element list and an empty list, because those are the two cases that break careless code.

Picture a list of response times written out in order, with the smallest on the left. The p95 is the value that most of the list sits at or below, with only the slowest few above it. Writing the list out first is the easiest way to check the function against a small example.

Second, a reservoir sample keeps k values chosen uniformly from a stream of unknown length. After the first k, item number n replaces a random slot with probability k over n. The effect is that every item seen so far has the same chance of being in the sample, however long the stream has run.

Third, a fixed-bucket histogram counts how many samples fall in each of a set of buckets with geometric spacing. This is the idea behind a Prometheus histogram. Its memory depends on the number of buckets, not on the traffic, and histograms from many servers add bucket by bucket. The Prometheus histogram guide says the error is limited by the width of the bucket the quantile falls in. The error depends on the bucket ratio. I measured it on 200,000 lognormal samples. The exact p99 was 551.79. A ratio of 1.1 with 123 buckets gave 593.35, and a ratio of 1.02 with 584 buckets gave 553.93. Finer buckets, smaller error. The trade is memory for accuracy, and you can choose the point on that curve.

```python
"""Streaming percentiles: exact, reservoir sample, fixed-bucket histogram, and the averaging trap."""
import bisect
import math
import random

def percentile(sorted_vals, p):
    """Nearest-rank percentile, p in (0, 100]. The smallest value with at least p% at or below it."""
    if not sorted_vals:
        raise ValueError("empty")
    if not 0 < p <= 100:
        raise ValueError("p must be in (0, 100]")
    rank = math.ceil(p / 100 * len(sorted_vals))
    return sorted_vals[rank - 1]

class Reservoir:
    """Algorithm R: a uniform random sample of k items from a stream of unknown length."""

    def __init__(self, k, rng=None):
        self.k, self.n, self.items = k, 0, []
        self.rng = rng or random.Random()

    def add(self, x):
        self.n += 1
        if len(self.items) < self.k:
            self.items.append(x)
        else:
            j = self.rng.randrange(self.n)      # 0 .. n-1 inclusive
            if j < self.k:
                self.items[j] = x

    def percentile(self, p):
        return percentile(sorted(self.items), p)

class LogHistogram:
    """Fixed buckets with geometric boundaries, like a Prometheus histogram.

    Memory is the number of buckets. Error is bounded by the bucket ratio.
    Histograms from many servers can be added bucket by bucket.
    """

    def __init__(self, lo=1.0, hi=100_000.0, ratio=1.1):
        self.bounds = []
        b = lo
        while b < hi * ratio:
            self.bounds.append(b)
            b *= ratio
        self.counts = [0] * (len(self.bounds) + 1)   # last bucket: above every bound

    def add(self, x):
        self.counts[bisect.bisect_left(self.bounds, x)] += 1

    def merge(self, other):
        assert self.bounds == other.bounds
        for i, c in enumerate(other.counts):
            self.counts[i] += c

    def quantile(self, q):
        """Upper bound of the bucket holding the q-th quantile, q in (0, 1]."""
        total = sum(self.counts)
        target = math.ceil(q * total)
        seen = 0
        for i, c in enumerate(self.counts):
            seen += c
            if seen >= target:
                return self.bounds[min(i, len(self.bounds) - 1)]
        raise ValueError("empty")

def average_of_p99s(groups):
    """The wrong way to get a fleet p99: average each server's p99."""
    return sum(percentile(sorted(g), 99) for g in groups) / len(groups)

def true_p99(groups):
    return percentile(sorted(x for g in groups for x in g), 99)
```

A t-digest is a more advanced sketch. At a high level it keeps a small set of clusters, each with a mean and a count, with very small clusters at the tails so extreme percentiles stay accurate, and two digests can be merged. It is not implemented in the code folder. If asked, describe that idea and say a library is the right choice in practice, because a well-tested library beats a quick implementation under pressure.

The trap in the last two functions is the one to remember. If a quiet server has 1,000 requests with p99 of 10 and a busy one has 10 requests with p99 of 100, the average of the two p99s is 55. The true p99 across all 1,010 requests is 12. The test asserts exactly those numbers. Averaging percentiles weights a server with ten requests as much as one with a thousand. **To combine servers, merge the histograms or the raw samples, then take the percentile.** The same rule explains why a Prometheus query for a fleet p99 uses `histogram_quantile` over summed bucket rates and not an average of per-instance quantiles. The Prometheus histogram guide shows `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))` as the good form. It says averaging quantiles gives statistically nonsensical values, and it adds that this works only while the bucket boundaries match across instances.

Decide: say "I would never average percentiles, I would merge histograms" before the interviewer has to ask. Saying it first shows that you know the trap and that you avoid it by design.

#### 15. String compression and parsing

The last two small patterns are text. A support engineer pastes a log line with a quoted message and asks what the fields are, or asks for a compressed form of a repeated string. Run-length encoding replaces a run of the same character by its count and the character. A tokeniser turns a line like `level=info msg="hello world"` into fields while respecting quotes.

A short way to say the tokeniser idea is "I read one character at a time, and I change state when I see a quote." That sentence names the approach, and it prepares you for the edge cases that follow.

```python
"""String compression and parsing: run-length encoding and a quote-aware tokeniser."""
import re

def rle_encode(s):
    out, i = [], 0
    while i < len(s):
        j = i
        while j < len(s) and s[j] == s[i]:
            j += 1
        out.append(f"{j - i}{s[i]}")
        i = j
    return "".join(out)

def rle_decode(s):
    """Decode '3a2b' style text. The input must not contain digits as data characters."""
    out, num = [], ""
    for ch in s:
        if ch.isdigit():
            num += ch
        else:
            if not num:
                raise ValueError("missing count before %r" % ch)
            out.append(ch * int(num))
            num = ""
    if num:
        raise ValueError("trailing count")
    return "".join(out)

def tokenize(line):
    """Parse logfmt text (key=value pairs, values may be quoted with backslash escapes) into a dict."""
    out, i, n = {}, 0, len(line)
    while i < n:
        while i < n and line[i] == " ":
            i += 1
        if i >= n:
            break
        j = i
        while j < n and line[j] not in "= ":
            j += 1
        key = line[i:j]
        if j >= n or line[j] == " ":
            out[key] = ""
            i = j
            continue
        j += 1  # skip '='
        if j < n and line[j] == '"':
            j += 1
            buf = []
            while j < n and line[j] != '"':
                if line[j] == "\\" and j + 1 < n:
                    j += 1
                buf.append(line[j])
                j += 1
            if j >= n:
                raise ValueError("unterminated quote")
            out[key] = "".join(buf)
            i = j + 1
        else:
            k = j
            while k < n and line[k] != " ":
                k += 1
            out[key] = line[j:k]
            i = k
    return out

def collapse_ids(path):
    """Normalise URL paths for metrics labels: /users/123/jobs/9f2c... -> /users/:n/jobs/:hex"""
    path = re.sub(r"/\d+(?=/|$)", "/:n", path)
    return re.sub(r"/[0-9a-f]{8,}(?=/|$)", "/:hex", path)
```

Both are O(n). Run-length encoding has two classic traps. When the count has more than one digit, decoding must read all the digits, and the test uses a run of 25. And the format is ambiguous when the data itself contains digits, so the decoder documents that restriction and rejects a missing count. A round-trip test over random strings proves the pair is consistent, which means encoding and then decoding gives back the original.

The tokeniser reads one character at a time with a small state machine. Inside quotes a backslash escapes the next character, and an unterminated quote raises an error. Python's `str.split` would break `"hello world"` apart, and that is the point of the exercise. The `collapse_ids` helper turns `/users/123/jobs/9f2c4a1b88` into a stable label, tying back to cardinality, which is why the same helper appears in the first section.

Decide: for any parser, write the three bad inputs first: empty, truncated, and the character that has a special meaning. Writing the bad inputs first gives the parser its shape before you write it.

#### 16. Basic concurrency: queues, counters and asyncio

An ingest service has a fast reader and slow writers. A counter is updated from many threads. A fan-out call asks five backends and must not wait for the slowest forever. These are the three concurrency questions an SRE round asks, and each one has a standard answer that is short to say and easy to get wrong.

```python
"""Basic concurrency: producer/consumer, a thread-safe counter, asyncio gather with timeouts."""
import asyncio
import queue
import threading

SENTINEL = object()

def run_pipeline(items, n_workers, work):
    """Producer puts items on a bounded queue. n_workers consumers apply work().

    Each worker gets one sentinel so it knows when to stop. Returns results in completion order.
    """
    q = queue.Queue(maxsize=10)          # bounded: a slow consumer slows the producer
    results, lock = [], threading.Lock()

    def worker():
        while True:
            item = q.get()
            if item is SENTINEL:
                return
            r = work(item)
            with lock:
                results.append(r)

    threads = [threading.Thread(target=worker) for _ in range(n_workers)]
    for t in threads:
        t.start()
    for it in items:
        q.put(it)
    for _ in threads:
        q.put(SENTINEL)
    for t in threads:
        t.join()
    return results

class Counter:
    """`self.n += 1` is read, add, write: three steps. Without the lock updates can be lost."""

    def __init__(self):
        self.n = 0
        self._lock = threading.Lock()

    def inc(self):
        with self._lock:
            self.n += 1

class UnsafeCounter:
    def __init__(self):
        self.n = 0

    def inc(self):
        self.n += 1

def hammer(counter, threads=8, per_thread=20_000):
    ts = [threading.Thread(target=lambda: [counter.inc() for _ in range(per_thread)])
          for _ in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return counter.n

async def fetch_all(fns, per_call_timeout, overall_timeout):
    """Run coroutine functions concurrently. Return a list of ('ok', value) or ('err', name).

    A slow call times out alone. The overall budget cancels whatever is still running.
    """
    async def one(fn):
        try:
            return ("ok", await asyncio.wait_for(fn(), per_call_timeout))
        except asyncio.TimeoutError:
            return ("err", "timeout")
        except Exception as e:
            return ("err", type(e).__name__)

    try:
        return await asyncio.wait_for(asyncio.gather(*(one(f) for f in fns)), overall_timeout)
    except asyncio.TimeoutError:
        return [("err", "overall_timeout")] * len(fns)
```

Producer and consumer. A bounded `queue.Queue` connects them, so a slow consumer slows the producer instead of letting memory grow. This is the same idea as the bounded request queue that Distributed AI Systems, chapter 9, recommends, with 503 as the overflow response. The producer sends one sentinel per worker so each worker knows when to stop. Without the sentinel, the workers would wait on the queue forever.

Picture a conveyor belt with a fixed length. The producer can only add items while there is room on the belt, and the workers take items off as they finish. When the belt is full, the producer waits, which is exactly the backpressure you want in a service under load.

The thread-safe counter. The Python FAQ for 3.12 says that `i = i+1` is not atomic and that, when in doubt, you should use a mutex. So the locked `Counter` is correct and `UnsafeCounter` is wrong by specification. Running the unsafe counter with 8 threads and 200,000 increments each on Python 3.12.7 reported exactly 1,600,000, so the race did not appear. That does not make it safe. The scheduler may switch between the bytecodes of the read, the add and the write, and other interpreter versions or other operations can lose updates. Never offer "it worked when I ran it" as a proof. Systems Performance, chapter 5, describes mutexes as making other threads block and wait off the CPU.

A simple way to remember the lesson is that the lock turns three steps into one. Without the lock, two threads can each read the same value, each add one, and each write back the same result. Two increments then leave the count one lower than it should be. The lock makes the read, add and write happen as one unit.

Asyncio. Fluent Python, chapter 21, shows `asyncio.gather` waiting for all awaitables and returning results in the order they were submitted. The 3.12 documentation adds that if one raises and `return_exceptions` is false, the exception propagates immediately and the other awaitables keep running. Our `fetch_all` therefore wraps each call so it never raises, gives each call its own timeout with `wait_for`, and puts an overall timeout around the whole gather. The tests show three different outcomes for a fast, a slow and a failing call, and that the overall timeout cancels everything. Python 3.11 added `asyncio.timeout` and `asyncio.TaskGroup` as the modern alternatives.

A simple mental model is a set of waiters in a restaurant. Each call is a table, and the gather is the host waiting for every table to finish. The per-call timeout is a rule that a slow table is cleared alone, and the overall timeout is a rule that the whole room closes at a fixed time.

For CPU-bound work, threads do not help in standard CPython because of the global interpreter lock, so use processes. For I/O-bound fan-out, threads or asyncio work. The question to ask is where the time goes: waiting on the network or computing on the processor.

Decide: name the bottleneck first, I/O or CPU, because the right tool follows from it. Naming the bottleneck is the step that turns a vague concurrency question into a concrete design.

### How to answer out loud

The rhythm for every coding question is the same. Restate the problem and ask two clarifying questions. Name the pattern. Say the plan and the complexity. Write the code, test it on a tiny example, then on edge cases. Finish with the follow-up you would expect. Five short questions follow, one for each of the patterns most often asked, and each answer is written as you might say it in the room.

Keep the rhythm in your head as a checklist of five short moves. Restate, pick the pattern, state the cost, write and test, then name the follow-up. A candidate who follows the same five moves each time sounds calm, and calm is what the interviewer hears first.

**Question 1. "Implement a rate limiter for 100 requests a minute per key."** Ask per key or global, one process or many, bursts or not. Name the four options, then choose the token bucket. Write `allow(now)` with a lazy refill. Say the memory is two numbers per key. Name the boundary burst of the fixed window, which is up to twice the limit, as the reason you rejected the simpler option. Expect follow-ups on idle-key eviction and a shared store, and say that a shared store is a different design with its own failure modes.

**Question 2. "Find the slowest ten endpoints in a huge log."** Say you will stream the file, not load it. Aggregate with a dictionary keyed by endpoint, then take the top ten with a size-ten heap. State O(n) for the pass and O(m log 10) for the heap over m endpoints. Ask whether slowest means the mean or p99. If p99, say you cannot keep every sample and would use a histogram per endpoint.

**Question 3. "Design an LRU cache."** Begin with the pair of needs: lookup by key and removal of the oldest. Offer `OrderedDict` in five lines. Then, if asked, draw the hash map pointing at nodes of a doubly linked list with sentinels, and walk through a get and an eviction. State O(1). Mention the zero-value trap, because it is the one most often missed in a live round.

**Question 4. "Given service dependencies, give a start order."** Say topological sort and Kahn's algorithm. Explain the in-degree counting in two sentences. Leftover nodes mean a cycle. State O(V + E). If the interviewer adds a cycle to the graph, name the cycle rather than returning an empty list.

**Question 5. "Retries: how would you write them?"** Say capped exponential backoff with full jitter, a total deadline, retries only for safe errors and idempotent calls, and a retry budget so a partial outage does not multiply load. Point to chapter 20.21 for the layered-amplification arithmetic. Expect the follow-up "why jitter", and answer that without it every client retries at the same instants.

### Worked scenarios

#### Scenario 1. A rolling error-rate alert with a quiet-period guard

A tired on-call engineer wakes up to a page that fires for a single failed request in the middle of the night. Problem. The on-call wants an alert when the five-minute error rate exceeds one percent. At 03:00 traffic is so low that one failed request out of two is a 50 percent rate. How do you build it, so that the page means something?

Reasoning. The window pattern gives the rate. The empty or tiny window gives a noisy result. So the alert needs a minimum number of requests as well as a rate threshold. A rate on its own is misleading when there is almost no traffic, and the minimum volume is what stops the noise from paging anyone.

Steps. Feed events into `RollingErrorRate`. Before alerting, read `len(r.events)` and require at least a stated minimum. Choose the minimum from the traffic: with 100 requests in the window, a single error is already one percent, so a minimum of a few hundred keeps one stray failure from paging anyone. That figure is an example, not a Nebius standard. Pick the number that matches your own traffic, and write it down with the reason.

Think of the minimum as a guard rail rather than a threshold. It does not say whether the service is healthy. It says whether the number is big enough to be worth reading at all, and that is a separate question that the interviewer may ask.

Answer. Window rate plus a volume floor. Memory is the number of events in the window, so at 10,000 requests a second and a 300-second window the deque would hold three million tuples. Say that this is too much and switch to per-second buckets of two counters, which is 300 entries. This bucket trick is the same window pattern with a coarser unit, and it trades a little precision for a large drop in memory.

#### Scenario 2. Fitting a maintenance job into GPU reservations

A planner has two nodes, a stack of reservations and a job that must fit somewhere before a deadline. Problem. A node has reservations `(0, 4)` and `(2, 6)` hours, and a second node has `(8, 10)`. All are half-open. How many nodes do you need for all three, and where can a two-hour job run?

Reasoning. The first two overlap during hours 2 to 4, so they need separate nodes, and `(8, 10)` can reuse either. `min_gpu_nodes` returns 2. For the job, `free_slots` on the first node, after merging to `(0, 6)`, leaves `(6, 8)` and `(8, 10)` free. Walk the timeline on paper before you trust the function, because the picture makes the gaps obvious.

Answer. Two nodes, and the job fits at hours 6 to 8 on the first. Your first reply to a real request should be whether reservations are per node or pooled, because that answer changes the whole model.

#### Scenario 3. Which services break, and what starts first

A network outage has just been announced, and the team asks which services will break and in what order to bring them back. Problem. The dependency map is `api -> db, cache`, `cache -> net`, `db -> net`, and `web -> api`. The network layer goes down. What is the blast radius, and in what order do you bring things back?

Reasoning. Blast radius is every service that transitively depends on `net`. `blast_radius(deps, "net")` reverses the edges and walks. It returns `cache`, `db`, `api` and `web`. Recovery order is the topological order, with `net` first, then `cache` and `db`, then `api`, then `web`. The order is deterministic because ties are broken alphabetically, which means the team gets the same plan every time they run it.

A useful habit is to read the reversed edges aloud. If the network depends on nothing, every line that starts at the network leads to a service that is affected. That sentence explains the reverse walk without a diagram.

Answer. Everything except `net` is affected, and the start order is `net, cache, db, api, web`. The tests assert the blast radius and a topological order for a graph of this shape. If someone later adds `net -> web`, the graph has a cycle, and `topo_order` returns the stuck nodes and `find_cycle` names the loop. The correct behaviour is to refuse to proceed and print the cycle, so that the team fixes the map before they restart anything.

### Drill questions

1. What does a deque buy you over a list in a sliding window?

<details><summary>Answer</summary>

Removing from the front of a deque is constant time. On a list it shifts every other element.

</details>

2. In the maximum-of-window algorithm, why is the work O(n) when there is a loop inside the loop?

<details><summary>Answer</summary>

Each index is appended once and removed once. The inner loop only removes, so the total number of removals across the whole run is at most n.

</details>

3. Why does a fixed-window limiter allow twice the limit, and which algorithms avoid it?

<details><summary>Answer</summary>

The counter resets at the boundary, so a client can send the full limit just before it and again just after. The sliding log avoids it exactly, the sliding counter approximately, and the buckets through continuous refill.

</details>

4. Token bucket or leaky bucket for protecting a GPU endpoint that tolerates short bursts?

<details><summary>Answer</summary>

Token bucket. It passes a burst up to the bucket size and enforces the long-run rate. The leaky bucket smooths output and rejects bursts the backend could take.

</details>

5. What goes wrong if an LRU node does not store its key?

<details><summary>Answer</summary>

When you evict the tail node, you must delete its entry from the hash map. Without the key in the node, you cannot find which map entry to delete, and the map keeps a stale pointer.

</details>

6. Why use virtual nodes, and what did the measurement show?

<details><summary>Answer</summary>

With one point per node the arcs are uneven. In my run the busiest of 10 nodes had 1.935 times the mean load with 1 point and 1.035 times with 1,000.

</details>

7. Why is modulo hashing a poor choice when replicas change?

<details><summary>Answer</summary>

Changing the divisor changes the owner of almost every key. In the test, going from 10 to 11 nodes moved over 85 percent of keys with modulo and between 5 and 15 percent with the ring, close to one in eleven.

</details>

8. What are the three parts of a senior retry answer beyond "backoff"?

<details><summary>Answer</summary>

Full jitter, a total deadline, and retrying only safe errors on idempotent operations. A retry budget is the fourth, in chapter 20.21.

</details>

9. How does Kahn's algorithm tell you there is a cycle?

<details><summary>Answer</summary>

It removes nodes whose dependencies are done. If nodes are left over, they are on a cycle or wait on one.

</details>

10. A quiet server has p99 of 10 ms over 1,000 requests and a busy one p99 of 100 ms over 10 requests. What is the fleet p99, and why is the average wrong?

<details><summary>Answer</summary>

In the test the true p99 over all 1,010 requests is 12 ms, while the average of the two p99s is 55 ms. The average gives a server with ten requests as much weight as one with a thousand. Merge histograms or samples first, then compute the percentile.

</details>

### Common mistakes and weak answers

| Weak answer | What loses points | Say instead |
|---|---|---|
| Starts typing at once | The interviewer cannot hear your reasoning | "I will restate, pick the pattern, give the cost, then code" |
| Loads the whole log into a list | Fails on large input | "I will iterate the file line by line and aggregate" |
| Fixed-window limiter with no comment | Misses the boundary burst | "This allows up to 2x at the edge, so I prefer a token bucket" |
| Uses `hash()` for a ring | Not stable between processes | "A stable hash such as SHA-256" |
| Averages p99 values | Statistically wrong | "I merge histograms, then take the quantile" |
| Retries with no jitter or deadline | Creates herds, outlives the caller | "Capped backoff, full jitter, a deadline, a budget" |
| Recursive DFS on a long chain | Hits the recursion limit | "Iterative with an explicit stack" |
| "It worked when I ran it" on a race | Proves nothing | "The docs say it is not atomic, so I use a lock" |
| A default of `[]` for a mutable argument | Learning Python, chapter 17, notes defaults keep state between calls | Use `None` and create the list inside |
| Claims a speedup without measuring | Unsupported | "O(n log k) versus O(n log n), and I would measure" |

## 20.10 Complexity, latency numbers and measuring your own code

![Complexity, latency and measuring code](/img/linux-prelims/nb-210-complexity.jpg)

*Figure: Big-O table, latency ladder, timeit and cProfile.*

### What the interviewer is testing

Picture the moment after you finish a coding answer. The interviewer leans back and asks, "What is the complexity, and would it survive ten million items?" That follow-up is what this chapter prepares you for. It serves the coding round, and it feeds the design round too, where the plan lists "estimate performance and compute".

You do not need to memorise a long table to answer it well. You need to name the sizes involved, compare the cost of each step, and say when a measurement is worth more than an estimate. Those three habits show up in every answer below.

One secondary source says candidates should know "Numbers Every Programmer Should Know". Whether Nebius asks it is not verified. So treat the latency table in the core ideas as practice for estimating, not as a quiz you are certain to face.

A realistic question in the interviewer's voice: "Your function checks each of 10 million log lines against a list of 5,000 blocked IPs. Is that fine? Then tell me how you would measure it."

### The core ideas

#### 1. Say Big-O in a way that survives a follow-up

You are halfway through a log processor, and you write `if ip in blocked` inside a loop. You say "that is O(n)", and the interviewer asks, "n of what?" That one question is the whole test, so it is worth preparing for.

Big-O is a short way of saying how the work grows as the input grows. It leaves out the speed of your particular machine and keeps only the shape of the curve. The letter n stands for the size of the input, and O(n) means the work grows in step with that size. An answer that names no size is the answer that invites the follow-up.

Here is the loop in plain steps. For each log line, Python takes the address and walks the blocked list from its first entry. It compares the address with each entry until it finds a match or reaches the end. For an address that is not blocked, the walk visits every entry. Multiply that full walk by 10 million lines and you have the cost the interviewer is pointing at. Write the steps out like this before you name a big-O, because the steps make the cost obvious.

Start every complexity answer by naming the variables. Here there are two: the number of log lines, which we call n, and the number of blocked addresses, which we call m. A list scan costs O(m) per line, so the loop costs O(n times m). Make the blocked list a set, and the cost per line drops to O(1) on average, so the loop costs O(n). Say "on average" because a hash table can slow down when many keys land in the same slot. A hash table turns each key into a slot number with a hash function, and two keys that land in the same slot are called a collision.

Amortised cost is the other phrase that gets probed. Appending to a Python list is usually cheap, but sometimes the list has no spare room. Then it must grow and copy its items into a bigger block. Think of a coat rack with a few spare hooks. Most coats go onto a free hook at once. Now and then you buy a longer rack and move every coat across. That move is the expensive part, but it happens rarely, so averaged over many appends the cost per append is constant. A check on one machine shows it. Appending 64 items changed the list's allocated size only 8 times, so most appends did no copying.

Name worst case against average case too. Fluent Python, chapter 3, explains that a dict or set derives an index from the key's hash. Chapter 2 says Python's sort is Timsort, which adapts to how ordered the data is, so sorted input sorts faster. Naming both cases protects you. An answer of "O(1)" with no qualifier sounds careless to an experienced interviewer, because a hash table really can slow down.

**Name the variables, say average or worst case, then give the cost.** Next time you write a loop, say its cost in terms of the sizes you can name, before anyone asks.

#### 2. The hidden costs of Python operations, measured

You review code that looks like O(n) and runs like O(n squared). Python hides the cost behind a short operator, so a one-line change can change the whole complexity. A reviewer who has measured these operators spots the trap quickly, and a reviewer who has not may approve it.

The table below comes from `c10_complexity_bench.py`, which ran on an Apple M3 laptop with 24 GB of memory, macOS, and CPython 3.12.7. CPython is the standard Python interpreter, the program that reads and runs your code. Each time is the best of several repeats, a method explained later in this chapter. Your numbers will differ, and the ratios matter more than the digits.

| Operation | Small size | Large size | What it shows |
|---|---|---|---|
| `x in list`, last item | 3.2 us at 1,000 | 330 us at 100,000 | Cost grows with list length |
| `x in set` | 0.015 us at 1,000 | 0.015 us at 100,000 | Cost does not grow |
| `list.insert(0, x)` | 0.61 us at 1,000 | 30 us at 100,000 | Shifts every item |
| `deque.appendleft(x)` | 0.014 us at 1,000 | 0.16 us at 100,000 | Flat, within noise |
| `s += 'ab'`, one reference | 0.30 ms for 10,000 pieces | 6.6 ms for 200,000 | About linear |
| `s += 'ab'`, a second reference held | 1.5 ms for 10,000 pieces | 25 ms for 40,000 | Four times the data, about 17 times the time |
| `sorted`, 1 million floats | 127 ms random | 22 ms already sorted | Timsort uses existing order |

Read the table row by row, and ask the same question each time: does the cost grow when the size grows? The first two rows make the point. A list search gets slower as the list grows, while a set lookup stays flat. The insert row shows the same pattern at the front of a list, and the deque row shows that a different structure can stay flat at both sizes.

A useful habit in a review is to match each operator in the code with a row in the table. If the code writes `x in list` inside a loop over another list, you have a nested scan, and the table tells you the inner part grows with the size of the list. Matching the code to a row like this takes a few seconds and often finds the problem that a quick read misses.

The official Python documentation page "Time complexity of built-in types" lists `list.pop(0)` and `list.insert(0, x)` as O(n), `x in list` as O(n), set and dict lookups as O(1) on average and O(n) in the worst case, and `list.append` as O(1) amortised. The collections page gives deque appends and pops at either end as O(1). A deque is a double-ended queue, a structure built to add and remove at both ends. Fluent Python, chapter 2, says inserting at the head of a list is costly because the whole list shifts in memory. It recommends `collections.deque` for both ends, and warns that removing from the middle of a deque is not fast.

The string result needs care. The textbook says `+=` on strings is quadratic, and the first run showed no such thing. Quadratic means the work grows much faster than the size, so the textbook warning deserves respect. CPython can resize a string in place when nothing else refers to it. That is an implementation detail, so do not rely on it. When a second reference was kept to the string, the optimisation was defeated, and four times the data cost about 17 times the time. A sentence that holds up in the room is "it is quadratic in general, CPython sometimes hides it, so I use join".

For the opening question the membership gap matters most. At 100,000 items a list scan took 330 microseconds and a set lookup 0.015, a factor of about 22,000. That gap is the reason the blocklist answer changes from a scan to a set.

**When a loop contains `in`, ask what the container is.** Check list, tuple and string containers first, because the same word hides different costs.

#### 3. Space against time

Picture a service that starts running out of memory some time after someone adds a cache to speed it up. The cache worked, but nobody counted what it cost. This section is about counting that cost, because interviewers listen for it.

The set is not free. A set of 100,000 integers reported 4.19 MB and a list of them 0.8 MB, both ignoring the integer objects themselves. The set bought a lookup thousands of times faster for about five times the container memory. Both figures leave out the integer objects, because the list and the set only hold references to them, so the real totals are larger.

That is the general trade. A hash index, a cache or a precomputed table spends memory to avoid repeating work. You pay once in space so that every later lookup is quick.

Three questions help you decide whether the trade is worth it. How often is the lookup done? How large is the table? How much memory can the service spare? A set that is checked on every line of a large job, and holds a modest list of items, usually pays for itself. A set that is built once and read only a handful of times may not be worth the memory, and a plain list is then the honest choice.

The KV cache in chapter 20.12 is the same trade in serving: GPU memory spent so attention is not recomputed. KV stands for key and value, the two sets of numbers an attention layer keeps for each token it has already processed. Chapter 20.18 shows the engine recomputing when that memory runs out. State the memory cost in your answer. "I would use a set" is half an answer, and "a set, which costs a few megabytes for 5,000 addresses" is a whole one.

#### 4. The latency numbers, with sources and dates

An interviewer says, "How long does a network call take compared with reading memory?" You need a ruler in your head before you can answer. By ruler I mean a short list of how long common operations take, from the fastest to the slowest. Here are three printed sources. Each has an age, and hardware has changed since all of them, so use the table for ratios and orders of magnitude.

The first is Jeff Dean's keynote slides "Designs, Lessons and Advice from Building Large Distributed Systems", given at LADIS 2009. The file's creation date is October 2009. Its slide "Numbers Everyone Should Know" is the table below. The second is an undated Dean slide set, "Software Engineering Advice from Building Large-Scale Distributed Systems", with older values for a few rows. The third is Peter Norvig's page "Teach Yourself Programming in Ten Years", which lists a similar table without the datacenter round trip.

Read the table from the top down, as if it were a ladder. The rungs near the top are the cheap operations, and each rung down costs more. The right-hand column divides each time by the time of a main memory read, so it tells you how many memory reads fit inside each operation. A ratio is often easier to remember than a raw time.

| Operation | Time in 2009 slide | Time as a ratio to a memory read |
|---|---|---|
| L1 cache reference | 0.5 ns | 0.005 |
| Branch mispredict | 5 ns | 0.05 |
| L2 cache reference | 7 ns | 0.07 |
| Mutex lock/unlock | 25 ns | 0.25 |
| Main memory reference | 100 ns | 1 |
| Compress 1K bytes with Zippy | 3,000 ns | 30 |
| Send 2K bytes over 1 Gbps network | 20,000 ns | 200 |
| Read 1 MB sequentially from memory | 250,000 ns | 2,500 |
| Round trip within same datacenter | 500,000 ns | 5,000 |
| Disk seek | 10,000,000 ns | 100,000 |
| Read 1 MB sequentially from disk | 20,000,000 ns | 200,000 |
| Send packet CA to Netherlands and back | 150,000,000 ns | 1,500,000 |

The older Stanford slides list mutex lock/unlock at 100 ns and reading 1 MB from disk at 30,000,000 ns. Norvig's table gives a disk seek of 8,000,000 ns. The digits move between versions and the orders of magnitude do not. When two sources disagree on a digit, quote the order of magnitude and say so. An interviewer would rather hear the right order of magnitude, stated as roughly right, than a precise figure you cannot defend.

A newer ruler comes from Systems Performance, chapter 2, in its table of latency scales. It gives main memory access at 100 ns, a solid-state disk I/O at 10 to 100 microseconds, a rotational disk I/O at 1 to 10 ms, and an internet round trip from San Francisco to New York at 40 ms. It scales this to human time: if one CPU cycle took one second, a memory access would take about 6 minutes. That scaling helps in an interview, because a second and a minute are easier to feel than nanoseconds.

For inference numbers, such as KV bytes per token or GPU memory bandwidth, use the table in chapter 20.12 and do not copy it from here. The 500 microsecond figure is from 2009. A round trip on current cloud hardware was not measured, and Nebius has not published its network latencies. Say "half a millisecond is the 2009 figure, and today I would measure it".

**Remember the rungs: nanoseconds for cache and memory, microseconds for flash, milliseconds for a disk or datacenter hop, tens of milliseconds for a continent.** Say the year when you quote a figure, so the listener knows how old it is.

#### 5. Arithmetic that makes the numbers useful

Suppose you are on a design call, and someone proposes a service that makes a long chain of calls for every user request. The table of times does not tell you whether that is a problem. You have to divide one time by another before you can say anything useful.

A table of times does nothing on its own until you divide one entry by another. The first division is the one to practise. A round trip in the same datacenter takes 500,000 ns and a memory read takes 100 ns. The ratio is 5,000, so one network round trip costs as much as 5,000 memory reads. A cache in the same process that avoids one network call pays for thousands of reads.

The same division shows why chatty designs fail. Twenty sequential calls cost 20 times 0.5 ms, which is 10 ms, before any work is done. Dean's slides make the point with an image page: 30 sequential reads cost about 560 ms, and issuing them in parallel cut it to about 18 ms. Parallel work has its own cost, as the next section shows.

The second piece of arithmetic is what a nine in an availability target means in requests. At 99.9 percent, one request in a thousand may fail. Out of one million requests that is 1,000 failures. Over a 24-hour day, the same target allows 86.4 seconds of total failure. Say both forms. Teams often write these targets as percentages, and the percentage hides how many failures a user will actually see. Chapter 20.19 turns this into error budgets, which is the amount of failure a service is allowed to spend.

The third piece is queueing. Queueing is the wait in line. When a server is busy, a new request can arrive to find it occupied, so it waits. Systems Performance, chapter 2, gives the M/D/1 formula for mean response time, r equals s times two minus u, divided by two times one minus u. Here s is service time and u is utilisation. M/D/1 is a queue model with random arrivals and fixed service times. The script `c10_latency_math.py` computes the results. At 50 percent busy the response time is 1.5 times the service time. At 80 percent it is 3 times. At 90 percent it is 5.5 times, and at 95 percent it is 10.5 times. Systems Performance summarises that beyond 60 percent utilisation the average response time doubles. The model is simplified, so treat it as a shape. AI Systems Performance Engineering, chapter 16, says p95 latency can rise steeply as load nears a limit.

```python
# code/part20/c10_latency_math.py
"""Latency numbers and the arithmetic that makes them useful.

The table is the one on the last slides of Jeff Dean's LADIS 2009 keynote,
"Numbers Everyone Should Know". Hardware has changed since 2009, so use the
table for orders of magnitude and ratios, never for a prediction.
"""
import math

# name -> nanoseconds, copied from the 2009 slide
DEAN_2009_NS = {
    "L1 cache reference": 0.5,
    "Branch mispredict": 5,
    "L2 cache reference": 7,
    "Mutex lock/unlock": 25,
    "Main memory reference": 100,
    "Compress 1K bytes with Zippy": 3_000,
    "Send 2K bytes over 1 Gbps network": 20_000,
    "Read 1 MB sequentially from memory": 250_000,
    "Round trip within same datacenter": 500_000,
    "Disk seek": 10_000_000,
    "Read 1 MB sequentially from disk": 20_000_000,
    "Send packet CA->Netherlands->CA": 150_000_000,
}

def ratio(slow: str, fast: str) -> float:
    """How many times slower one operation is than another."""
    return DEAN_2009_NS[slow] / DEAN_2009_NS[fast]

def reads_per_round_trip(trip: str = "Round trip within same datacenter",
                         read: str = "Main memory reference") -> float:
    return ratio(trip, read)

def failures_in(requests: int, availability: float) -> float:
    """Requests that fail at a given availability, for example 0.999."""
    if not 0 <= availability <= 1:
        raise ValueError("availability must be between 0 and 1")
    return requests * (1 - availability)

def downtime_seconds(period_seconds: float, availability: float) -> float:
    return period_seconds * (1 - availability)

def prob_all_fast(p_slow: float, fanout: int) -> float:
    """Chance that none of `fanout` independent calls hits the slow tail."""
    return (1 - p_slow) ** fanout

def prob_any_slow(p_slow: float, fanout: int) -> float:
    return 1 - prob_all_fast(p_slow, fanout)

def per_call_percentile_needed(target: float, fanout: int) -> float:
    """Per-call quantile q so that q**fanout equals the target quantile."""
    return target ** (1 / fanout)

def md1_response(service_time: float, utilisation: float) -> float:
    """Mean response time of an M/D/1 queue: s(2 - u) / (2(1 - u)).

    The formula is in Systems Performance, chapter 2, "M/D/1 and 60% Utilization".
    """
    if not 0 <= utilisation < 1:
        raise ValueError("utilisation must be at least 0 and below 1")
    return service_time * (2 - utilisation) / (2 * (1 - utilisation))

def loop_seconds(items: int, ns_per_item: float) -> float:
    """Back-of-envelope time for a loop: items times cost per item."""
    return items * ns_per_item / 1e9

def items_per_second_budget(ns_per_item: float) -> float:
    return 1e9 / ns_per_item

if __name__ == "__main__":
    print(f"memory reads per datacenter round trip: {reads_per_round_trip():,.0f}")
    print(f"1M requests at 99.9%: {failures_in(1_000_000, 0.999):,.0f} fail")
    day = 24 * 3600
    print(f"99.9% over a day: {downtime_seconds(day, 0.999):,.1f} s of failure")
    for n in (1, 10, 100, 1000):
        print(f"fan-out {n:>4}: P(any call in the slow 1%) = {prob_any_slow(0.01, n):.3f}")
    for u in (0.5, 0.6, 0.8, 0.9, 0.95):
        print(f"M/D/1 at {u:.0%} busy: {md1_response(1.0, u):.2f} x service time")
    print(f"per-call quantile for a 99th overall at fan-out 100: "
          f"{per_call_percentile_needed(0.99, 100):.5f}")
```

**Divide before you decide: put two times in the same unit, then say what the ratio changes about the design.**

#### 6. Why the p99 of a fan-out is worse than the p99 of one call

A search request fans out to 100 backends and waits for all of them. Fan-out means one request starts many parallel calls. Each backend is fast 99 percent of the time and slow the other 1 percent. Your dashboard shows each backend with a healthy p99, yet users complain. The request is slow whenever any one of the calls is slow.

p99 is the 99th percentile, the response time that 99 percent of calls beat. The slowest 1 percent sit in what engineers call the tail, and the tail is where the trouble hides. A healthy p99 on one backend says nothing about the tail that the whole request must wait through.

The formula is short. If each call lands in the slow tail with probability p, and the N calls are independent, the chance that every call is fast is the quantity one minus p, raised to the power N. Independent here means that one call being slow does not make another call slow, which is an assumption and not a given. The chance that at least one is slow is one minus that. With p equal to 0.01, the numbers are:

| Fan-out N | Chance at least one call is slow |
|---|---|
| 1 | 1.0 percent |
| 10 | 9.6 percent |
| 100 | 63.4 percent |
| 1,000 | about 99.996 percent |

Walk through one request to see why. It sends 100 calls at once. Almost every call returns quickly, but the request cannot finish until every call has returned. The single slowest call therefore decides how long the user waits. You need no clever algorithm for that, only the knowledge that the slowest of a group is the one the user feels.

So with 100 backends, nearly two requests in three include a call from the slow 1 percent. The 99th percentile of the whole request is no longer the 99th percentile of one call. You can run the formula backwards. To keep the overall p99 at 0.99 with 100 calls, each call must meet its target at the 0.9999 quantile, roughly the 99.99th percentile. Dean and Barroso make this argument in "The Tail at Scale". Their example is a server with a one-second p99, and with 100 such servers in parallel they report that 63 percent of user requests take more than one second, the same figure as the table above. Here the formula is just arithmetic.

The simulation uses a continuous distribution. Each call is lognormal with a median of 10 ms, so the single-call p99 is about 40 ms. The request waits for the maximum of the calls. The code is seeded, which means the random numbers repeat exactly from run to run. A lognormal shape has a long right tail, so a few calls are much slower than the typical one.

The diagram shows the wait. Each call starts at once, and the request leaves only when the last of them returns. The code below runs that model.

```python
# code/part20/c10_fanout_sim.py
"""Why the p99 of a fan-out request is worse than the p99 of one call.

One request calls `fanout` backends in parallel and waits for all of them,
so its latency is the maximum of the calls. Each call is drawn from a
lognormal distribution. Seeded, standard library only.
"""
import math
import random

def percentile(sorted_values, q):
    """Nearest-rank percentile, q between 0 and 1."""
    if not sorted_values:
        raise ValueError("no values")
    k = max(0, min(len(sorted_values) - 1, math.ceil(q * len(sorted_values)) - 1))
    return sorted_values[k]

def simulate(fanout, requests=20_000, mu=math.log(10.0), sigma=0.6, seed=1):
    """Return (p50, p99) of the request latency, in the unit of mu (ms)."""
    rng = random.Random(seed)
    lat = sorted(
        max(rng.lognormvariate(mu, sigma) for _ in range(fanout))
        for _ in range(requests)
    )
    return percentile(lat, 0.50), percentile(lat, 0.99)

def single_call_p99(mu=math.log(10.0), sigma=0.6, z99=2.3263478740408408):
    """Closed form p99 of a lognormal: exp(mu + z * sigma)."""
    return math.exp(mu + z99 * sigma)

if __name__ == "__main__":
    print(f"closed-form single-call p99: {single_call_p99():.1f} ms")
    print("fanout   p50 ms   p99 ms")
    for n in (1, 10, 100):
        p50, p99 = simulate(n)
        print(f"{n:>6}  {p50:7.1f}  {p99:7.1f}")
```

Running it gives:

```text
closed-form single-call p99: 40.4 ms
fanout   p50 ms   p99 ms
     1     10.0     40.0
    10     24.7     64.0
   100     43.7     92.7
```

With one call the median is 10 ms and the p99 is 40 ms. With 100 calls the median is 43.7 ms, which is above the single-call p99. The p99 is 92.7 ms. The model assumes independent calls with a lognormal shape. Real calls share queues and fail together, so this is an illustration, not a prediction. Read the output as a shape, not as a forecast for your own service.

The paper describes the defences. A hedged request sends the same request to a second replica after a short delay and cancels the loser. Waiting for the 95th percentile expected latency before sending it limits the extra load to about 5 percent. In the paper's BigTable benchmark of 1,000 keys over 100 servers, a hedge after 10 ms cut the 99.9th percentile from 1,800 ms to 74 ms. The cost was 2 percent more requests. Tied requests, micro-partitions, selective replication, latency-induced probation, good-enough responses and canary requests are the other techniques the paper lists. Reducing fan-out and setting deadlines are standard advice that the paper does not use as headings, so present them as your own options. Chapter 20.21 covers hedging.

**With fan-out N, a rare slow call becomes a common slow request, so budget the per-call tail at the quantile that gives the overall target.**

#### 7. Caches and locality

A loop reads the same array twice, once in order and once in a random order. The work is identical and the second loop is slower. Picture reading a book page by page, then reading the same book by opening it at random pages. You do the same amount of reading, but the second way keeps jumping, and the jumping costs you. The reason is the memory hierarchy, the set of stores that a CPU reads through, from small and fast to large and slow. Systems Performance, chapter 6, says a CPU cache line, the unit stored and transferred together, is typically 64 bytes on x86. Reading one value pulls in its neighbours. A sequential walk uses the neighbours and a random walk wastes them.

The script `c10_locality.py` measures this. It sums 5 million 8-byte values from an `array`, first in index order and then in a shuffled order. On this machine the ordered pass took 0.157 seconds and the shuffled pass took 0.622 seconds, a ratio of about 4. The cause was not isolated in this run, so the claim that the run supports is only that scattered access costs time. The cache is the likely explanation, but this run did not separate it from the other effects.

Systems Performance, chapter 2, gives the cache formula: runtime is hit rate times hit latency plus miss rate times miss latency. A hit is a lookup the cache answers, and a miss is one it cannot. Systems Performance, chapter 2, notes that going from 98 to 99 percent hits matters far more than 10 to 11 percent, because a miss is so much slower. The same reasoning applies to a KV cache, a page cache and a CDN, which is a content delivery network, a set of servers close to users that keep copies of files. In Python remember that a list of objects stores pointers, so even a sequential walk touches objects wherever they live.

**When the same data is read in two orders, expect the sequential one to win, and keep hot data small enough to stay in cache.** Hot data means the data you touch most often.

#### 8. Measuring your own code with timeit and cProfile

You think a function is slow, and an interviewer who hears "I would just optimise it" will push back. A better reply is a method. Measure the whole, find where the time goes, change one thing, and measure again. Systems Performance, chapter 5, says to profile the CPU and start with the most common code path. A measurement tells you where to look, while a guess only tells you where you hope the problem is.

For small snippets use `timeit`. The Python 3.12 documentation says the lowest value from repeated runs is a lower bound on how fast your machine can run the snippet, because higher values mostly come from other processes. It advises using the `min()` of the results. Learning Python, chapter 21, builds the same best-of idea by hand. The numbers in section 2 are minimums of repeats.

```python
# code/part20/c10_complexity_bench.py
"""Measure the hidden costs of common Python operations with timeit.

Each function returns seconds (best of several repeats, as the timeit
documentation advises). Run this file to print a table for your machine.
"""
import sys
import timeit
from collections import deque

def best(stmt, setup="pass", number=1, repeat=5, globals_=None):
    """Smallest total time over `repeat` runs of `number` executions."""
    return min(timeit.repeat(stmt, setup=setup, number=number, repeat=repeat,
                             globals=globals_))

def membership(n, probes=200):
    """Time `probes` lookups of the worst-case item in a list and in a set."""
    data_list = list(range(n))
    data_set = set(data_list)
    g = {"L": data_list, "S": data_set, "x": n - 1}
    t_list = best("for _ in range(%d): x in L" % probes, number=1, globals_=g)
    t_set = best("for _ in range(%d): x in S" % probes, number=1, globals_=g)
    return t_list, t_set

def front_insert(n, ops=2000):
    """Insert `ops` items at the front of a list of size n versus a deque."""
    g = {"base": list(range(n)), "deque": deque}
    t_list = best("L = list(base)\nfor i in range(%d): L.insert(0, i)" % ops,
                  number=1, repeat=3, globals_=g)
    t_deque = best("D = deque(base)\nfor i in range(%d): D.appendleft(i)" % ops,
                   number=1, repeat=3, globals_=g)
    return t_list, t_deque

def concat(n):
    """Build a string from n pieces with += versus join."""
    g = {"n": n}
    t_plus = best("s = ''\nfor i in range(n): s += 'ab'", number=1, globals_=g)
    t_join = best("s = ''.join(['ab' for i in range(n)])", number=1, globals_=g)
    return t_plus, t_join

def concat_shared(n):
    """Same += loop, but a second reference to the string defeats CPython's
    in-place resize, so every step copies the whole string."""
    g = {"n": n}
    return best("s = ''\nfor i in range(n):\n    keep = s\n    s += 'ab'",
                number=1, repeat=3, globals_=g)

def sort_cost(n):
    """sorted() on random data versus on data that is already sorted."""
    import random
    rnd = random.Random(0)
    data = [rnd.random() for _ in range(n)]
    srt = sorted(data)
    g = {"R": data, "S": srt}
    return best("sorted(R)", globals_=g), best("sorted(S)", globals_=g)

def growth_points(limit=64):
    """Sizes at which a list's allocation changes while appending."""
    lst, last, points = [], sys.getsizeof([]), []
    for i in range(limit):
        lst.append(i)
        size = sys.getsizeof(lst)
        if size != last:
            points.append((len(lst), size))
            last = size
    return points

if __name__ == "__main__":
    print(sys.version.split()[0], sys.platform)
    for n in (1_000, 100_000):
        a, b = membership(n)
        print(f"membership n={n:>7}: list {a*1e6/200:9.2f} us, set {b*1e6/200:7.3f} us per lookup")
    for n in (1_000, 100_000):
        a, b = front_insert(n)
        print(f"front insert n={n:>7}: list {a*1e6/2000:8.2f} us, deque {b*1e6/2000:6.3f} us per op")
    for n in (10_000, 200_000):
        a, b = concat(n)
        print(f"concat n={n:>7}: += {a*1e3:8.2f} ms, join {b*1e3:8.2f} ms")
    for n in (10_000, 40_000):
        print(f"concat with a second reference n={n:>6}: += {concat_shared(n)*1e3:8.2f} ms")
    a, b = sort_cost(1_000_000)
    print(f"sorted 1M floats: random {a*1e3:7.1f} ms, already sorted {b*1e3:7.1f} ms")
    print("append growth (length, bytes):", growth_points())
```

For finding where time goes in a whole program, use `cProfile`. The documentation describes it as a deterministic profiler, a C extension with reasonable overhead. It reports for each function the call count, `tottime` for time inside the function itself, and `cumtime` including callees. Running `c10_profile_demo.py` on 20,000 items shows it. The slow version removes duplicates with a list scan:

```text
         4002 function calls in 0.133 seconds
   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.133    0.133    0.133    0.133 c10_profile_demo.py:7(dedupe_slow)
     4000    0.000    0.000    0.000    0.000 {method 'append' of 'list' objects}
```

Read the columns from left to right. ncalls is how many times the function ran. `tottime` is the time spent inside the function itself, and `cumtime` adds the functions it calls. When the two times are close, the function is doing its own work. When `cumtime` is much larger, the time is going into the calls it makes.

The fast version, using a set, finished in 0.001 seconds. Notice what the slow report does not say. The `in` operator is not a function call, so the profiler attributes all 0.133 seconds to `dedupe_slow` itself. It tells you which function is hot, not which line. For the line you read the code, and the table from section 2 tells you what to suspect.

The profiler also changes the program. Calling a function a million times took 0.045 seconds without it. It took 0.110 seconds under `cProfile` on this machine, a factor of 2.4. Systems Performance, chapter 5, warns that user-mode profilers can skew time. AI Systems Performance Engineering, chapter 16, says heavy profilers are impractical to run continuously in production. So say: "timeit for snippets, cProfile in a test environment, metrics in production".

**Report the minimum for micro-benchmarks, use a profiler to find the function, and say what the profiler cannot see.**

#### 9. Why measured numbers differ from the textbook

The table says a memory reference costs 100 ns, yet my plain loop did an addition per item in 18 ns. That does not break the table. The table is about a miss that goes to main memory, and a small loop stays in cache. Python's own interpreter cost also sits on top, so a loop in Python is never a bare memory read.

Four things separate a textbook figure from your measurement: newer hardware, whether the data fits in cache, interpreter overhead, and a busy machine, which is why you take the minimum. Systems Performance, chapter 12, warns that benchmarks often report averages and hide variance. Its example is a "latency" that was really the client timeout, because a firewall blocked every request. A reading called latency can really be a timeout, so check what the number measures before you trust it.

**Use the textbook for the order of magnitude and your own measurement for the decision. A tenfold gap between the two means one of them is wrong.**

#### 10. Will this loop of ten million items finish in a second?

The interviewer says, "Ten million items, one second, yes or no?" Do not answer from feeling. Compute a budget instead. One second divided by 10 million items leaves 100 ns per item. Then estimate the work per item and compare the two numbers.

A budget is a ceiling that the question sets, here one second. Dividing the ceiling by the item count gives the most time each item may use. If the per-item cost sits well under that limit, the plan fits. If it sits close to the limit, you need a faster approach or a smaller sample before you commit.

A pure Python loop that does one addition costs tens of nanoseconds per item on this machine. `c10_loop_budget.py` measures it on 10 million items:

| Loop body | Cost per item | Time for 10 million |
|---|---|---|
| `for` loop with `total += i` | 18 ns | 0.18 s |
| Same loop with one Python function call | 41 ns | 0.41 s |
| Built-in `sum(range(n))` | 8 ns | 0.08 s |

So a simple loop fits in a second here, and a loop with a function call fits with a margin of about two. One network call per item is out of the question: at 500 microseconds each, 10 million calls take 5,000 seconds, or about 83 minutes.

Now return to the opening question. Ten million lines against a list of 5,000 addresses cost, in the worst case, 50 billion comparisons. At about 3 ns each that is 150 seconds, on the order of minutes. The 3 ns comes from a measured list scan, which was 3.2 us for 1,000 items, and it is a rough figure. With a set the work is 10 million lookups at 15 to 20 ns each, so under a second of lookups. State both, and then say you would measure with `timeit` on a sample before you commit.

```python
# code/part20/c10_loop_budget.py
"""Will a loop over N items finish in a second? Estimate, then measure."""
import time

def plain_loop(n):
    total = 0
    for i in range(n):
        total += i
    return total

def with_call(n):
    def f(x):
        return x + 1
    total = 0
    for i in range(n):
        total += f(i)
    return total

def builtin_sum(n):
    return sum(range(n))

def ns_per_item(fn, n):
    start = time.perf_counter()
    fn(n)
    return (time.perf_counter() - start) / n * 1e9

if __name__ == "__main__":
    n = 10_000_000
    for fn in (plain_loop, with_call, builtin_sum):
        ns = ns_per_item(fn, n)
        print(f"{fn.__name__:12} {ns:6.1f} ns per item, {ns*n/1e9:5.2f} s for 10M")
```

**Divide the time budget by the item count, estimate the cost per item from a measured rung, and say what you would measure to confirm.**

### How to answer out loud

Imagine the interviewer has just finished the question and is waiting for you to begin. Your first sentence sets the tone, so each answer below starts with a frame you can say aloud. The frame gives the interviewer a map before the details arrive, and a map is easier to follow than a list of facts. Keep each one short enough to finish without rushing, then listen back for the places where you hesitate.

**Question 1. "What is the complexity of this, and would it scale?"** Name the variables first, because the interviewer is listening for sizes and not for a single letter. Give the cost per step, multiply, and say whether you mean average or worst case. Give the memory cost. Then offer a better version and state its cost.

**Question 2. "Why is `x in list` slow and `x in set` fast, and what does the set cost?"** A list scan checks items one by one, which is O(n). A set hashes the key and goes straight to an index, which is O(1) on average. Quote your measured ratio, about 22,000 at 100,000 items on my machine, and then the memory price.

**Question 3. "How long does a network call take compared with memory?"** Give the rungs: about 100 ns for memory and 500 microseconds for a datacenter hop, from a 2009 slide. State the ratio of 5,000. Say that hardware has changed and that you would measure before you rely on the figure.

**Question 4. "Each backend has p99 of 50 ms. What is the p99 of a request that calls 100 of them?"** Say it is worse, and do not answer 50 ms. Give the formula: the chance all are fast is the quantity one minus p, to the power N. At 1 percent slow and N of 100 that is 63 percent of requests touching the tail. Add that the exact p99 depends on the distribution, and that you would simulate or measure it. Name hedging, deadlines and reduced fan-out, and say that independence is an assumption.

**Question 5. "How would you find out why this function is slow?"** Say the order: reproduce with a fixed input, time the whole thing, profile to find the hot function, form a hypothesis from complexity, change one thing, and measure again. Name `timeit` with the minimum of repeats and `cProfile` with `tottime`. Mention the profiler's overhead and that it cannot see inside an operator.

### Worked scenarios

Each case below is a short piece of work with the reasoning written out, so you can copy the pattern on your own problems.

#### Scenario A. The blocklist check

A log processor reads 10 million lines. For each line it tests whether the source IP is in a list of 5,000 blocked addresses. The job takes several minutes and the owner wants it under 10 seconds.

Reasoning. The check is `ip in blocked` on a list, so each line costs up to 5,000 comparisons, O(n times m). Convert the list to a set once, before the loop, so that cost is paid one time and not per line. Each line then costs one hash lookup, so the loop is O(n). Parsing each line will now dominate, so measure before promising a time.

Answer. Use a set. Expect the lookup part to fall from minutes to under a second, and profile what remains. Say the answer in that order: the change, the expectation, and the next measurement. The interviewer hears that you know which part of the job will still be slow once the lookup is fixed.

#### Scenario B. The fan-out dashboard that looks healthy

A gateway fans out to 50 shards. Each shard's p99 is 40 ms and the dashboards are green. The gateway's p99 is 90 ms and users complain.

Reasoning. If each shard is slow 1 percent of the time, the chance that at least one of 50 is slow is one minus 0.99 to the power 50, about 39.5 percent. So two requests in five wait for a tail call. The simulation at 100 calls moved the p99 from 40 ms to 92.7 ms, close to the user report.

Answer. Per-shard dashboards hide the effect, because each shard's number is correct on its own. Measure the gateway's own latency, set a deadline per call, consider a hedged request, and reduce fan-out if the design allows. Independence is an approximation.

### Drill questions

Imagine a friend with a whiteboard quizzing you on this chapter. Answer each question out loud before you open the answer.

1. What do you say first when asked for the complexity of a loop?

<details><summary>Answer</summary>

Name the variables, such as the number of lines and the size of the list. Then say the cost per step, multiply, and say whether it is average or worst case.

</details>

2. What does amortised constant time mean for list append?

<details><summary>Answer</summary>

Most appends copy nothing. Occasionally the list grows and copies. Averaged over many appends, the cost is constant.

</details>

3. Why is `list.insert(0, x)` slow, and what is the alternative?

<details><summary>Answer</summary>

Every item must shift by one place in memory. Use `collections.deque` and `appendleft`. Removing from the middle of a deque is still not fast.

</details>

4. Is `s += piece` in a loop always quadratic in Python?

<details><summary>Answer</summary>

No. CPython can resize in place when nothing else refers to the string, so my test looked near-linear. With a second reference it was worse than linear. Use `join`.

</details>

5. How many main-memory reads fit in one datacenter round trip, using the 2009 figures?

<details><summary>Answer</summary>

500,000 ns divided by 100 ns gives 5,000. Say it is a 2009 ratio and that hardware has changed.

</details>

6. What does 99.9 percent availability mean in requests and in time?

<details><summary>Answer</summary>

One request in a thousand may fail, so 1,000 per million. Over a day it allows 86.4 seconds of failure.

</details>

7. Each call has a 1 percent chance of being slow. What is the chance a 100-way fan-out has a slow call?

<details><summary>Answer</summary>

One minus 0.99 to the power 100, which is about 63 percent. It assumes independent calls.

</details>

8. Why does the p99 of a fan-out exceed the p99 of one call?

<details><summary>Answer</summary>

The request waits for the slowest call. More calls make it more likely that one lands in the tail.

</details>

9. Which number from `timeit.repeat` do you report, and why?

<details><summary>Answer</summary>

The minimum. The Python documentation says higher values mostly come from other processes interfering, so the minimum is the best estimate of what the code can do.

</details>

10. `cProfile` says all the time is inside one function that contains `x in some_list`. What does it not show?

<details><summary>Answer</summary>

The line or the operator, because `in` is not a function call. You find it by reading the code. The profiler also slows the program, 2.4 times in my call-heavy test.

</details>

### Common mistakes and weak answers

Imagine the interviewer's notes at the end of the round. The same few weak answers show up again and again, and each one has a one-sentence fix you can rehearse before the day.

Giving a formula without the variables. Say what n is, and say what m is when there are two inputs. An interviewer cannot check a formula whose letters are undefined.

Saying "a set is O(1)" and stopping. Add "on average", name the memory cost, and say the keys must be hashable. Hashable means the key has a stable hash value, which is why a list cannot be a set member.

Quoting latency numbers as current facts. Say they come from a 2009 slide, that hardware has changed, and that you would measure.

Using the average for a fan-out. Averages hide the tail. Give the formula for the chance of hitting a slow call and mention the maximum.
