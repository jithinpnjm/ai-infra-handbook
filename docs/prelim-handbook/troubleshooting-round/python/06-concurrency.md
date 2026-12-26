---
id: "tr-py-06"
title: "Concurrency: Threads, asyncio and Processes"
sidebar_label: "6. Concurrency"
sidebar_position: 6
description: "Threads, asyncio, multiprocessing, the GIL, when to use which, worker pools, queues, locks, rate limiting and timeouts, with runnable examples and practice problems."
---

# Concurrency: Threads, asyncio and Processes

You have to check the health endpoint of 400 hosts. Your script does it one at a time. Each call waits about 300 ms for the network, so the whole run takes two minutes. Most of that time the script is doing nothing. It is waiting for answers. If it could start the next call while the first is still waiting, the same job would finish in a few seconds. That is concurrency, and it is one of the most common follow-up questions in an SRE coding round: "How would you make this faster?"

The hard part is not the syntax. It is choosing between threads, asyncio and processes, and knowing what can go wrong. This chapter gives you a clear rule for the choice and then shows each tool with code that runs.

## Basic ideas

A few words first.

- A process is a running program with its own memory. The operating system keeps processes apart.
- A thread is a path of execution inside a process. Threads in one process share memory.
- Concurrency means several tasks are in progress at the same time, possibly taking turns.
- Parallelism means several tasks are running at the very same instant on different CPU cores.
- I/O-bound work spends its time waiting for something outside the CPU: network, disk, a database.
- CPU-bound work spends its time calculating: compressing, hashing, parsing, number crunching.
- Blocking means a call that does not return until the thing it waits for has finished.

Everything in this chapter follows from one question: is the work I/O-bound or CPU-bound?

## The GIL in plain words

CPython, the standard Python, has the Global Interpreter Lock, or GIL. It is a rule that only one thread may run Python bytecode at a time within one process. The reason is memory safety inside the interpreter.

Two consequences:

1. Threads do not speed up CPU-bound Python code. Two threads doing arithmetic take turns on one core.
2. Threads do help with I/O-bound work, because a thread waiting on the network releases the GIL, and another thread can run.

That is the whole story at interview level. Python 3.13 added an optional free-threaded build without the GIL, but it is not the default, so reason as above unless told otherwise.

## Choosing: the decision rule

![Threads, asyncio or multiprocessing](/img/tr/py-06/01-choose-concurrency.jpg)

*Figure 6.1. The GIL and a decision tree for threads, asyncio or multiprocessing.*

| Situation | Best tool | Why |
| --- | --- | --- |
| Few to a few hundred slow I/O calls, normal blocking libraries | threads (`ThreadPoolExecutor`) | simple, works with any code |
| Thousands of concurrent connections, async-aware code | `asyncio` | tiny cost per task, one thread |
| Heavy calculation on many cores | processes (`ProcessPoolExecutor`) | each process has its own GIL |
| Quick scripts, a handful of tasks | threads | least code |
| Mixed: calls plus CPU work | threads or asyncio for I/O, a process pool for the CPU part | match each part |

A short sentence to say in the interview: "This is I/O-bound, so I will use a thread pool. If it were CPU-bound I would use processes, and if we needed ten thousand connections I would move to asyncio."

## Threads

The `threading` module starts threads. The easiest way is the pool in `concurrent.futures`, which manages the threads for you and lets you collect results.

```python
import time
from concurrent.futures import ThreadPoolExecutor

def check(host):
    time.sleep(0.2)                 # pretend this is a network call
    return host, "ok"

hosts = [f"web{i}" for i in range(10)]

start = time.perf_counter()
with ThreadPoolExecutor(max_workers=10) as pool:
    results = list(pool.map(check, hosts))
elapsed = time.perf_counter() - start

print(results[:2])                  # [('web0', 'ok'), ('web1', 'ok')]
print(f"{elapsed:.1f}s")            # about 0.2s, instead of 2.0s one by one
```

`pool.map` runs the function over the inputs and returns results in input order. The `with` block waits for all work to finish and then shuts the pool down.

For finer control use `submit`, which returns a `Future`. A future is a promise of a result that is not ready yet.

```python
from concurrent.futures import ThreadPoolExecutor, as_completed

def work(n):
    time.sleep(0.05 * (5 - n))      # later numbers finish sooner
    if n == 3:
        raise RuntimeError("bad host 3")
    return n * n

with ThreadPoolExecutor(max_workers=5) as pool:
    futures = {pool.submit(work, n): n for n in range(5)}
    for fut in as_completed(futures):           # in order of completion
        n = futures[fut]
        try:
            print(n, "->", fut.result(timeout=5))
        except RuntimeError as exc:
            print(n, "failed:", exc)
```

