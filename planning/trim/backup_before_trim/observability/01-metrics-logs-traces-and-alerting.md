---
id: "tr-obs-01"
title: "Metrics, logs, traces, SLOs and alerting"
sidebar_label: "1. Observability and alerting"
sidebar_position: 1
description: "Interview practice for observability: metrics, logs and traces, Prometheus and Grafana, Loki and OpenTelemetry, SLOs, alerting and health checks, with six console practice cases."
---

# Metrics, logs, traces, SLOs and alerting

This chapter is the interview-practice version of observability for the troubleshooting round. Observability means you can tell what a system is doing by reading the data it sends out. The chapter has four parts. Part 1 covers the three kinds of data and the methods for choosing what to measure. Part 2 covers Prometheus and Grafana. Part 3 covers logs with Loki and traces with OpenTelemetry. Part 4 covers SLOs, alerting and health checks. Each part starts with basics, then the full theory, then failure modes and checkpoint questions. The console practice at the end has six cases.

Nothing in this chapter was run against a live Prometheus, Loki, Tempo or Grafana. The PromQL, LogQL and commands are reading material. The ones that were not checked are listed in the section Not verified here at the end. Check their flags on your own system before you rely on them in the round.

### What the interviewer is testing

The round tests whether you can move from a symptom to evidence without guessing. Expect a question such as "the dashboard is green but customers are angry", and expect to be asked which tool you open first and why. Expect questions about what a query result means, and about what to do when logs or traces are missing.

Nebius has not published a format for this part of the loop. Treat the material here as general SRE practice, and say so if the interviewer asks what Nebius does.

The method is the same as in the Linux round. Name the question, name the tool, predict what the answer should look like, then read the answer.

## Part 1. Observability foundations: metrics, logs and traces

### Basics before you start

In simple words, observability is how you learn what a system is doing from the data it sends out. Monitoring asks questions you planned in advance, such as whether the error rate is high. Observability helps you answer questions you did not plan for.

Some terms come up again and again in this part.

- Telemetry. The data a system sends out about itself. The three kinds are metrics, logs and traces.
- Metric. A number measured over time, such as requests per second. A metric has a name and optional labels.
- Label. A key and value attached to a metric, such as `method="GET"`. Labels split one metric into groups.
- Time series. One metric with one set of label values, recorded over time. Series is the plural.
- Log. A record of one event, with a time stamp and a message.
- Trace. The record of one request as it moves through several services.
- Span. One step inside a trace, with a start time and an end time.
- Cardinality. The number of distinct time series a metric creates. High cardinality means too many series.
- Percentile. The value that a given share of requests finishes within. The 99th percentile, written p99, is the time that 99 percent of requests finish within.

A tiny example: `http_requests_total{method="GET", status="200"}` is one time series. The same metric with `status="500"` is a second series. Each new label value adds another series.

### Observability at a glance

Picture an on-call night when a page arrives and you open the first tool that comes to hand. Some of the time that tool shows the answer, and some of the time it shows nothing useful. The diagram below shows where each kind of evidence comes from, so you know which tool to open first.

```mermaid
flowchart LR
    subgraph Sources["Workloads"]
        W1[HTTP handler]
        W2[Inference engine]
        W3[Training job]
    end

    subgraph Pillars["Three pillars"]
        M[Prometheus<br/>metrics]
        L[Loki<br/>logs]
        T[Tempo<br/>traces]
    end

    subgraph Consumers["Consumers"]
        G[Grafana<br/>dashboards]
        A[Alertmanager<br/>alerts]
        R[Runbooks<br/>recovery]
    end

    W1 --> M --> G
    W1 --> L --> R
    W1 --> T --> A
    W2 --> M
    W2 --> T
    W3 --> M
    W3 --> L
```

Read the diagram from left to right, and notice where you would look first during an incident. Every workload feeds one or more of the three pillars, and each pillar feeds a different consumer. Dashboards show trends, alerts fire when something crosses a line, and runbooks tell the on-call what to do next.

The diagram also shows something easy to miss. A single HTTP handler sends its data to all three pillars, so one slow request leaves a trail in metrics, in logs, and in traces. The three trails only help you when you can line them up by time, and that is why this part of the chapter keeps coming back to the same question: can you move from one pillar to the next without guessing?

### 1. The three pillars

#### 1.1 Metrics, logs, traces: what each is for

Imagine a model endpoint that suddenly takes twice as long to answer. One kind of evidence will not explain it. Chapter 11 of *Engineering AI Systems* walks through the three pillars, and each one answers a different question.

| Pillar | What it is | What question it answers | Cardinality |
|---|---|---|---|
| Metrics | Numeric time series with labels | How much, how fast, how often? | Low to medium (10k-200k series) |
| Logs | Discrete events with structured fields | What happened at this point in time? | High (millions of events/day) |
| Traces | Directed acyclic graph of spans | Where did the time go? | Medium (1k-100k traces/day) |

The ranges in the Cardinality column are example values, not measurements. Your team should size its own limits from what its cluster can store and query.

The three pillars complement each other. Metrics show that something is wrong. Logs show what the system was doing at that moment. Traces show where the time went inside one request. Start with metrics to find the symptom, then open the logs and traces for the same time window. That order keeps you from reading a long pile of log lines before you know which minute matters.

Here is how the three pillars work together on one slow endpoint. The metric panel shows that latency climbed at a particular minute. You then open the logs for that minute and look for errors, retries, or a timeout message from the same service. Finally you open a trace for one of the slow requests and see which span took the time. Each step narrows the question, and each one reuses the time window from the step before.

#### 1.2 The RED method for services

Think about a web API that returns errors for ten minutes. You need a few numbers on every service to see that failure quickly. The RED method gives you three: how many requests arrive, how many fail, and how long they take. The name is a memory aid for the three letters, Rate, Errors and Duration. *Production Kubernetes* Chapter 9 introduces the RED method, and every request-driven service should emit these three metrics.

The three measures answer the questions a customer would ask. Is the service taking requests at all? Are those requests succeeding? Are they fast enough to feel acceptable? If any answer is no, you have a reason to look closer. Because the same three questions apply to every service, a team can build one dashboard template and reuse it everywhere.

| Metric | What it measures |
|---|---|
| Rate | The number of requests per second |
| Errors | The fraction of requests that failed (5xx, 4xx for client errors) |
| Duration | The latency of each request (typically p50, p95, p99) |

RED fits serving systems well. An LLM InferenceService emits Rate, Errors, and Duration for each model and each replica. A replica is one running copy of the service. Alerts usually fire on p99 latency and on the error rate. The p99 value is the time that almost all requests finish within, leaving out only the slowest few, so it shows how the slowest requests feel to a customer.

#### 1.3 The USE method for resources

A training job can look busy while most of its GPUs sit idle. The USE method asks three questions about every resource, such as a GPU, a memory pool, or a network link. Brendan Gregg's USE method gives you utilisation, saturation, and errors for each one. Utilisation tells you how busy the resource is, saturation tells you how much work is waiting for it, and errors tell you whether it is failing.

Think of a checkout line. Utilisation is how many cashiers are busy, saturation is the length of the queue, and errors are the transactions that fail at the register. A line can have every cashier busy and no queue, which is healthy, or a long queue with busy cashiers, which means you need more registers. The three measures together tell you which case you are in, and one measure alone does not.

| Metric | What it measures |
|---|---|
| Utilisation | The fraction of the resource that is in use (e.g. GPU utilisation, memory utilisation) |
| Saturation | The degree to which the resource has more work queued than it can process (e.g. queue depth, NCCL pending collectives) |
| Errors | The rate of error events on the resource (e.g. ECC errors, GPU Xid events) |

USE fits AI workloads well. A training job emits GPU utilisation, GPU memory utilisation, the NCCL pending collective count, and the ECC error count. NCCL is the library that moves data between GPUs, and a pending collective is a step that is waiting for the other GPUs to join. Alerts sit on utilisation (too high means wasted; too low means under-provisioned) and on the errors.

When you read a GPU panel with USE in mind, you first ask whether the GPU is busy. Then you ask whether work is queuing behind it, such as pending collectives that wait for a slow peer. Last you check the error counters. A GPU that is busy with no queue and no errors is doing its job, even if the number looks lower than you hoped.

#### 1.4 The golden signals

Picture a new service on its first day in production, with time to build only four charts. When you can only chart four things, the golden signals are a good place to start. They combine RED and USE into one short list, and they are the four that most teams pick.

The golden signals are not a replacement for RED and USE. They are a short starting set that keeps a new dashboard from growing into dozens of panels nobody reads. Once the first four charts are in place, add the detailed panels that your incidents show you are missing.

| Signal | Method | What it measures |
|---|---|---|
| Latency | RED | The duration of a successful request |
| Traffic | RED | The rate of requests |
| Errors | RED | The rate of failed requests |
| Saturation | USE | The degree to which the service is approaching its capacity |

An AI factory adds two AI-specific signals.

| Signal | Method | What it measures |
|---|---|---|
| GPU utilisation | USE | The fraction of GPU SMs in use |
| Model quality | (new) | The live accuracy of the model's predictions |

A model can be unhealthy while every operational metric stays green. The model quality signal catches a model that gives bad predictions even though the serving system works. Add it to the stack before you need it, not after the first bad release.

---

### 2. The cardinality budget

#### 2.1 What cardinality is

Imagine adding a `user_id` label to a request counter. The change is one line of code. In storage, it creates one time series for every user, and that count grows with your traffic.

Cardinality is the number of unique time series a metric produces. Take `http_requests_total` with three labels: `method` with 10 values, `status` with 10 values, and `path` with 100 values. The metric then produces 10 × 10 × 100 = 10,000 series. A label built from user IDs, request IDs, or timestamps can push the count into the millions. When you see a count like that, the label is the first suspect.

Every label multiplies the count by its own number of values.

A simple way to check a change is to multiply the number of values for each label in your head before you merge it. If the product is small, the change is probably safe. If the product runs into the millions, stop and ask whether the label belongs in a metric at all. That is why a metric can grow from a modest number of series to millions after one careless change, even though the code change looked tiny.

```text
Cardinality math (background reading: Production Kubernetes; the figures below are examples, not quotations):
- 1 metric x 3 labels x 10 values each = 10 * 10 * 10 = 1,000 series
- 1 metric x 5 labels x 100 values each = 100 * 100 * 100 * 100 * 100 = 10^10 series (impossible)
```

The platform team owns the cardinality budget. It decides which labels are safe to add. One label with 1,000 possible values turns one metric into up to 1,000 series. A label with 1000000 possible values turns it into up to 1000000 series, and you will feel that in memory.

#### 2.2 Safe and unsafe labels

Picture a developer who asks to add the pod name as a label to every request metric so they can debug one replica. The request sounds reasonable, and that is exactly why you need a table to check it against. Use this table when a developer proposes a new label.

Keep the table next to the code review checklist, so the question gets asked in the same review every time. Ask how many values the label could take as the system grows, not how many you see today.

The value you see today is a poor guide, because labels tend to grow with the business. A label that holds one value per team looks harmless until the company hires many more teams. Ask what the label could look like in a year, and write that answer down with the change.

| Label | Cardinality | Safe? |
|---|---|---|
| `method` (GET, POST, PUT, DELETE) | 4 | Yes |
| `status` (200, 404, 500) | 3 | Yes |
| `region` (us-central1, europe-west1) | 10 | Yes |
| `team` (5 teams) | 5 | Yes |
| `model_name` (10 models) | 10 | Yes |
| `user_id` (millions of users) | millions | No |
| `request_id` (every request) | millions | No |
| `gpu_uuid` (8 GPUs per node × 1000 nodes) | 8000 | Yes (with care) |
| `pod_name` (every pod is unique) | 1000s | No |

A common rule of thumb says a label is safe if it has fewer than 1,000 possible values. The source notes describe that figure as an inference from common practice, so treat it as a starting point. A label above the line should be dropped at the source, moved into a log or trace, or aggregated before it reaches the metric.

Dropping the label at the source is the cleanest option, because the metric never sees it. Moving the value into a log or trace keeps the detail for debugging without paying for it in every series. Aggregating before it reaches the metric keeps the totals and removes the per-item detail, which is often what the dashboard needed anyway.

#### 2.3 The consequences of getting cardinality wrong

Picture a Prometheus that uses more memory every week without anyone changing its settings. A bad cardinality budget shows up in three ways. The table below matches each symptom with its root cause and with what the on-call sees.

| Symptom | Root cause | Operational consequence |
|---|---|---|
| Prometheus uses too much memory | Too many time series | Prometheus OOM; metric ingestion stops |
| Grafana dashboards load slowly | Too many series per query | Dashboards take minutes to render; on-call loses situational awareness |
| The TSDB grows too fast | Too many series | Storage costs balloon, and the cluster's storage becomes the bottleneck |

The usual response is a hard limit on the series each metric may produce. Prometheus has a `--storage.tsdb.max-label-values-per-label-name` flag and a similar flag for series limits. Set the limit to fit the cluster's memory budget, and alert when you see a metric go over it.

Pick the limit by working backward from memory. Start with the memory your Prometheus server can use, estimate how much each series needs, and set the limit below that ceiling with room to spare. The alert should fire before the limit is hit, so the team has time to act. A limit that fires only after the server has crashed is not a limit at all.

---

### 3. The data shape

#### 3.1 Metrics: Prometheus exposition format

Picture a GPU exporter writing its numbers in one shape while Prometheus expects another. Every exporter and every scraper has to agree on one format. The Prometheus exposition format is widely used for AI infrastructure metrics, and it is plain text. Each sample is one line that holds the metric name, its labels, and its value. An exporter is a small program that reads a system and publishes its numbers in that format.

```text
# HELP gpu_utilization_ratio The fraction of GPU SMs in use
# TYPE gpu_utilization_ratio gauge
gpu_utilization_ratio{gpu="0",node="gpu-node-1",model="churn-model"} 0.87
gpu_utilization_ratio{gpu="1",node="gpu-node-1",model="churn-model"} 0.92
gpu_utilization_ratio{gpu="2",node="gpu-node-2",model="churn-v3"} 0.65
```

Because the format is plain text, you can read an endpoint with curl and see the numbers directly.

This matters during an incident. When a dashboard looks wrong, you can open the raw endpoint, check the value yourself, and decide whether the exporter or the dashboard is at fault. That quick check often saves a long argument about which tool is lying. Prometheus pulls from each endpoint on a schedule, so the application never has to push data anywhere. Exporters such as DCGM, cAdvisor, and kube-state-metrics expose the numbers. Prometheus scrapes them, and Grafana draws the results. Scraping is the name for that pull, and it happens on a fixed interval.

#### 3.2 Logs: structured JSON

Picture an engineer searching a month of text logs for every slow step of one model, and finding a line for each step with a different wording. A log line that says a step finished is easy to write and hard to query. A structured log carries the same event as named fields. That lets you filter by model, by run, or by severity without parsing free text.

```json
{
  "timestamp": "2024-03-15T10:30:00.000Z",
  "severity": "INFO",
  "message": "Training step 1000 completed",
  "run_id": "abc-123",
  "model": "churn-model",
  "step": 1000,
  "loss": 0.234,
  "throughput_tokens_per_sec": 45000,
  "gpu_utilization": 0.92
}
```

Loki (covered in Part 3 of this chapter) indexes these logs by label, so you can ask questions across many records at once. For example, `sum by (model) (rate({model="churn-model", severity="ERROR"}[5m]))` shows the error rate per model. Agree on one schema across services first. Otherwise every team ends up writing its own parser, and the dashboards break every time a team renames a field.

A schema is a short written list of field names, types, and meanings that every service follows. When a new field appears, the schema changes first and the code follows. Without that discipline, a query that worked last week returns nothing because one team spelled the model field differently.

#### 3.3 Traces: OpenTelemetry

Picture a chat reply that is slow, and nobody can say which service it passed through caused the delay. A trace follows one request through every service it touches. Each step in the trace is a span, with a name, a start time, an end time, a parent span, and attributes. The OpenTelemetry trace format is widely used for this, and the tree below shows what one request looks like.

```text
Trace abc-123
├─ Span inference-svc[churn-model]
│  ├─ Span http-handler
│  ├─ Span tokenize-prompt
│  ├─ Span feature-fetch[user_features]
│  ├─ Span vector-search[churn-v3]
│  └─ Span llm-inference[vllm]
│     ├─ Span prefill
│     └─ Span decode
└─ (response sent)
```

The tree shows where the time went. In the worked example, an 800 ms request splits into 200 ms of prefill, 500 ms of decode, and 100 ms of feature fetch. Prefill is the step that reads the whole prompt, and decode is the step that writes the answer one token at a time. Those three parts add up to the full 800 ms, so the on-call engineer knows which step to inspect first. The numbers are an illustration, not measurements.

#### 3.4 Trace context propagation

Picture a request that leaves the handler, reaches the inference service, and then stops appearing in the trace. The usual cause is a hop that forgot to forward the ID. A trace stays whole only when every hop passes the trace ID along. The W3C Trace Context standard does this with the `traceparent` header. The header carries the trace ID and the parent span ID from the client to the server, then on to the database and the inference engine.

```python
# code/part17/snippets/trace_propagation.py
import requests
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

tracer = trace.get_tracer(__name__)

@tracer.start_as_current_span("http-handler")
def handle_request(request):
    # Propagate the trace context to downstream services
    headers = {}
    TraceContextTextMapPropagator().inject(headers)
    response = requests.post(
        "http://llm-inference/v1/chat/completions",
        headers=headers,
        json=request.json(),
    )
    return response.json()
```

The snippet writes the header into the outgoing request, so the inference service can join the same trace. The inference service creates child spans, and the handler sends the finished trace to the collector. Your application still needs instrumentation. A service mesh does not remove that work, because the request headers must still pass from one service to the next. With the trace in place, the on-call engineer can follow one request from the HTTP handler to the LLM inference and to the GPU kernel.

Think of the trace ID as a ticket number that every hop writes on its paperwork. If one hop loses the ticket, the paperwork for the rest of the journey cannot be found. That is why the header must be copied on every outgoing call, even when the code path looks trivial.

---

### How it fails

Picture a page that arrives with no obvious cause on the dashboard. Six failure modes recur. Each one below starts with the symptom you see first, then the likely cause, then the fix. Read them in that order, because the symptom is the only thing you can see at the start of a page.

#### 6.1 "Prometheus OOM'd because of a high-cardinality label"

Prometheus crashes. The dashboards stop refreshing and the alerts stop firing. From the outside, the cluster can look healthy while it is on fire. That is the symptom to notice first.

The likely cause is that someone added a metric with a high-cardinality label, such as a request ID, a user ID, or a timestamp. The series count grew past what Prometheus can hold in memory.

