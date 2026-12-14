---
id: "tr-obs-01"
title: "Metrics, logs, traces, SLOs and alerting"
sidebar_label: "1. Observability and alerting"
sidebar_position: 1
description: "Interview practice for observability: metrics, logs and traces, Prometheus and Grafana, Loki and OpenTelemetry, SLOs, alerting and health checks, with six console practice cases."
---

# Metrics, logs, traces, SLOs and alerting

This chapter is the interview-practice version of observability for the troubleshooting round. Observability means you can tell what a system is doing by reading the data it sends out. The chapter has four parts. Part 1 covers the three kinds of data and the methods for choosing what to measure. Part 2 covers Prometheus and Grafana. Part 3 covers logs with Loki and traces with OpenTelemetry. Part 4 covers SLOs, alerting and health checks. Each part starts with basics, then the theory, then failure modes and checkpoint questions. The console practice at the end has six cases.

Nothing in this chapter was run against a live Prometheus, Loki, Tempo or Grafana. The PromQL, LogQL and commands are reading material. Check their flags on your own system before you rely on them in the round.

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

![Metrics, logs, traces and the cardinality budget](/img/tr/obs-01/01-pillars-cardinality.jpg)

*Figure 7.1.1. What each pillar answers, the drill-down order in an incident, and the cardinality budget.*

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

#### 6.4 "The traces are incomplete"

The on-call sees a trace that stops at the LLM inference. The inference service's child spans are missing, so the trace looks finished when it is not.

The likely cause is that the trace context does not reach the inference service. The service starts a new trace instead of adding child spans to the existing one.

The fix is to confirm that the W3C Trace Context header leaves every outgoing request from the handler. Confirm that the inference service reads the header and creates child spans. Add an integration test that checks the trace from end to end.

### Checkpoint questions

<details><summary>2. The dashboard shows a healthy cluster but the on-call gets paged anyway. What went wrong and what alert would have caught it?</summary>

Prometheus cannot scrape one or more targets, and the failure is silent, so the dashboard keeps drawing old data. Add an `up` metric alert for every Prometheus target, and alert when scrape latency grows too high. The source's example values are 5 minutes of downtime and 10 seconds of scrape latency.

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

![Prometheus: scrape, store, query](/img/tr/obs-01/02-prometheus.jpg)

*Figure 7.2.1. The Prometheus pull model, metric types, PromQL basics, rules and the Targets page.*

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

### 3. Grafana

### How it fails

Picture a dashboard that goes quiet at the worst moment of an incident. Six failure modes come up again and again. Each one starts with a symptom you can see, and each has a diagnosis and a fix. Picture the first symptom as the only clue on a dark night, and the diagnosis as the step that turns the clue into a cause.

#### 6.3 "The alert fires but the page is empty"

Alertmanager fires, and the page goes out. The on-call opens the dashboard and sees that the metric is green. The alert and the picture disagree, and that disagreement is the symptom.

The diagnosis is that the alert rule has a typo in its PromQL. It fires on a label combination the on-call does not care about.

The fix is to test the alert rule before you deploy it. Add a `for:` clause to the alert rule so that it fires only when the condition holds for a set time, and tighten the expression to filter out the cases you do not need. Then add an alert rule that catches the false positive.

### Checkpoint questions

<details><summary>1. Prometheus is OOM-killed, the dashboards go stale and the alerts stop firing. What is the cause and what is the fix order?</summary>

Cardinality has outgrown the memory budget, because someone added a metric with a high-cardinality label. Find the metric with `prometheus_tsdb_head_series`. Drop the label at its source or aggregate the metric before it reaches Prometheus, then add a cardinality alert.

</details>

<details><summary>3. Alertmanager pages the on-call, but the metric on the dashboard is green. What is the likely cause and how do you fix it?</summary>

The alert rule has a typo in its PromQL and fires on a label combination the on-call does not care about. Test the rule before deploying it. Add a `for:` clause so it fires only when the condition holds for a set time, and tighten the expression to filter out cases you do not need.