`fut.result()` returns the value or re-raises the exception that happened inside the thread. Exceptions in threads do not appear on their own. They wait inside the future until you ask. A good script always asks.

### Choosing the number of workers

For I/O-bound work, more workers means more overlap, up to a limit set by the remote side and your open file limit. Tens are normal. Hundreds are possible. A common default is `min(32, cpu_count + 4)`. Do not fire 10,000 threads. Use a pool to cap it, and that cap is also a form of rate limit towards the target.

### Shared state and race conditions

Threads share memory, which makes them quick to use and dangerous to get wrong. A race condition happens when two threads touch the same data and the result depends on timing.

```python
import threading

counter = 0
lock = threading.Lock()

def bump_unsafe(n):
    global counter
    for _ in range(n):
        counter += 1              # read, add, write: three steps, can interleave

def bump_safe(n):
    global counter
    for _ in range(n):
        with lock:                # only one thread inside at a time
            counter += 1

def run(fn):
    global counter
    counter = 0
    threads = [threading.Thread(target=fn, args=(50_000,)) for _ in range(4)]
    for t in threads: t.start()
    for t in threads: t.join()
    return counter

print(run(bump_safe))             # always 200000
# run(bump_unsafe) may print a smaller number on some Python versions
```

`counter += 1` looks like one step but is three: read, add, write. Another thread can slip in between. A `Lock` makes the section atomic. Use `with lock:` so the lock is always released.

Lock-related problems to know by name:

- Deadlock. Two threads each hold one lock and wait for the other. Avoid it by always taking locks in the same order, or by holding only one lock at a time.
- Starvation. One thread never gets its turn.
- Lost update. The counter example above.

Other tools in `threading`: `RLock` (the same thread may take it again), `Event` (one thread signals others), `Semaphore` (allow at most N inside), `Condition`, and `Thread(daemon=True)` for helpers that must not block program exit.

### Queues: the safe way to share

Instead of sharing variables and locks, pass messages. `queue.Queue` is thread-safe and the standard way to build a worker pool by hand.

```python
import queue, threading

jobs = queue.Queue(maxsize=10)        # maxsize gives back-pressure
results = queue.Queue()
STOP = object()                       # a unique marker

def worker():
    while True:
        item = jobs.get()
        if item is STOP:
            jobs.task_done()
            break
        results.put((item, item * item))
        jobs.task_done()

threads = [threading.Thread(target=worker) for _ in range(3)]
for t in threads: t.start()

for n in range(8):
    jobs.put(n)                       # blocks if the queue is full
for _ in threads:
    jobs.put(STOP)                    # one stop marker per worker

jobs.join()                           # wait until every task_done is called
for t in threads: t.join()

out = sorted(results.get() for _ in range(results.qsize()))
print(out)    # [(0, 0), (1, 1), (2, 4), ... (7, 49)]
```

Key points:

- `maxsize` makes `put` wait when the queue is full. That is back-pressure, which stops a fast producer from overwhelming memory or a slow consumer.
- A sentinel, a special marker value, tells a worker to exit cleanly.
- `task_done` and `join` let the main thread wait until all work is finished.
- Results arrive in any order, so sort or carry an id.

## asyncio

![asyncio: the event loop](/img/tr/py-06/02-asyncio.jpg)

*Figure 6.2. Coroutines, the event loop, gather, semaphores, timeouts and the blocking rule.*

`asyncio` runs many tasks in a single thread. A task runs until it reaches an `await`, which means "I am waiting, someone else can run now." A scheduler, the event loop, switches to another task that is ready. Because tasks give up control only at an `await`, there are no surprise interruptions, and plain operations between awaits are safe without locks.

Terms:

- A coroutine is a function defined with `async def`. Calling it returns a coroutine object. It does nothing until it is awaited or scheduled.
- `await` pauses the current coroutine until the awaited thing is done.
- A task wraps a coroutine and schedules it to run on the loop.

```python
import asyncio, time

async def check(host):
    await asyncio.sleep(0.2)            # pretend network wait
    return host, "ok"

async def main():
    hosts = [f"web{i}" for i in range(10)]
    results = await asyncio.gather(*(check(h) for h in hosts))
    return results

start = time.perf_counter()
print(asyncio.run(main())[:2])          # [('web0', 'ok'), ('web1', 'ok')]
print(f"{time.perf_counter() - start:.1f}s")    # about 0.2s
```

`asyncio.run(main())` starts the loop, runs `main` and closes the loop. `asyncio.gather` runs many awaitables together and returns the results in order.

