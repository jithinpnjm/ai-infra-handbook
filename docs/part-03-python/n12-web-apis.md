---
id: "py-12"
title: "Python 12: Talking to web APIs"
sidebar_label: "Python 12: Web APIs"
sidebar_position: 12
description: "How HTTP requests and responses work, calling an API from Python with urllib or requests, status codes, timeouts, retries with backoff, and building a tiny API of your own."
---

# Python 12: Talking to web APIs

**Time:** about 75 minutes. **You need:** Python 11. **You will build:** a client that calls an API safely, with timeouts and retries.

Almost every system you run exposes an **API**: Kubernetes, cloud providers, Prometheus, Slurm, your own services. An API lets programs talk to each other over HTTP. Python scripts spend a lot of time calling them, so this chapter teaches the habits that make those calls reliable.

## 12.1 What HTTP looks like

HTTP is a conversation: you send a **request**, the server sends back a **response**.

![A GET request and a 200 response containing JSON](./img/py12-http.svg)

*Figure 12.1. A request has a method, a URL and headers. The response has a status code, headers and usually a JSON body.*

The four things to remember:

- **Method**: `GET` reads, `POST` creates, `PUT` or `PATCH` changes, `DELETE` removes.
- **URL**: where to send it, such as `http://host:8080/hosts/gpu-01?verbose=1`.
- **Status code**: a three-digit number saying what happened.
- **Body**: the data. For APIs it is almost always JSON, which you already know from chapter 6.

### Status codes

![Status code families: 2xx success, 4xx your fault, 5xx their fault](./img/py12-status.svg)

*Figure 12.2. The first digit tells you who is at fault and whether a retry makes sense.*

## 12.2 A safe place to practise

Calling real services needs accounts and network access. So we will first start a **tiny API on your own computer** and call it. The server part is provided for you. Focus on the client part, which is what you will write in real life.

```python
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            body, code = {"status": "ok", "gpus": 8}, 200
        elif self.path == "/hosts/gpu-01":
            body, code = {"host": "gpu-01", "temp": 71.5}, 200
        else:
            body, code = {"error": "not found"}, 404
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass

server = HTTPServer(("127.0.0.1", 0), Handler)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{port}"

with urllib.request.urlopen(base + "/health", timeout=5) as resp:
    print(resp.status, resp.headers["Content-Type"])
    data = json.load(resp)
print(data)

try:
    urllib.request.urlopen(base + "/nope", timeout=5)
except urllib.error.HTTPError as e:
    print("HTTP error", e.code, json.load(e))

try:
    urllib.request.urlopen("http://127.0.0.1:1/", timeout=2)
except urllib.error.URLError as e:
    print("connection failed:", type(e.reason).__name__)

req = urllib.request.Request(base + "/hosts/gpu-01", headers={"Accept": "application/json"})
with urllib.request.urlopen(req, timeout=5) as resp:
    print(json.load(resp)["temp"])

server.shutdown()
```

```text
200 application/json
{'status': 'ok', 'gpus': 8}
HTTP error 404 {'error': 'not found'}
connection failed: ConnectionRefusedError
71.5
```

The server class at the top is only scenery. Here is what the **client** lines do:

1. `urllib.request.urlopen(url, timeout=5)` sends a GET and waits up to 5 seconds. `urllib` is part of the standard library, so nothing needs installing.
2. `with ... as resp` closes the connection for you, like a file.
3. `resp.status` is the status code. `resp.headers[...]` reads a header. `json.load(resp)` reads the body and turns the JSON into a Python dict.
4. A `404` (or any 4xx/5xx) makes `urlopen` raise `HTTPError`. The error object itself can be read like a response, so `json.load(e)` shows the server's explanation.
5. Nothing listening at all (here, port 1) raises `URLError`. `e.reason` says why: `ConnectionRefusedError` means "nobody is there".
6. `Request(url, headers=...)` lets you add headers, such as `Accept` or `Authorization`.

### The `requests` library

Most people use the third-party `requests` library because it is shorter. Install it inside a virtual environment (chapter 8) with `pip install requests`:

```python
import requests

r = requests.get(
    "https://api.example.com/hosts/gpu-01",
    headers={"Authorization": "Bearer MY_TOKEN"},
    params={"verbose": 1},
    timeout=5,
)
r.raise_for_status()
data = r.json()
print(data["temp"])

r = requests.post("https://api.example.com/jobs", json={"name": "train", "gpus": 8}, timeout=5)
print(r.status_code)
```

- `params={...}` builds the `?verbose=1` query string safely.
- `json={...}` converts a dict to JSON and sets the right header.
- `r.raise_for_status()` raises an error for any 4xx or 5xx, so you do not forget to check.
- `r.json()` parses the body.
- **Always pass `timeout=`.** Without it, `requests` waits forever, and so does your script.

(This block calls a pretend server, so it is for reading, not for running.)

**Never write secrets such as tokens directly in code.** Read them from an environment variable: `token = os.environ["API_TOKEN"]` (after `import os`).

## 12.3 Retries with backoff

Networks and servers fail briefly all the time. Retrying is often the right answer, if you do it carefully.

![Four attempts with doubling waits between them](./img/py12-retry.svg)

*Figure 12.3. Wait longer after each failure, add some randomness, and stop after a limit.*