The fix is to find the metric with `prometheus_tsdb_head_series`. Drop the label at the source, or aggregate the metric before it reaches Prometheus. Then set a hard limit on the series each metric may produce.

#### 6.2 "The dashboards are stale"

The dashboard shows a healthy cluster. The on-call gets paged anyway, because the dashboard is out of date. The stale picture is what makes this failure hard to catch.

The likely cause is that Prometheus cannot scrape one or more targets, and the failure is silent. The dashboard keeps drawing old data while the cluster degrades.

The fix is to add an `up` metric alert for every Prometheus target. Choose how long a target may stay down before it pages, and alert when scrape latency grows too high. The source's example values are 5 minutes of downtime and 10 seconds of scrape latency.

A fixed threshold is the simplest alert, and it is easy to get wrong. *AI Factory*, Chapter 11, describes threshold alerts as either too nervous, firing more often than needed, or too relaxed, firing too rarely. Start with a few alerts, and improve each one as you learn how the system behaves.

#### 6.3 "The logs are searchable but not queryable"

The on-call can find a specific log line but cannot answer "what was the error rate per model in the last 5 minutes". The search works, and the question still cannot be answered. That gap is the symptom.

The likely cause is that the logs are plain text. The fields the team wants to query sit inside the message, so Loki cannot index them as labels.

The fix is to move to structured JSON logs with a declared schema. Use the OpenTelemetry log SDK and emit the labels as separate fields.

#### 6.4 "The traces are incomplete"

The on-call sees a trace that stops at the LLM inference. The inference service's child spans are missing, so the trace looks finished when it is not.

The likely cause is that the trace context does not reach the inference service. The service starts a new trace instead of adding child spans to the existing one.

The fix is to confirm that the W3C Trace Context header leaves every outgoing request from the handler. Confirm that the inference service reads the header and creates child spans. Add an integration test that checks the trace from end to end.

#### 6.5 "The model quality signal is missing"

The model gives bad predictions, but the operational metrics are green. Nobody knows. This failure hides well, because every dashboard that the team checks looks healthy.

The likely cause is that the live accuracy signal from the model quality topic is not connected to the observability stack. That topic is not covered in depth in this chapter. The model can degrade without anyone seeing it.

The fix is to send the live accuracy signal to Prometheus. Alert when it drops below a threshold your team chooses. Also alert when the signal goes missing for a period your team sets, because silence is also a failure.

#### 6.6 "The observability stack is the bottleneck"

Dashboards take 30 seconds to load. Alert evaluation takes minutes, and queries take a minute. The stack is still running, but every question you ask it takes too long to answer during an incident.

The likely cause is that the stack is under-resourced. Prometheus needs more memory, Loki needs more storage, and a slow stack slows down every debugging session.

The fix is to right-size the stack. Give it a dedicated node pool. For high-cardinality workloads, consider Prometheus sharding, which splits the series across several Prometheus servers.

#### 6.7 "The GPU panel looks busy, but the job is slow"

The training job is slow, and the GPU utilisation panel shows about 90 percent. The on-call assumes the GPUs are the bottleneck and adds more nodes, and the job does not get faster.

The likely cause is that the panel shows utilisation only. The GPUs are busy, but the work waits on a slow peer or on data. The NCCL pending collective count and the data loading throughput would show that queue, and the panel does not show them.

The fix is to read utilisation together with saturation and errors, as the USE method says. Add a panel for pending collectives and one for data loading throughput. Then decide whether more hardware is the answer.

#### 6.8 "The dashboard and the logs show different times"

The metric spike is at 10:14, but the error log appears at 10:19. The events seem to happen in the wrong order, and the engineer cannot tell which came first.

The likely cause is that the clocks on the nodes are not in sync. Another common cause is one service that writes local time while another writes UTC. A gap of a few minutes breaks the time window join that the three pillars depend on.

The fix is to run a time sync service, such as chrony or systemd-timesyncd, on every node. Check that each node reports a synchronised clock. Write time stamps in UTC. Compare the offset on one suspect host before you trust any timeline that crosses sources.

#### 6.9 "The average looks fine, but customers wait"

The mean latency is 180 ms, which looks healthy. Support says some chat replies take many seconds.

The likely cause is that the average hides a slow tail. A few very slow requests barely move the mean, but they are the requests customers complain about.

The fix is to chart the p95 and p99 from a histogram, not only the average. Alert on the tail, as the p99 example in the checkpoint questions shows.

#### 6.10 "A slow trace exists, but no metric ever spiked"

An engineer finds a slow trace, but the latency dashboard looks flat.

The likely cause is sampling. The trace was kept because it was slow, but the metric averages away a small group of slow requests. Another cause is that the metric and the trace measure different steps.

The fix is to check which spans the metric covers. Keep slow and error traces in the sampling policy, as Part 3 explains. Use exemplars where you can, so a metric bucket links to one trace.

#### Quick reference

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Prometheus memory from a high-cardinality label | Prometheus is killed and graphs stop | A label with millions of values, found with prometheus_tsdb_head_series | Drop or aggregate the label. Set a series limit and alert on it |
| 2 | Silent scrape failure | Dashboard looks healthy, cluster is not | Target is down, and the graph shows old data | Alert on up for each target |
| 3 | Logs searchable but not queryable | Error rate per model cannot be counted | Plain text logs with no fields | Structured JSON logs with a declared schema |
| 4 | Broken trace context | Trace stops at the first hop | traceparent header is not forwarded | Forward the header on every call and test for a child span |
| 5 | Model quality not measured | Customers complain, dashboards are green | Live accuracy signal not connected | Export the signal, alert on drops and on silence |
| 6 | Slow observability stack | Dashboards and queries take minutes | Under-resourced Prometheus, Loki or Grafana | Right-size, use a dedicated node pool, consider sharding |
| 7 | GPU busy but job slow | Utilisation high, throughput low | Utilisation shown without saturation | Add pending collective and data loading panels |
| 8 | Clock skew | Events appear out of order | Unsynced node clocks or mixed time zones | Sync clocks and write UTC time stamps |
| 9 | Average hides the tail | Mean is fine, customers are slow | Only the mean is charted | Chart p95 and p99 from histograms |
| 10 | Slow trace with no matching metric | Trace is slow, graph is flat | Sampling, or a different step measured | Keep slow and error traces, use exemplars |

### Checkpoint questions

<details><summary>1. Prometheus crashes, the dashboards stop refreshing and the alerts stop firing, yet the cluster looks healthy from outside. What is the likely cause and how do you find it?</summary>

Someone added a metric with a high-cardinality label, such as a request ID, a user ID or a timestamp. The series count grew past what Prometheus can hold in memory. Find the metric with `prometheus_tsdb_head_series`, drop the label at the source or aggregate before Prometheus, and set a hard limit on series per metric.

</details>

<details><summary>2. The dashboard shows a healthy cluster but the on-call gets paged anyway. What went wrong and what alert would have caught it?</summary>

Prometheus cannot scrape one or more targets, and the failure is silent, so the dashboard keeps drawing old data. Add an `up` metric alert for every Prometheus target, and alert when scrape latency grows too high. The source's example values are 5 minutes of downtime and 10 seconds of scrape latency.

</details>

<details><summary>3. On-call can find one log line but cannot answer "what was the error rate per model in the last 5 minutes". What is wrong with the logs?</summary>

The logs are plain text, so the fields the team wants to query sit inside the message and Loki cannot index them as labels. Move to structured JSON logs with a declared schema, and emit the labels as separate fields. Then a query such as `sum by (model) (rate(...[5m]))` works.

</details>

<details><summary>4. A trace stops at the LLM inference span and the inference service's child spans are missing. What do you conclude and what do you check?</summary>

The trace context does not reach the inference service, so it starts a new trace instead of adding child spans to the existing one. Confirm that the W3C Trace Context header leaves every outgoing request from the handler. Confirm that the inference service reads the header, and add an end-to-end integration test.

</details>

<details><summary>5. Customers complain about bad predictions while every operational metric is green. Which signal is missing?</summary>

The model quality signal is not connected to the observability stack, so the model can degrade unseen. Send the live accuracy signal to Prometheus. Alert when it drops below a threshold your team chooses, and also when the signal goes missing for a period your team sets.

</details>

<details><summary>6. Dashboards take 30 seconds to load, alert evaluation takes minutes and queries take a minute. What is the diagnosis and the fix?</summary>

The observability stack is under-resourced, so it slows every debugging session. Right-size it and give it a dedicated node pool. For high-cardinality workloads, consider Prometheus sharding.

</details>

<details><summary>7. Why does adding one label to a counter multiply storage instead of adding to it?</summary>

Cardinality is the number of unique time series a metric produces. Each label multiplies the possible combinations with the values of the other labels. So a label with a million possible values can turn one metric into up to a million series, and you feel that in memory.

</details>

<details><summary>8. Why do metrics, logs and traces need to be used together during an incident, and in what order?</summary>

Each answers a different question. Metrics show that something is wrong, logs show what the system was doing at that moment, and traces show where the time went inside one request. Start with metrics to find the symptom, then open the logs and traces for the same time window.

</details>

<details><summary>9. Why does the chapter say to watch p95 and p99 latency and not only the median?</summary>

A median hides the slow requests. Even a 0.1 percent outlier shows up often in a large cluster, so the tail matters more than the average. The chapter cites AI Systems Performance Engineering Chapter 16 for the same reasoning.

</details>

<details><summary>10. Why does a slow data loader show up as a GPU problem in the dashboards, and which metric tells you the loader is the cause?</summary>

A slow loader leaves the GPUs waiting, so GPU utilisation drops while you still pay for the hardware. The `data_loading_throughput` metric shows whether the loader is feeding the GPUs. That is why the chapter says to watch the loader as closely as the GPUs.

</details>

<details><summary>11. When would you choose RED metrics over USE metrics, and what does each give up?</summary>

RED fits request-driven services such as an InferenceService, where you track rate, errors and duration. USE fits resources such as a GPU, a memory pool or a network link, where you track utilisation, saturation and errors. RED says nothing about whether a GPU is saturated, and USE says nothing about request latency, so an AI platform needs both.

</details>

<details><summary>12. A developer wants a `gpu_uuid` label across 1000 nodes with 8 GPUs each. How do you decide whether to allow it?</summary>

Ask how many values the label could take as the system grows. The table marks `gpu_uuid` as safe only with care, and the 1,000-value rule of thumb is an inference from common practice. Compare the count with your series budget, and alert when a metric goes over it.

</details>

<details><summary>13. Short evaluation jobs finish before Prometheus scrapes them. What do you use, and what is the trade-off of Prometheus pulling by default?</summary>

Use the Pushgateway, which accepts metrics a job pushes before it exits. By default Prometheus pulls from each endpoint on a schedule, so the application never has to push data anywhere. That pull model is simple, but a job shorter than the scrape interval can vanish unseen.

</details>

<details><summary>14. A team adds a service mesh, and the trace still breaks at the first hop between the HTTP handler and the inference service. Can the team stop adding instrumentation to the application now, and what must each hop pass along?</summary>

No. The chapter says a service mesh does not remove the instrumentation work, because the request headers must still pass from one service to the next. The application has to inject and read the `traceparent` header on every hop. Without that header, the trace breaks at the first hop that drops it.

</details>

<details><summary>15. `http_requests_total` has three labels: `method` with 10 values, `status` with 10 values and `path` with 100 values. How many series can it produce?</summary>

Multiply the values of the three labels. That is 10 times 10 times 100, which is 10,000 series. A label built from user IDs or request IDs could push it into the millions.

</details>

<details><summary>16. An 800 ms request has 200 ms of prefill and 500 ms of decode. How much time is left for the other step in the worked example, and where do you look first?</summary>

The rest is 800 minus 200 minus 500, which is 100 ms for feature fetch. Decode is the largest part at 500 ms, so that is where to look first. The numbers are an illustration, not measurements.

</details>

<details><summary>17. A metric already has 10,000 series. A developer adds a `model_name` label with 10 values. What is the worst-case series count, and does it fit a budget of 200,000?</summary>

The count multiplies, so 10,000 times 10 is 100,000 series. That is under 200,000, which is the top of the example range for a mature cluster. But all other metrics share that budget, so check the total before approving.

</details>

<details><summary>18. The TSDB disk usage alert is set at more than 80 percent for 1 hour. How much of a 1 TB disk is left when the alert fires, and what else do you check?</summary>

At 80 percent used, 20 percent is left, which is 200 GB of 1 TB. Then check cardinality per metric, because too many series makes the TSDB grow fast. The thresholds in the chapter are example values.

</details>

<details><summary>19. You get paged for a slow endpoint. In what order do you look at the three pillars, and why?</summary>

First metrics, to find the symptom such as p99 latency or error rate. Second logs for the same time window, to see what the system was doing. Third traces, to see where the time went inside one slow request.

</details>

<details><summary>20. Dashboards are stale and you suspect Prometheus OOM. What do you check first, second and third?</summary>

First check whether Prometheus is running and ingesting, because an out-of-memory failure is silent and the dashboards simply go stale. Second query `prometheus_tsdb_head_series` to find the metric with too many series. Third find the label responsible and drop it at the source or aggregate it.

</details>

---

## Part 2. Prometheus and Grafana

### Basics before you start

In simple words, Prometheus is a tool that collects numbers from your systems on a schedule and stores them. Grafana is a tool that draws those numbers as graphs, tables and panels. Prometheus does the collecting. Grafana does the showing.

Some terms come up again and again in this part.

- Scrape. One visit by Prometheus to an endpoint, to read its current numbers.
- Target. An endpoint that Prometheus scrapes, such as one exporter or one pod.
- Exporter. A small program that reads a system and publishes its numbers at a `/metrics` page.
- Sample. One measured value with its time stamp.
- TSDB. The time-series database on disk where Prometheus keeps its samples.
- PromQL. The query language for Prometheus. You write it to pick series and to calculate on them.
- Recording rule. A query that Prometheus runs on a schedule and saves as a new series.
- Alert rule. A query with a condition. When the condition holds, Prometheus sends an alert to Alertmanager.
- Operator. A Kubernetes program that creates and manages Prometheus parts from custom resources.
- Custom resource. An extra object type that Kubernetes learns about, such as a ServiceMonitor.

A tiny example: a GPU exporter serves a page at `/metrics`. Prometheus visits that page every 15 seconds, stores each number with its time stamp, and Grafana draws the stored numbers as a line.

Prometheus has an `up` series for every target. The value 1 means the last scrape worked, and the value 0 means it failed.

### 1. Prometheus

#### 1.1 The Prometheus architecture

Suppose a GPU node runs hot, and you want its temperature on a dashboard within a minute. Something has to collect that number, store it, and answer questions about it. *Production Kubernetes*, chapter 9, walks through how Prometheus does this. Prometheus is pull-based. The server scrapes metrics from a set of targets, stores them in its time-series database, the TSDB, and answers queries written in PromQL.

```mermaid
flowchart LR
    subgraph Targets["Scrape targets"]
        T1[DCGM exporter]
        T2[cAdvisor]
        T3[kube-state-metrics]
        T4[Node exporter]
        T5[App exporter]
    end

    P[Prometheus server<br/>scrape + TSDB]
    A[Alertmanager]
    G[Grafana]

    T1 --> P
    T2 --> P
    T3 --> P
    T4 --> P
    T5 --> P
    P --> A
    P --> G
```

Every workload exposes a `/metrics` endpoint in the Prometheus exposition format. Prometheus scrapes that endpoint every N seconds and stores the samples in its TSDB. Grafana queries the TSDB, and Alertmanager evaluates the alert rules.

Notice that the arrows point one way. Applications never push metrics anywhere. They only expose them, so each application needs to know the format and nothing about the metrics system behind it. A sample is one measured value with its timestamp, and a series is the full run of samples for one metric with one set of labels. When you read the diagram, follow the arrows from each exporter into the server, and then out to the two consumers.

Picture a scrape that fails at night. Prometheus does not stop the world when one target stops answering. It keeps scraping the others, and it records the failure as a value of the up series for that target. A down value means the last scrape failed. That is why an up alert is one of the first alerts a new stack should have, and why the scrape job is worth reading before you read anything else in the stack.

#### 1.2 Scrape configuration

Picture a new GPU node that joins the cluster on a Tuesday afternoon. Nobody edits a config file by hand, and the node's GPUs still show up on the dashboard by the next scrape. The scrape configuration is a YAML file that tells Prometheus which targets to scrape and how to label them. This file relies on Kubernetes service discovery, so new pods join the scrape without a manual edit. Service discovery is the way Prometheus asks Kubernetes which targets exist right now. Relabel rules then add the labels your team needs, such as the GPU product and the node name.

```yaml
# code/part17/prometheus_scrape.yaml
scrape_configs:
  - job_name: 'dcgm-exporter'
    scrape_interval: 15s
    kubernetes_sd_configs:
      - role: endpoints
    relabel_configs:
      - source_labels: [__meta_kubernetes_pod_label_nvidia_com_gpu_product]
        target_label: gpu_product
      - source_labels: [__meta_kubernetes_pod_node_name]
        target_label: node
      - source_labels: [__address__, __meta_kubernetes_pod_annotation_prometheus_io_port]
        regex: ([^:]+)(?::\d+)?
        target_label: __address__
        replacement: ${1}:9400

  - job_name: 'cadvisor'
    scrape_interval: 15s
    kubernetes_sd_configs:
      - role: node

  - job_name: 'kubelet'
    scrape_interval: 15s
    kubernetes_sd_configs:
      - role: node
    relabel_configs:
      - target_label: __address__
        replacement: kubernetes.default.svc:443
      - source_labels: [__meta_kubernetes_node_name]
        regex: (.+)
        target_label: __metrics_path__
        replacement: /api/v1/nodes/${1}/proxy/metrics

  - job_name: 'app-exporter'
    scrape_interval: 10s
    kubernetes_sd_configs:
      - role: endpoints
    relabel_configs:
      - source_labels: [__meta_kubernetes_service_annotation_prometheus_io_scrape]
        action: drop
        regex: false
      - source_labels: [__meta_kubernetes_service_label_app]
        target_label: job
```

Use service discovery to find the targets, and use relabel rules to add labels.

Think of service discovery as a phone book that updates itself. Each time a pod starts or stops, the list of endpoints changes, and Prometheus reads the new list on its next refresh. You never write the pod's address into the file. The relabel rules then decide which labels the series will carry, so a dashboard can filter by GPU product or by node name without any extra work from the application team. The fields `__metrics_path__` and `__address__` point Prometheus at the exporter's endpoint. Each job name groups one kind of target, so you can see at a glance which group is failing. Read the file one job at a time, and ask what each job is meant to find.