</details>

<details><summary>8. The Prometheus server dies overnight, the dashboard stops updating, and no alert fires. Why can an ordinary alert not report this, and how does a dead man's switch report it?</summary>

You cannot get an alert from a system that is itself down. A dead man's switch is an alert that fires on a regular schedule under normal operation. If that alert stops arriving, a critical alert reaches on-call and tells them the metrics or alerting system is down. The switch works because silence becomes the signal.

</details>

---

## Part 3. Logging with Loki and tracing with OpenTelemetry

![Logs with Loki and traces with OpenTelemetry](/img/tr/obs-01/03-loki-otel.jpg)

*Figure 7.3.1. Log and trace pipelines, log-to-trace correlation and the usual failures.*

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

### How it fails

Picture a dashboard that looks healthy while a customer is waiting. You will meet six failure modes again and again. Each one gives you a symptom to spot first, a likely cause, and a fix. Start with the symptom, then follow the diagnosis to the layer that owns the problem.

#### 5.1 "Loki is running out of disk"

Loki's ingest fails. Logs stop flowing, and the on-call cannot query them. The symptom is quiet at first, because the queries still answer, just with older data.

The diagnosis is that the object storage bucket is full. Usually the chunk lifecycle is not pruning old data, or the retention period is longer than the bucket can hold.

The fix is to check the bucket size and the chunk lifecycle policy first. Then shorten the retention period, and add an alert on storage use.

#### 5.7 "The logs for a pod are missing"

A pod is running and answering requests, but a Loki query for its logs returns nothing for the last hour.

The likely cause is one of three things. The agent may not be running on the node where the pod runs. The agent may be reading a path that does not match where the container writes its logs. Or log rotation may have moved the file, and the agent lost its place.

The fix is to check the agent pod on the same node first. Then check the path the agent reads, and check the rotated files next to the live file. Last, check that the labels in your query match the labels the agent attaches. Console case 4 walks through the same checks in order.

### Checkpoint questions

<details><summary>1. Loki ingest fails, logs stop flowing and the on-call cannot query them. What do you check and in what order?</summary>

The object storage bucket is probably full. Check the bucket size and the chunk lifecycle policy first, since the lifecycle may not be pruning old data. Then shorten the retention period and add an alert on storage use.

</details>

<details><summary>4. The on-call cannot filter logs by field because the fields are not in the message. What do you change?</summary>

The application writes unstructured text, so there is no schema to query against. Standardise on the OpenTelemetry log SDK, declare the schema and enforce it in CI. Then check the schema on production logs too.

</details>

<details><summary>6. The on-call clicks a spike on a latency panel and no trace opens. Why, and what do you fix?</summary>

The application does not emit exemplars, so nothing links the metric sample to a trace. Wire the OTel SDK to emit exemplars and test that metric samples carry one. Add an integration test for it.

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

Two limits apply to this method. A tenant with 100 percent errors can hide inside a healthy global ratio, so page on per-model ratios and use per-tenant ratios for tickets. And a low-traffic series needs a traffic guard, or three failed requests produce a 100 percent ratio. Check both limits before you trust the rule.

**A page should mean the budget is burning fast and is still burning now.**

---

### 2. Alertmanager

![From SLO to alert: Alertmanager routing](/img/tr/obs-01/04-alertmanager.jpg)

*Figure 7.4.1. From SLI and SLO to a Prometheus rule, Alertmanager grouping and routing, and good versus bad alerts.*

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

### 3. Health checks

#### 3.1 The Kubernetes health check primitives

Picture a pod that is running in the cluster but answers every request with an error. Kubernetes sees a running process and does nothing. A running pod can still fail to serve a single request. Kubernetes uses three probes to tell those states apart: the readiness probe, the liveness probe, and the startup probe. A probe is a check that Kubernetes runs on a schedule, and its result decides what Kubernetes does with the pod. The three probes run at different times in a pod's life. The startup probe runs first, while the pod is starting. Once it passes, the liveness and readiness probes take over, and they keep running for as long as the pod exists.