```python
import random
import time

def retry(func, attempts=4, base=0.01):
    """Call func(). If it raises, wait and try again, up to `attempts` times."""
    for attempt in range(attempts):
        try:
            return func()
        except ConnectionError as e:
            if attempt == attempts - 1:
                raise
            delay = base * 2 ** attempt * random.uniform(0.5, 1.5)
            print(f"try {attempt + 1} failed ({e}); waiting {delay:.3f}s")
            time.sleep(delay)

calls = {"n": 0}

def flaky():
    calls["n"] += 1
    if calls["n"] < 3:
        raise ConnectionError("server busy")
    return "ok"

print(retry(flaky))
print("calls:", calls["n"])

calls["n"] = -100
try:
    retry(flaky, attempts=2)
except ConnectionError:
    print("gave up")
```

```text
try 1 failed (server busy); waiting 0.014s
try 2 failed (server busy); waiting 0.016s
ok
calls: 3
try 1 failed (server busy); waiting 0.011s
gave up
```

The waiting times are random, so your numbers will differ slightly. The important parts:

- `for attempt in range(attempts)` limits the number of tries.
- `return func()` leaves the loop as soon as the call works.
- On the last attempt, a bare `raise` re-raises the original error, so the caller learns it really failed.
- `base * 2 ** attempt` doubles the wait each time (**exponential backoff**). `random.uniform(0.5, 1.5)` multiplies it by a random factor (**jitter**), so many clients do not retry in lockstep and hammer a server that is struggling.
- In a real tool, use `base=1` (seconds) and retry only on errors that make sense: timeouts, connection errors, and status codes 429 and 5xx. Never retry a 400 or 404.

## 12.4 Building a tiny API of your own

Sometimes your script must **be** an API, for example to expose health or metrics. The popular library is **FastAPI**. Install it in a venv with `pip install fastapi uvicorn`. This is the whole program:

```python
from fastapi import FastAPI, HTTPException

app = FastAPI()

HOSTS = {"gpu-01": {"temp": 71.5}, "gpu-02": {"temp": 83.0}}

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/hosts/{name}")
def get_host(name: str):
    if name not in HOSTS:
        raise HTTPException(status_code=404, detail="no such host")
    return {"host": name, **HOSTS[name]}
```

Save it as `api.py` and run it:

```bash
uvicorn api:app --port 8000
```

Then `curl http://127.0.0.1:8000/hosts/gpu-01` returns `{"host":"gpu-01","temp":71.5}`, and FastAPI also serves automatic interactive documentation at `/docs`.

- `@app.get("/health")` is a decorator that says "run this function for GET requests to `/health`".
- `{name}` in the path becomes the function argument `name`. The type hint `name: str` tells FastAPI to validate it.
- Returning a dict sends it as JSON. `HTTPException(status_code=404, ...)` sends an error response.
- `{"host": name, **HOSTS[name]}` builds a new dict: the `**` spreads the inner dict's keys into it.

(This block is for reading and for you to try once FastAPI is installed.)

## 12.5 Mini-project checklist: a good API client

Write each client in this order, and you will avoid most outages:

1. Put the base URL and token in configuration (environment variables), not in the code.
2. Give **every** request a timeout.
3. Check the status code (`raise_for_status` or `HTTPError`).
4. Retry only temporary failures, with backoff and jitter, and a maximum.
5. Log what you did: the URL, the status, and how long it took.
6. Return clean Python data (dicts, dataclasses) to the rest of your program, so only one function knows about HTTP.

## 12.6 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| No timeout | The script hangs forever | `timeout=5` on every call. |
| Not checking the status | A 500 error page is parsed as data | `raise_for_status()`. |
| Retrying 4xx errors | Wasted time, same failure | Retry only 429 and 5xx, and connection errors. |
| Retrying instantly | Makes an overloaded server worse | Backoff plus jitter. |
| Tokens in source code | Secrets leak into git | Use environment variables. |
| Building URLs by gluing text | Broken or unsafe query strings | `params={...}`. |

## 12.7 Practice

1. Which status codes should a client retry: 200, 404, 429, 500, 503?
2. Write the `requests` call that sends the JSON `{"name": "train"}` to `https://api.example.com/jobs` with a 5-second timeout.
3. Why is `except ConnectionError` safer in `retry` than `except Exception`?
4. What does `**HOSTS[name]` do inside a dict literal?

<details>
<summary>Answers</summary>

1. 429, 500 and 503. Never 200 (success) or 404 (missing).
2. `requests.post("https://api.example.com/jobs", json={"name": "train"}, timeout=5)`
3. It only retries failures that are really temporary. `except Exception` would also retry programming mistakes and hide them.
4. It copies every key and value from that dict into the new dict.

</details>

## 12.8 Check yourself

1. What is the difference between a 4xx and a 5xx status?
2. Why must every network call have a timeout?
3. What are backoff and jitter for?
4. What does `r.raise_for_status()` do?
5. Where should an API token live?
6. What does `@app.get("/health")` mean in FastAPI?

<details>
<summary>Answers</summary>

1. 4xx means the request was wrong (your side). 5xx means the server failed (their side).
2. Without one, a stuck connection blocks your script forever.
3. Backoff spaces out retries so the server can recover. Jitter randomises the wait so many clients do not retry at the same moment.
4. It raises an exception if the status is 4xx or 5xx.
5. In an environment variable or secret store, never in source code or git.
6. Call this function when a GET request arrives at `/health`.

</details>

## 12.9 What you learned

- HTTP is request and response. Methods say what to do. Status codes say what happened.
- `urllib` is built in. `requests` is shorter. Always set a timeout and check the status.
- Retry only temporary failures, with exponential backoff and jitter, and a limit.
- Keep secrets out of code.
- FastAPI turns a few decorated functions into a documented JSON API.

**Next:** Python 13 does several things at once with threads, processes and `asyncio`.