#### 1.4 What Prometheus does for the platform

Picture a platform team that learns about an outage from a customer's email. Metrics and alerting services are vital to the usability of a platform. Metrics plot measured data on a timeline, and divergences on that timeline point to undesirable or unexpected behavior. They show whether applications are behaving as you expect, and they suggest how to remedy a problem. Most critically, they give you measurements to alert on. Warnings of impending failures, ideally before users notice, give you a chance to avert downtime or minimize it.

Prometheus is an open source metrics tool, and it has become the prevalent open source solution for Kubernetes-based platforms. Control plane components expose Prometheus metrics, and virtually every production cluster uses exporters to collect metrics from things like the underlying nodes. For this reason, enterprise systems such as Datadog, New Relic, and VMware Tanzu Observability can consume Prometheus metrics. Because so many tools read the same format, the choice of Prometheus does not lock you into one vendor.

Prometheus provides five core functions:

- It collects metrics from targets with its scraping model.
- It stores the metrics in a time-series database.
- It sends alerts, usually to Alertmanager, based on alerting rules.
- It exposes an HTTP API that other components use to read the stored metrics.
- It provides a dashboard for ad hoc queries and status information.

Many teams start with Prometheus for collection and Grafana for visualization. Keeping that setup organized becomes hard for a small team as the system grows. Long-term storage, scaling, and federation all need ongoing work. Federation means one Prometheus server pulls selected series from another. If the stack becomes too much to maintain, you can move to a commercial system without changing the metrics your workloads already expose.

#### 1.5 Pushing metrics with the Pushgateway

Picture a nightly evaluation job that runs for a short while and exits before the Prometheus server ever visits it. Some workloads do not live long enough to be scraped. A batch job that finishes its work and shuts down may disappear before the Prometheus server collects its metrics. For this case, the job pushes its metrics to the Prometheus Pushgateway. The gateway holds those metrics, and the Prometheus server scrapes the gateway like any other target.

Not every workload fits the scraping model, so treat the Pushgateway as the exception. If your platform supports these workloads, deploy the Pushgateway as part of the metrics stack. Then publish where it runs and how tenants use its REST-like HTTP API. Tenants need both facts before their batch jobs can push anything. A pushed value also stays on the gateway until someone deletes it, so a job that died halfway can leave a stale number that looks current.

#### 1.6 Custom metrics and exporters

Picture an internal inference wrapper that your team wrote last month. Nobody has told Prometheus about it yet. Some applications expose Prometheus metrics natively. Many applications built for Kubernetes do this. Official and community client libraries make it simple to publish custom metrics for scraping.

When an application cannot expose metrics itself, an exporter does the work. An exporter collects data from an application or system and publishes it as Prometheus metrics. The Node Exporter is the common example, and community exporters cover many other popular tools.

Once an application exposes metrics, add it to the scrape configuration. The usual way is a ServiceMonitor resource. A ServiceMonitor is a custom resource that tells the Prometheus Operator which services to scrape. The rule of thumb is simple. Instrument the software you build in-house. Build or find an exporter where native instrumentation is not possible. Then collect the exposed metrics with auto-discovery.

Be careful: labels make the Prometheus data model powerful, but they can also cause harm. Overusing labels can make the resource use of your Prometheus servers unmanageable. Learn how high cardinality affects metrics, and read the instrumentation guide in the Prometheus documentation before you add labels.

#### 1.7 The Prometheus Operator

Picture a platform engineer who must create the same Prometheus setup in several clusters by hand. The Prometheus Operator is a Kubernetes operator. It deploys and manages the parts of a metrics system, both for the platform and for tenant workloads. It uses custom resources to describe Prometheus servers, Alertmanager deployments, scrape configurations, and rules for recording and alerting. Platform engineers spend much less time on repetitive configuration this way.

The same custom resources also work as an interface for tenants. A team that needs a dedicated Prometheus server can submit a Prometheus resource to its namespace. A team that wants more alerting rules on an existing server can add a PrometheusRule resource. The Operator does the rest, so the tenant does not need to edit the server's configuration file.

The kube-prometheus project is a good place to start. It provides manifests for a complete metrics stack, along with Grafana dashboards. Treat it as a starting point, though. Learn what each component does, then change the configuration to fit your needs. Only then can you be confident that your metrics and alerting cover your systems.

#### 1.10 Alertmanager

Picture a single outage that makes many replicas fail at once, each one trying to page someone. Alertmanager is a separate workload. It processes alerts and routes them to receivers, which reach the on-call engineers. Prometheus fires alerts when a measurable condition occurs, and it sends them to Alertmanager. Alertmanager groups and deduplicates them, so engineers do not get a flood of pages when one outage affects many replicas or components.

Receivers are the supported notification channels, such as email, Slack, or PagerDuty. For a custom or unsupported system, the webhook receiver sends a POST request with a JSON payload to a URL you provide. A webhook is simply a request that one system sends to another when something happens.

With the Operator, you deploy Alertmanager with a manifest like this one.

```yaml
apiVersion: monitoring.coreos.com/v1
kind: Alertmanager
metadata:
  labels:
    alertmanager: main
  name: main
  namespace: platform-monitoring
spec:
  image: quay.io/prometheus/alertmanager:v0.21.0
  nodeSelector:
    kubernetes.io/os: linux
  replicas: 2
  securityContext:
    fsGroup: 2000
    runAsNonRoot: true
    runAsUser: 1000
  serviceAccountName: alertmanager-main
  version: v0.21.0
```

Setting `replicas` above one gives you a highly available Alertmanager. Most clusters need only one Alertmanager, and one per cluster is the wise choice. Each cluster's own Alertmanager reduces its external dependencies. A centralized Alertmanager for several clusters is possible, but one per cluster is the safer default. If the shared Alertmanager is down, every cluster that depends on it goes quiet at once.

A shared Alertmanager also helps tenants. Each Prometheus server sends its alerts to the cluster's Alertmanager, so a tenant can add alerting rules through a single PrometheusRule resource.

Be careful not to over-alert. Excess critical alerts burn out on-call engineers, and false positives can drown out real critical events. Tune your alerts until each one is useful. Add clear descriptions to the annotations, so the engineer has context right away. Link to runbooks or other docs that help resolve the incident. A good alert tells the reader what is broken, how bad it is, and what to do first.

Offer tenants a way to add their own alerting rules, and set up notifications through Alertmanager so each team gets alerted according to the rules it sets.

Silences and maintenance windows are the other side of alerting. During a planned upgrade, an engineer can silence the alerts for one service for a short time, so the pager does not ring for a known change. A silence should always carry a comment and an expiry time. A silence without an expiry is an alert that has been turned off by accident, and nobody remembers to turn it back on.

#### 1.11 The dead man's switch

Picture the morning after a storm, when the alerting system itself was down all night and nobody was paged. One alert deserves special attention because every platform needs it. What happens when the metrics or alerting system goes down? You will not get an alert from a system that is itself down.

The answer is a dead man's switch. Set up an alert that fires on a regular schedule under normal operation. If that alert stops arriving, a critical alert reaches on-call and tells them the metrics or alerting system is down. PagerDuty offers an integration called Dead Man's Snitch that provides this. You can also build a custom solution with webhook alerts to a system you install. Either way, make sure you are notified urgently when your alerting system goes offline. The switch works because silence becomes the signal.

#### 1.12 Node exporter, kube-state-metrics and the Prometheus adapter

Picture a pod stuck in a crash loop late at night, and you want to see the restart count without typing a long kubectl command. The node exporter usually runs as a DaemonSet and collects machine and operating system metrics. It reports host-level CPU, memory, disk I/O, disk space, network statistics, and file descriptor information. Linux does not export Prometheus metrics natively, so the node exporter reads the values from the kernel and exposes them for scraping. Use it whenever you want to monitor the hardware and system of Unix-like machines.

kube-state-metrics is an exporter for Kubernetes resources. It reads information from the Kubernetes API and exposes it as metrics. It reports Pod start times, status, labels, priority class, resource requests, and limits. These are the same facts you would normally gather with `kubectl get` or `kubectl describe`. The metrics help you spot critical conditions, such as Pods stuck in crash loops or Namespaces close to their resource quotas. The difference matters. kube-state-metrics tells you the state of an object, and a node exporter tells you the state of the machine under it.

The Prometheus adapter ships in the kube-prometheus stack, but it is not an exporter. It also plays no part in Prometheus core functions. Instead, it is a client of Prometheus. It reads metrics from the Prometheus API and serves them through the Kubernetes metrics APIs. That lets workloads autoscale on those metrics. In other words, the adapter lets the autoscaler ask Prometheus a question.

### 3. Grafana

#### 3.1 The Grafana architecture

Picture a single incident that needs the metric spike, the error log, and the slow trace on the same screen. A single incident often needs metrics, logs, and traces on one screen. Grafana puts them there. It queries its data sources, which in this chapter are Prometheus, Loki, and Tempo, and it renders the results as panels. Panels are grouped into dashboards, and dashboards are grouped into folders for each team.

```mermaid
flowchart LR
    subgraph Sources["Data sources"]
        P[Prometheus]
        L[Loki]
        T[Tempo]
    end

    G[Grafana<br/>dashboards + alerts]
    U[Users<br/>on-call + teams]

    P --> G
    L --> G
    T --> G
    G --> U
```

Dashboards are JSON files, so you can version them in Git. The platform team deploys them through its GitOps loop, which makes every change reviewable. GitOps means that the desired state of the cluster lives in Git, and a tool applies whatever Git says.

#### 3.2 The on-call dashboard

Picture the on-call engineer who opens a page late at night and needs to know within a minute whether the problem is the cluster, the model, or the cost. The on-call engineer needs one page that answers the first questions of an incident. The on-call dashboard is that page, and it is the most important dashboard in the platform. Its job is to show the state of the system as soon as it opens.

```yaml
# code/part17/on_call_dashboard.json
{
  "dashboard": {
    "title": "AI Factory - On-Call",
    "panels": [
      {"title": "Cluster p99 inference latency", "type": "timeseries", "targets": [{"expr": "inference:latency:p99:5m"}]},
      {"title": "Inference error rate per model", "type": "timeseries", "targets": [{"expr": "inference:error_rate:5m"}]},
      {"title": "GPU pool utilisation", "type": "stat", "targets": [{"expr": "gpu_pool:utilization:avg5m"}]},
      {"title": "GPU memory pressure", "type": "timeseries", "targets": [{"expr": "gpu_pool:memory_pressure:avg5m"}]},
      {"title": "Recent error logs", "type": "logs", "targets": [{"expr": "{severity=\"ERROR\"}"}]},
      {"title": "Open incidents", "type": "stat", "targets": [{"expr": "alertmanager_alerts_state{state=\"active\"}"}]},
      {"title": "Cost per team this month", "type": "bargauge", "targets": [{"expr": "cost:team:monthly"}]},
      {"title": "Model quality signals", "type": "stat", "targets": [{"expr": "model_quality_score"}]}
    ]
  }
}
```

This dashboard has eight panels, and each one answers a question the on-call asks during an incident. The aim is a page that loads fast enough to be useful in the first minute of a page. Each panel reads a recording rule, so the page stays quick even when many engineers open it at once.

The order of the panels matters too. Put the question that the on-call asks first at the top left, where the eye lands first. Put the slow, detailed panels further down, where the on-call only reaches them when the top panels point somewhere. A page built this way answers the first question quickly, even if the rest of the dashboard takes a moment to finish.

#### 3.3 The per-team dashboard

Picture a data science lead who asks where the team's own models show up in the dashboards. Each team needs a view of its own models, pipelines, and costs. The platform team owns one template, and each team fills in its own specifics. A template keeps the layout the same from team to team, so an on-call engineer who is new to one team can still find things quickly.

#### 3.4 Dashboard as code

Picture a dashboard that someone edited by hand last week, with no record of the change. When it breaks, nobody knows what changed or why. Keep dashboards as JSON files in Git instead. Reviewers can read each change in a pull request, and a GitOps tool such as Argo CD can deploy the file.

```bash
# code/part17/dashboard_deploy.sh
#!/bin/bash
# Deploy a Grafana dashboard via the Grafana API
DASHBOARD_JSON=$(cat dashboards/on-call.json | jq -c '.dashboard')
curl -X POST -H "Content-Type: application/json" \
  -H "Authorization: Bearer $GRAFANA_API_KEY" \
  -d "{\"dashboard\": $DASHBOARD_JSON, \"overwrite\": true}" \
  $GRAFANA_URL/api/dashboards/db
```

Once the dashboard is a file in Git, every change has a reviewer, an automated deploy, and a record. The script above is a simple way to push a dashboard file to Grafana through its API. In a mature setup, a GitOps tool does this step for you.

### 4. Storage and retention

#### 4.1 The TSDB

Suppose Prometheus restarts in the middle of an incident. It must not lose the last few minutes of data, and it must keep answering queries. Prometheus keeps its metrics in a time-series database, or TSDB, on local disk. The TSDB has three parts: the head block for recent data, the write-ahead log, or WAL, and compacted blocks for older data.

```mermaid
flowchart LR
    H[Head block<br/>recent data in memory]
    W[Write-ahead log<br/>disk]
    B[Compacted blocks<br/>older data on disk]

    S[Scrape] --> H
    H -->|flush| W
    H -->|compact| B
    W -->|replay| H
```

Each sample goes to the write-ahead log on disk and into the head block in memory. After a restart, Prometheus replays the log to rebuild the head block. Roughly every two hours, the head block is compacted into an immutable block on disk. Queries read the head block and the compacted blocks together. Compaction is the housekeeping step that merges small blocks into larger ones, so queries over long ranges stay fast.

Queries read the head block and the compacted blocks together. Compaction is the housekeeping step that merges small blocks into larger ones, so queries over long ranges stay fast. If the disk fills up, Prometheus stops writing new samples, and the dashboards show gaps that look like a healthy system. That is why the disk budget and the disk alert belong in the same review as the retention period.

#### 4.3 Remote storage

Picture an audit request that asks for metrics from more than a year ago. Local disk handles recent data well, but it is not built for long-term history. *Production Kubernetes*, chapter 9, makes the same point. Prometheus supports writing to remote endpoints, and the book names Thanos and Cortex as projects for that job.

The pattern splits the work. Prometheus keeps recent data locally, a remote backend keeps historical blocks in object storage, and the query layer merges both.

```mermaid
flowchart LR
    P[Prometheus<br/>recent data]
    R[Thanos Receive<br/>remote write]
    S[Object storage<br/>historical blocks]
    Q[Querier<br/>merged query]
    G[Grafana]

    P -->|remote_write| R
    R --> S
    P --> Q
    S --> Q
    Q --> G
```

This is the usual split for storage: recent data stays local, and history moves to object storage. That split is what keeps 90-day retention affordable. Before you promise a retention period, test a query against the oldest data you plan to keep. A promise that the query layer cannot answer is worse than a shorter period you can actually deliver.

---

### How it fails

Picture a dashboard that goes quiet at the worst moment of an incident. Six failure modes come up again and again. Each one starts with a symptom you can see, and each has a diagnosis and a fix. Picture the first symptom as the only clue on a dark night, and the diagnosis as the step that turns the clue into a cause.

#### 6.1 "Prometheus is using too much memory"

Prometheus is OOM-killed. The dashboards go stale, and the alerts stop firing. That is the symptom. The out-of-memory kill is silent from the outside, so the first sign is usually an empty graph.

The diagnosis is that cardinality has outgrown the memory budget. Someone added a metric with a high-cardinality label.

The fix is to find the metric with `prometheus_tsdb_head_series`. Drop the high-cardinality label at its source, or aggregate the metric before it reaches Prometheus. Then add a cardinality alert, so the next creep is caught before the crash.

#### 6.2 "The dashboards are loading slowly"

The on-call opens the dashboard and waits. For example, the page takes 30 seconds to load, and the on-call cannot answer the question in time. The delay is the symptom, and it is easy to blame the network first.

The diagnosis is that the dashboard has too many panels. Each panel queries many series, and none of those queries is a recording rule.

The fix is to cut the number of panels per dashboard. Record the expensive queries as recording rules. Use Prometheus federation so each dashboard queries the right Prometheus server.

#### 6.3 "The alert fires but the page is empty"

Alertmanager fires, and the page goes out. The on-call opens the dashboard and sees that the metric is green. The alert and the picture disagree, and that disagreement is the symptom.

The diagnosis is that the alert rule has a typo in its PromQL. It fires on a label combination the on-call does not care about.

The fix is to test the alert rule before you deploy it. Add a `for:` clause to the alert rule so that it fires only when the condition holds for a set time, and tighten the expression to filter out the cases you do not need. Then add an alert rule that catches the false positive.

#### 6.4 "The retention period is too short"

The on-call needs historical data from 60 days ago, and Prometheus no longer has it. The incident cannot be debugged without that data. The symptom only appears when you go looking for old data.

The diagnosis is that the retention period is shorter than the age of the incident.

The fix is to increase the retention period. Use Thanos remote storage for long-term history. Document the retention period on the platform's status page, so the next person knows how far back the data goes.

#### 6.5 "The Thanos remote write is failing"

Prometheus is healthy, but historical data never reaches object storage. Long-term queries fail. The local dashboards look fine, so the failure hides in the background.

The diagnosis is that the remote write endpoint is unhealthy, the network is failing, or the credentials are wrong.

The fix is to check the remote write endpoint, the credentials, and the network. Then add an alert on remote write latency.

#### 6.6 "The cardinality budget is silently exceeded"

Prometheus uses more memory than expected, and the cardinality alert has never fired. The memory graph climbs slowly, week after week, and nobody has noticed the trend.

The diagnosis is that the alert threshold is set too high to catch a slow creep. A threshold that suits a sudden jump can miss a slow rise.

The fix is to lower the cardinality alert threshold. Add an alert on the cardinality growth rate, and review the budget every quarter.

Pick the failure you are most likely to meet, and write its alert before you need it.

#### 6.7 "The scrape times out on a large endpoint"

The Status page in the Prometheus UI shows the target as down, with a timeout error. The graph for that target has gaps at a regular rhythm.

The likely cause is that the endpoint takes longer to answer than the scrape timeout allows. Large exporters with many series are the usual case. The scrape timeout must not be longer than the scrape interval.

The fix is to time one request to the endpoint with curl. Reduce the series the exporter publishes, or raise the scrape timeout up to the scrape interval. If the endpoint is still too slow, split the job into smaller targets.

#### 6.8 "A counter is charted as a gauge"

A request total graph only climbs, and it tells you nothing about current traffic. Or a gauge is wrapped in rate, and the result is a flat or odd line.