### The rule you must not break

Never call a blocking function inside a coroutine. `time.sleep(1)` freezes the entire loop, and every other task stops with it. Use `await asyncio.sleep(1)`. If you must call blocking code, hand it to a thread.

```python
async def main2():
    loop_result = await asyncio.to_thread(time.sleep, 0.1)   # runs in a thread, loop stays free
    return loop_result

asyncio.run(main2())
```

### Timeouts, cancellation and errors

```python
async def slow():
    await asyncio.sleep(5)

async def demo():
    try:
        await asyncio.wait_for(slow(), timeout=0.2)
    except asyncio.TimeoutError:
        print("timed out")

    results = await asyncio.gather(
        asyncio.sleep(0.01, result="a"),
        failing(),
        return_exceptions=True,          # collect errors instead of raising the first
    )
    print(results)

async def failing():
    raise ValueError("nope")

asyncio.run(demo())
```

Since Python 3.11 there is `asyncio.timeout()` as a context manager and `asyncio.TaskGroup`, which waits for a group of tasks and cancels the rest if one fails.

```python
async def tg_demo():
    async with asyncio.TaskGroup() as tg:
        t1 = tg.create_task(asyncio.sleep(0.05, result=1))
        t2 = tg.create_task(asyncio.sleep(0.01, result=2))
    return t1.result() + t2.result()

print(asyncio.run(tg_demo()))    # 3
```

When a task is cancelled, `asyncio.CancelledError` is raised inside it at the next `await`. Let it propagate. If you catch it, clean up and raise it again.

### Limiting concurrency with a semaphore

Starting 10,000 tasks at once will overload the target and your file descriptors. A semaphore allows only N tasks inside a section.

```python
async def fetch(i, sem, active, peak):
    async with sem:
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        await asyncio.sleep(0.01)
        active[0] -= 1
        return i

async def limited():
    sem = asyncio.Semaphore(5)
    active, peak = [0], [0]
    out = await asyncio.gather(*(fetch(i, sem, active, peak) for i in range(40)))
    return len(out), peak[0]

print(asyncio.run(limited()))    # (40, 5), never more than 5 at once
```

### Async queues and producers

`asyncio.Queue` mirrors `queue.Queue` and is used the same way with `await q.put()` and `await q.get()`. It suits crawlers and pipelines.

```python
async def producer(q, n):
    for i in range(n):
        await q.put(i)
    await q.put(None)               # sentinel

async def consumer(q):
    total = 0
    while (item := await q.get()) is not None:
        total += item
    return total

async def pipeline():
    q = asyncio.Queue(maxsize=3)
    _, total = await asyncio.gather(producer(q, 10), consumer(q))
    return total

print(asyncio.run(pipeline()))   # 45
```

The standard library has no async HTTP client. Real code uses `aiohttp` or `httpx`. In an interview without those, use `asyncio.open_connection` for raw sockets, or call blocking `urllib` through `asyncio.to_thread`.

## Multiprocessing

To use several CPU cores for CPU-bound Python, use several processes. Each has its own interpreter and its own GIL. The price is that data must be copied between processes, because they do not share memory. That copying uses pickling, which turns objects into bytes. Only picklable arguments and results work, so lambdas and open files cannot be sent.

```python
from concurrent.futures import ProcessPoolExecutor

def heavy(n):
    total = 0
    for i in range(n):
        total += i * i
    return total

if __name__ == "__main__":                 # required on macOS and Windows
    with ProcessPoolExecutor(max_workers=4) as pool:
        print(list(pool.map(heavy, [2_000_000] * 4))[0])
```

Notes:

- The `if __name__ == "__main__":` guard is mandatory. Without it, each child process re-imports the file and tries to start more processes.
- Starting a process costs far more than starting a thread. Use processes for jobs that take long enough to pay that cost, such as at least tens of milliseconds.
- Send big chunks of work, not one tiny item per call. The `chunksize` argument of `map` helps.
- For shared state use `multiprocessing.Queue`, `Pipe`, `Value` or `Manager`, or better, just pass inputs and outputs.
- On Linux the default start method has long been `fork`, which copies the parent (Python 3.14 changes the Linux default to `forkserver`). On macOS and Windows it is `spawn`, which starts fresh. Code that works with fork can fail under spawn if it depends on globals.
- If a worker process dies, the pool raises `BrokenProcessPool`.

When processes are not the answer: if the heavy part is already in C, such as `hashlib`, compression or NumPy, threads can use several cores because those libraries release the GIL. Mention this nuance and you will stand out.

## Rate limiting

![Race conditions, locks and rate limiting](/img/tr/py-06/03-race-ratelimit.jpg)