It helps to read each probe as a different kind of question. A readiness failure is a question about traffic, and the answer is "not right now". A liveness failure is a question about survival, and the answer is "this process is stuck, so replace it". Mixing those two questions is where most probe trouble begins.

| Probe | What it does | When it fires |
|---|---|---|
| Readiness probe | Is the workload ready to serve traffic? | Removes the workload from the load balancer |
| Liveness probe | Is the workload alive? | Restarts the workload |
| Startup probe | Is the workload starting up? | Disables the liveness probe until the startup is complete |

### How it fails

Picture the same week going wrong in six different ways. Each failure below shows up in a different place, so the first job is to match the symptom to a pattern. Most alerting and health-check problems fall into six patterns. When something misbehaves, you can match the symptom to one of these patterns and go straight to its fix. Each pattern has a telltale symptom, and each one points to a different fix.

#### 6.1 "The on-call is paged for every alert"

The on-call wakes up to a phone full of pages from one night. Most of them were ignored by morning, and the one that mattered is somewhere in the pile.

Symptom: The on-call receives 200 pages a day, which is an example volume, and cannot respond to all of them. Soon the pages are ignored.

Diagnosis: The routing is too aggressive. Alerts are not grouped or inhibited, and the severity labels are wrong.

Fix: Tune the routing, and group alerts by cluster and service. Add inhibit rules, review the severity labels, and page only for alerts the on-call can act on.

#### 6.4 "The liveness probe fails and Kubernetes restarts the pod in a loop"

A model pod restarts every few minutes, and its logs show it never reaches the point of serving. The restarts look like a crash, but the process is actually healthy and only slow.

Symptom: The liveness probe fails again and again, so Kubernetes restarts the pod. The workload never finishes starting and never serves traffic. A failing readiness probe alone would not cause this. It only keeps the pod out of the load balancer.

Diagnosis: The liveness probe may be too aggressive, check a dependency that is not ready yet, or use a timeout that is too short.

Fix: Increase the initial delay and the timeout of the liveness probe. Use a startup probe for slow starts, since it holds off the other probes until it passes. Production Kubernetes, chapter 14, adds a useful rule here: let the readiness check reflect a dependency, and keep the liveness check local, because restarting a pod rarely fixes a dependency that is down.

### Checkpoint questions

<details><summary>1. The on-call receives 200 pages a day and has started ignoring them. What is wrong and what do you change?</summary>

The routing is too aggressive. Alerts are not grouped or inhibited, and the severity labels are wrong. Tune the routing, group alerts by cluster and service, add inhibit rules, and review the severity labels. Page only for alerts the on-call can act on, so a page means someone must act now.

</details>

<details><summary>3. The dashboard shows an SLO breach, but no alert fires. Where do you look?</summary>

Look at the alert rule first. It may contain a PromQL typo, track the wrong SLI, or use the wrong time window. Compare the rule with the SLO field by field, confirm the SLI and window match, and add a test that catches any mismatch.

</details>

<details><summary>6. A GPUXidTier3 alert fires for a node. What do you do, in what order?</summary>

The alert means a GPU reported an Xid that signals uncorrectable memory errors, a failed remap or a lost GPU. Read the Xid sequence in the kernel log and check the GPU count. Then cordon and drain the node, flag checkpoints from the fault window, and run `dcgmi diag -r 3` before it takes work again. Start an RMA if the diagnostic fails.

</details>

<details><summary>19. A pod fails its probe repeatedly and never serves traffic. What do you check first, second and third?</summary>

First check whether the probe is too aggressive for a slow start. Second check whether it tests a dependency that is not ready yet. Third check the timeout, which may be too short. The fixes are a longer initial delay and timeout and a startup probe for slow starts.

</details>

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone. Say each step out loud, as you would in the round.

None of these cases was run on a live stack. Each one describes a situation you might meet, and the readings of the output are reasoning. Commands that are not verified here are marked `(not verified here)`. Check their flags on your own system before you run them.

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