The likely cause is that the query does not match the metric type. A counter only goes up, so it needs rate or increase. A gauge goes up and down, so it is charted as it is.

The fix is to read the TYPE line in the exposition output to check the type. Use rate or increase for counters. Use the raw value or an average for gauges.

#### 6.9 "Rule evaluation falls behind"

Recording rules and alerts update late, and the graphs show data that is minutes old.

The likely cause is that a rule group takes longer to evaluate than its interval. Heavy queries over many series on every cycle are the usual reason.

The fix is to check the evaluation time for each rule group. Split heavy rules, cut the series they read, or lengthen the interval where the business allows it. Record the expensive expression once, and let dashboards read the result.

#### 6.10 "The dashboard variables are empty"

The namespace or model dropdown shows no values, so every panel on the dashboard is blank.

The likely cause is that the variable query points at the wrong data source, uses a time range with no data, or asks for a label name that does not exist after relabeling.

The fix is to run the variable query in Explore. Check the data source, widen the time range, and read the label names on the series in the Prometheus UI.

#### Quick reference

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | High-cardinality label | Prometheus OOM, dashboards go stale | Series count past memory, found with prometheus_tsdb_head_series | Drop or aggregate the label, set a limit and a cardinality alert |
| 2 | Slow dashboards | Page takes 30 seconds | Too many panels, no recording rules | Fewer panels, recording rules, federation |
| 3 | Alert and graph disagree | Page fires, graph is green | PromQL typo or missing for clause | Test the rule, add for, tighten the expression |
| 4 | Retention too short | Old data gone when needed | Retention shorter than the incident age | Longer retention, Thanos for history, document the limit |
| 5 | Remote write failing | Long-term queries fail | Endpoint, credentials or network | Check endpoint, credentials, network, and alert on write latency |
| 6 | Slow cardinality creep | Memory climbs week after week | Threshold set for a sudden jump | Lower the threshold, alert on growth rate, review quarterly |
| 7 | Scrape timeout | Target down with timeout, gaps in graph | Endpoint slower than scrape timeout | Reduce series, raise timeout up to the interval, split the job |
| 8 | Counter charted as gauge | Line only climbs, or odd values | Query does not match metric type | Read the TYPE line, use rate or increase for counters |
| 9 | Rule evaluation late | Graphs minutes behind | Rule group slower than its interval | Split heavy rules, record them once, adjust the interval |
| 10 | Empty dashboard variables | Dropdowns empty, panels blank | Wrong data source, time range or label name | Run the variable query in Explore and check labels |

### Checkpoint questions

<details><summary>1. Prometheus is OOM-killed, the dashboards go stale and the alerts stop firing. What is the cause and what is the fix order?</summary>

Cardinality has outgrown the memory budget, because someone added a metric with a high-cardinality label. Find the metric with `prometheus_tsdb_head_series`. Drop the label at its source or aggregate the metric before it reaches Prometheus, then add a cardinality alert.

</details>

<details><summary>2. The on-call opens a dashboard and waits 30 seconds for it to load. What is the diagnosis and the fix?</summary>

The dashboard has too many panels, each panel queries many series, and none of the queries is a recording rule. Cut the number of panels and record the expensive queries as recording rules. Use federation so each dashboard queries the right Prometheus server.

</details>

<details><summary>3. Alertmanager pages the on-call, but the metric on the dashboard is green. What is the likely cause and how do you fix it?</summary>

The alert rule has a typo in its PromQL and fires on a label combination the on-call does not care about. Test the rule before deploying it. Add a `for:` clause so it fires only when the condition holds for a set time, and tighten the expression to filter out cases you do not need.

</details>

<details><summary>4. The on-call needs data from 60 days ago, and Prometheus no longer has it. What do you change?</summary>

The retention period is shorter than the age of the incident. Increase the retention period and use Thanos remote storage for long-term history. Document the retention period on the platform's status page.

</details>

<details><summary>5. Prometheus is healthy, but long-term queries fail because history never reaches object storage. What do you check?</summary>

Check the remote write endpoint, because it may be unhealthy. Then check the credentials and the network. Last, add an alert on remote write latency so the failure does not go unseen.

</details>

<details><summary>6. Prometheus uses more memory than expected, yet the cardinality alert never fired. What went wrong?</summary>

The alert threshold is set too high to catch a slow creep. Lower the threshold, add an alert on the cardinality growth rate, and review the budget every quarter.

</details>

<details><summary>7. A team ships a new inference service and wants it on the Grafana dashboards. Does the team need to change anything in Prometheus itself, and what must the service expose?</summary>

Not for the metrics path. Prometheus is pull-based, so the arrows point one way, and the service only has to expose a `/metrics` endpoint in the Prometheus exposition format. The server scrapes that endpoint every N seconds. Once the service exposes metrics, add it to the scrape configuration, usually with a ServiceMonitor resource, and the Operator updates the scrape configuration of the matching Prometheus server.

</details>

<details><summary>8. The Prometheus server dies overnight, the dashboard stops updating, and no alert fires. Why can an ordinary alert not report this, and how does a dead man's switch report it?</summary>

You cannot get an alert from a system that is itself down. A dead man's switch is an alert that fires on a regular schedule under normal operation. If that alert stops arriving, a critical alert reaches on-call and tells them the metrics or alerting system is down. The switch works because silence becomes the signal.

</details>

<details><summary>9. Why do recording rules make an incident dashboard faster?</summary>

Prometheus evaluates the rule on a schedule and writes the result to a new time series. The dashboard then reads that precomputed series instead of running the heavy query on every page load. The cost is paid once per interval and not once per viewer.

</details>

<details><summary>10. Why does Alertmanager group and deduplicate alerts, and what does it protect against?</summary>

When one outage affects many replicas or components, each would fire its own alert. Grouping and deduplicating prevents a flood of pages. The chapter warns that excess critical alerts burn out on-call engineers and bury real events.

</details>

<details><summary>11. A batch job finishes before Prometheus scrapes it. Why does the Pushgateway help, and why is it the exception?</summary>

The job pushes its metrics to the gateway, the gateway holds them, and Prometheus scrapes the gateway like any other target. It is the exception because most workloads fit the scraping model. If you deploy it, publish where it runs and how tenants use its HTTP API.

</details>

<details><summary>12. When would you offer tenants a dedicated Prometheus server, and what do you give up?</summary>

Offer it when a team's applications emit so many metrics that they overwhelm the shared servers. Its cost can count toward the team's resource budget. You give up simplicity, because dashboards, alerting, federation and long-term storage all get more complex.

</details>

<details><summary>13. Should tenants see metrics through federation or through several data sources in one Grafana dashboard?</summary>

Federation moves the complexity into the Prometheus layer, and multiple data sources move it into Grafana configuration. Federation uses more resources. If that cost is acceptable, the choice is mostly a matter of preference. The goal is that tenants do not have to log in to many dashboards every day.

</details>

<details><summary>14. When would you charge by requests and when by consumption, and what does each give up?</summary>

The requests method matches what the scheduler can assign, but a burst into unused capacity is effectively free. The consumption method charges for actual usage or requests, whichever is higher, which removes the incentive to set requests low. Its downside is that it can cause resource contention on overcommitted nodes.

</details>

<details><summary>15. A Deployment has 10 replicas that each request 1 CPU core. Under the requests method, how many cores are charged, and how many are left unattributed if each replica averages 1.5 cores?</summary>

The requests method charges 10 times 1, which is 10 cores. Actual use is 10 times 1.5, which is 15 cores. The extra 5 cores are not attributed to the workload.

</details>

<details><summary>16. A workload uses 1 percent of cluster CPU and 3 percent of cluster memory. What share do you apply for showback, and why?</summary>

Apply the higher of the two, which is 3 percent. A cluster that runs out of either CPU or memory cannot host more workloads. So the workload effectively uses 3 percent of the cluster.

</details>

<details><summary>17. A scrape job uses `scrape_interval: 15s`. How many samples does one series gain per day?</summary>

A day has 24 times 60 times 60, which is 86,400 seconds. Divided by 15, that is 5,760 samples per series per day. A `10s` interval would give 8,640.

</details>

<details><summary>18. Your retention is 30 days and you want 90 days for capacity planning. Using the chapter's table, how does disk use per series change?</summary>

The table gives 346 KB for 30 days and 1.0 MB for 90 days. Disk use grows in step with retention, so the factor is 90 divided by 30, which is 3. The figures assume 15-second scrapes and 2 bytes per sample, so measure your own before you set a budget.

</details>

<details><summary>19. After a restart in the middle of an incident, what do you expect Prometheus to do and why does it not lose the last minutes?</summary>

Each sample goes to the write-ahead log on disk and into the head block in memory. After a restart, Prometheus replays the log to rebuild the head block. Roughly every two hours the head block is compacted into an immutable block on disk.

</details>

<details><summary>20. A `gpu_pool:utilization:avg5m` query returns nothing after the lab. In what order do you check?</summary>

First check that the DCGM exporter scrape works by querying `DCGM_FI_DEV_GPU_UTIL` and looking for a value per GPU. Second check that the recording rules were loaded and that Prometheus was reloaded. Third query the recording rule again. These are the steps that confirm the series exists.

</details>

---

## Part 3. Logging with Loki and tracing with OpenTelemetry

### Basics before you start

In simple words, logs are the written record of what a program did, one event per line. Traces are the record of one request as it moves through several services. This part covers how logs get from a pod to a store, how you query them, and how traces are built and kept.

Some terms come up again and again in this part.

- Structured log. A log line written as fields, usually JSON, so a tool can filter and count the fields without reading free text.
- Agent. A small program that runs on each node and reads the log files of every pod there. Promtail and Alloy are two agents that send logs to Loki.
- DaemonSet. A Kubernetes object that runs one copy of a pod on every node, so an agent can reach every pod on that node.
- Loki. A log store that indexes only the labels of each log stream, and keeps the text in compressed chunks.
- Chunk. A compressed block of log lines.
- LogQL. The query language for Loki. It starts with a label selector in braces and can count lines per second.
- Kubernetes Event. A short record that a cluster component writes about something it did to an object, such as scheduling a pod. Events expire.
- OpenTelemetry (OTel). A standard for making traces, metrics and logs, with a common wire format called OTLP.
- Collector. The OpenTelemetry service that receives spans, processes them and sends them to a backend.
- Sampling. Keeping only some traces to save space. Head sampling decides at the start of a request. Tail sampling decides after the request is complete.
- Exemplar. A trace ID attached to a metric sample, so a dashboard can link a spike to one real request.

A tiny example: the line `error for model churn-model` is hard to count. The line `{"severity":"error","model":"churn-model"}` can be counted by model with one query.

### 1. Loki

#### 1.1 The Loki architecture

Suppose one pod out of a hundred fails overnight. You need its last few minutes of logs without logging into the node. Loki stores those logs, but first they must reach it.

*Production Kubernetes*, chapter 9, describes three ways logs leave a pod. The application can send its logs straight to the backend. A sidecar container can process them, or a node agent can collect the output of every pod on the node. Promtail or Alloy is the node agent in the diagram below. Each route has a cost, and the next subsections explain why the node agent is the usual choice.

Loki indexes logs by label, stores the log chunks in object storage, and answers queries written in LogQL. A chunk is a compressed block of log lines, and the index only records which labels each chunk carries. That split is what keeps Loki cheap. The index stays small, and the bulk of the text sits in object storage where it costs little to keep.

```mermaid
flowchart LR
    subgraph Sources["Log sources"]
        S1[kubelet logs]
        S2[Container stdout/stderr]
        S3[Sidecar logs]
    end

    P[Promtail<br/>or Alloy]
    L[Loki distributor]
    I[Loki ingester<br/>labels + chunks]
    Q[Loki querier]
    G[Grafana]

    S1 --> P
    S2 --> P
    S3 --> P
    P --> L
    L --> I
    I --> Q
    Q --> G
```

Before you add a new log source, decide which agent will ship its lines to Loki. Write the decision down with the source name, so the next engineer knows where the logs come from when a new service goes quiet.

Picture the new service that goes quiet a week after launch. If the decision about its agent was written down, the engineer checks the agent first and skips the guesswork. If it was not written down, the team spends the first hour working out which agent was supposed to be running.

#### 1.2 The Loki labels

Picture a new service that adds a customer ID as a log label, and the index grows every time a new customer signs up. A label is a key-value pair that Loki indexes and uses to filter and aggregate logs. The labels you choose decide what Loki can find quickly. The table lists the labels a typical AI platform uses, with a rough sense of how many distinct values each one takes.

| Label | Cardinality | Source |
|---|---|---|
| `job` | Low | From the Kubernetes service |
| `namespace` | Medium | From the Kubernetes namespace |
| `pod` | Medium | From the Kubernetes pod name |
| `container` | Low | From the Kubernetes container name |
| `severity` | Low | From the log message |
| `model` | Low | From the application exporter |
| `run_id` | High | From the training script |
| `customer_id` | Very high | From the application |

Cardinality is the number of distinct values a label can take. Each distinct combination of labels forms its own log stream, so a label with a new value for every customer makes the index grow with your customer count. Production Kubernetes, chapter 9, gives the same warning about Prometheus labels: overusing them can make the server's resource use untenable.

Keep customer IDs and request IDs out of the labels. Write them into the JSON log message as fields instead, where they stay searchable without growing the index. A search across the message text is slower than a label lookup, but it costs far less than an index that never stops growing.

Before you add a label, count how many values it can take in a month.

Here is a worked case. A team wants to add a label for the request path, and the paths include a parameter for each user. The label looks useful in the first week. Count the values in a month, and the number grows with every user who uses the service. The better move is to label the route pattern, such as one path with a placeholder for the user, and keep the user in the log message.

#### 1.3 LogQL for AI workloads

Suppose the error rate of one model climbs right after a deploy. You want the answer in one query, not a scroll through pods. LogQL is the language for that. A query starts with a label selector in braces, optionally adds a text filter, and then aggregates the result.

The basic shape is `{labels} |= "text"`. The braces pick the streams, and `|=` keeps only the lines that contain the text. Read a query from left to right. The selector narrows the streams first, the filter narrows the lines second, and the aggregation counts what is left.

```logql
# The error rate per model over the last 5 minutes
sum by (model) (
  rate({severity="error", namespace="mlops"}[5m])
)

# The error logs for a specific training run
{run_id="abc-123", severity="error"}

# The throughput per model per minute
sum by (model) (
  rate({namespace="mlops", msg=~"inference_request_completed"}[1m])
)

# The latency warnings for a specific inference service
{inference_service="churn-model", level="warn"}

# The audit log entries from a specific user
{namespace="audit", user="alice"}
```

The first query counts errors per model over five minutes, which is the first thing to run when a deploy goes wrong. The second pulls every error from one training run by its run ID. The last three follow throughput, latency warnings, and audit entries. Each one follows the same pattern, so once you can read the first, you can read the rest.

A query returns nothing when a label is misspelled, and it raises no error. Test each query against a known failure first. A quiet panel is not proof that the system is healthy. It may only mean the selector matched nothing.

Turn the queries your on-call runs most often into dashboard panels, so the next incident does not start with a search from memory.

Keep a short file of tested queries next to the runbook. Each entry names the question it answers, the query itself, and the failure it was tested against. When a new incident arrives, the on-call copies the entry instead of rebuilding the query under stress.

#### 1.4 Structured logging

Picture an engineer who wants to count how many requests for one model failed in the last hour. A plain-text line about a failed request is hard to count. A JSON line with separate model, request ID, and duration fields can be filtered, counted, and graphed. The code below writes one such line for each completed request.

```python
# code/part17/structured_log.py
import logging
import json
from pythonjsonlogger import jsonlogger

logger = logging.getLogger("inference-service")

def log_request(model: str, request_id: str, duration_ms: float, status: str):
    logger.info(
        "Inference request completed",
        extra={
            "model": model,
            "request_id": request_id,
            "duration_ms": duration_ms,
            "status": status,
        },
    )
```

Loki can extract these fields from the JSON at query time. Every log line is JSON, every JSON line follows a documented schema, and CI checks that schema.

Every log line is JSON, every JSON line follows a documented schema, and CI checks that schema. The check runs on the service's test output, so a developer sees the failure on their own branch and not in production. A change that breaks a field name then fails the build before it reaches the cluster. The schema is the contract between the service and the people who query it. When a field gets renamed without a schema change, every dashboard that used the old name goes blank at once.

Before you accept a new service, check that its logs parse as JSON and carry the fields your queries need. A quick test is to read one line of its output and find each field your dashboards expect.

#### 1.7 Kubernetes Events

Picture a pod that will not start, and you want to know what the cluster already did to it. Events are a native Kubernetes resource. Platform components use them to report what happened to an object, so they work as a kind of platform log. Unlike other logs, Events usually stay out of the logging backend. They are stored in etcd and kept for one hour by default. Operators most often read them when they want to know what actions were taken against an object. etcd is the key-value store that holds the cluster's state.

`kubectl describe` shows the Events for one Pod. The output below is from a newly created Pod.

```
$ kubectl describe pod nginx-6db489d4b7-q8ppw
Name:         nginx-6db489d4b7-q8ppw
Namespace:    default
...
Events:
  Type    Reason     Age        From                                Message
  ----    ------     ----       ----                                -------
  Normal  Scheduled  <unknown>  default-scheduler                   Successfully assigned default/nginx-6db489d4b7-q8ppw
  Normal  Pulling    34s        kubelet, ip-10-0-0-229.us-east-2.compute.internal   Pulling image "nginx"
  Normal  Pulled     30s        kubelet, ip-10-0-0-229.us-east-2.compute.internal   Successfully pulled image "nginx"
  Normal  Created    30s        kubelet, ip-10-0-0-229.us-east-2.compute.internal   Created container nginx
  Normal  Started    30s        kubelet, ip-10-0-0-229.us-east-2.compute.internal   Started container nginx
```

To see Events for a whole namespace, run `kubectl get events -n default`. This view also includes Events for the ReplicaSet and the Deployment, not only for the Pod.

```
$ kubectl get events -n default
LAST SEEN   TYPE     REASON               OBJECT                              MESSAGE
2m5s        Normal   Scheduled            pod/nginx-6db489d4b7-q8ppw          Successfully assigned default/nginx-6db489d4b7-q8ppw
2m5s        Normal   Pulling              pod/nginx-6db489d4b7-q8ppw          Pulling image "nginx"
2m1s        Normal   Pulled               pod/nginx-6db489d4b7-q8ppw          Successfully pulled image "nginx"
2m1s        Normal   Created              pod/nginx-6db489d4b7-q8ppw          Created container nginx
2m1s        Normal   Started              pod/nginx-6db489d4b7-q8ppw          Started container nginx
2m6s        Normal   SuccessfulCreate     replicaset/nginx-6db489d4b7         Created pod: nginx-6db489d4b7-q8ppw
2m6s        Normal   ScalingReplicaSet    deployment/nginx                    Scaled up replica set nginx-6db489d4b7 to 1
```

