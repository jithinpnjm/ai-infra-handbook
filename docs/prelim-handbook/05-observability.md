---
id: ph-05-observability
title: "5. Observability and SRE basics"
sidebar_label: "5. Observability"
sidebar_position: 5
description: "Observability basics to advanced in one flow: metrics, logs, traces, Prometheus, alerting, SLIs, SLOs, error budgets and incident response."
---

# 5. Observability and SRE basics

**Observability** is how well you can understand what a system is doing from the outside. You build it from three kinds of data, then use that data to define reliability targets and alerts.

## 5.1 The three pillars

| Pillar | Answers | Example |
|---|---|---|
| **Metrics** | How much, how fast, over time | Requests per second, CPU, error rate |
| **Logs** | What happened in one event | A line saying a request failed and why |
| **Traces** | Where the time went across services | One request followed through ten services |

Use them in this order during an incident: metrics tell you something is wrong and when it started, traces show which service, logs show why.

## 5.2 Metrics and Prometheus

Prometheus **pulls** (scrapes) metrics over HTTP from each target's `/metrics` endpoint at an interval, stores them as time series, and lets you query them with **PromQL**. Grafana draws dashboards from it. **Alertmanager** receives alerts from Prometheus, groups them, silences duplicates and sends notifications.

**Metric types:**

- **Counter**: only goes up (requests total). Always wrap it in `rate()`.
- **Gauge**: goes up and down (memory in use).
- **Histogram**: counts observations in buckets (request duration). Use it to compute percentiles.

A series is a metric name plus **labels**: `http_requests_total{method="GET", status="500"}`.

**Essential PromQL:**

```promql
rate(http_requests_total[5m])                         # per-second rate
sum by (status) (rate(http_requests_total[5m]))       # group by label
sum(rate(http_requests_total{status=~"5.."}[5m]))
  / sum(rate(http_requests_total[5m]))                # error ratio
histogram_quantile(0.99,
  sum by (le) (rate(http_request_duration_seconds_bucket[5m])))   # p99 latency
```

**Cardinality** is the number of distinct label combinations. Each combination is a separate series. A label with unbounded values (user ID, request ID, full URL) creates millions of series and can bring Prometheus down. Keep labels to small, fixed sets.

Never average percentiles from different pods. Combine the histogram buckets first, then compute the percentile.

## 5.3 Logs

Write logs as **structured** records (JSON with fields) so they can be searched. Include a timestamp, level, service name and a request or trace ID. A log pipeline collects logs from nodes (agents such as Fluent Bit or Promtail), ships them to storage (Loki or Elasticsearch) and lets you query them. Do not log secrets. Keep retention limited, because logs are expensive.

## 5.4 Traces

A **trace** is one request's journey. It is made of **spans**, each a timed step in one service. A trace ID is passed between services in headers so the spans join up. **OpenTelemetry** is the standard way to produce them. Traces answer "which downstream call made this request slow".

## 5.5 What to measure: the golden signals

For any service, watch four things:

1. **Latency**: how long requests take (look at p95 and p99, not the average).
2. **Traffic**: how many requests.
3. **Errors**: the fraction failing.
4. **Saturation**: how full the resource is (queue length, memory, GPU use).

For resources use the **USE method** (utilisation, saturation, errors). For services use the **RED method** (rate, errors, duration).

For AI inference, also watch time to first token, tokens per second, queue depth and GPU memory and utilisation (from the DCGM exporter). GPU utilisation alone can mislead, so pair it with queue length.

## 5.6 SLI, SLO and error budget

- **SLI** (indicator): a measurement of user-visible quality, such as the fraction of requests that succeed under 300 ms.
- **SLO** (objective): the target for that SLI over a window, such as 99.9 percent over 30 days.
- **SLA** (agreement): a contract with consequences if you miss it. It is looser than the SLO.
- **Error budget**: the allowed failure. At 99.9 percent over 30 days the budget is 0.1 percent, which is about 43 minutes of full outage.

The budget turns reliability into a decision tool. While budget remains, ship features. When it is nearly gone, slow releases and fix reliability.

Pick SLIs the user feels (availability, latency, correctness). CPU use is a poor SLI.

## 5.7 Alerting

Alert on **symptoms** that need a human, not on every cause. A page should be urgent, actionable and clear about what to do.

**Burn-rate alerts** compare how fast you are spending the budget with the sustainable rate. A burn rate of 1 uses the budget exactly over the window. A burn rate of 14.4 over 1 hour spends 2 percent of a 30-day budget, which is worth a page. Use a fast window for severe problems and a slow window for gradual ones, and require both a long and a short window to agree so alerts reset quickly.

Good alerts have: a clear name, a threshold with a duration (`for: 5m`) to avoid flapping, a severity, and a link to a runbook. Delete alerts that nobody acts on.

## 5.8 Incident response

1. **Detect**: an alert or a user report.
2. **Triage**: how bad, who is affected. Declare severity and assign a lead.
3. **Mitigate first**: roll back, fail over, scale up, or disable a feature. Restore service before finding the root cause.
4. **Communicate**: regular short updates to stakeholders.
5. **Resolve and verify**: confirm metrics recover.
6. **Post-mortem**: blameless. Timeline, impact, causes, what worked, and action items that prevent, detect or mitigate a repeat.

Roles: an incident commander directs, an operator makes changes, a communicator updates people. Only the operator changes the system.

## 5.9 Health checks and deployments

Probes and load balancer health checks remove broken instances from rotation. Deployment strategies limit damage:

- **Rolling**: replace a few at a time.
- **Blue-green**: run a full new copy, switch traffic at once, switch back if bad.
- **Canary**: send a small share of traffic to the new version, watch the SLIs, then widen.

A fast, tested **rollback** is the most important safety feature.

## 5.10 Closing questions: answer aloud

1. What are the three pillars, and in what order do you use them in an incident?
2. Counter, gauge, histogram: what is each for?
3. What is cardinality, and how does it break Prometheus?
4. Write the PromQL for an error ratio and for p99 latency.
5. Define SLI, SLO, SLA and error budget. What is the budget at 99.9 percent over 30 days?
6. What is a burn-rate alert, and why use two windows?
7. What are the four golden signals?
8. A service is slow. Which signals and tools do you check, in order?
9. What do you do in the first five minutes of an incident?
10. Rolling, blue-green, canary: what are the trade-offs?
