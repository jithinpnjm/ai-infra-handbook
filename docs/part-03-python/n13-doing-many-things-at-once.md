---
id: "py-13"
title: "Python 13: Doing many things at once"
sidebar_label: "Python 13: Concurrency"
sidebar_position: 13
description: "When and how to use threads, process pools and asyncio: ThreadPoolExecutor for network checks, locks for shared data, ProcessPoolExecutor for CPU work, and async/await with gather and timeouts."
---

# Python 13: Doing many things at once

**Time:** about 60 minutes. **You need:** Python 12. **You will build:** a fast checker that tests many hosts at the same time.

Imagine checking 200 hosts, each taking a second to answer. One after another that takes over three minutes. Most of that time your program is just **waiting** for the network. If it waits for many hosts **at the same time**, the whole job takes a few seconds. That idea is called **concurrency**.

**Rule zero:** do not add concurrency until something is measurably too slow. A simple loop is easier to read, debug and trust.

## 13.1 Choosing the tool

![Threads for waiting, asyncio for huge numbers of connections, processes for CPU work](./img/py13-choose.svg)

*Figure 13.1. Pick by what your program spends its time on.*

- **Waiting** (network, disk, running other programs): use **threads** or **asyncio**.
- **Calculating** (parsing huge data, number crunching): use **processes**, because ordinary Python threads cannot run Python code on several CPU cores at once (a rule called the GIL).

## 13.2 Threads with a pool

![Four checks in sequence take 0.8 s; four threads at once take about 0.2 s](./img/py13-timeline.svg)

*Figure 13.2. Waits overlap, so the total time is about one wait, not four.*

```python
import time
from concurrent.futures import ThreadPoolExecutor

def check(host):
    time.sleep(0.2)
    return f"{host}: ok"

hosts = ["gpu-01", "gpu-02", "gpu-03", "gpu-04"]

t = time.perf_counter()
seq = [check(h) for h in hosts]
t_seq = time.perf_counter() - t

t = time.perf_counter()
with ThreadPoolExecutor(max_workers=4) as pool:
    par = list(pool.map(check, hosts))
t_par = time.perf_counter() - t

print(seq == par)
print(t_seq > 0.7, t_par < 0.5)
print(par)
```

```text
True
True True
['gpu-01: ok', 'gpu-02: ok', 'gpu-03: ok', 'gpu-04: ok']
```

What each part does:

- `check` pretends to contact a host: `time.sleep(0.2)` stands in for waiting on the network.
- The first loop runs the checks one after another. That takes about 0.8 seconds.
- `ThreadPoolExecutor(max_workers=4)` creates four worker threads. `with` shuts them down at the end.
- `pool.map(check, hosts)` runs `check` on every host using the workers, and returns the results **in the same order as the input**. Wrapping it in `list(...)` collects them.
- The comparisons print `True True` (sequential is slower than 0.7 s, parallel is faster than 0.5 s). We print comparisons instead of exact times because exact times change on every run.

Choose `max_workers` sensibly. For network checks, 10 to 50 is common. Too many can overwhelm the thing you are calling.

### Errors in worker threads

An error inside a worker does not appear until you ask for the result. Use `submit` and `as_completed` when you want to handle each one on its own:

```python
from concurrent.futures import ThreadPoolExecutor, as_completed

def flaky(host):
    if host == "bad":
        raise ValueError("boom")
    return host

with ThreadPoolExecutor(2) as pool:
    futures = {pool.submit(flaky, h): h for h in ["a", "bad", "c"]}
    for f in sorted(as_completed(futures), key=lambda f: futures[f]):
        host = futures[f]
        try:
            print(host, f.result())
        except ValueError as e:
            print(host, "failed:", e)
```

```text
a a
bad failed: boom
c c
```

- `pool.submit(func, arg)` starts one job and returns a **future**: a promise of a result.
- `as_completed(...)` gives futures in the order they **finish**. (We sorted them only so the output is predictable.)
- `f.result()` returns the value, or **re-raises** the error the job raised. Wrap it in `try` to treat each host separately, so one bad host does not stop the others.

## 13.3 Shared data and locks

Threads share memory, and that causes trouble when two of them change the same value.

![Two threads read 5 and both write 6; a lock makes one wait](./img/py13-race.svg)

*Figure 13.3. `count = count + 1` is several steps. Two threads can interleave them and lose an update.*

```python
import threading

count = 0
lock = threading.Lock()

def work():
    global count
    for _ in range(100000):
        with lock:
            count += 1

threads = [threading.Thread(target=work) for _ in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()

print(count)
```

```text
400000
```

- `threading.Thread(target=work)` creates a thread. `.start()` launches it. `.join()` waits for it to finish.
- `with lock:` lets only one thread at a time run the indented lines.
- `global count` is needed because the function assigns to a name from outside it.
- Without the lock the total can come out below 400000. With the lock it is always exact.

The best fix is to **not share**: let each worker return its own result and combine them yourself (which is what `pool.map` does). Then you rarely need a lock.

## 13.4 Processes for CPU-heavy work

```python
from concurrent.futures import ProcessPoolExecutor

def square(n):
    return n * n

if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=2) as pool:
        print(list(pool.map(square, [1, 2, 3, 4])))
```

```text
[1, 4, 9, 16]
```

- A process pool starts separate Python processes, each with its own interpreter and its own CPU core.
- Data is **copied** between processes, so use it for big calculations on small inputs, not for tiny jobs.
- The `if __name__ == "__main__":` guard (chapter 8) is **required**. On macOS and Windows each worker re-imports your file, and without the guard it would start the pool again and again.

## 13.5 asyncio

`asyncio` runs many waiting tasks on **one thread**. A task says "I am waiting, someone else can run" with `await`.