The Kubernetes API exposes Events, so you could write automation that watches for specific Events and reacts to them. In practice, few teams do this. Another option is an Event exporter, which turns Events into metrics. Part 2 explains how exporter metrics are scraped. Remember the one-hour window when you plan an investigation, because an Event older than that is gone.

Remember the one-hour window when you plan an investigation, because an Event older than that is gone. If the question is about last week, look at the audit logs or the metrics instead, because the Events have already expired.

#### 1.8 Alerting on logs and log access

Picture an alert that starts firing the week after a developer rewords a log message. Application logs describe how your software behaves. They matter most when an unexpected failure needs investigation. Patterns in the logs often reveal what comes before a problem. If you want an alert based on a logged event, consider metrics first. Expose a metric that represents the behavior, then write the alerting rule against that metric. Log messages change more often than metrics do, and a small edit to the text can silently break an alert.

Think about access to the logs in your backend, too.

Think about access to the logs in your backend, too. A common pattern is to give the on-call read access to every log, and to give the security team a separate backend for the audit logs that only they can search. That split keeps sensitive lines away from people who do not need them, and it keeps the on-call's dashboards fast. You may not want production API server audit logs visible to everyone. Some systems hold information that only privileged users should see. Restricting access can change how you tag logs, and it may require several backends. That changes the forwarding configuration. The access rule is part of the design, not an afterthought added at the end.

---

### 2. OpenTelemetry

#### 2.1 The OpenTelemetry architecture

Picture a slow chat reply that crossed an HTTP handler, an inference engine, and a feature store, and the on-call wants one record of that single request. A slow request crosses several services, such as an HTTP handler, an inference engine, and a feature store. A trace is the record of that one request across all of them. OpenTelemetry (OTel) is the standard for producing that record. It defines the data model, which covers spans, traces, metrics, and logs. It also defines the API that applications use to create spans, and the OTLP protocol that carries them. OTLP is the wire format the SDK uses to send spans to the Collector.

Production Kubernetes, chapter 9, uses the same model. A trace is made of spans, with one span for each service that handles the request. Tags are the searchable metadata attached to each span.

The diagram shows how the pieces connect.

```mermaid
flowchart LR
    subgraph Apps["Instrumented applications"]
        A1[HTTP handler<br/>OTel SDK]
        A2[Inference engine<br/>OTel SDK]
        A3[Feature store<br/>OTel SDK]
    end

    C[OpenTelemetry Collector<br/>receives OTLP]
    B[Tempo<br/>trace backend]
    G[Grafana]

    A1 -->|OTLP| C
    A2 -->|OTLP| C
    A3 -->|OTLP| C
    C --> B
    B --> G
```

Each workload uses the OTel SDK, which creates spans and attaches the W3C Trace Context. The SDK sends the spans to the Collector over OTLP. The Collector batches them and exports them to Tempo, and Grafana reads them from there. Notice that the applications never talk to Tempo directly.

Notice that the applications never talk to Tempo directly. They speak OTLP to the Collector, which is the wire format for spans and can run over gRPC or HTTP. Because every service uses the same format, adding a new service is a configuration change and not a new integration. The Collector sits in the middle, so you can change the backend later without touching every service.

#### 2.2 The OpenTelemetry Collector

Picture a cluster with many services that each need a trace route. Doing that by hand is slow and fragile, so the Collector is the single place where the routing lives. The Collector sits between your applications and the trace backend. You can run it as a DaemonSet, with one copy per node, for low-latency collection. You can also run it as a Deployment for central processing. Each choice trades latency against the number of places you must manage.

```yaml
# code/part17/otel_collector.yaml
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318

processors:
  batch:
    timeout: 1s
    send_batch_size: 1024
  memory_limiter:
    check_interval: 1s
    limit_percentage: 80
  tail_sampling:
    decision_wait: 10s
    num_traces: 100000
    expected_new_traces_per_sec: 1000
    policies:
      - name: errors
        type: status_code
        status_code:
          status_codes: [ERROR]
      - name: slow-traces
        type: latency
        latency:
          threshold_ms: 500
      - name: sample-default
        type: probabilistic
        probabilistic:
          sampling_percentage: 10

exporters:
  otlp/tempo:
    endpoint: tempo.monitoring:4317
    tls:
      insecure: true
  prometheus:
    endpoint: 0.0.0.0:8889

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [memory_limiter, tail_sampling, batch]
      exporters: [otlp/tempo]
    metrics:
      receivers: [otlp]
      processors: [batch]
      exporters: [prometheus]
```

The pipeline reads from top to bottom. It receives OTLP from every workload, applies the memory limit, makes the sampling decision, batches the spans, and exports them to Tempo. The metrics pipeline sends metrics to a Prometheus exporter on port 8889, which Prometheus scrapes. Tempo stores traces only, so metrics must not go there. Set the memory limit before you tune the sampling policy, because an out-of-memory restart drops spans.

Set the memory limit before you tune the sampling policy, because an out-of-memory restart drops spans. A memory limiter processor refuses new data when the Collector nears its ceiling, which is safer than a crash that loses everything in memory at once. Check the limiter's own metrics after a load test, so you know it engages before the pod is killed.

The numbers in this file are example values. Set the batch size, memory limit, and sampling rate for your own traffic.

#### 2.4 Trace context propagation

Picture a chat request that shows up in the handler's trace, then vanishes before it reaches the model. A trace breaks at the first service that forgets to pass it on. The W3C Trace Context standard prevents that with the `traceparent` header. The header carries the trace ID and the parent span ID from the client, through the server and the database, to the inference engine.

```python
# code/part17/snippets/trace_propagation.py
import requests
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

tracer = trace.get_tracer(__name__)

@tracer.start_as_current_span("http-handler")
def handle_request(request):
    # Propagate the trace context to downstream services
    headers = {}
    TraceContextTextMapPropagator().inject(headers)
    response = requests.post(
        "http://llm-inference/v1/chat/completions",
        headers=headers,
        json=request.json(),
    )
    return response.json()
```

The SDK's propagator writes the header into every outgoing request. The downstream service reads it and starts a child span, so the trace stays whole. The on-call can follow the trace from the HTTP handler to the inference engine. Trace context travels in HTTP headers between services; it does not reach inside a GPU kernel, so kernel-level detail comes from a profiler.

Production Kubernetes, chapter 9, adds that a service mesh does not remove the need for instrumentation. Request headers still have to pass from one service to the next.

Before you call a service instrumented, send one request through it and check that the trace shows a child span.

Picture the check as a small test. Send one request, open its trace in Grafana, and look for the child span that the downstream service should have created. If the child span is missing, the header is the first suspect. Run the same check after every release, because a dependency update can remove the header without any visible error.

#### 2.5 Traces, spans and tags

Picture a user who waits a long time for an answer and asks which of the services took the time. Distributed tracing follows one request as it moves across services. OpenTracing is an open source specification for distributed tracing. Its goal is to help the ecosystem agree on common standards for implementations. The specification is built around three concepts.

- Trace. When an end user makes a request, that request traverses several distinct services. Each one participates in satisfying it. The trace represents that whole transaction, and it is what you analyze. A trace is made of spans.
- Span. Each distinct service that processes a request represents a span. The operations occurring inside one workload's boundaries constitute a single span that belongs to the trace.
- Tag. Tags are metadata attached to spans. They contextualize each span within its trace, and they provide searchable indexes.

When traces are visualized, you see each one and the components that are impacting performance the most. The same view shows where errors occur and how they are affecting other components of the application. Read the view as a timeline. Each bar shows when a span started and how long it ran, and the nesting shows which span called which.

Read the view as a timeline. Each bar shows when a span started and how long it ran, and the nesting shows which span called which. A wide bar with no children is a step that did all its own work, and a bar with many small children is a step that waited on other services.

OpenTracing merged with OpenCensus to form OpenTelemetry.

For a newcomer, the history is mostly useful as a warning. Older tutorials use OpenTracing names, and the libraries they mention may be gone. When you copy a snippet from an old post, check that its imports match the OpenTelemetry packages in your environment. *Production Kubernetes*, chapter 9, notes that OpenTelemetry support in Jaeger was still experimental when it was written. It also expects OpenTelemetry to become the de facto standard. The rest of this chapter follows that direction.

#### 2.7 Instrumentation and service meshes

Picture an application team that is asked to add tracing and answers that their library is too old to support it. Spans become traces only when applications send them. A tracing platform cannot correlate data that applications never report. Get buy-in from application teams before you build the service. The best tracing platform is useless if the applications do not deliver the raw data it needs.

Compatibility matters more for tracing than for logs and metrics. Logs need no special handling as long as the application writes to standard out and standard error. CPU and memory can be collected without special instrumentation. Tracing is different. If an application uses a client library that the platform's tracing system does not support, tracing will not work at all. Platform and application teams must work closely together for this reason.

If you use a service mesh, include the mesh data in your traces. Mesh proxies sit on the requests going to and from your workloads. Timing spans from those proxies show how the mesh affects performance. Applications still need their own instrumentation, because the request headers must pass from one service to the next. A mesh proxy can time the hop, but it cannot see inside the application code that decides what to call next.

Before you roll out tracing, confirm that each application's tracing library works with the platform's tracing system.

---

### 3. Integration with Grafana

Picture the spike on a latency panel in the middle of the night, with the cause hidden somewhere else. A metric spike tells you that something changed, but not why. Grafana can show that spike next to the logs and traces from the same minute, which narrows down the why.

Grafana can show that spike next to the logs and traces from the same minute, which narrows down the why. The goal is to move from a question about the graph to a specific line of code in fewer clicks than the old way of logging into each node.

#### 3.1 The unified Grafana data sources

Picture an on-call engineer who opens three tabs, one for each backend, and loses the time window between them. Grafana reads from three sources. Prometheus holds the metrics, Loki holds the logs, and Tempo holds the traces. One on-call dashboard can combine all three, and a single time picker keeps them in step.

```mermaid
flowchart LR
    M[Prometheus<br/>metrics]
    L[Loki<br/>logs]
    T[Tempo<br/>traces]
    G[Grafana]

    M --> G
    L --> G
    T --> G
    G -->|on-call dashboard| U[On-call engineer]
```

Each panel should link to the other two pillars. When an engineer clicks a metric spike, the dashboard opens the logs and traces from that moment. Linking the panels turns three separate screens into one investigation.

Linking the panels turns three separate screens into one investigation. The link is worth the setup time, because the on-call no longer has to remember a timestamp and retype it in three different tools.

AI Systems Performance Engineering, chapter 16, makes the same point. APM tools and OpenTelemetry can correlate logs and traces with metrics, which gives you one timeline across the whole system. APM means application performance monitoring, a family of tools that watch an application's speed and errors.

#### 3.2 The trace-to-logs link

Picture a customer complaint that quotes a single request ID, and you need every log line from that one request. The trace ID is the join key between traces and logs. If a log line carries the trace ID, you can paste that ID into Loki and see every line from that request.

```python
# code/part17/trace_log_link.py
import logging
from opentelemetry import trace

logger = logging.getLogger("inference-service")
tracer = trace.get_tracer(__name__)

@tracer.start_as_current_span("inference-request")
def handle_inference(prompt: str):
    # Add the trace id to the log line
    span = trace.get_current_span()
    trace_id = format(span.get_span_context().trace_id, "032x")
    logger.info(
        "Inference request started",
        extra={"trace_id": trace_id, "prompt_length": len(prompt)},
    )
```

The function above stamps the trace ID onto a log line at the start of each request. That stamp is what lets you join the line to its trace later. Without it, the log and the trace live in separate systems with no shared key.

Without it, the log and the trace live in separate systems with no shared key. The stamp is cheap to write, and it is the single most useful field for joining the two pillars during an incident.

#### 3.3 The exemplar-to-trace link

Picture a latency panel with one red spike, and an engineer who wants to open a real request from that spike. A metric value alone does not name the request behind it. An exemplar attaches a trace ID to a metric sample, so the dashboard can link a bucket of slow requests to one trace that landed in it.

```promql
# A metric query that returns exemplars
inference_request_duration_seconds_bucket{le="0.5"} with Exemplars
```

The application emits the trace ID with the metric. Prometheus stores it alongside the sample, and Grafana draws it as a link. Clicking a spike then opens a trace that produced it. The link is only as good as the sample behind it, so a single exemplar is enough to start an investigation, not to prove a cause.

Before you rely on the spike link, click it once during a test and confirm it opens a real trace.

---

### How it fails

Picture a dashboard that looks healthy while a customer is waiting. You will meet six failure modes again and again. Each one gives you a symptom to spot first, a likely cause, and a fix. Start with the symptom, then follow the diagnosis to the layer that owns the problem.

#### 5.1 "Loki is running out of disk"

Loki's ingest fails. Logs stop flowing, and the on-call cannot query them. The symptom is quiet at first, because the queries still answer, just with older data.

The diagnosis is that the object storage bucket is full. Usually the chunk lifecycle is not pruning old data, or the retention period is longer than the bucket can hold.

The fix is to check the bucket size and the chunk lifecycle policy first. Then shorten the retention period, and add an alert on storage use.

#### 5.2 "The trace context is broken"

A trace stops at the HTTP handler. The inference engine's child spans are missing, and the trace looks complete to the eye while it is not.

The diagnosis is that the header is not reaching the inference service. The engine starts a new trace instead of a child span.

The fix is to confirm the handler sets the W3C Trace Context header (`traceparent`) on every outgoing request, and that the engine reads it. Then add an integration test that checks a trace crosses both services.

#### 5.3 "The tail-sampling policy is dropping the interesting traces"

The on-call cannot find the trace for the incident, because the sampler dropped it. The incident happened, the customer complained, and the trace is missing from the search results.

The diagnosis is that the policy is too aggressive, so it removes traces you need.

The fix is to keep 100 percent of error traces and 100 percent of slow traces. Then raise the share of healthy traces you keep, so the baseline stays useful.

#### 5.4 "The structured logs are missing the schema"

The on-call cannot filter by field, because the fields are not in the message. The search returns text matches, and the query for the model name returns nothing useful.

The diagnosis is that the application writes unstructured text, so there is no schema to query against.

The fix is to standardise on the OpenTelemetry log SDK, declare the schema, and enforce it in CI. Then check the schema on production logs too.

#### 5.5 "The Collector is OOM"

The Collector restarts, spans are dropped, and traces are incomplete. The restart is visible in the pod list, but the traces that arrived before the crash look fine.

The diagnosis is that the memory limit is too low for the batch size, or the propagation creates more spans than the Collector can hold.

The fix is to raise the memory limit or lower the batch size, and add a memory limiter processor. Then check the trace context propagation rate.

#### 5.6 "The exemplar is missing"

The on-call clicks a metric spike, and the dashboard shows no trace. The spike is real, and the link that should lead to the trace goes nowhere.

The diagnosis is that the application does not emit exemplars, so nothing links the metric to a trace.

The fix is to wire the OTel SDK to emit exemplars, and test that every metric sample carries one. Add an integration test for it.

#### 5.7 "The logs for a pod are missing"

A pod is running and answering requests, but a Loki query for its logs returns nothing for the last hour.

The likely cause is one of three things. The agent may not be running on the node where the pod runs. The agent may be reading a path that does not match where the container writes its logs. Or log rotation may have moved the file, and the agent lost its place.

The fix is to check the agent pod on the same node first. Then check the path the agent reads, and check the rotated files next to the live file. Last, check that the labels in your query match the labels the agent attaches. Console case 4 walks through the same checks in order.

#### 5.8 "Loki rejects logs with a rate limit error"

The agent logs show rate limit messages, and some lines never appear in Loki.

The likely cause is that a stream or a tenant hit a limit. Too many streams often come from a high-cardinality label, and one chatty pod can hit a per-stream rate limit on its own.

The fix is to remove the high-cardinality label, as Part 3 explained in the labels table. Reduce the chatter of the noisy pod, and raise the limit only with a stated reason. The exact error text changes between versions, so check it on your own system before you search for it.

#### 5.9 "Log lines arrive out of order"

The agent or Loki reports that an entry is too far behind, or that it is out of order.

The likely cause is clock skew between the node and the store. Another cause is an agent restart that replays old lines with their old time stamps.

The fix is to sync the clocks, as Part 1 described. Check that the agent keeps its position in each log file, so a restart does not replay lines. Confirm the out-of-order settings on the stream match what you expect, and check the exact message on your own version.

#### 5.10 "The traces never reach Tempo"

The applications send spans, but the Collector logs show export errors, and no traces appear in Tempo.

The likely cause is a mismatch in the endpoint, the port or the TLS setting. The example Collector config above uses `insecure: true` for its Tempo exporter, so a server that requires TLS would refuse it.

The fix is to check the endpoint and the TLS setting on both the Collector and the receiving side. Then read the Collector's own logs for the exact export error.

When you see one of these symptoms, start with it and check the layer that owns it.

#### Quick reference

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Loki disk full | Ingest fails, queries show old data only | Bucket full, lifecycle not pruning | Check bucket size and lifecycle, shorten retention, alert on use |
| 2 | Broken trace context | Trace stops at the handler | traceparent not sent or not read | Set the header on every call, test for a child span |
| 3 | Sampling too aggressive | Incident trace missing | Errors and slow traces dropped | Keep 100 percent of errors and slow traces |
| 4 | No structured schema | Field filters return nothing | Unstructured text messages | Standard log SDK, declared schema, CI check |
| 5 | Collector OOM | Spans dropped, pod restarts | Memory limit too low for batch size | Raise limit or lower batch, add memory limiter |
| 6 | Exemplar missing | Spike link opens nothing | SDK does not emit exemplars | Wire the SDK, test that samples carry one |
| 7 | Pod logs missing | Query returns nothing for a running pod | Agent absent on node, wrong path, or rotation | Check agent on node, path, rotated files, and labels |
| 8 | Loki rate limit | Agent shows rate limit errors | High-cardinality stream or chatty pod | Drop the label, reduce chatter, raise limit with reason |
| 9 | Out-of-order logs | Too far behind or out-of-order messages | Clock skew or replayed lines after restart | Sync clocks, keep agent position, check stream settings |
| 10 | Traces never reach Tempo | Collector export errors, no traces | Endpoint, port or TLS mismatch | Check endpoint and TLS on both sides, read Collector logs |

### Checkpoint questions