*Figure 6.3. A lost update, locks and queues, a worker pool and the token bucket.*

A rate limiter stops callers from doing something more often than allowed. SRE questions about it are common because every API has limits.

Common models:

- Fixed window. Allow N requests in each clock minute. Simple, but allows a burst of 2N across a window boundary.
- Sliding window log. Remember each request time and count those within the last period. Accurate, but uses memory.
- Token bucket. A bucket refills at a steady rate up to a capacity. A request takes a token. It allows bursts and enforces a long-run average. This is the most common choice.
- Leaky bucket. Requests enter a queue that drains at a fixed rate, which smooths traffic.

Here is a thread-safe sliding window limiter.

```python
import threading, time
from collections import deque

class SlidingWindowLimiter:
    def __init__(self, limit, period, clock=time.monotonic):
        self.limit, self.period, self.clock = limit, period, clock
        self._hits = deque()
        self._lock = threading.Lock()

    def allow(self):
        now = self.clock()
        with self._lock:
            while self._hits and self._hits[0] <= now - self.period:
                self._hits.popleft()               # forget old hits
            if len(self._hits) < self.limit:
                self._hits.append(now)
                return True
            return False

t = [0.0]
lim = SlidingWindowLimiter(limit=3, period=10, clock=lambda: t[0])
print([lim.allow() for _ in range(4)])    # [True, True, True, False]
t[0] = 10.5
print(lim.allow())                         # True, the old hits aged out
```

Each call is amortised O(1), because each hit is added once and removed once. Memory is O(limit).

A distributed limiter, shared by many servers, needs a shared store such as Redis, with atomic operations. Say so, and mention that clocks differ between machines.

## Timeouts everywhere

A good rule: every call that waits for something outside your process needs a timeout. Threads cannot be killed from outside in Python, so a thread stuck in a blocking call stays stuck. Prefer calls that support their own timeout, such as `socket` timeouts, `urlopen(timeout=...)` and `subprocess.run(timeout=...)`. With futures, `fut.result(timeout=...)` stops waiting but does not stop the work. With asyncio, `wait_for` cancels the task.

## Measuring before you trust it

Never assume that concurrency helped. Time the sequential version and the concurrent version on the same input with `time.perf_counter()`, and compare. If the concurrent version is not clearly faster, the work may be CPU-bound, the remote side may be the limit, or the pool may be too small. Also check that the result is the same. A faster wrong answer is not an improvement. In an interview, saying "I would measure first" is a strong sentence, because it shows you treat performance as a fact to check and not a belief.

## Common mistakes

1. Using threads to speed up CPU-bound Python. They will not.
2. Using processes for tiny tasks, where the start and copy cost is larger than the work.
3. Sharing a variable between threads without a lock.
4. Holding a lock while doing slow I/O, which blocks every other thread.
5. Taking two locks in different orders, causing a deadlock.
6. Calling a blocking function such as `time.sleep` or `requests.get` inside a coroutine.
7. Forgetting to `await` a coroutine. The call returns a coroutine object and nothing runs. Python warns "coroutine was never awaited".
8. Starting an unlimited number of tasks or threads with no cap.
9. Never reading `fut.result()`, so exceptions in workers are silently lost.
10. Forgetting the `if __name__ == "__main__":` guard with multiprocessing.
11. Trying to send a lambda or an open file to another process.
12. Forgetting sentinels, so workers wait forever and the program never exits.
13. Using `asyncio.run` inside an already running loop. Await the coroutine instead.
14. Assuming results come back in submission order with `as_completed`.
15. No timeouts, so one hung host stalls the whole run.

## What interviewers look for

- You start by asking whether the work is I/O-bound or CPU-bound and use the answer to choose.
- You explain the GIL correctly: it limits CPU-bound threads, not I/O-bound ones.
- You cap concurrency with a pool size or semaphore and explain why.
- You protect shared state with a lock or, better, avoid sharing by using a queue.
- You handle failures from workers and set timeouts.
- You can describe back-pressure and what happens when the queue is full.
- You know the main rate limiting algorithms and the tradeoff of each.
- You keep it simple. A thread pool is often the right answer, and saying so is a strength.
- You mention how you would test it, for example with an injected clock and a fake slow function.

## Practice problems

### Problem 1: Check many hosts concurrently

Check a list of hosts with a thread pool. Return a dict with the hosts that failed, and never let one failure stop the rest.