```python
import asyncio
import time

async def check(host, delay):
    await asyncio.sleep(delay)
    return f"{host}: ok"

async def main():
    t = time.perf_counter()
    results = await asyncio.gather(check("a", 0.2), check("b", 0.2), check("c", 0.2))
    print(results)
    print(time.perf_counter() - t < 0.4)

    try:
        await asyncio.wait_for(asyncio.sleep(1), timeout=0.1)
    except asyncio.TimeoutError:
        print("timed out")

asyncio.run(main())
```

```text
['a: ok', 'b: ok', 'c: ok']
True
timed out
```

- `async def` defines a **coroutine**: a function that can pause. Calling it does not run it. You must `await` it or hand it to `asyncio`.
- `await asyncio.sleep(delay)` pauses this task and lets the others run.
- `asyncio.gather(a, b, c)` runs all three together and returns their results in order. Three 0.2-second waits finish in about 0.2 seconds, so the second print is `True`.
- `asyncio.wait_for(task, timeout=...)` gives up if the task takes too long.
- `asyncio.run(main())` starts the event loop. Call it **once**, at the bottom of your program.

The big rule of async: **every call inside must also be async**. A normal blocking call such as `time.sleep(5)` or `requests.get(...)` freezes every task. Use async libraries such as `aiohttp` or `httpx` for the network, and `asyncio.sleep` instead of `time.sleep`.

For most operations scripts, a **thread pool** is simpler and good enough. Reach for `asyncio` when you need thousands of simultaneous connections, or when a framework such as FastAPI already uses it.

## 13.6 Mini-project: check many hosts

```python
import time
from concurrent.futures import ThreadPoolExecutor

def ping(host):
    """Pretend network check. gpu-03 is down, gpu-05 is slow."""
    time.sleep(0.3 if host == "gpu-05" else 0.05)
    if host == "gpu-03":
        raise ConnectionError("no route to host")
    return "up"

def safe_ping(host):
    try:
        return host, ping(host), None
    except ConnectionError as e:
        return host, "down", str(e)

hosts = [f"gpu-{i:02d}" for i in range(1, 7)]

with ThreadPoolExecutor(max_workers=6) as pool:
    results = list(pool.map(safe_ping, hosts))

for host, state, error in results:
    suffix = f"  ({error})" if error else ""
    print(f"{host}: {state}{suffix}")

down = [h for h, state, _ in results if state == "down"]
print("down:", down)
```

```text
gpu-01: up
gpu-02: up
gpu-03: down  (no route to host)
gpu-04: up
gpu-05: up
gpu-06: up
down: ['gpu-03']
```

How it works:

1. `ping` simulates a check that can be slow or fail.
2. `safe_ping` wraps it so that **every host gives an answer**. Errors are turned into data (`"down"` plus a message) inside the worker. One failure cannot crash the whole run.
3. `pool.map` runs six checks together. The slow `gpu-05` does not hold up the others.
4. Because `map` keeps the input order, the report is in a stable order.
5. The final comprehension collects the hosts that failed.

The pattern **"turn failures into data inside the worker"** is the single most useful idea in concurrent scripts.

## 13.7 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Using threads for CPU-heavy maths | No speed-up | `ProcessPoolExecutor`. |
| Forgetting the `__main__` guard with processes | Endless process spawning or errors | Guard the start-up code. |
| Calling blocking code inside `async def` | Everything freezes | Use async libraries. |
| Sharing a counter between threads without a lock | Wrong totals | `Lock`, or return results instead. |
| Letting one exception stop the whole batch | Lost work | Catch errors per task. |
| Too many workers | Overloads the target or your machine | Start with 10 and measure. |
| Forgetting a timeout | One stuck task blocks forever | Timeouts on every network call. |

## 13.8 Practice

1. Which would you use to download 500 small files over HTTP: threads or processes?
2. Which would you use to compute a hash of 50 huge files: threads or processes?
3. What does `pool.map` return, and in which order?
4. Make `safe_ping` also return the time taken (use `time.perf_counter()` before and after).

<details>
<summary>Answers</summary>

1. Threads (or asyncio). The work is waiting on the network.
2. Processes. Hashing is CPU work.
3. An iterator of results, in the same order as the inputs.
4. ```python
   def safe_ping(host):
       start = time.perf_counter()
       try:
           state, error = ping(host), None
       except ConnectionError as e:
           state, error = "down", str(e)
       return host, state, error, time.perf_counter() - start
   ```

</details>

## 13.9 Check yourself

1. Why does a thread pool speed up network checks but not number crunching?
2. What does `with lock:` do?
3. Why must a process-pool script use `if __name__ == "__main__":`?
4. What does `await` mean?
5. What is a future?
6. Why catch errors inside the worker function?

<details>
<summary>Answers</summary>

1. Waiting on the network lets other threads run, but Python threads cannot run Python calculations on several cores at the same time.
2. It lets only one thread at a time run the indented block.
3. Worker processes import your file again, and without the guard they would start new pools themselves.
4. "Pause this task until the result is ready, and let other tasks run meanwhile."
5. A promise of a result that will be ready later. `result()` gives the value or re-raises the error.
6. So one failing item becomes data and the rest of the batch still completes.

</details>

## 13.10 What you learned

- Concurrency helps when your program mostly **waits**. Measure first.
- `ThreadPoolExecutor.map` is the easiest way to run many checks together and keep the order.
- Use `submit` and `as_completed` to handle each result or error separately.
- Protect shared data with a `Lock`, or better, do not share it.
- Use processes for CPU-heavy work and always guard the start-up code.
- `asyncio` runs many tasks on one thread. Everything inside it must be async.

**Next:** Python 14 teaches you to test your code with pytest.