<details><summary>1. Loki ingest fails, logs stop flowing and the on-call cannot query them. What do you check and in what order?</summary>

The object storage bucket is probably full. Check the bucket size and the chunk lifecycle policy first, since the lifecycle may not be pruning old data. Then shorten the retention period and add an alert on storage use.

</details>

<details><summary>2. A trace stops at the HTTP handler and the inference engine's child spans are missing. What is the cause and the fix?</summary>

The header is not reaching the inference service, so the engine starts a new trace instead of a child span. Confirm the handler sets the `traceparent` header on every outgoing request and that the engine reads it. Add an integration test that checks a trace crosses both services.

</details>

<details><summary>3. After an incident the on-call cannot find the trace for the failing requests. What is wrong with the sampling policy?</summary>

The policy is too aggressive and drops traces you need. Keep 100 percent of error traces and 100 percent of slow traces. Then raise the share of healthy traces you keep so the baseline stays useful.

</details>

<details><summary>4. The on-call cannot filter logs by field because the fields are not in the message. What do you change?</summary>

The application writes unstructured text, so there is no schema to query against. Standardise on the OpenTelemetry log SDK, declare the schema and enforce it in CI. Then check the schema on production logs too.

</details>

<details><summary>5. The Collector restarts, spans are dropped and traces are incomplete. What do you do?</summary>

The memory limit may be too low for the batch size, or propagation may create more spans than the Collector can hold. Raise the memory limit or lower the batch size, and add a memory limiter processor. Then check the trace context propagation rate.

</details>

<details><summary>6. The on-call clicks a spike on a latency panel and no trace opens. Why, and what do you fix?</summary>

The application does not emit exemplars, so nothing links the metric sample to a trace. Wire the OTel SDK to emit exemplars and test that metric samples carry one. Add an integration test for it.

</details>

<details><summary>7. Why do customer IDs and request IDs belong in the JSON message and not in Loki labels?</summary>

Each distinct combination of labels forms its own log stream, so a label with a new value per customer makes the index grow with your customer count. Written as fields in the JSON message, the values stay searchable without growing the index. Count how many values a label can take in a month before you add it.

</details>

<details><summary>8. Why does a LogQL query with a misspelled label return nothing and raise no error?</summary>

The selector simply matches no streams, so the result is empty and not an error. An empty result can then look like a healthy system. That is why the chapter says to test each query against a known failure first.

</details>

<details><summary>9. Why does tail sampling keep failed and slow requests every time, when head sampling cannot?</summary>

Tail sampling waits until a trace is complete before deciding, so the decision uses the whole trace. Head sampling decides at the start, before anyone knows how the request will end. So it may drop the very request that later fails.

</details>

<details><summary>10. Why does the chapter prefer alerting on a metric rather than on a log message?</summary>

Log messages change more often than metrics do, and a small edit to the text can silently break an alert. Expose a metric that represents the behavior and write the alerting rule against it. Logs are best for investigating after the alert.

</details>

<details><summary>11. Why does a trace-to-logs link need the trace ID inside each log line?</summary>

The trace ID is the join key between traces and logs. If a line carries it, you can paste it into Loki and see every line from that request. Without the ID stamped on the line, there is nothing to join on.

</details>

<details><summary>12. Would you use application forwarding, a sidecar or a node agent to ship logs, and what do you give up with the winner?</summary>

Use a node agent, which is by far the most common. You get one integration point with the backend, and filtering, metadata and forwarding are configured in one place. You give up isolation, because a node agent overloaded by one noisy workload can stop collecting logs for every other workload on that node.

</details>

<details><summary>13. Should you run Fluentd or Fluent Bit as the node agent, and when does the aggregator change the answer?</summary>

Use Fluent Bit unless a Fluentd plug-in offers a feature you need. Fluent Bit is written in C, uses far less memory and has fewer plug-ins. If you need a Fluentd plug-in, keep Fluent Bit as the DaemonSet node agent and run Fluentd as a cluster-wide aggregator.

</details>

<details><summary>14. Should the Fluentd aggregator run as a Deployment or a StatefulSet, and what is the trade-off?</summary>

As a Deployment it buffers logs in the Pod's ephemeral storage, so if the Pod is killed before it flushes, those logs are lost. As a StatefulSet the buffered logs stay safe when the Pod goes down. A centralized aggregator is still a single point of failure for the whole cluster.

</details>

<details><summary>15. Why would you drop `system:kube-proxy` watches from the audit policy while still logging secrets at `Metadata` level?</summary>

An audit policy limits volume without losing the important data. The kube-proxy watches on endpoints and services are noisy, so the `None` level skips them. Secrets are logged at `Metadata`, which records who did what but leaves out the request and response bodies.

</details>

<details><summary>16. A 100-pod cluster has each pod emit between 10 MB and 100 MB of logs per hour. What is the range for the whole cluster?</summary>

At the low end, 100 times 10 MB is 1,000 MB, which is about 1 GB per hour. At the high end, 100 times 100 MB is 10,000 MB, which is about 10 GB per hour. The chapter treats these as example values to replace with your own measurements.

</details>

<details><summary>17. A tail-sampling policy keeps all error traces, all traces over 500 ms and 10 percent of healthy traces. Out of 10,000 healthy, fast traces, how many are kept?</summary>

Ten percent of 10,000 is 1,000 traces. The rest are dropped. Any trace with an error or a root span above 500 ms is kept whatever its share.

</details>

<details><summary>18. An 800 ms inference splits into prefill 200 ms and decode 500 ms. How long is the remaining step, and which step would you inspect first?</summary>

The rest is 800 minus 200 minus 500, which is 100 ms for feature fetch. Decode is the largest at 500 ms, so look there first. The numbers are illustrations, not measurements.

</details>

<details><summary>19. A new workload shows up with broken traces. What do you check first, second and third?</summary>

First check the trace context propagation rate, which should hold at its baseline. Second send one request through the service and look for a child span. Third check whether the application's tracing client library is supported by the platform's tracing system, since an unsupported library means tracing does not work at all.

</details>

<details><summary>20. An error rate per model jumped right after a deploy. In what order do you use the three pillars and which LogQL do you run first?</summary>

Start with metrics to see the symptom. Then run the error rate query per model, `sum by (model) (rate({severity="error", namespace="mlops"}[5m]))`, which the chapter calls the first thing to run when a deploy goes wrong. Last open a trace for a slow or failing request to see where the time went.

</details>

---

## Part 4. SLOs, alerting and health checks for GPU clusters

### Basics before you start

In simple words, an SLO is a promise you make about a service, written as a number you can measure. Alerting is the step that tells a person when that promise is at risk. Health checks are the small tests that Kubernetes runs to decide whether a pod can take traffic or must be restarted.

Some terms come up again and again in this part.

- SLO, or Service Level Objective. A target for a measurement over a time window, such as 99.9 percent of requests succeed in a month.
- SLI, or Service Level Indicator. The measurement itself, such as the share of requests that returned a success code.
- Error budget. The amount of failure an SLO allows. If the target is 99.9 percent, the budget is the other 0.1 percent.
- Burn rate. How fast you use the error budget compared with an even pace. A burn rate of 1 uses the whole budget by the end of the window.
- Alert rule. A query with a condition. When the condition holds for long enough, the rule fires an alert.
- Route and receiver. A route picks which alerts go where. A receiver is the place the alert goes, such as PagerDuty or Slack.
- Inhibit rule. A rule that mutes some alerts while a more important alert is firing.
- Silence. A temporary mute for alerts that match a set of labels, with a comment and an expiry time.
- Probe. A check that Kubernetes runs on a schedule. The three kinds are the startup, liveness and readiness probes.
- Runbook. A written set of steps for one alert, from what it means to how to fix it.
- Xid. The error code format that the NVIDIA GPU driver writes to the kernel log when a GPU has a problem.

A tiny example: a 99.9 percent monthly SLO over a 30-day month allows 43.2 minutes of downtime. Those minutes are the error budget.

### 1. The SLOs

#### 1.1 What an SLO is

Picture a customer who asks, "Is your service reliable?" If the team has no shared definition, every engineer answers differently. One engineer thinks about the server, another thinks about the average response, and a third thinks about the worst requests of the day. A Service Level Objective (SLO) gives that answer a measurable form. An SLO has three parts: a Service Level Indicator (SLI), a target, and a time window. The SLI is the measurement itself, the target is the line it must stay on, and the window is the period over which the team checks.

A good SLI is close to what the customer experiences. A count of requests that returned a success code is a fair choice for availability, because a customer who gets an error feels it directly. A CPU reading on a server is a poor SLI for the same promise, because a server can run hot and still answer every request quickly, or run cool and still drop them. Pick the measurement first, then pick the target, so the target always means something a customer would notice.

| Component | Example |
|---|---|
| SLI | The metric that measures the SLO |
| Target | The threshold that the SLI must meet |
| Time window | The period over which the SLI is measured |

#### 1.2 The SLOs for an AI factory

Picture a product manager asking whether the chatbot is up. The cluster team hears "is the GPU pool running", the model team hears "is the endpoint answering", and the customer means "does my answer arrive quickly". All three are reasonable, and they produce three different answers. An AI factory makes promises at three layers. The cluster team promises that the infrastructure stays up. The team that runs a model promises latency and availability for its endpoint. The customer feels only the end-to-end result, and that is the layer the business cares about most.

Every target in the table below is an example starting point for your team to choose, not a figure from a source. Read each row as a promise with one layer, one measurement and one window.

| Layer | SLO | SLI | Target | Window |
|---|---|---|---|---|
| Cluster | Cluster availability | Uptime of the cluster | 99.9% | Monthly |
| Cluster | GPU pool availability | Uptime of the GPU pool | 99.5% | Monthly |
| Cluster | Registry availability | Uptime of the model registry | 99.95% | Monthly |
| Team | Inference latency p99 | p99 inference latency | `< 300 ms` | Monthly |
| Team | Inference availability | Uptime of the InferenceService | 99.9% | Monthly |
| Team | Training throughput | Training samples per second | `> 1000 samples/sec` | Per run |
| Customer | End-to-end latency p99 | p99 latency from request to response | `< 500 ms` | Monthly |
| Customer | End-to-end availability | Uptime of the customer-facing service | 99.9% | Monthly |

A chain of services can never be more reliable than its weakest link. When a customer request passes through several services, the combined availability ends up below any single target. Check the dependencies before you promise a customer-facing number. If the customer path passes through three services that each promise 99.9%, the customer cannot be promised the same 99.9%, because any one of those services can fail the request.

#### 1.3 The error budget

Suppose your SLO promises 99.9% availability for the month. That promise leaves a small amount of allowed downtime, and the allowance is the error budget. Think of it as a bank account for failure. Every minute of downtime is a withdrawal, and the account refills at the start of the next window. Teams spend it on work that carries risk, such as canary releases, chaos experiments, and rolling upgrades. A canary release sends a small share of traffic to a new version first, so a bad change costs less.

When the budget runs out, a common policy is to pause new deployments until the next window begins. That policy is a team choice, not something an SLO imposes on you. The SLO only states the target. What the team does when the target is at risk is a separate decision that should be written down before the bad month arrives.

```text
Error budget at 99.9% monthly availability:
- Total time per month: 30 days * 24 hours * 60 minutes = 43,200 minutes
- Budget: 0.1% * 43,200 = 43.2 minutes of downtime per month
- Burn rate 1 spends the budget at an even pace: 43.2 minutes / 30 days = 1.44 minutes per day
- Burn rate 10 spends it in 3 days: 14.4 minutes per day
```

Read the block as a chain of small facts. The month has 43,200 minutes, a tenth of a percent of that is 43.2 minutes, and spreading those minutes evenly over 30 days gives 1.44 minutes a day. A burn rate of 10 means you are spending the budget ten times faster than that even pace, which empties it in 3 days.

The arithmetic assumes a 30-day month. If your window is different, recalculate the 43.2 minutes before you publish the number. The burn-rate topic below turns burn rate into alert rules.

Before you publish an SLO, do the budget arithmetic for its window, so the team knows how much room it really has. A team that discovers its budget is 43 minutes on the day of an outage will make different choices than a team that knew the number in advance.

#### 1.4 Burn-rate alerting for a token API

Picture a token API, which is an HTTP service that streams model output one token at a time. Its owners want to know the moment it starts failing, but not every bad minute deserves a page. The list of what to measure for a token API is a separate topic. The main measures are time to first token, inter-token latency, and per-tenant slices. This section covers only the alerting method, shown with the simplest SLI, availability.

The method works on a ratio. The burn rate is the observed error ratio divided by the error budget ratio. With a 99.9 percent SLO the budget ratio is 0.001, so an error ratio of 0.02 is a burn rate of 20. A burn rate of 1 uses exactly the whole budget by the end of the window. Think of the burn rate as a speedometer for the budget. It tells you how fast the account is emptying right now, which is more useful than a count of how much has already gone.

Start with the traffic. Say the API serves 100 requests per second. In a 30-day month that is 259,200,000 requests, and the budget allows 259,200 failures. At a 2 percent error ratio the API fails 7,200 requests per hour, and the budget lasts 36 hours.

A single threshold such as "error ratio above 0.1 percent for 5 minutes" fails in both directions. It pages on a one-minute blip that costs almost nothing, and it stays silent on a steady 0.2 percent error ratio that spends the budget in 15 days. The fix is to alert on burn rate over two windows at once. The long window shows the problem is large enough to matter. The short window shows it is still happening, so the alert clears soon after the fix.

| Severity | Long window | Short window | Burn rate | Error ratio threshold | Budget spent in the long window |
|---|---|---|---|---|---|
| Page | 1 hour | 5 minutes | 14.4 | 0.0144 | 2% |
| Page | 6 hours | 30 minutes | 6 | 0.006 | 5% |
| Ticket | 3 days | 6 hours | 1 | 0.001 | 10% |

Check the first row by hand. A burn rate of 14.4 for one hour spends 14.4 times 1 divided by 720 hours, which is 2 percent of the budget. At 100 requests per second that is 5,184 failed requests, and 5,184 divided by 259,200 is 0.02. The second row gives 6 times 6 over 720, which is 5 percent. The third gives 1 times 72 over 720, which is 10 percent. Doing this arithmetic once by hand is the best way to trust the table, because then you know where each number came from.

How fast do the rules fire? If the API goes fully dark after a clean hour, the one-hour ratio reaches 0.0144 after 0.0144 hours, about 52 seconds. At a steady 2 percent error ratio the first row fires after 0.0144 divided by 0.02 hours, about 43 minutes. At 1 percent errors the first row never fires, because 1 percent is below 1.44 percent, and the second row fires after 3.6 hours. At 0.5 percent only the ticket rule fires, after about 14 hours. Slower leaks cost less per hour, so a slower alert is acceptable.

Here is the page rule as PromQL, with the ratios kept as recording rules so the alert stays short.

```promql
# page when both windows burn above 14.4 times the budget
gateway_error_ratio:rate1h > 0.0144 and gateway_error_ratio:rate5m > 0.0144
```

The source material holds tested rule files for this method. They are named code/part20/slo_burn_alerts_availability.yaml, with a calculator beside them. Those files are not part of this chapter. Two limits apply to this method. A tenant with 100 percent errors can hide inside a healthy global ratio, so page on per-model ratios and use per-tenant ratios for tickets. And a low-traffic series needs a traffic guard, or three failed requests produce a 100 percent ratio. Check both limits before you trust the rule.

**A page should mean the budget is burning fast and is still burning now.**

---

### 2. Alertmanager

#### 2.1 The Alertmanager architecture

Picture a network switch failing in the middle of the night. Within a short time, dozens of alerts fire across the cluster, all with the same root cause. The on-call should receive one page, not dozens. A single network fault can make many alerts fire in the same minute, and the on-call should not receive them one by one. Alertmanager is the router that stands between Prometheus and the on-call. It receives the alerts, removes duplicates, groups related ones, and sends each group to the right receiver.

```mermaid
flowchart LR
    P[Prometheus<br/>alert rules]
    A[Alertmanager]
    PD[PagerDuty<br/>critical]
    SL[Slack<br/>warning]
    EM[Email<br/>info]

    P -->|firing alerts| A
    A -->|critical| PD
    A -->|warning| SL
    A -->|info| EM
```

Read the diagram as one-way traffic. Prometheus evaluates the rules and sends the firing alerts to Alertmanager, and Alertmanager decides where each one goes based on its severity. Prometheus never talks to PagerDuty or Slack directly, which keeps the routing decisions in one place.

#### 2.2 The alert routing

Picture the first week on a new rotation, when someone asks which alerts go to the pager and which go to chat. The answer lives in one routing file. Routing lives in one YAML file. It names which alerts go to which receiver, and how often each one repeats. A route is a rule that matches alerts by their labels, such as a severity, and sends the matches to a named receiver. A receiver is the destination itself, such as a PagerDuty service or a Slack channel. Routes are checked in order, so a narrow route placed early can catch alerts before a broader one sees them. When you read the file, start with the critical route, since that is the one that wakes someone up.

```yaml
# code/part17/alertmanager.yaml
route:
  receiver: 'default-receiver'
  group_by: ['alertname', 'cluster', 'service']
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
  routes:
    - matchers:
        - severity="critical"
      receiver: 'pagerduty-critical'
      group_wait: 10s
      repeat_interval: 1h
    - matchers:
        - severity="warning"
      receiver: 'slack-warnings'
      repeat_interval: 12h
    - matchers:
        - severity="info"
      receiver: 'email-info'
      repeat_interval: 24h

receivers:
  - name: 'default-receiver'
    webhook_configs:
      - url: 'http://alertmanager-webhook/health'
  - name: 'pagerduty-critical'
    pagerduty_configs:
      - service_key: 'REPLACE_WITH_PAGERDUTY_INTEGRATION_KEY'
        description: '{{ .CommonAnnotations.summary }}'
  - name: 'slack-warnings'
    slack_configs:
      - api_url: 'https://hooks.slack.com/services/REPLACE/WITH/WEBHOOK'
        channel: '#ai-factory-warnings'
  - name: 'email-info'
    email_configs:
      - to: 'platform-team@example.com'
        from: 'alertmanager@example.com'
        smarthost: 'smtp.example.com:587'
```

In this config, critical alerts go to PagerDuty and repeat every hour. Warnings go to Slack and repeat every 12 hours, and info alerts go to email and repeat daily. The repeat interval keeps one unchanged alert from re-notifying too often, and the group interval keeps related alerts together. The group wait is the short pause Alertmanager takes before it sends the first notification, so that a burst of related alerts can be combined. Production Kubernetes, chapter 9, warns that excessive critical alerts burn out on-call engineers and bury the real ones, so tune each route until a page means someone must act now.