```python
import time
from concurrent.futures import ThreadPoolExecutor

def probe(host):
    time.sleep(0.05)
    if host.endswith("3"):
        raise ConnectionError("refused")
    return "up"

def check_all(hosts, workers=8):
    failures = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(probe, h): h for h in hosts}
        for fut, host in futures.items():
            try:
                fut.result(timeout=2)
            except Exception as exc:
                failures[host] = str(exc)
    return failures

print(check_all([f"web{i}" for i in range(6)]))    # {'web3': 'refused'}
```

Each error is captured by `result()` and recorded. Time is about the slowest probe times (hosts divided by workers).

### Problem 2: Thread-safe counter class

Write a `SafeCounter` with `incr()` and `value`, and prove it with 4 threads.

```python
import threading

class SafeCounter:
    def __init__(self):
        self._n = 0
        self._lock = threading.Lock()

    def incr(self):
        with self._lock:
            self._n += 1

    @property
    def value(self):
        with self._lock:
            return self._n

c = SafeCounter()
def spin():
    for _ in range(20_000):
        c.incr()
threads = [threading.Thread(target=spin) for _ in range(4)]
for t in threads: t.start()
for t in threads: t.join()
print(c.value)    # 80000
```

The lock wraps both the increment and the read, so every update is seen exactly once.

### Problem 3: Async fetch with a concurrency limit and a timeout

Fetch 20 fake URLs, at most 5 at a time, giving up on any single one after 0.2 seconds. Return a dict of url to result or `"timeout"`.

```python
import asyncio

async def fake_get(url):
    delay = 0.5 if url.endswith("7") else 0.02
    await asyncio.sleep(delay)
    return f"body of {url}"

async def bounded(url, sem):
    async with sem:
        try:
            return url, await asyncio.wait_for(fake_get(url), timeout=0.2)
        except asyncio.TimeoutError:
            return url, "timeout"

async def fetch_all(urls, limit=5):
    sem = asyncio.Semaphore(limit)
    pairs = await asyncio.gather(*(bounded(u, sem) for u in urls))
    return dict(pairs)

res = asyncio.run(fetch_all([f"u{i}" for i in range(20)]))
print(res["u7"], res["u1"])    # timeout body of u1
```

The semaphore caps concurrency. `wait_for` cancels any request that runs too long, and the caller still gets a value for every URL.

### Problem 4: A producer and consumer pipeline

Use two threads and a bounded queue. The producer sends the numbers 1 to 10. The consumer adds up the squares. Make it stop cleanly.

```python
import queue, threading

def pipeline():
    q = queue.Queue(maxsize=3)
    total = []

    def produce():
        for i in range(1, 11):
            q.put(i)
        q.put(None)               # sentinel

    def consume():
        s = 0
        while (item := q.get()) is not None:
            s += item * item
        total.append(s)

    t1, t2 = threading.Thread(target=produce), threading.Thread(target=consume)
    t1.start(); t2.start(); t1.join(); t2.join()
    return total[0]

print(pipeline())    # 385
```

The bounded queue forces the producer to wait when the consumer falls behind. The `None` marker ends the loop.

### Problem 5: Run CPU work in parallel

Count primes below several limits across processes.

```python
from concurrent.futures import ProcessPoolExecutor

def count_primes(limit):
    sieve = bytearray([1]) * limit
    sieve[:2] = b"\x00\x00"
    for i in range(2, int(limit ** 0.5) + 1):
        if sieve[i]:
            sieve[i * i::i] = bytearray(len(range(i * i, limit, i)))
    return sum(sieve)

if __name__ == "__main__":
    limits = [100_000, 200_000, 300_000, 400_000]
    with ProcessPoolExecutor(max_workers=2) as pool:
        print(list(pool.map(count_primes, limits)))   # [9592, 17984, 25997, 33860]
```

The sieve is CPU-bound, so processes help. The function sits at the top level of the module, which makes it picklable. Time for the sieve is about O(n log log n).

### Problem 6: Rate limit a function with a decorator

Write `@limit_calls(n, per_seconds)` that raises `RuntimeError` when called too often.

```python
import functools, time
from collections import deque

def limit_calls(n, per_seconds, clock=time.monotonic):
    def decorator(fn):
        stamps = deque()
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            now = clock()
            while stamps and stamps[0] <= now - per_seconds:
                stamps.popleft()
            if len(stamps) >= n:
                raise RuntimeError("rate limit exceeded")
            stamps.append(now)
            return fn(*args, **kwargs)
        return wrapper
    return decorator

@limit_calls(2, 60)
def ping():
    return "pong"

print(ping(), ping())
try:
    ping()
except RuntimeError as exc:
    print(exc)    # rate limit exceeded
```

The deque holds timestamps of recent calls. Old ones are dropped from the left. For threaded use, add a lock around the check and the append.