#### 2.3 The alert inhibition

Picture a cluster that has gone down entirely. Every workload on it raises its own alert, and the on-call sees a wall of red that hides the one fact that matters. Inhibition tackles a different kind of noise. When a whole cluster is down, its many lower-severity alerts add little new information. An inhibit rule can mute them, so the on-call sees the root cause first.

```yaml
# code/part17/inhibit_rules.yaml
inhibit_rules:
  - source_matchers:
      - alertname="ClusterDown"
    target_matchers:
      - severity!="critical"
    equal: ['cluster']
  - source_matchers:
      - alertname="GPUNodeDown"
    target_matchers:
      - alertname=~"GPUXidTier[23]"
    equal: ['gpu', 'node']
```

The first rule mutes any alert below critical severity that shares a cluster label with a firing ClusterDown alert. The second rule mutes the tier 2 and tier 3 Xid alerts from the runbook section below that share the gpu and node labels with a firing GPUNodeDown alert. Both rules cut noise, so the on-call sees the most important alert first. Before you rely on them, check that your exporters really set the labels the rules match on. A rule that matches nothing fails quietly, and you only find out during the next outage.

---

### 3. Health checks

#### 3.1 The Kubernetes health check primitives

Picture a pod that is running in the cluster but answers every request with an error. Kubernetes sees a running process and does nothing. A running pod can still fail to serve a single request. Kubernetes uses three probes to tell those states apart: the readiness probe, the liveness probe, and the startup probe. A probe is a check that Kubernetes runs on a schedule, and its result decides what Kubernetes does with the pod. The three probes run at different times in a pod's life. The startup probe runs first, while the pod is starting. Once it passes, the liveness and readiness probes take over, and they keep running for as long as the pod exists.

It helps to read each probe as a different kind of question. A readiness failure is a question about traffic, and the answer is "not right now". A liveness failure is a question about survival, and the answer is "this process is stuck, so replace it". Mixing those two questions is where most probe trouble begins.

| Probe | What it does | When it fires |
|---|---|---|
| Readiness probe | Is the workload ready to serve traffic? | Removes the workload from the load balancer |
| Liveness probe | Is the workload alive? | Restarts the workload |
| Startup probe | Is the workload starting up? | Disables the liveness probe until the startup is complete |

#### 3.2 Health checks for AI workloads

Picture a model server that starts, opens its port and begins answering the health endpoint, while it is still reading tens of gigabytes of weights from disk. A process can be alive and still useless. A check that only asks whether the process exists would send it traffic too early, so the check has to ask whether the workload can serve. Model weights are the learned numbers that make up the model, and loading them takes time that a simple check cannot see.

```yaml
# code/part17/health_checks.yaml
livenessProbe:
  httpGet:
    path: /health/live
    port: 8080
  initialDelaySeconds: 30
  periodSeconds: 10
  timeoutSeconds: 3
  failureThreshold: 3

readinessProbe:
  httpGet:
    path: /health/ready
    port: 8080
  initialDelaySeconds: 10
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 3

startupProbe:
  httpGet:
    path: /health/startup
    port: 8080
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 30

lifecycle:
  preStop:
    exec:
      command: ["/bin/sh", "-c", "sleep 10"]
```

Each probe asks a different question. The liveness probe asks whether the process is alive, the readiness probe asks whether the model is loaded and the inference engine is ready, and the startup probe asks whether the model is still loading. Keep the liveness check local. Kubernetes restarts a pod when liveness fails, so a liveness check that calls a database would restart healthy pods during a database outage. Production Kubernetes, chapter 14, makes the same point and suggests failing the readiness probe instead. The preStop hook gives in-flight requests time to finish before Kubernetes sends SIGTERM, which is the signal that asks a process to shut down. That sleep counts against the pod's graceful shutdown period, which defaults to 30 seconds and can be tuned with terminationGracePeriodSeconds. The timing values in the manifest are examples, so set them from how long your model takes to load and drain.

#### 3.3 Health checks for GPU nodes

Picture a pod whose probe passes while the GPU on its node has quietly stopped responding. The probe lives inside the pod, and it cannot see the driver or the DCGM service on the host. A probe inside a pod cannot see a broken GPU stack on the host. The script below checks the node itself. It asks whether the DCGM service and the DCGM exporter are active, and whether nvidia-smi returns utilization output.

```bash
# Health check script for a GPU node
#!/bin/bash
# Check that DCGM is running
systemctl is-active nvidia-dcgm || exit 1
# Check that the GPU is responsive
nvidia-smi -q -d UTILIZATION | grep -q "GPU" || exit 1
# Check that the DCGM exporter is running
systemctl is-active dcgm-exporter || exit 1
exit 0
```

Be careful with the third check. The grep only tests that the word GPU appears in the output. It does not read a utilization value, so treat it as a weak signal and add a real query if you need certainty. A script that looks thorough but checks only a word can pass on a broken node, and that false comfort is worse than no check at all.

---

### 4. The on-call runbook

#### 4.1 What the runbook contains

Picture an on-call engineer, half awake, reading an alert on a phone with a cluster that is misbehaving. At night, an on-call engineer needs one question answered fast: what do I do now? A runbook answers that question for each alert. Every runbook has six sections, and each section answers one question, from what the alert means to what to write in the post-mortem. A post-mortem is the written review that follows an incident, and it turns the outage into a fix. The sections are in the order the engineer needs them. The first two sections explain whether the alert is real. The next two say what to type. The last two say who to call and what to write down afterwards.

A runbook that skips any of those sections leaves a gap at the worst possible time. A runbook with no escalation path leaves the engineer alone once the first mitigation fails, and a runbook with no post-mortem template means the lesson from the outage is lost.

| Section | What it contains |
|---|---|
| What the alert means | A one-paragraph explanation of the alert |
| Symptoms | The user-facing symptoms that the alert detects |
| Diagnostic steps | The commands to run to confirm the alert |
| Mitigation steps | The commands to run to fix the alert |
| Escalation path | Who to page if the mitigation fails |
| Post-mortem template | The template for the post-mortem document |

#### 4.2 The runbook template

Picture a new engineer taking their first on-call shift, with a single alert and no context. The template below is what they can follow without asking anyone. It is a complete example for one alert. The escalation conditions are example values. Set them from your own incident history and your team's response time. Xid is the error code format that the NVIDIA GPU driver writes to the kernel log. The tiers group those codes by how serious they are, and this example pulls the tier 3 codes together for one alert.

```markdown
# Alert: GPUXidTier3

## What the alert means
A GPU reported a tier 3 Xid code (48, 61, 62, 64, 79 or 95) in the last hour. These codes mean uncorrectable memory errors, a failed row remap or a GPU that fell off the bus. Running jobs on this GPU may have produced bad output.

## Symptoms
- A training job on the node hangs or crashes with a CUDA or NCCL error
- The kernel log shows an NVRM Xid line for the GPU
- The node may report fewer GPUs than it advertises

## Diagnostic steps
1. Read the Xid sequence: `dmesg -T | grep Xid` on the node
2. Check the GPU count: `nvidia-smi -L` and `lspci | grep -i nvidia`
3. Check the row remapper: `nvidia-smi -q -d ROW_REMAPPER`

## Mitigation steps
1. Cordon and drain the node: `kubectl cordon <node>` then `kubectl drain <node> --ignore-daemonsets`
2. Flag checkpoints written during the fault window as suspect
3. After recovery, run `dcgmi diag -r 3` before the node takes work again

## Escalation path
If the diagnostic fails or the Xid repeats after reset, open an RMA with the hardware vendor and page the platform lead if a training run lost more than one checkpoint interval.

## Post-mortem template
- What was the alert?
- What was the root cause?
- What was the impact (downtime, customer-facing)?
- What was the mitigation?
- What is the prevention (alert tuning, code change, hardware change)?
```

#### 4.3 The runbook integration with Alertmanager

Picture the page arriving with a link in it, and the link opening the exact steps for that alert. The runbook is integrated with Alertmanager via the `runbook_url` annotation. An annotation is a note attached to an alert, and it travels with the alert into the page.

```yaml
- alert: GPUXidTier3
  expr: (DCGM_FI_DEV_XID_ERROR == 79) and (changes(DCGM_FI_DEV_XID_ERROR[1h]) > 0)
  labels:
    severity: critical
  annotations:
    summary: "GPU {{ $labels.gpu }} on {{ $labels.node }} reported Xid 79"
    runbook_url: "https://wiki.example.com/runbooks/gpu-xid-tier3"
```

The expression here is a one-code excerpt using the 4.9.0 name. The full rule, with every tier 3 code and the 4.8.x names, is not part of this chapter. Metric names changed between releases, so check the names on your own version before you copy a rule. Every alert should carry a `runbook_url` annotation, so the page links straight to its steps. Alert annotations should give enough context to act on, including a link to the runbook. A page with no link forces the on-call to search a wiki at the worst moment, and that search is where minutes go missing.

---

### How it fails

Picture the same week going wrong in six different ways. Each failure below shows up in a different place, so the first job is to match the symptom to a pattern. Most alerting and health-check problems fall into six patterns. When something misbehaves, you can match the symptom to one of these patterns and go straight to its fix. Each pattern has a telltale symptom, and each one points to a different fix.

#### 6.1 "The on-call is paged for every alert"

The on-call wakes up to a phone full of pages from one night. Most of them were ignored by morning, and the one that mattered is somewhere in the pile.

Symptom: The on-call receives 200 pages a day, which is an example volume, and cannot respond to all of them. Soon the pages are ignored.

Diagnosis: The routing is too aggressive. Alerts are not grouped or inhibited, and the severity labels are wrong.

Fix: Tune the routing, and group alerts by cluster and service. Add inhibit rules, review the severity labels, and page only for alerts the on-call can act on.

#### 6.2 "The critical alert is not paged"

A customer emails to say the service is down. The on-call has no alert, no page and no idea that anything happened. The team checks the logs and finds the critical alert did fire in Prometheus, so the failure sits somewhere between the rule and the phone. That gap is the one to close first, because every minute spent there is a minute the customer waits.

Symptom: The cluster is down, but the on-call does not know. The customer reports the outage first.

Diagnosis: The critical alert may be misconfigured, inhibited by another alert, sent to the wrong route, or blocked by a broken PagerDuty integration.

Fix: Simulate a cluster failure and confirm that you see the critical alert fire and reach PagerDuty. Then add an integration test, so the path is checked again after every change.

#### 6.3 "The SLO is breached but the alert does not fire"

A manager points at the dashboard, where the SLO line is red, and asks why nobody was paged. Nobody can say, because the alert never fired.

Symptom: The dashboard shows the SLO breach, but no alert fires. If you see this, the alert rule is the first thing to check.

Diagnosis: The alert rule may contain a PromQL typo, track the wrong SLI, or use the wrong time window.

Fix: Compare the alert rule with the SLO, field by field. Confirm that the SLI and the window both match the SLO, and add a test that catches any mismatch.

#### 6.4 "The liveness probe fails and Kubernetes restarts the pod in a loop"

A model pod restarts every few minutes, and its logs show it never reaches the point of serving. The restarts look like a crash, but the process is actually healthy and only slow.

Symptom: The liveness probe fails again and again, so Kubernetes restarts the pod. The workload never finishes starting and never serves traffic. A failing readiness probe alone would not cause this. It only keeps the pod out of the load balancer.

Diagnosis: The liveness probe may be too aggressive, check a dependency that is not ready yet, or use a timeout that is too short.

Fix: Increase the initial delay and the timeout of the liveness probe. Use a startup probe for slow starts, since it holds off the other probes until it passes. Production Kubernetes, chapter 14, adds a useful rule here: let the readiness check reflect a dependency, and keep the liveness check local, because restarting a pod rarely fixes a dependency that is down.

#### 6.5 "The error budget is exhausted but the team does not know"

The team ships a release on a Friday afternoon, and the month's budget was already gone on Wednesday. Nobody had looked at the number since the start of the month.

Symptom: The budget is spent, but the team keeps deploying. Customers feel an outage the team did not expect.

Diagnosis: No budget alert exists, nobody tracks the budget on a dashboard, and nothing pauses releases when the budget runs out.

Fix: Add a budget alert that fires early, before the budget is gone. An early trigger such as 75 percent spent is an example value. Show the remaining budget on the team dashboard, and pause new deployments when it runs out.

#### 6.6 "The runbook is out of date"

The on-call follows the runbook step by step, and the first command fails because a flag was renamed months ago. The incident grows while the engineer searches for the new way to do it.

Symptom: The on-call follows the runbook, but the mitigation no longer works, so the incident grows.

Diagnosis: Nobody updated the runbook after the last incident. The mitigation or the escalation path changed after it was written.

Fix: Before you trust a runbook, check its last update date. Update the runbook after every incident, and review it on a fixed schedule, such as each quarter. Automate a freshness check, so a stale runbook gets flagged before an incident exposes it.

#### 6.7 "Every alert flaps between firing and resolved"

The pager goes off every few minutes for the same alert, and each time it clears again. The on-call stops trusting the page.

The likely cause is a threshold that sits right at the normal value of the metric, with no `for:` clause to hold the alert until the condition lasts. Each small swing crosses the line and fires the alert again.

The fix is to add a `for:` clause, so the condition must hold for a set time before the alert fires. Move the threshold away from the normal value, or add a second condition that must also be true. Count how long the alert fires each day with `count_over_time(ALERTS{alertname="YourAlert", alertstate="firing"}[1d])`. The name in braces is a placeholder for your own alert. The count is approximate, because it counts evaluation samples. Many short firing runs in one day is the flapping pattern.

#### 6.8 "Pods are ready in the logs but the service has no endpoints"

A deploy finishes, the logs show the model server started, and the Service sends no traffic to any pod. Customers get errors at the load balancer.

The likely cause is a readiness probe that keeps failing. The probe may call a dependency that is not ready yet, use a path that returns an error, or use a timeout shorter than the model takes to answer.

The fix is to read the events for the pod, which show the failing probe and its reason. Check the probe path with curl from inside the cluster. Fix the path or the dependency, and raise the probe timeout if the answer is slow but correct. Use a startup probe for a slow load, so readiness checks do not start too early.

#### 6.9 "The burn-rate page never fires for a slow leak"

Customers complain about a steady trickle of errors, about 0.5 percent of requests, every day for a week. No page fires, and the on-call says the alert is working as designed.

The likely cause is that only a page rule exists. A slow leak is too small to justify a page, but it still spends the budget. The ticket rule in the burn-rate table is the one meant to catch it, and that rule is missing.

The fix is to add the ticket rule, with its long window of 3 days and its short window of 6 hours. The ticket goes to the team queue, not to the pager. Check the arithmetic against the earlier example, where a 0.5 percent leak fires the ticket rule after about 14 hours.

#### 6.10 "The dead man's switch is missing"

The Prometheus server dies overnight. The dashboard stops updating, and no alert fires. The team learns about it when a customer reports the outage in the morning.

The likely cause is that no alert exists for the silence itself. An ordinary alert cannot report that the system which evaluates it is down.

The fix is to add a heartbeat alert that always fires under normal operation, and route it to an outside service. If the heartbeat stops arriving, the outside service pages on-call. Part 2 describes the pattern in the dead man's switch section.

#### Quick reference

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Alert storm | On-call ignores pages | Routing too aggressive, no grouping or inhibition | Group, inhibit, review severity, page only for action |
| 2 | Critical alert not paged | Customer reports the outage first | Misconfigured route, inhibition, or broken integration | Simulate a failure, test the path end to end |
| 3 | SLO breached, no alert | Dashboard red, no page | PromQL typo, wrong SLI or window | Compare the rule with the SLO, add a test |
| 4 | Liveness restart loop | Pod restarts before it serves | Liveness too aggressive or checks a dependency | Longer delay and timeout, startup probe, local liveness check |
| 5 | Budget silently spent | Releases continue after budget is gone | No budget alert or dashboard | Early budget alert, budget on dashboard, pause releases |
| 6 | Runbook out of date | Mitigation fails mid-incident | Runbook not updated after changes | Check dates, update after incidents, schedule reviews |
| 7 | Flapping alert | Pages every few minutes | No for clause, threshold at the normal value | Add for, move the threshold, count state changes |
| 8 | Readiness failing | Service has no endpoints | Probe path, dependency, or timeout wrong | Read pod events, test the path, fix the dependency or timeout |
| 9 | Slow leak never pages | Steady errors, no alert | Ticket rule missing | Add the ticket burn-rate rule |
| 10 | Silent Prometheus outage | Dashboard stops, no alert | No heartbeat alert | Always-firing heartbeat routed to an outside service |

### Checkpoint questions

<details><summary>1. The on-call receives 200 pages a day and has started ignoring them. What is wrong and what do you change?</summary>

The routing is too aggressive. Alerts are not grouped or inhibited, and the severity labels are wrong. Tune the routing, group alerts by cluster and service, add inhibit rules, and review the severity labels. Page only for alerts the on-call can act on, so a page means someone must act now.

</details>

<details><summary>2. The cluster is down and the customer reports it before the on-call knows. What do you check?</summary>

The critical alert may be misconfigured, inhibited by another alert, sent to the wrong route, or blocked by a broken PagerDuty integration. Simulate a cluster failure and confirm the critical alert fires and reaches PagerDuty. Then add an integration test so the path is checked again after every change.

</details>

<details><summary>3. The dashboard shows an SLO breach, but no alert fires. Where do you look?</summary>

Look at the alert rule first. It may contain a PromQL typo, track the wrong SLI, or use the wrong time window. Compare the rule with the SLO field by field, confirm the SLI and window match, and add a test that catches any mismatch.

</details>

<details><summary>4. A database outage restarts healthy model pods across the cluster. What mistake in the probes would explain this?</summary>

The liveness probe probably calls the database. Kubernetes restarts a pod when liveness fails, so every healthy pod restarts when the database goes down. Keep the liveness check local. Let the readiness check reflect the dependency, so the pod leaves the load balancer instead of restarting.

</details>

<details><summary>5. The team spent its whole error budget but keeps deploying, and customers hit an outage nobody expected. What was missing?</summary>

There was no budget alert, nobody tracked the budget on a dashboard, and nothing paused releases when the budget ran out. Add a budget alert that fires early, such as at 75 percent spent. Show the remaining budget on the team dashboard and pause new deployments when it is gone.

</details>

<details><summary>6. A GPUXidTier3 alert fires for a node. What do you do, in what order?</summary>

The alert means a GPU reported an Xid that signals uncorrectable memory errors, a failed remap or a lost GPU. Read the Xid sequence in the kernel log and check the GPU count. Then cordon and drain the node, flag checkpoints from the fault window, and run `dcgmi diag -r 3` before it takes work again. Start an RMA if the diagnostic fails.

</details>

<details><summary>7. Why is the end-to-end availability of a request below every single service's target?</summary>

A chain of services can never be more reliable than its weakest link. When a request passes through several services, each one can fail, so the combined availability ends up below any single target. Check the dependencies before you promise a customer-facing number.

</details>

<details><summary>8. Why does the ClusterDown inhibit rule use `equal: ['cluster']`?</summary>

The rule mutes only alerts that share the same cluster label as the firing ClusterDown alert. Without that match, it would mute alerts from healthy clusters too. If your exporters do not set the label, the rule never matches, so check the labels before you rely on it.

</details>

<details><summary>9. Why does adding a startup probe stop a slow-loading model from being restarted in a loop?</summary>

The startup probe disables the liveness probe until startup completes. A model that needs a long time to load can therefore fail early liveness checks without being killed. Without it, the other probes run too early and restart the pod before the weights are loaded.

</details>

<details><summary>10. Why does the pod spec have a preStop hook that sleeps 10 seconds?</summary>

The hook gives in-flight requests time to finish before Kubernetes sends SIGTERM. The sleep counts against the pod's graceful shutdown period, which defaults to 30 seconds and can be tuned with `terminationGracePeriodSeconds`. Set the timing from how long your model takes to drain.

</details>

<details><summary>11. Why does the chapter add a node-level health script when pods already have probes?</summary>

A probe inside a pod cannot see a broken GPU stack on the host. The script checks that the DCGM service and the DCGM exporter are active and that nvidia-smi answers. The third check only greps for the word GPU, so it is a weak signal and needs a real utilization query if you want certainty.

</details>

<details><summary>12. When would you mark an alert critical rather than warning, and what do you give up?</summary>

Mark it critical only when someone must act now. Critical alerts go to PagerDuty and repeat every hour, while warnings go to Slack and repeat every 12 hours. You give up fast attention on warnings, because Slack may be read later. Excess critical alerts burn out the on-call and bury the real ones.

</details>

<details><summary>13. Why does the page rule need both a one-hour window and a five-minute window?</summary>

The one-hour ratio shows the problem is large enough to matter, because it has already spent 2 percent of the budget. The five-minute ratio shows the errors are still happening, so the alert clears soon after the fix. With only the long window the alert would keep firing for up to an hour after recovery. With only the short window it would page on every blip.

</details>

<details><summary>14. Should a readiness probe check the database the model depends on, and what do you give up?</summary>

Yes, let the readiness check reflect a dependency and keep the liveness check local. A failing readiness probe only removes the pod from the load balancer, while a failing liveness probe restarts it. You give up an automatic restart, but restarting a pod rarely fixes a dependency that is down.

</details>

<details><summary>15. When the error budget runs out, would you pause deployments, and what do you give up?</summary>

Pausing new deployments until the next window is a common policy, but it is a team choice that the SLO does not impose. You give up release speed and protect customers while the budget is spent. A team below target for the example hour should discuss it using the remaining budget.

</details>

<details><summary>16. A 99.95 percent monthly SLO for the model registry, on a 30-day month. What is the error budget?</summary>

A 30-day month has 30 times 24 times 60, which is 43,200 minutes. The budget is 0.05 percent of that, which is 21.6 minutes. This is half the 43.2 minutes at 99.9 percent. The targets are examples.

</details>

<details><summary>17. A token API serves 100 requests per second against a 99.9 percent monthly SLO. How many failed requests does the budget allow, and how long does a 2 percent error ratio take to spend it?</summary>

A 30-day month has 259,200,000 requests, so the budget allows 259,200 failures. A 2 percent ratio fails 7,200 requests per hour, so the budget lasts 259,200 divided by 7,200, which is 36 hours. That is a burn rate of 20, so the 14.4 rule pages after about 43 minutes.

</details>

<details><summary>18. The startup probe has `periodSeconds: 5` and `failureThreshold: 30`. How long can the model take to start?</summary>

The pod can fail the probe 30 times, 5 seconds apart. That is 30 times 5, or 150 seconds. If the model takes longer to load, the pod will be restarted. The timing values are examples, so set them from your own load time.

</details>

<details><summary>19. A pod fails its probe repeatedly and never serves traffic. What do you check first, second and third?</summary>

First check whether the probe is too aggressive for a slow start. Second check whether it tests a dependency that is not ready yet. Third check the timeout, which may be too short. The fixes are a longer initial delay and timeout and a startup probe for slow starts.

</details>

<details><summary>20. You inject a synthetic critical alert in a test environment. In what order do you confirm the page path works?</summary>

First post the alert to the Alertmanager API with severity critical. Second port-forward to Alertmanager and list the alerts to confirm it arrived. Third confirm it was routed to the `pagerduty-critical` receiver. These steps show where the path breaks.

</details>
## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone. Say each step out loud, as you would in the round.

None of these cases was run on a live stack. Each one describes a situation you might meet, and the readings of the output are reasoning. Commands that are not verified here are marked `(not verified here)`. Check their flags on your own system before you run them. The full list is at the end of this section.

### Case 1: Prometheus target down

Situation: the dashboard for the churn model has been flat since 09:40. The on-call asks you why the panel stopped moving. The graph is not wrong, because Prometheus has stopped collecting from one target.

What you check first:

1. Open the Status page, then Targets, in the Prometheus UI. Find the job for the model's exporter and read the error text in its last scrape column.
2. Query the up series for that job. Run `curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=up{job="churn-inference"} == 0'` against a port-forwarded Prometheus (not verified here). The job name is a placeholder.
3. Check that the pods behind the Service exist and are ready. Run `kubectl get pods -n <ns> -o wide` and `kubectl get endpoints <service> -n <ns>` (not verified here).
4. Check that the ServiceMonitor selects the Service. Run `kubectl get servicemonitor -n <ns> -o yaml` (not verified here) and compare its selector labels and port name with the Service.
5. Fetch the endpoint by hand from inside the cluster. Run `curl -s http://<pod-ip>:<port>/metrics | head` (not verified here).

What the output tells you: the error text on the Targets page is the fastest clue. "connection refused" means nothing listens on that port, so the process is down or the port is wrong. "context deadline exceeded" means the endpoint answered too slowly, which is a timeout. A 404 means the metrics path is wrong. A 401 or 403 means authentication failed, and a TLS certificate error means the scheme or the certificate does not match. An empty endpoint list means the ServiceMonitor selector matches no Service. These readings are reasoning and are not verified here.

The fix: fix the layer the error names. Correct the port or path in the Service or ServiceMonitor, fix the selector labels, restart the failing process, or raise the timeout if the answer is slow but correct. Then confirm that up returns 1 for the job, and make sure an up alert exists for every target.

<details><summary>Checkpoint: the Targets page says "connection refused" for one target, and the up series is 0. What does that mean and where do you fix it?</summary>

The port is closed, so nothing answers on it. Either the exporter process is down, or the Service or ServiceMonitor points at the wrong port. Check the pod and its listening port first, then correct the Service or ServiceMonitor. Confirm that up returns 1 once the scrape works.

</details>

### Case 2: An alert fires but the value is wrong

Situation: an alert named HighErrorCount fires every few minutes, with the message "more than 5 errors". The service team says it had only 2 errors in the last hour. The rule is `rate(inference_errors_total[5m]) > 5`.

What you check first:

1. Read the rule expression on the Rules page of the Prometheus UI, and note the threshold and its unit.
2. Run the same expression in the expression browser, and read the value that it returns.
3. Run `increase(inference_errors_total[1h])` and `rate(inference_errors_total[1h])` side by side, with the same window.
4. Check the metric type. Fetch the `/metrics` output with curl and read the `# TYPE` line for `inference_errors_total`. A counter is expected here.
5. Check the order of rate and aggregation. A rule that reads `rate(sum(...))` is different from `sum(rate(...))`. Read the expression as written.

What the output tells you: `rate` returns a per-second average. A threshold of 5 in that expression means 5 errors per second, which is far above 2 errors in an hour. The alert is correct about its own expression, and the expression is wrong about what the team meant. `increase` returns the total count over the window, so `increase(inference_errors_total[1h]) > 5` says "more than 5 errors in an hour". An increase can show a fraction such as 1.8, because Prometheus extrapolates the value over the window. That is expected. If the expression puts `sum` outside `rate`, a restarted pod can make the total fall, and the result can be wrong. Apply `rate` or `increase` first, then `sum`.

The fix: write the threshold in the unit you mean. Use `increase` for a count, and `rate` only when you want a per-second value. Apply rate or increase before you sum. Add `for:` so the alert holds for a set time, and test the rule against a known failure before you deploy it.

<details><summary>Checkpoint: a rule says `rate(errors[5m]) > 5` and the team meant "more than 5 errors in 5 minutes". What is wrong and what is the fix?</summary>

`rate` gives a per-second average, so `> 5` means 5 errors per second. That is about 1500 errors in 5 minutes, far above what the team meant. Use `increase(errors[5m]) > 5` for a count in the window, test the rule against a known failure, and add a `for:` clause.

</details>

### Case 3: A high-cardinality metric blows up Prometheus memory

Situation: Prometheus memory grew from about 6 GB to 28 GB over two days. The pod is OOM-killed every few hours. A release went out two days ago that added a new label to one request counter.

What you check first:

1. Read why the pod stopped. Run `kubectl describe pod <prometheus-pod> -n <ns>` and look for `OOMKilled` under Last State (not verified here).
2. Read the current memory use. Run `kubectl top pod <prometheus-pod> -n <ns>` (not verified here; it needs the metrics server).
3. Read the total series count and its trend. Query `prometheus_tsdb_head_series` in the Prometheus UI, and look at the graph since the release.
4. Open the TSDB Status page in the Prometheus UI. It lists the metrics with the most series and the label pairs with the most values.
5. Count the values of the suspect label. Run `count(count by (user_id) (inference_requests_total))` for a label called user_id (not verified here). The label name is a placeholder. Run heavy queries over a short range, or off-peak, because they cost memory too.

What the output tells you: a step in `prometheus_tsdb_head_series` at the release time points at the change. The TSDB Status page names the metric and the label responsible. A distinct count that grows with users or requests means the label is unbounded, and it fits the cardinality table in Part 1. A count of 10 or 20 would not explain the growth, so look further.

The fix: remove the label in the application, which is the cleanest fix. If you need a short-term stop, drop the label in the scrape configuration with `metric_relabel_configs` and `action: labeldrop` (not verified here). Set a `sample_limit` on the scrape job to cap the samples per target (not verified here). Be careful with `sample_limit`. When a target goes over it, the whole scrape of that target is dropped, so the metrics from that target disappear, not only the extra series. Add an alert on head series growth, so the next creep is caught early.

<details><summary>Checkpoint: why does the TSDB Status page help you find the bad label, and what happens to a target that goes over its sample limit?</summary>

The page lists the metrics with the most series and the label pairs with the most values, so it names the metric and the label quickly. A target that goes over its `sample_limit` has its whole scrape dropped, so its metrics vanish, not only the extra series. Fix the label at its source and alert on series growth.

</details>

### Case 4: No logs for a running pod

Situation: the pod `churn-trainer-7f9d` is running, and `kubectl logs` prints new lines. A Loki query for its namespace returns nothing for the last 30 minutes. The team says the logging system is broken.

What you check first:

1. Find the pod and its node. Run `kubectl get pod churn-trainer-7f9d -n <ns> -o wide`.
2. Check the query itself. In Grafana Explore, run `{namespace="<ns>", pod="churn-trainer-7f9d"}` and widen the time range. Read the label names that the agent really sends, because the names differ between agent setups.
3. Find the agent that should run on that node. List the agent pods with their node, for example `kubectl get pods -n <monitoring-ns> -o wide`, and find the one on the same node (not verified here; the namespace and labels depend on your install).
4. Read the agent logs for errors. Run `kubectl logs <agent-pod> -n <monitoring-ns> --tail=100` (not verified here).
5. On the node, list the log files for the pod. Look under `/var/log/pods/` for the pod's directory, and check for rotated files next to the live one (not verified here; the layout depends on the runtime and the kubelet version).

What the output tells you: no agent pod on that node means the DaemonSet does not run there. A common cause is a taint on GPU nodes that the agent does not tolerate. An agent log line with "permission denied" or "no such file" points at the path or the volume mount. Log files that exist while the agent stays on an old position suggests a rotation problem, because the agent kept reading a file that was rotated away. Lines that arrive with a different label name point at the query. These readings are reasoning and are not verified here.

The fix: make the DaemonSet tolerate the GPU taint, or run the agent where the pod runs. Correct the volume mount or the path in the agent config. Check that the agent handles rotation, as its documentation describes for your version. Fix the query labels. Then confirm that a new line from the pod appears in Loki within a short time.

<details><summary>Checkpoint: why does a GPU node often have no log agent, even though the agent is a DaemonSet?</summary>

A DaemonSet runs on every node that its pod spec allows. GPU nodes are often tainted, so the pod is not scheduled on them unless the agent tolerates the taint. Check the taints on the node, and add a matching toleration to the agent before you assume the agent is broken.

</details>

### Case 5: Grafana dashboard shows no data

Situation: after a Grafana upgrade, every panel on the on-call dashboard shows "No data". The Prometheus UI answers the same queries without trouble.

What you check first:

1. Open one panel and the Query inspector. Read the request and the response. Look for an error text such as a connection failure or a bad gateway.
2. Check the data source at the top of the panel. After an upgrade the panel can point at a data source with an old name or a new identifier.
3. Check the time range picker. Set the last hour, and check that the series has samples in that window.
4. Run the same PromQL in the Prometheus UI. If the answer is empty there too, the fault is in the query, not in Grafana.
5. Check the dashboard variables. A variable query such as `label_values(gpu_utilization_ratio, model)` returns nothing if the label name changed, so every panel that uses the variable is empty.

What the output tells you: if Explore works and the panel fails, the panel points at the wrong data source. If the Prometheus UI is also empty, the label or the metric name is different, such as `namespace` against `kubernetes_namespace` after a relabel change, or a recording rule was not loaded. If the data appears only for an old time range, the scrape or the retention changed. A connection error in the inspector points at the data source URL. These readings are reasoning and are not verified here.

The fix: point the panel at the correct data source, and fix the variable query or the label name. Load the missing recording rule and reload Prometheus, as Part 2 describes. Reset the time range. Keep the dashboard as a JSON file in Git, so a change like this is reviewable.

<details><summary>Checkpoint: the Prometheus UI answers the query but the Grafana panel shows no data. Where do you look first, and why not in Prometheus?</summary>

The data is there, so Prometheus is not the fault. Look first at the panel's data source, then at the time range, then at the variables that feed the query. Check the Query inspector for the exact request that Grafana sent, and compare it with the query you ran in the Prometheus UI.

</details>

### Case 6: Alert fatigue triage

Situation: the platform channel receives about 200 pages a week. Most of them are closed without any action. The on-call lead asks you to cut the noise in one afternoon, without losing a real page.

What you check first:

1. Count firing alerts by name. In the Prometheus UI, run `sum by (alertname) (ALERTS{alertstate="firing"})`. The ALERTS series is the built-in series that shows the state of each alert.
2. Count how long each alert fires over a week. Run `count_over_time(ALERTS{alertstate="firing"}[7d])` grouped by alertname. The result is approximate, because it counts evaluation samples.
3. List the active alerts in Alertmanager, grouped by name. Use the Alertmanager UI, or its HTTP API (not verified here).
4. Check the silences and inhibit rules. Look for silences without an expiry, and for inhibit rules that match nothing.
5. For each of the top ten alert names, write one line: did a person act on it within the hour, yes or no.

What the output tells you: a few alert names usually cause most of the pages, so start there. An alert with many short firing runs is flapping, and it needs a `for:` clause. An alert that fires and nobody acts on is a candidate for deletion or for a ticket instead of a page. Several alerts that fire for one cause need grouping or an inhibit rule. A silence without an expiry is an alert that was turned off by accident.

The fix, in one afternoon: add `for:` clauses to the top flapping alerts. Move the non-actionable ones from critical to warning, and send them to the channel instead of the pager. Delete or merge the duplicates. Add an inhibit rule for the cluster-down case, as Part 4 describes. Set a weekly review that records how many pages each alert produced and how many led to action. Last, check that the dead man's switch still fires, because a change to routing can break it.

<details><summary>Checkpoint: an alert has many short firing runs every day. Which query shows the pattern, and what do you change first?</summary>

Count how long it fires with `count_over_time(ALERTS{alertstate="firing"}[1d])`, and read many short runs as flapping. The first change is a `for:` clause, so the condition must hold for a set time before the alert fires. Then review the threshold and the routing.

</details>

### Common mistakes and weak answers

Imagine the interviewer's notes at the end of the console round. The weak answers leave the same few marks on the page, and each one can be fixed with a single sentence you practise in advance.

- Opening a dashboard and saying "it looks fine". Say which pillar you are reading, and which question it answers.
- Trusting a green panel. Say the panel may use the wrong query, time range or data source, and check the expression before you trust the color.
- Reading `rate` as a count. Say `rate` is per second and `increase` is the total over the window.
- Adding a label to fix a question. Say you would count the values of the label first, and keep customer or request IDs in logs.
- Restarting Prometheus or the agent first. Say what you would capture first, such as the Targets page, the TSDB status and the agent log.
- Assuming a log agent is running on every node. Say you would check the DaemonSet on that node, and its taints.
- Silencing an alert to make the page quiet. Say the silence needs a comment and an expiry, and that you would fix the rule.
- Going quiet. Say your next question aloud. When stuck, return to the three pillars and name the one you have not checked.

### Not verified here

The commands and flags below appear in the sections above, but they were not run against a live stack. Check them on your system before you rely on them in the round.

- The Prometheus HTTP API calls, such as `curl -sG http://localhost:9090/api/v1/query --data-urlencode`
- `kubectl describe pod` for OOMKilled, and `kubectl top pod`
- `kubectl get servicemonitor`, `kubectl get endpoints`, `kubectl logs --tail`
- `curl -s http://<pod-ip>:<port>/metrics`
- `metric_relabel_configs` with `action: labeldrop`, and `sample_limit`
- The label placeholders in the cardinality and alert queries, such as `user_id` and `churn-trainer-7f9d`
- The Alertmanager HTTP API and its UI behaviour
- The agent layout under `/var/log/pods/`, the rotation naming, and the exact Loki error text for rate limits and out-of-order entries
- The `ALERTS` and `count_over_time` behaviour described in Case 6, which is reasoning about the built-in series and not a run result
- The chrony and systemd-timesyncd checks named in Part 1
- The `label_values` variable query in Case 5
