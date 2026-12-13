---
id: "tr-obs-02"
title: "Reliability, incidents, failure modes and on-call"
sidebar_label: "2. Reliability and on-call"
sidebar_position: 2
description: "Error budgets and SLOs, incident response and game days, on-call runbooks and escalation, failure modes and detection, and performance bottleneck methods, with five console practice cases for the SRE round."
---

# Reliability, incidents, failure modes and on-call

This chapter prepares you for the reliability and on-call questions in the Nebius Senior SRE (Token Factory) round. It keeps all the source material. It adds plain basics before each part, a table of common failure modes, and five practice cases at the end.

The chapter has five parts. Part 1 covers reliability targets and error budgets. Part 2 covers incident response and game days. Part 3 covers on-call runbooks and escalation. Part 4 covers failure modes and how to detect them. Part 5 covers the performance method for finding a bottleneck.

## Part 1. Reliability, SLOs and error budgets

### Basics before you start

In simple words, reliability means the service works when users need it. A site reliability engineer, or SRE, keeps a service reliable with measurements, targets, alerts and process.

Some terms come up again and again in this part.

- SLI, or service level indicator. A measured value that shows how the service behaves, such as uptime or response time.
- SLO, or service level objective. The target for an SLI, such as 99.9 percent uptime in a month.
- Error budget. The amount of failure that an SLO allows. If the SLO is 99.9 percent, the other 0.1 percent is the budget.
- Burn rate. How fast the budget is being used. A burn rate of 1 uses the budget evenly across the month.
- Chaos engineering. Breaking things on purpose, in a controlled way, to test whether the system holds.
- Redundancy. Keeping a spare, so that one failure does not stop the service.
- Failover. Moving work from a failed system to a backup.

A tiny example: a 99.9 percent monthly SLO allows 43.2 minutes of downtime in a 30-day month.

### 1. The reliability model

Picture a manager who asks why the team spends so much time on targets when the service looks fine. This section builds the model that answers that question.

#### 1.1 The reliability triangle

Picture a platform team that wrote a clear promise on a slide. In a review, someone asked what happens when a node dies on a Friday evening. The slide had no answer. Reliability needs three parts that check one another. The reliability triangle is a simple picture of those parts. It joins an SLO (the commitment), an error budget (the allowed unreliability) and chaos engineering (the drill). If one corner is missing, the other two cannot prove much.

Each corner answers a different question. The SLO answers what the team promised. The error budget answers how much the team may miss in the meantime. Chaos engineering answers whether the promise holds when something breaks.

```mermaid
flowchart TB
    SLO[SLO<br/>the commitment]
    EB[Error budget<br/>the cost of unreliability]
    CE[Chaos engineering<br/>the drill]
    SLO --- EB
    EB --- CE
    CE --- SLO
```

#### 1.2 The reliability metrics

Start with a user who types a question and waits for the answer. Two things decide whether that user is happy. Did the answer come back quickly, and did it come back at all? The measurements that capture those feelings are called service level indicators, or SLIs. They are the raw material for every SLO. You cannot set a target until you can measure the service, so the measurements come first. This chapter uses five SLIs: availability, latency, throughput, error rate and model quality. Each one answers a question a user would ask, such as "Is it up?" or "Is it fast?"

The targets in the table below are example values. Your team should choose its own numbers after it measures what users actually see. A target set from a guess is only a wish.

| SLI | Target | Measurement |
|---|---|---|
| Availability | 99.9% monthly | Uptime / total time |
| Latency p99 | `< 300 ms` | Histogram percentile |
| Throughput | > 1000 RPS | Rate counter |
| Error rate | `< 0.1%` | Rate counter / total requests |
| Model quality | > 0.85 AUC | Live accuracy signal |

Read the table as five questions. Availability asks whether the service is up at all. Latency asks how long a request waits. The p99 entry describes the slowest tail of requests, which is the time that 99 percent of requests beat. Most users rarely see that tail, but the unlucky few always do. Throughput asks how much work the service handles each second. Error rate asks how often a request fails. Model quality asks whether the answers are still good. This matters because a model can stay fast and up while its answers drift.

Measure these all the time. The measurements feed the SLO dashboard. That dashboard drives the error budget, and the budget decides how fast the team can change the system. A measurement taken once a quarter cannot steer anything. The value of an SLI comes from its steady, always-on stream.

#### 1.3 The reliability tiers

Consider two requests that reach the same platform on the same day. A data scientist wants a notebook server that is always there for her experiments. Another team wants a fast chatbot for paying customers. Should both get the same promise? Probably not. A promise costs money to keep, and the customer-facing service needs a stronger one than the experiment does.

Not every consumer needs the same reliability, and higher reliability costs more to run. Tiers let each consumer pick a level that fits its job. Bronze suits experiments, and platinum suits critical services. The tier is a shared language. A team can say "we need gold" and everyone knows what that means for availability and latency.

| Tier | Availability | Latency | Use case |
|---|---|---|---|
| Bronze | Best-effort | Best-effort | Development; experimentation |
| Silver | 99.9% monthly | `< 500 ms` | Internal services |
| Gold | 99.99% monthly | `< 300 ms` | Customer-facing services |
| Platinum | 99.999% monthly | `< 100 ms` | Critical services |

The numbers in this table are example values, not industry standards. Each consumer picks a tier. The tier sets the SLO, and the tier sets the cost. The platform team can then charge each consumer for the level it chooses.

### 2. The error budget

Picture a team that has just shipped a risky change and must explain how much room is left. The error budget is the number that answers that question. This section explains how to compute it, how to write its policy and how to show it on a dashboard. Most teams find the budget hardest at first.

#### 2.1 The error budget model

Suppose your team promises 99.9 percent availability for a month. That promise leaves a small amount of room for failure. A team that hears "99.9%" for the first time often pictures a service that never goes down. The promise actually allows a little downtime. The error budget turns that allowance into minutes. The team can then spend those minutes on risky changes, such as a new model version or a risky network change, and know exactly how much room is left.

```text
Error budget at 99.9% monthly availability:
- Total time per month: 30 days * 24 hours * 60 minutes = 43,200 minutes
- Budget: 0.1% * 43,200 = 43.2 minutes of downtime per month
- Burn rate 1 spends it evenly: 43.2 minutes / 30 days = 1.44 minutes per day
- Burn rate 10 spends it in 3 days: 14.4 minutes per day
```

The arithmetic is simple. A 30-day month has 43,200 minutes. The 0.1 percent allowance is 43.2 minutes of that. The burn rate measures how fast you spend the allowance. At a burn rate of 1, you spend it evenly across the month. At a burn rate of 10, you spend it ten times faster. Think of the budget as a fuel tank. A steady drive uses fuel slowly, but a race uses it up in a few laps. Burn-rate paging rules use two time windows. A fast burn wakes someone up, and a slow leak can wait for the morning.

Before you set an alert, decide how much budget you are willing to lose before someone must act. That decision is a team choice. Write it down before the first bad week arrives.

#### 2.2 The error budget policy

Picture a Thursday when a release is ready, the budget is nearly gone, and nobody agrees on what happens next. A budget helps only when the team agrees in advance what happens when it runs low. Without that agreement, every low-budget week turns into a debate. The debate usually goes the way of whoever is most senior in the room. That agreement is the policy. The steps below are example values. Your team chooses the percentages and the freezes, writes them down and reviews them on a fixed schedule, such as every quarter.

```text
Error budget policy:
- Budget at 50% remaining: no impact on deployment velocity
- Budget at 25% remaining: the team freezes non-critical deployments
- Budget at 10% remaining: the team freezes all deployments except critical security patches
- Budget at 0% remaining: the team freezes all deployments; the IC convenes a war room
```

The IC in the last line is the incident commander. The incident commander is the person who runs a response while the rest of the team works the problem. Writing the steps down means the on-call engineer never has to invent the rules while the budget is already gone.

A GPU fleet adds two budget rules of its own. GPUs are the graphics processors that run model training and inference. First, count the repair backlog as budget spend. A pool that is 99.2 percent available against a 99.5 percent target is out of budget, even if every service SLO is green. So freeze non-critical changes, and freeze upgrades that drain nodes, until spares are back. Draining means moving the work off a node before you take the node out of service. Second, spend budget on purpose. A planned driver upgrade takes nodes out of service. The budget should say how many node-hours per month planned work may use. That way, planned work does not eat the margin that failures need. Planned work is a deliberate withdrawal, and an unplanned failure is a surprise charge. Both draw from the same account.

#### 2.3 The error budget dashboard

Picture the Thursday meeting where a product manager asks whether the next release can go out. The dashboard lets the team see the budget before a problem forces the question. If the answer lives on a dashboard that everyone already reads, the meeting takes one minute. Show the remaining budget, the burn rate and the forecast for the end of the month together. The JSON below is a starting point for a Grafana dashboard. Grafana is an open dashboard tool that many teams use to draw charts from their metrics.

```yaml
# code/part17/error_budget_dashboard.json
{
  "dashboard": {
    "title": "AI Factory - Error Budget",
    "panels": [
      {"title": "Error budget remaining", "type": "stat", "targets": [{"expr": "cluster_availability_budget_remaining"}]},
      {"title": "Burn rate (1h)", "type": "stat", "targets": [{"expr": "cluster_availability_burn_rate_1h"}]},
      {"title": "Burn rate (24h)", "type": "stat", "targets": [{"expr": "cluster_availability_burn_rate_24h"}]},
      {"title": "Budget forecast (end of month)", "type": "stat", "targets": [{"expr": "cluster_availability_budget_forecast_eom"}]}
    ]
  }
}
```

Each panel answers one question. The remaining budget asks how much room is left. The two burn rates ask whether the spending is a spike or a steady drain. The forecast asks where the month will end if nothing changes. Together they tell the team whether to freeze, slow down or keep shipping.

### 3. Chaos engineering

#### 3.1 The chaos engineering principles

Picture a team that learns its weakest spot during a real outage, in front of customers, at the worst possible moment. Chaos engineering sounds reckless until you see the alternative. It moves that learning to a calm afternoon, with a plan and a way to stop.

Consider a new engineer who asks, in her first week, what happens if one pod in the inference service disappears. A pod is a group of one or more containers that Kubernetes runs together. Nobody in the room is sure. Chaos engineering replaces that uncertainty with a test. It means breaking things on purpose, in a controlled way, to learn whether the system holds. The principles below keep each experiment safe and useful.

Every experiment starts by measuring the steady state. The steady state is the normal value of the SLI. You then state a hypothesis, which is a prediction that the SLI stays in that state. Next you inject the failure and watch the SLI. Keep the blast radius small enough to reverse quickly. The blast radius is the set of users and systems that the experiment could touch, and a good experiment keeps that set small.

| Principle | What it means |
|---|---|
| Define steady state | The SLIs are measured, and the steady state is the expected SLI value |
| Hypothesise | The hypothesis is "the SLI will remain in steady state during the experiment" |
| Run experiments | The experiment injects a failure, and the team observes the SLI |
| Minimise blast radius | The experiment is small, reversible and contained |

Notice the order. The team measures first, predicts second and breaks things third. Skipping the first step leaves the team with no baseline, so the result cannot be read. Skipping the last step turns an experiment into an outage.

#### 3.2 The chaos engineering tools

Picture a new engineer who must break a pod for the first time and does not know which tool to trust. Tools run the experiments, so your team does not have to script each failure by hand. A tool also keeps a record of what was injected and when. The post-mortem needs that record later. Chaos Mesh and LitmusChaos run inside Kubernetes. Gremlin is a managed service. Choose the one your team can operate, and check each tool's current documentation before you depend on it. The best tool is the one your on-call engineers already know how to stop in a hurry.

| Tool | What it does |
|---|---|
| Chaos Mesh | Inject failures into Kubernetes pods, nodes, networks |
| LitmusChaos | Inject failures into Kubernetes pods, nodes, networks, cloud APIs |
| Gremlin | Inject failures into Kubernetes pods, nodes, networks, cloud APIs |

The table is a lookup of what each tool can touch. Chaos Mesh stays close to Kubernetes objects. LitmusChaos and Gremlin also reach cloud APIs. That matters when the failure you want to test lives outside the cluster.

### 4. Redundancy patterns

Picture a single rack switch that fails on a busy afternoon and takes a whole training job with it. Redundancy means keeping a spare of something important, so that losing one piece does not stop the service. This section covers the larger spares, from a whole second region down to a second copy of the service that is already running. The spare node example is only mentioned in the checkpoint questions below.

#### 4.1 Multi-region failover

Picture a regional power problem that takes every node in one region offline at once. Some failures are bigger than one node. A whole region can go down because of a power, network or provider problem. No number of spare nodes inside that region will help. Multi-region failover keeps a second region ready. The workload runs in the primary region until that region fails. Then it moves to the secondary. The second region sits warm and waiting, so the move does not have to build anything from scratch.

```text
Multi-region failover:
- Primary region: us-central1
- Secondary region: europe-west1
- Workload runs in us-central1
- When us-central1 fails: the workload is failed over to europe-west1
- Cost overhead: 2x the compute (two regions)
```

Think of this as a spare house with the power switched on. The family lives in the first house. If a storm takes the first house offline, they move to the second, which is already furnished. A second region doubles the compute cost, and that is the price of surviving a regional outage. A failover that has never been run is only a guess, so treat the first drill as part of the design.

#### 4.2 Active-active inference

Picture a customer on the far side of the world who waits while a secondary region starts up. Failover takes time, because the secondary region has to start and then take traffic. That customer may give up before the new region is ready. Active-active avoids that delay. It serves inference from two regions at the same time. Inference means running a trained model to answer a request. A load balancer sends each request to the nearest region. If one region fails, the other already handles the traffic, so the answers keep coming without a switch.

```text
Active-active inference:
- Region A: us-central1 (50% traffic)
- Region B: europe-west1 (50% traffic)
- Load balancer: routes to the nearest region
- When a region fails: the load balancer routes to the other region
- Cost overhead: 2x the compute (two regions)
```

The block shows the cost. Both regions run at once, so compute is doubled. The trade is clear. Failover is cheaper and slower. Active-active is faster and always busy. Choose active-active only when even a short outage costs the service too much.

### 5. How it fails

Picture a Monday review where the budget reads zero, yet the deploy log shows three releases went out on Friday. Ten failure modes come up again and again. You may recognise one of them from your own team. Each one below names what you see, what usually sits underneath it and what to do about it. Most of them share one root. The practice exists on paper only.

#### 5.1 "The error budget is exhausted but the team continues to deploy"

The budget dashboard reads 0 percent, yet new deployments keep going out, and the SLO stays breached. That is the symptom. The likely cause is that the policy exists on paper, but nobody enforces it. The team may not even know the budget is gone, because the number lives in a tool nobody opens. The fix is to enforce the policy in CI, which is the automated build and release system. Also alert when the budget runs out, and train the team on what the policy requires. Consider which of these you can add this week.

#### 5.2 "The chaos engineering experiment is too aggressive"

The experiment takes down the cluster, the SLO is breached, and a customer complains. The likely cause is that the blast radius was too large. Nothing contained the experiment, and nothing let the team reverse it quickly. The fix is to shrink the blast radius, add a rollback to every experiment, and rehearse first in staging. Staging is a copy of production that is used for testing.

#### 5.3 "The redundancy pattern is not tested"

The team has N+1 GPU nodes and a second region, but the failover has never run. N+1 means one spare for every group of N working units. When a real failure arrives, the failover fails too. The team learns that its backup was only a diagram. The likely cause is that the redundancy exists only on paper. Nobody has drilled it, and nobody has written down the steps. The fix is to run the failover as a chaos experiment every quarter, document each step, and test in staging first.

#### 5.4 "The SLO is breached but the team does not know"

The dashboard shows the breach, but nobody acts on it, and the customer raises the problem first. The likely cause is that the SLO alert is missing, or that nobody watches the dashboard. The breach goes undetected, which is the worst way to learn about it. The fix is to add an SLO alert, name an owner for the dashboard, and add breach checks to the on-call routine.

Hardware signals belong on the same alert list. Treat any uncorrectable ECC memory error as a critical alert, because it corrupts data and requires a reset. ECC is the error-correcting code memory that GPUs use. An uncorrectable error is one that the memory cannot repair on its own.

#### 5.5 "The reliability metrics are not tracked"

The team cannot say whether reliability is improving or getting worse. It cannot name its weakest service. Ask a team lead which service breaks most often, and you may get three different answers. The likely cause is that no reliability dashboard or review exists, so the numbers never get looked at. The fix is to build the reliability dashboard, hold a regular review, and add reliability goals to the team's planning cycle.

#### 5.6 "The reliability discipline is not followed"

The team writes SLOs but does not track them. It sets budgets but does not enforce them, and it plans drills but never runs them. This is the most common failure, and it looks busy from the outside. The likely cause is that the discipline is written down but not enforced, and the team never learned how to use it. The fix is to train the team, enforce the rules in CI, and include the discipline in onboarding for new engineers.

#### 5.7 "The SLO targets were set from a guess"

The targets were copied from a template, or chosen in a meeting, and nobody checked them against the measured SLI. The symptom is a target that the service either always beats or always misses, so the number carries no information. The likely cause is that the steady state was never measured first. The fix is to measure each SLI for a few weeks, look at what users actually see, and then set the target. Write the date and the reason next to the target, so the next reviewer knows where it came from.

#### 5.8 "The error budget number cannot be recomputed"

A dashboard or handover shows a budget figure, but no one on the team can reproduce it. The symptom is a number that changes when someone recalculates it by hand. The likely cause is that the window, the target or the counting rule is different from what the reader assumes. The fix is to write the formula next to the number, do the arithmetic once by hand, and check that the window is the same month the SLO uses.

#### 5.9 "The repair backlog is not counted as budget spend"

Every service SLO is green, yet the GPU pool is below its pool target. The symptom is a pool that is out of budget, while the service dashboards say all is well. The likely cause is that the budget only counts service-level failures and ignores spare capacity lost to repairs. The fix is to count repair backlog as spend, and to freeze non-critical changes and node-draining upgrades until the spares return.

#### 5.10 "Planned work uses up the failure margin"

A driver upgrade or maintenance window takes nodes out of service on the same day that a real failure happens. The symptom is a surprise breach during a planned change. The likely cause is that planned work has no allowance of its own. The fix is to set a monthly node-hour allowance for planned work. Planned work then draws from a known amount, and the rest of the budget stays free for failures.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. The error budget is at 0 percent, yet deployments keep going out and the SLO stays breached. What went wrong and how do you fix it?</summary>

The policy exists on paper, but nobody enforces it, and the team may not even know the budget is gone. At 0 percent remaining, the policy says all deployments freeze and the IC convenes a war room. Enforce the policy in CI, alert when the budget runs out, and train the team on what it requires.

</details>

<details><summary>2. A chaos experiment takes down the cluster, the SLO is breached, and a customer complains. What does the chapter say went wrong?</summary>

The blast radius was too large. Nothing contained the experiment, and nothing let the team reverse it quickly. Shrink the blast radius, add a rollback to every experiment, and rehearse in staging first.

</details>

<details><summary>3. A region fails and the failover to the second region fails too. The team had a spare region for a year. Why?</summary>

The failover had never been run, so the redundancy existed only on paper. Nobody had drilled it or written down the steps. Run the failover as a chaos experiment every quarter, document each step, and test in staging first.

</details>

<details><summary>4. The dashboard shows an SLO breach, but nobody acts and the customer reports the problem first. What is missing?</summary>

The SLO alert is missing, or nobody watches the dashboard, so the breach goes undetected. Add an SLO alert, name an owner for the dashboard, and add breach checks to the on-call routine.

</details>

<details><summary>5. With the example policy, the error budget has 20 percent left. What happens to deployments?</summary>

The remaining budget is below the 25 percent step, so the team freezes non-critical deployments. It has not yet reached 10 percent, where all deployments except critical security patches freeze. The percentages are example values that your team chooses and reviews.

</details>

<details><summary>6. The regular always-firing alert stops arriving while everything looks healthy. What should you do?</summary>

Treat it as a critical notice, because your alerting may be down without anyone knowing. The alert fires on a schedule while the system is healthy, so its silence is the signal.

</details>

<details><summary>7. Why does the error budget make the SLO commitment honest?</summary>

The budget is the amount of unreliability the team is allowed, and the team spends it on change. When the budget runs out, the team stops changing things and works on stability. Without it, the SLO is a number nobody has to act on.

</details>

<details><summary>8. Why does the chapter say a team with SLOs but no chaos engineering has never tested its SLOs?</summary>

An SLO only describes what the team commits to. Chaos engineering injects a failure and watches whether the SLI stays in steady state. Without that drill, the commitment has never been put under stress.

</details>

<details><summary>9. Why must you measure steady state before you inject a failure?</summary>

The experiment's hypothesis is that the SLI will remain in steady state. You cannot say whether the SLI stayed there unless you measured its normal value first. The SLIs are measured continuously, so the baseline already exists.

</details>

<details><summary>10. Why does active-active inference avoid the delay that failover has?</summary>

With failover, the secondary region has to start and then take traffic. With active-active, both regions already serve traffic, each with about half. If one fails, the load balancer routes to the other, which already handles requests.

</details>

<details><summary>11. Why does the chapter treat an uncorrectable ECC memory error as a critical alert?</summary>

Such an error corrupts data and requires a reset. It is a hardware signal, so it belongs on the same alert list as the SLO signals. Waiting for a customer to notice would be too late.

</details>

<details><summary>12. A service is customer-facing and another is an internal tool. Which tier do you give each, and what do you give up?</summary>

Give the customer-facing service Gold, at 99.99 percent monthly and under 300 ms. Give the internal tool Silver, at 99.9 percent and under 500 ms. Higher tiers cost more to run, so you give up spend for the stronger commitment. The tier sets the SLO and the cost, so the platform team can charge accordingly.

</details>

<details><summary>13. When would you choose spare nodes, multi-region failover, or active-active, and what do you give up with each?</summary>

Spare nodes cover single node failures and cost a few percent of nodes in the 128-node example. Multi-region failover covers a whole region outage, but it doubles compute and takes time to switch. Active-active has no switch delay, but it also doubles compute. Choose it only when even a short outage costs too much.

</details>

<details><summary>14. Would you start chaos experiments in production or in staging, and what is the trade-off?</summary>

Rehearse in staging first, with a small reversible blast radius. You give up the realism of production. In return, a mistake does not breach the SLO or reach a customer. That is exactly what happened in the too-aggressive experiment.

</details>

<details><summary>15. Do you freeze deployments at 25 percent budget left, or wait until 10 percent, and what do you give up?</summary>

Freezing early protects the SLO but slows delivery. Waiting keeps velocity high, but it leaves little room if something breaks. The example policy freezes non-critical work at 25 percent and nearly everything at 10 percent. Your team chooses its own steps and reviews them each quarter.

</details>

<details><summary>16. What is the error budget for a 99.9 percent monthly SLO in a 30-day month, and how much is that per day?</summary>

A month has 30 times 24 times 60, which is 43,200 minutes. The allowance of 0.1 percent is 43.2 minutes. At a burn rate of 1x, that is 43.2 divided by 30, or 1.44 minutes per day.

</details>

<details><summary>17. In Meta's 54-day Llama 3 405B run, 148 of 419 unexpected interruptions were faulty GPUs. What share is that, and how often did the fleet restart?</summary>

148 divided by 419 is 35.3 percent. The 54 days are 1,296 hours, and 1,296 divided by 419 is 3.1 hours. So the job was interrupted about every three hours.

</details>

<details><summary>18. A 1,024-GPU pool fails at 0.5 nodes a day and repairs take 2 days. How many nodes are out on average, and what does that do to a 128-node pool's availability?</summary>

The average number out is 0.5 times 2, which is 1 node. One node out of 128 is 0.8 percent, so the pool is about 99.2 percent available. That misses a 99.5 percent pool SLO that a one-day repair time would have met.

</details>

<details><summary>19. The fast burn-rate page fires. What do you look at first, second, and third?</summary>

First check the error budget remaining, to see how much room is left. Second compare the one-hour and six-hour burn rates, to see whether the spend is a spike or a steady drain. Third read the end-of-month forecast, to decide whether to freeze deployments under the policy.

</details>

<details><summary>20. A chaos experiment starts and the SLI leaves steady state. What do you do, in order?</summary>

First watch the SLI against the steady state you measured. Second, reverse the experiment. That is why each one needs a rollback and a small blast radius. Third, write up what failed and shrink the blast radius before running it again.

</details>

## Part 2. Incident response and game days

### Basics before you start

In simple words, an incident is an event that hurts a service or threatens to. Incident response is the set of steps a team follows to handle one.

Some terms come up again and again in this part.

- Alert. A message that says a measured value has crossed a line.
- Page. An alert that wakes the person on call.
- On-call. The engineer who answers pages during a shift.
- Acknowledge. Telling the team that you have seen the page, so nobody else starts the same work.
- Severity, or SEV. A level that says how urgent an incident is. SEV-1 is the most urgent.
- Mitigation. An action that reduces harm now, before the root cause is known.
- Rollback. Returning a workload to the version that ran before the change.
- Root cause. The deeper reason the problem happened.
- Post-mortem. A written review of what happened and what the team will change.
- Game day. A planned drill where the team practises a failure.

A tiny example: an alert fires for slow answers. The on-call engineer acknowledges the page, opens the runbook, checks the dashboard and then picks a severity.

### 1. The severity levels

Picture an alert that fires on a Friday evening. Somebody has to decide whether it can wait until Monday, or whether the whole team is needed now. Severity answers that question. It tells the on-call engineer how fast to move and who to wake up. Pick the level from customer impact, not from how hard the bug looks to fix. A bug that is hard to fix but touches nothing a customer sees is usually a low severity. The response times, deadlines and cadences in the tables below are example values. A cadence is how often updates go out. Your team should choose its own values, based on its SLOs and its staffing.

#### 1.1 SEV-1: customer-facing outage

A SEV-1 means customers cannot use the service. Think of the inference API that your product team sells, which has gone dark for every user at once. The SLO is breached, and revenue stops or drops. Treat it as the top priority. The on-call engineer is paged at once, and the escalation clock starts. Every other piece of work waits behind it. A SEV-1 is the one case where normal planning stops for the people involved, because the cost of waiting is paid by customers in real time.

| Property | Value |
|---|---|
| Response time | Immediate (page the on-call) |
| Escalation | IC within 15 minutes; VP Engineering within 30 minutes; CEO within 1 hour |
| Communication cadence | Every 30 minutes |
| Resolution time | Within 4 hours |
| Post-mortem | Within 5 business days |

#### 1.2 SEV-2: degraded service

A SEV-2 means the service still works, but customers get a worse experience. Answers arrive, but they are slow enough that some users give up. The SLO is at risk, and revenue may suffer. The on-call engineer responds quickly, but most of the company does not need to drop everything. The difference between a SEV-1 and a SEV-2 is whether customers can use the service at all. When you are unsure between the two, ask whether customers can still use the service at all. If they cannot, the incident is a SEV-1.

| Property | Value |
|---|---|
| Response time | Within 15 minutes (page the on-call) |
| Escalation | IC within 30 minutes; VP Engineering within 1 hour |
| Communication cadence | Every 2 hours |
| Resolution time | Within 24 hours |
| Post-mortem | Within 10 business days |

#### 1.3 SEV-3: internal issue

A SEV-3 is a problem inside your team. A failing dashboard that only the platform team reads is a good example. Customers do not notice it. It can wait for business hours, so the on-call engineer notifies the team, and the work goes into the normal queue. When you rank a new alert, ask first whether a customer would ever notice it. If the answer is no, the alert is probably a SEV-3, however annoying it is.

| Property | Value |
|---|---|
| Response time | Within 1 hour (notify the on-call) |
| Escalation | IC within 4 hours |
| Communication cadence | Once per business day |
| Resolution time | Within 1 week |
| Post-mortem | Optional |

Before your next incident, write down your team's three severity levels, with one real example of each. Examples from your own history make the levels easier to apply under pressure than the definitions do on their own.

### 2. The incident response process

#### 2.1 The process stages

Picture a page at night. An alert fires, and within minutes someone has to decide what to do next. The process gives every incident the same path, so the on-call engineer does not have to invent one. It has six stages, shown in the diagram: detection, triage, mitigation, resolution, communication and post-mortem. The diagram adds one final step, which is updating the runbook. A runbook is the written set of steps for handling a known kind of problem. Updating it at the end is what stops the same surprise from happening twice.

```mermaid
flowchart LR
    A[Detection<br/>alert fires] --> B[Triage<br/>on-call investigates]
    B --> C[Mitigation<br/>reduce impact]
    C --> D[Resolution<br/>restore service]
    D --> E[Communication<br/>notify stakeholders]
    E --> F[Post-mortem<br/>learn from incident]
    F --> G[Update runbook<br/>prevent recurrence]
    G --> A
```

The stages are not a strict line. Communication runs alongside the others, and the post-mortem happens after the service is back. What matters is that each stage has an owner and a result, so nothing is skipped by accident. Each handoff between stages is a moment when information can get lost. The triage notes should reach the IC before mitigation starts, not after. That is why the handoff points are worth writing down.

#### 2.2 Detection

Picture a customer emailing to ask why answers are slow, before anyone on your team has seen an alert. That is a detection failure. Detection should happen before a customer tells you about the problem. The alerting stack watches the metrics and fires an alert. The alert pages the on-call engineer, who acknowledges it. An acknowledgement tells everyone that the page has been seen. That stops two people from starting the same investigation.

```bash
# Fire a synthetic alert through Alertmanager's API
curl -X POST http://alertmanager.monitoring:9093/api/v2/alerts \
  -H "Content-Type: application/json" \
  -d '[{"labels": {"alertname": "incident_test", "severity": "critical"}}]'
# expected: the alert fires; the on-call is paged
```

The example above assumes the on-call acknowledges within 5 minutes. That is a target to set for your team, not a standard. Too many critical alerts burn out the on-call and bury the real ones. Put a description and a runbook link in each alert's annotations, so the engineer knows what to check first. The Production Kubernetes book, in chapter 9, also suggests a dead man's switch. This is an alert that always fires and pages you when it stops. The point of the switch is that silence becomes the signal, so a broken alerting pipeline cannot hide itself.

#### 2.3 Triage

Picture an alert that wakes you up while the dashboard is a wall of colour and nobody has said what is wrong. Triage answers one question: what is actually broken? Start with the runbook, then open the dashboard. Decide the severity only after you have seen what is failing. A severity picked from the alert name alone is often wrong, in one direction or the other. Ask these questions at this stage. What changed recently? Who is affected? Is the problem getting worse? Those answers usually point at the right runbook section and the right severity.

```bash
# The on-call reads the runbook
open "$(curl -s http://localhost:9093/api/v2/alerts | jq -r '.[0].annotations.runbookURL')"

# The on-call checks the dashboard
curl -s 'http://prometheus.monitoring:9090/api/v1/query?query=histogram_quantile(0.99,%20rate(inference_request_duration_seconds_bucket[5m]))' | jq .

# The on-call determines the severity
echo "SEV-2: degraded inference latency" > /tmp/severity.txt
```

#### 2.4 Mitigation

Picture a bad release that is hurting customers right now, while the cause will take an hour to find. Mitigation buys time. The goal is to reduce customer impact now, even before you know the root cause. A rollback is often the fastest option. It returns the workload to the version that was running before the change. A rollback does not need you to understand the bug first. That is why it is so useful during an outage. Other options are draining a node, scaling out or switching to a backup. Each one trades some risk for speed, so write down your choice. Put it in the incident record with the time it was made. A later reader can then see why the team acted as it did, even if the choice turns out to be wrong.

```bash
# Roll back the recent change
kubectl --context=production rollout undo deployment/churn-model
# expected: the workload reverts to the previous version; the latency improves
```

#### 2.5 Resolution

Picture the latency graph coming back down after a fix, and the on-call wanting to say the incident is over. Resolution means the service is healthy, and it will stay that way. Find the root cause first, then apply a fix that addresses it. Check the SLO with the triage query, so you know the fix worked. A graph that dropped for a moment is not yet proof. The appendix of AI Systems Performance Engineering adds one habit. Measure throughput, latency and utilisation before and after each change. Those before and after numbers let you say the fix worked, and not just that the graph moved.

```bash
# The on-call identifies the root cause
kubectl logs -n mlops deployment/churn-model --previous | grep "error"
# expected: the root cause is identified

# The on-call applies the fix
kubectl --context=production apply -f fix_manifests/

# The on-call verifies the SLO
curl -s 'http://prometheus.monitoring:9090/api/v1/query?query=histogram_quantile(0.99,%20rate(inference_request_duration_seconds_bucket[5m]))'
# expected: the SLO is met
```

#### 2.6 Communication

Picture an executive typing in the chat, asking what is happening, while the on-call engineer is halfway through a command. Communication runs alongside the fix, not after it. The people waiting for news should not have to interrupt the people fixing the problem. The IC posts updates on the cadence set for the severity. Each update should say what is known, what is not known yet, and when the next update arrives. Keep updates regular, even when nothing has changed. A quiet channel makes people assume the worst.

```bash
# Send a status update to Slack
python code/part17/send_status_update.py \
  --incident-id INC-2024-03-15-001 \
  --severity SEV-2 \
  --status "Mitigation in progress; root cause identified; ETA 30 minutes"
# expected: the status update is sent to Slack; the status update is sent to email
```

Before your first drill, write the status-update template and the cadence for each severity. Then the first update will not wait for a decision.

### 3. The Incident Commander role

In a real incident, several engineers work at once. Without one person coordinating them, they duplicate work, contradict each other and forget to tell anyone outside the room. Picture two engineers rolling back the same service in different ways, while a third changes the alert thresholds. The Incident Commander, or IC, is the person who stops that. The IC does not have to fix the problem personally. The job is to keep the response organised and the decisions clear. A good IC is calm, asks short questions and says out loud who is doing what.

#### 3.1 The IC's responsibilities

The IC is the single point of contact during an incident. Everyone else reports to the IC, and the IC decides what happens next. The table below lists four duties. Each duty is a separate job. A person who tries to fix the problem and run the response at the same time usually does neither well.

| Responsibility | What the IC does |
|---|---|
| Coordinate | The IC assigns tasks. The IC tracks progress. The IC unblocks the team |
| Decide | The IC decides the mitigation strategy. The IC decides the rollback. The IC decides the escalation |
| Communicate | The IC sends status updates. The IC notifies stakeholders. The IC schedules the post-mortem |
| Document | The IC documents the timeline. The IC documents the decisions. The IC documents the action items |

#### 3.2 The IC's authority

The IC needs authority to act without waiting for a committee. Picture a rollback that is clearly right, while the person who must approve it is asleep. In practice, the IC can roll back a change, drain a node, scale a workload or change an SLO for the length of the incident. Agree on these powers before the incident starts. Nobody wants to debate who may roll back production at three in the morning. A debate in the moment costs minutes, and customers pay for those minutes. The list of powers should be short and written down. A longer list invites hesitation, because nobody can tell whether a given action is covered.

```bash
# The IC rolls back the recent change
kubectl --context=production rollout undo deployment/churn-model
# expected: the IC's authority is respected; the rollback proceeds
```

#### 3.3 The IC's communication

The IC's messages should be short, regular and easy to scan. Someone reading the channel for the first time should understand the state in a few seconds. The template below gives every update the same shape. Fill in every field each time you post, even the fields that have not changed, so readers never have to guess. The ETA is an example. Give your own.

```text
IC communication template:
- Incident: INC-2024-03-15-001
- Severity: SEV-2
- Status: Mitigating
- Root cause: Under investigation
- Mitigation: Rolling back the recent deployment
- ETA: 30 minutes
- Next update: 14:30 UTC
```

Before you name your first IC, put this template in the runbook. The next person on call can then use it without help.

### 4. Game days

Picture a Thursday afternoon when the team deliberately loses a GPU node, so it can see what happens before a real node fails at night. A game day is a drill. You plan a failure, inject it in a controlled way and watch how the team responds. A good game day tests the runbook, the escalation path and the post-mortem, not only the software. You learn the most from the places where the response stalls, because the real outage would stall there too. Write the stalls down as findings about the process, not as failures of the people involved.

#### 4.1 The game day plan

Picture the plan sitting in a shared document for a week before anyone runs it. That way everyone can read the scenario and the expected timings. The plan below describes one drill. A GPU node fails, and its workload has to move. Read it as a template. The times and targets in it, such as the one-minute alert window and the 30-minute window to meet the SLO, are example values for a practice run. They are not requirements.

```markdown
# Game Day Plan: GPU Node Failure

## Scenario
A GPU node fails; the workload is evicted; the workload must resume on a healthy node.

## Injection
At 14:00 UTC, we will simulate a GPU node failure by cordoning the node and evicting all workloads.

## Expected response
- 14:00: Alert fires
- 14:05: On-call acknowledges the alert
- 14:10: On-call investigates; identifies the failed node
- 14:15: On-call drains the node
- 14:20: Workloads resume on healthy nodes
- 14:30: SLO is met

## Success criteria
- The alert fires within 1 minute of the failure
- The on-call acknowledges the alert within 5 minutes
- The on-call identifies the root cause within 15 minutes
- The SLO is met within 30 minutes
- The post-mortem is written within 5 business days
```

Writing the expected response down before the drill is the key habit. Without it, you cannot tell afterwards whether the team was slow or whether the plan was never realistic.

#### 4.2 The game day execution

Schedule the game day ahead of time, so the participants can clear their calendars. On the day, the team stays on call and responds as it would to a real page. A drill that everyone knows is coming tests less than one that feels real, so keep the scenario close to a real failure. Someone should record the timeline as it happens, because timings are hard to recall accurately afterwards. Many teams give each person a role for the drill. One person injects the failure, one person runs the response and one person keeps the timeline. Splitting the roles means the person keeping the timeline is not also trying to fix the cluster.

```bash
# Schedule the game day
python code/part17/schedule_game_day.py \
  --date "2024-04-15" \
  --time "14:00 UTC" \
  --scenario "GPU Node Failure" \
  --participants platform-team
# expected: the game day is scheduled; the participants are notified
```

#### 4.3 The game day post-mortem

Write up every game day the same way you write up a real incident. Record what was tested, what worked, what did not, and who owns each fix. A game day that is not written up teaches the team for one afternoon and then fades. The numbers in the example below are illustrative, not measurements from a real drill. Use the example to see the shape of a good write-up, then replace its numbers with your own.

```markdown
# Game Day Post-Mortem: GPU Node Failure

## What was tested
- Alert fires when a GPU node fails
- On-call acknowledges the alert
- On-call identifies the root cause
- On-call drains the failed node
- Workloads resume on healthy nodes

## What worked
- The alert fired within 30 seconds
- The on-call acknowledged within 3 minutes
- The runbook was accurate and up to date

## What did not work
- The node drain took 10 minutes (expected 5 minutes)
- The SLO was not met within 30 minutes (took 45 minutes)

## Action items
- Investigate the node drain duration (Action: investigate, Owner: platform-team, Due: 2024-04-22)
- Update the runbook with the actual drain duration (Action: update, Owner: platform-team, Due: 2024-04-22)
```

Before you schedule the next drill, check that last quarter's action items are closed or have a new owner. An action item that nobody has picked up is the most common reason the same stall shows up again.

### 5. The post-mortem

Picture the team sitting down a few days after an outage, with the timeline on the screen and nobody sure who should speak first. A post-mortem is how an incident turns into something the team learns from. The most useful ones describe the system, not the person who was on call when things went wrong. Ask what allowed the failure, and what would have caught it sooner. If people fear blame, they hide details. Hidden details make the next incident harder to understand. A post-mortem is also a record for people who were not there. An engineer who joins the team next year should be able to learn from the failure without having lived through it.

#### 5.1 The blameless template

Every incident gets a blameless post-mortem. Blameless does not mean nobody made a mistake. It means the write-up asks why the system let the mistake reach customers. The template below shows the sections you need. The incident in it is illustrative. Its times, customer counts and severity are example values, not a record from a real outage. Notice that each action item has an owner and a due date, so the review can track it.

```markdown
# Post-Mortem: INC-2024-03-15-001

## Summary
The inference latency exceeded the SLO for 45 minutes on 2024-03-15. The root cause was a recent deployment that introduced a memory leak in the inference engine.

## Impact
- 100% of inference requests were affected for 45 minutes
- 500 customers experienced degraded latency
- 1 SEV-2 incident; 0 SEV-1 incidents

## Timeline
- 13:45: Deployment of churn-model v7 completed
- 13:50: Latency SLO exceeded
- 13:55: Alert fired; on-call paged
- 14:00: On-call acknowledged
- 14:10: On-call identified the recent deployment
- 14:15: On-call rolled back to v6
- 14:30: Latency returned to normal
- 14:35: SLO met
- 14:45: Incident closed

## Root cause
The deployment of churn-model v7 introduced a memory leak in the inference engine. The leak was caused by an unbounded KV cache. The leak was not detected in staging because the staging traffic was too low to trigger the leak.

## What worked
- The alert fired within 5 minutes
- The on-call acknowledged within 5 minutes
- The on-call identified the root cause within 15 minutes
- The rollback was successful

## What did not work
- The staging traffic was too low to detect the leak
- The promotion gate did not include a memory leak test

## Action items
- Add a memory leak test to the promotion gate (Action: implement, Owner: ml-platform-team, Due: 2024-04-15)
- Increase the staging traffic to match production (Action: implement, Owner: ml-platform-team, Due: 2024-04-30)
- Update the runbook with the rollback procedure (Action: update, Owner: ml-platform-team, Due: 2024-04-15)
```

Read the timeline first, because it shows where the minutes went. The gap between the SLO breach and the alert is detection time. The gap between the alert and the rollback is response time. Both gaps are things the team can improve, and the action items should aim at the larger one.

Keep configurations and benchmarks in source control, so you can trace a regression back to the change that caused it. Run the performance checks inside your CI/CD pipeline, not only by hand. CI/CD is the automated pipeline that builds, tests and ships changes. The appendix checklist of AI Systems Performance Engineering recommends both. In the example above, that is the difference between a memory leak test that runs on every release and one that depends on someone remembering it.

#### 5.2 The post-mortem review

The platform team reviews each post-mortem and looks for patterns across incidents. One incident is an accident. The same kind of incident three times in a row is a gap in the system. The review ranks the action items and tracks each one until it closes. Hold the review soon after the write-up, while people still remember the details. Check that every action item has an owner and a due date before the meeting ends. The review should also ask whether any action item repeats an old one. A repeated item means the earlier fix did not stick, and that is a finding in its own right.

```bash
# Schedule the post-mortem review
python code/part17/schedule_review.py \
  --incident-id INC-2024-03-15-001 \
  --date "2024-03-20" \
  --attendees platform-team
# expected: the review is scheduled; the attendees are notified
```

### 6. How it fails

Ten failure patterns recur in incident response. Each one below has a symptom you can see, a likely cause and a fix. Read them as warning signs for your own process. Most of them are process gaps rather than tool gaps, which is why the fixes are mostly about training, templates and enforcement. Read each one against your last incident, and ask which failure it resembles.

#### 6.1 "The on-call is paged but does not know what to do"

The on-call engineer is paged and opens the runbook, but the recovery step is missing, so the engineer is stuck. The runbook was not updated after the last incident. It has gaps, and the on-call was never trained on it. Update the runbook, train the on-call on it, and add an integration test that follows the runbook. A runbook that nobody has opened since the last reorganisation is unlikely to match the cluster as it is today.

#### 6.2 "The IC is missing"

A SEV-1 is open with no IC. The response is uncoordinated, and the incident escalates. The IC role is not defined, so there is no IC rotation, and the team does not know who the IC is. Define the role, set up the rotation, train the team on it, and add the IC declaration to your alerting. A rotation that is written down, with names and handover times, turns the question of who is IC into a lookup rather than a debate.

#### 6.3 "The comms cadence is wrong"

A SEV-1 gets an update only every 4 hours. Stakeholders hear nothing, and the incident escalates. The cadence was never defined, so nobody knows it, and nobody enforces it. Define the cadence for each severity, train the team on it, and enforce it in your incident management tool. A cadence is a promise to stakeholders. A missed update should be sent late, with a reason, rather than skipped quietly.

#### 6.4 "The post-mortem is not written"

The incident is resolved, but no post-mortem exists. The team does not learn from the incident, and it recurs. There is no template, so people do not know how to start one. Nobody enforces the step either. Create the template, train the team to use it, and make it a required step in the incident management tool. Without a template, the first draft is a blank page, and a blank page is easy to put off.

#### 6.5 "The game day is skipped"

The team has not drilled in six months. Its muscle memory is weak, and the response is slow. The schedule is missing, the team is busy, and nobody has made the drill a priority. Schedule a game day each quarter, automate the booking, and add the drill to the team's quarterly goals. A drill on the calendar with a named owner is far more likely to happen than one that depends on someone remembering it.

#### 6.6 "The post-mortem is not blameless"

The post-mortem names one engineer as the cause. The team does not learn from the incident, because people stop being candid. The team has not adopted a blameless culture, and its leaders have not modelled one. Train the team on blameless reviews, model the approach in your own write-ups, and remove blame language from the template. A post-mortem that names a person should go back for rewriting rather than being published as it stands.

#### 6.7 "The team skips mitigation to hunt the root cause"

Users are failing, and the team spends an hour looking for the bug before anyone rolls back. The symptom is a long outage with a known bad change still live. The likely cause is that the team treats the root cause as the first job. The fix is to mitigate first, usually with a rollback, and write the choice and its time in the incident record. Then investigate the cause with the logs and the previous version.

#### 6.8 "The severity is picked from the alert name"

The alert is named "latency critical", so the team declares SEV-1. The customers are slow but still able to use the service. The symptom is a severity that does not match customer impact. The likely cause is that the level was chosen before anyone looked at the dashboard. The fix is to decide the severity during triage, after you have seen what is failing, and to ask whether customers can still use the service.

#### 6.9 "Changes collide during the incident"

Three engineers change settings on the same cluster at once. One of them undoes what another has just done, and the outage gets longer. The symptom is changes that contradict each other, with no record of who made which one. The likely cause is that nobody holds the IC role. The fix is to name the IC, have the IC assign each change to one person, and keep a single timeline of every change.

#### 6.10 "The action items are never closed"

The post-mortem lists three action items. Two months later, the same stall shows up in a game day, and nobody remembers the fix. The symptom is a repeat of an old problem. The likely cause is that action items have no owner, no due date or no review. The fix is to give each item an owner and a date, check last quarter's items before each new drill, and ask in each review whether an item repeats an old one.

Pick the failure mode that matches your last incident, and fix it before the next drill.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. A page arrives at 02:00. Customers cannot run inference at all and revenue has stopped. Which severity is it, and what clock starts?</summary>

It is a SEV-1, because customers cannot use the service. The on-call is paged at once. The Incident Commander must be involved within 15 minutes, the VP Engineering within 30 minutes, and the CEO within 1 hour. Updates go out every 30 minutes.

</details>

<details><summary>2. Inference latency is slow but every request still succeeds. The SLO is at risk. Which severity do you declare, and what cadence do you follow?</summary>

It is a SEV-2, a degraded service. The on-call responds within 15 minutes, and the IC joins within 30 minutes. Status updates go out every 2 hours. Resolution is expected within 24 hours, and the post-mortem is due within 10 business days.

</details>

<details><summary>3. Three engineers are all changing settings on a failing cluster at once, and the outage is getting longer. What is missing, and what should it do?</summary>

There is no Incident Commander. The IC is the single point of contact and the single point of decision. They assign tasks, track progress, and decide the mitigation, rollback and escalation. Everyone else reports to the IC, so that changes stop colliding.

</details>

<details><summary>4. A SEV-1 has been open for four hours and stakeholders have heard nothing since the first page. What process gap is this, and how do you fix it?</summary>

The communication cadence was never defined, so nobody knew it and nobody enforced it. Define a cadence per severity, train the team on it, and enforce it in the incident management tool. For a SEV-1 the cadence is every 30 minutes. Each update says what is known, what is not known, and when the next update arrives.

</details>

<details><summary>5. The on-call opens the runbook during a page and finds the recovery step missing. What does the chapter say went wrong earlier, and what three changes does it recommend?</summary>

The runbook was not updated after the last incident, so it has gaps, and the on-call was never trained on it. The fix is to update the runbook, train the on-call, and add an integration test that follows the runbook. The aim is that the next person on call can act without improvising.

</details>

<details><summary>6. A post-mortem draft says "engineer A pushed a bad config and caused the outage." What is wrong with it, and what happens to the next incident if it stands?</summary>

It is not blameless. It names a person instead of describing what the system allowed and what would have caught the failure sooner. When people fear blame, they hide details, and hidden details make the next incident harder to understand. Remove the blame language and ask what let the config reach production.

</details>

<details><summary>7. Why does the incident commander need authority to roll back or drain a node without a committee?</summary>

During an incident, every minute of debate extends customer impact. If the IC must ask permission, the response waits on whoever answers the page. The chapter says to agree the IC's powers before the incident starts. Then nobody has to argue about who may roll back production at three in the morning.

</details>

<details><summary>8. Why does the process put mitigation before the root cause is known?</summary>

Mitigation buys time by reducing customer impact now. A rollback returns the workload to the version that was running before the change, so it often works without understanding the bug. Resolution comes after, once the root cause is found and a fix is applied and checked against the SLO.

</details>

<details><summary>9. Why does a team that drills with game days usually recover faster than one that does not?</summary>

Nobody has to invent the steps during the outage. A game day tests the runbook, the escalation path and the post-mortem, and it shows where the response stalls. Skipping drills for six months weakens muscle memory and slows the response.

</details>

<details><summary>10. Why did a memory leak in the example post-mortem reach production even though staging looked fine?</summary>

The staging traffic was too low to trigger the leak, and the promotion gate had no memory leak test. The cause was an unbounded KV cache in churn-model v7. The action items raise staging traffic to match production and add the leak test to the gate.

</details>

<details><summary>11. Why does the chapter require every post-mortem action item to have an owner and a due date?</summary>

An item with no owner has nobody who will do it, and an item with no date has no point at which it can be checked. The review ranks items and tracks each one until it closes. Without that, the same incident comes back.

</details>

<details><summary>12. You must choose a severity for a new alert. A hard-to-fix bug affects only an internal dashboard. Do you pick the severity from how hard the fix is or from customer impact, and what do you give up?</summary>

Pick it from customer impact. Customers do not notice an internal dashboard problem, so it is a SEV-3, with a response within 1 hour and resolution within 1 week. You give up fast attention on a bug that feels serious to engineers. In return, the SEV-1 and SEV-2 paths stay reserved for problems customers feel.

</details>

<details><summary>13. A rollback is available but the root cause is unknown. Do you roll back first or investigate first, and what do you give up?</summary>

Roll back first, because it is often the fastest way to cut impact. You give up some evidence of the broken state, and each mitigation option trades some risk for speed. That is why the chapter says to write down the choice. Then investigate the cause with the logs and the previous version.

</details>

<details><summary>14. When would you run a game day for a failure you have already handled in production, and what does it cost?</summary>

Run it when the runbook may have drifted from the cluster, or when the team has not drilled for a long time. The chapter asks for a game day each quarter and flags more than 90 days since the last one. The cost is calendar time and a planned failure. The gain is finding stale steps while nothing real is at stake.

</details>

<details><summary>15. A page tool shows many critical alerts every week. Do you keep every alert critical or reduce them, and what is the trade-off?</summary>

Reduce them. Too many critical alerts burn out the on-call and bury the real ones. You give up some early warning on lower-risk signals. Each alert should carry a description and a runbook link, so the engineer knows what to check first.

</details>

<details><summary>16. In the example post-mortem the latency SLO was exceeded at 13:50 and the alert fired at 13:55. How long was the detection delay, and how long after the first SLO breach was the service healthy again?</summary>

The delay was 5 minutes, from 13:50 to 13:55. The SLO was met again at 14:35. That is 45 minutes after the breach, which matches the post-mortem's statement of 45 minutes.

</details>

<details><summary>17. In the example game day the drain was expected to take 5 minutes and took 10, and the SLO target of 30 minutes was met at 45. By how much did each miss?</summary>

The drain missed by 5 minutes, since 10 minus 5 is 5. The SLO missed by 15 minutes, since 45 minus 30 is 15. The drain delay is only part of the gap, so the action items also investigate the drain duration and update the runbook with the real figure.

</details>

<details><summary>18. A SEV-1 has a 4-hour resolution target and a 30-minute update cadence. How many updates fit if the incident lasts the full 4 hours, and how many for a SEV-2 at 2-hour cadence over its 24-hour target?</summary>

For the SEV-1, 4 hours is 240 minutes, and 240 divided by 30 is 8 updates. For the SEV-2, 24 divided by 2 is 12 updates. The figures are example targets from the chapter, so set your own from your SLOs and staffing.

</details>

<details><summary>19. An alert fires and the on-call is not sure how bad it is. What do you check first, second, and third?</summary>

First open the runbook linked in the alert annotations. Second check the dashboard, for example the p99 latency query, to see what is actually failing. Third decide the severity, because the chapter says to set it only after you have seen what is broken.

</details>

<details><summary>20. After a rollback, how do you decide the incident is resolved, and in what order do you check?</summary>

First confirm the root cause is identified, for example in the previous container logs. Second apply the fix that addresses it. Third rerun the same triage query and confirm the SLO is met. Only then close the incident record and send the final update.

</details>

## Part 3. On-call runbooks and escalation

### Basics before you start

In simple words, on-call means you are the person who answers the pager for a set time. A runbook is the written set of steps for one alert. Escalation means passing the problem to a more senior person when you cannot solve it alone.

Some terms come up again and again in this part.

- On-call rotation. The schedule that decides who answers pages each week.
- Primary and secondary. The primary is the first person paged. The secondary is the backup who is paged if the primary does not answer or cannot fix the problem.
- Runbook. The written steps for handling a known alert.
- Escalation. Passing a problem up to a more senior person or role.
- Handover. The hand-off of open work and context from one on-call engineer to the next.
- MTTA, or mean time to acknowledge. The average wait before someone takes a page.
- MTTR, or mean time to resolve. The average time until the problem is fixed.
- Dead man's switch. An alert that always fires and pages you when it stops firing.

A tiny example: a page arrives at 3am with a runbook link. The link opens an empty page. The engineer is now on their own, which is exactly what a good runbook prevents.

### On-call at a glance

A page wakes the on-call engineer in the middle of the night. The engineer rolls over, opens a laptop and tries to remember what this alert means. How fast each step happens decides whether the problem stays small or grows into an outage. The flowchart below follows one page from the first alarm to the runbook update that comes after it.

```mermaid
flowchart LR
    Alert[Alert fires] --> AC[On-call acknowledges<br/>MTTA < 15 min]
    AC --> RB[Runbook opened]
    RB --> MIT[Mitigation step]
    MIT --> ESC{Escalate?}
    ESC -- no --> RES[Resolved<br/>MTTR < 4 h]
    ESC -- yes --> IC[IC paged]
    IC --> PM[Post-mortem<br/>blameless]
    PM --> RUN[Runbook updated]
```

Read the chart as a path with one decision in the middle. The engineer acknowledges, opens the runbook, tries a mitigation and then asks whether the problem is still growing. If it is, the incident commander (IC) joins. Either way, the chart ends with the runbook being updated. That is how the next engineer benefits from this one.

The times in the boxes are example targets. Choose your own before the first incident. MTTA is the mean time to acknowledge. MTTR is the mean time to resolve.

### 1. The runbook structure

Picture an engineer scanning a runbook for the next step while the pager is still ringing. A runbook is built from parts, and the parts come in a fixed order. This section walks through the template one section at a time, from the plain-language summary to the post-mortem questions.

#### 1.1 The 6-section template

It is 3 a.m., and an alert says GPU memory is almost full. The engineer on call needs to know what the alert means, what to check and what to do, without digging through old chat logs. A runbook answers those questions in a fixed order. The order matters, because a tired person reads the top of a page first and stops reading as soon as the answer appears.

Every runbook uses the same six sections. The fixed order helps a tired engineer find each part quickly, without reading the rest. Once the team has seen the same six headings on every page, searching for the right part becomes a habit rather than a hunt.

| Section | What it contains |
|---|---|
| What the alert means | A one-paragraph explanation of the alert |
| Symptoms | The user-facing symptoms that the alert detects |
| Diagnostic steps | The commands to run to confirm the alert |
| Mitigation steps | The commands to run to fix the alert |
| Escalation path | Who to page if the mitigation fails |
| Post-mortem template | The template for the post-mortem document |

#### 1.2 What the alert means

Picture a page that only says the metric crossed a line. Without more context, the on-call engineer has to guess whether the page is serious. Start with one paragraph that explains what the alert detects and why it matters. Even then, you may not know whether a customer is affected or whether the line is a normal evening peak. The Production Kubernetes book, in chapter 9, makes a related point about alerts. Add a description and a link to the runbook, so the page itself gives context.

The 90 percent and 5 minute values in the example below are illustrative. Pick thresholds that match your own workloads. A threshold that fits one model can be far too sensitive for another. The paragraph should say why the number was chosen.

```markdown
## What the alert means
The GPU's HBM utilisation has exceeded 90% for more than 5 minutes. The workload is at risk of CUDA OOM; the next training step may crash.
```

HBM is the high-bandwidth memory on the GPU. CUDA OOM is an out-of-memory error raised by the CUDA runtime, which is the software layer that runs code on NVIDIA GPUs.

Write this paragraph first. If you cannot explain the alert in one paragraph, the alert is probably not ready to page anyone. A paragraph that will not come out clearly is a sign the alert needs more thought. Fixing the alert is cheaper than fixing the page.

#### 1.3 Symptoms

Picture a memory alert that fires while the training job keeps running at full speed. Symptoms describe what users see, not what the metrics show. An alert can be real while users are fine, and the reverse can also happen. A customer may notice nothing, so the page is real but the impact is small. The symptom list helps the engineer judge how urgent the page is and how to explain the impact.

```markdown
## Symptoms
- The workload's training step is taking longer than expected
- The CUDA OOM error appears in the workload's logs
- The workload's metrics show high GPU memory pressure
- The customer may experience slow inference or training failures
```

Write each symptom as something a user or a dashboard would show. That way the engineer can confirm it in a minute. A symptom such as "the step is slower than it was" is easy to check. A vague feeling is not.

#### 1.4 Diagnostic steps

Picture an engineer who restarts a workload at midnight because a page looked scary. Diagnostic steps confirm that the alert is real before anyone changes anything. Restarting a healthy workload because of a false alarm costs far more than a few minutes of checking. A restart throws away the work in progress, and it can hide the very evidence the team needs for the post-mortem. Each step below is a command you can run and read, and each one narrows the question.

```markdown
## Diagnostic steps
1. Verify the GPU's HBM utilisation: `kubectl exec -it <pod> -- nvidia-smi`
2. Check the workload's memory usage: `kubectl top pod <pod>`
3. Check the workload's logs for CUDA OOM: `kubectl logs <pod> | grep OOM`
4. Check the GPU's DCGM metrics: `curl -s http://dcgm-exporter:9400/metrics | grep DCGM_FI_DEV_FB_USED`
```

A version note first. The dcgm-exporter 4.9.0 release, dated 2026-11-06, renamed many default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL`, which is a percent, became `DCGM_FI_DEV_GPU_UTIL_RATIO`, which runs from 0 to 1. `DCGM_FI_DEV_FB_USED`, which is in MiB, became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter, use the full name mapping for every metric you query, and change the thresholds together with the unit. A threshold that still says 90 against a ratio metric will never fire. The unit and the number must change together.

Run the steps in order. Each one narrows the cause before you touch the workload. The first step confirms the GPU is really under pressure. The second checks the workload's own footprint. The third looks for the error in the logs, and the fourth reads the exporter's view of the framebuffer, which is the GPU's memory. If all four agree, the alert is real.

#### 1.5 Mitigation steps

Picture a page at a busy hour, when the first instinct is to restart everything. Mitigation steps are what you do to make the alert go away. The list runs from the smallest change to the largest, so try the first items before the last. Think of it as a ladder. You climb one rung at a time, and you stop as soon as the problem is gone. Draining a node is the final option in this example, because it moves every workload on that node.

```markdown
## Mitigation steps
1. Reduce the model size
2. Enable gradient checkpointing
3. Move to a larger GPU (request a node with more HBM)
4. Reduce the batch size
5. If none of the above works, drain the node and restart the workload
```

The order is a judgment, and your team may rank the steps differently. Gradient checkpointing trades some compute for memory. It changes how the job behaves, so the on-call engineer should know that before choosing it. Batch size is the number of examples the job processes at one time. Write down the trade-off next to each step, so the next engineer can make the same call with the same information.

#### 1.6 Escalation path

Picture an engineer who has tried a few mitigations and is starting to feel stuck. Escalation is the plan for the moment the mitigation does not work. It names who to call and when. The escalation path tells that person the next call to make, so the decision is already made. The times in the example are values for your team to choose, not standards.

```markdown
## Escalation path
- If the mitigation fails within 30 minutes: page the secondary on-call
- If the secondary on-call cannot resolve within 1 hour: declare SEV-2; page the IC
- If the IC cannot resolve within 2 hours: declare SEV-1; page the VP Engineering
```

Agree on these times with your team before the first incident, not during it. A time agreed in the middle of a crisis tends to be either too short or too long, because the person deciding is already under pressure.

#### 1.7 Post-mortem template

Picture the morning after a bad night, when the team sits down to ask what happened. The post-mortem template lists the questions you answer after the incident. Its purpose is learning, not blame. Each answer should lead to a change in the alert, the code or the hardware. A post-mortem that ends with no change has recorded the incident without learning from it.

```markdown
## Post-mortem template
- What was the alert?
- What was the root cause?
- What was the impact (downtime, customer-facing)?
- What was the mitigation?
- What is the prevention (alert tuning, code change, hardware change)?
```

Fill in the prevention question before you close the incident ticket. That is where the learning happens. A ticket closed without a prevention answer will probably come back under a different name.

### 2. The escalation policy

Picture an on-call engineer who is not sure whether to wake the IC. An escalation policy is the written rule that says when a problem has grown too big for one person. This section covers the triggers, the contacts and the message that goes with each escalation.

#### 2.1 The escalation triggers

Picture a mitigation that has been failing for an hour. The on-call engineer has to decide whether to call for help now. Clear triggers remove that guesswork, because the decision was made in daylight, before the pressure arrived. A trigger is a condition that, once true, means the next person must be paged.

The text names four kinds of trigger: an SLO breach, a failed mitigation, several incidents at once and a customer escalation. The table gives example rules for three of them. It has no row for an SLO breach, so add one before you rely on the policy. An SLO breach is a service level objective being missed. It should page someone even when the mitigation has not yet had time to fail.

| Trigger | Escalation level |
|---|---|
| Mitigation fails within 30 minutes | Page secondary on-call |
| Mitigation fails within 1 hour | Declare SEV-2; page IC |
| Mitigation fails within 2 hours | Declare SEV-1; page VP Engineering |
| Customer escalates | Declare SEV-1 regardless of impact |
| Multiple incidents at once | Declare SEV-1; declare IC |

The times in the table are example values. Your team should set them based on its own service levels. Read the table from the top down, because the rows are ordered by time. Each row is a later and more serious step than the one above it.

#### 2.2 The escalation contacts

Picture a page that reaches the secondary on-call and then stops, because nobody knows who sits above that level. The contacts are the people who receive an escalation, from the secondary on-call up to the CEO. Each level has its own paging schedule and an agreed response time. A paging schedule is the list of who is on duty at that level for each period. The YAML below is an example, so replace the schedule names with your own.

```yaml
# code/part17/escalation_contacts.yaml
escalation:
  - level: 1
    contact: secondary-oncall
    pagerduty_schedule: secondary-oncall-rotation
    response_time: 15 minutes
  - level: 2
    contact: incident-commander
    pagerduty_schedule: ic-rotation
    response_time: 30 minutes
  - level: 3
    contact: vp-engineering
    pagerduty_schedule: vp-engineering-rotation
    response_time: 1 hour
  - level: 4
    contact: ceo
    pagerduty_schedule: executive-rotation
    response_time: 2 hours
```

Read the file as a ladder with four rungs. Each rung names a person or a role, the schedule that finds that person, and how long the page may wait for an answer. A missing schedule name is the most common reason an escalation stalls, so test each one before you rely on it. PagerDuty is the paging service that these schedule names refer to.

#### 2.3 The escalation communication

Picture the IC reading the message on a phone in a taxi. A good escalation message lets the next person act without asking questions. It states the severity, the impact, what you already tried and what you need from the reader. If the message is clear, the IC can decide in a minute. The numbers in the example message are illustrative.

```markdown
## Escalation: GPU Memory Pressure on churn-model

**Severity:** SEV-2 (degraded inference latency)
**Impact:** 30% of inference requests are affected; p99 latency is 800ms vs. SLO of 300ms
**Mitigation attempted:** Reduced batch size; enabled gradient checkpointing; still failing
**Asking for:** IC to take over; secondary on-call is engaged
**ETA:** 1 hour for IC to take over
```

Before you send a message like this, check that someone who has not seen the alert could understand it. If the reader would have to ask what churn-model is, add a short line that explains it. The message is the handoff. A handoff that needs a follow-up question has not finished its job.

### 3. The on-call rotation

Picture one engineer who has carried the pager every week for a whole quarter. A rotation spreads the pager across the team, so no single person carries it forever. This section covers the schedule, the handover that passes context between people, and the duties of the person on call.

#### 3.1 The rotation schedule

Picture a team where nobody knows who is on call until the phone rings. A rotation answers one question for every week: who gets paged? That team loses time on every page while people ask around. Publish the schedule early, so people can plan around it. The YAML below alternates a primary and a secondary each week. A weekly cadence is only an example. A larger or smaller team may choose a different length.

```yaml
# code/part17/oncall_rotation.yaml
rotation:
  - week: 2024-04-01
    primary: alice
    secondary: bob
  - week: 2024-04-08
    primary: bob
    secondary: carol
  - week: 2024-04-15
    primary: carol
    secondary: alice
```

Read the schedule as a loop. Each person takes the primary role once in the cycle, and the secondary role rotates in the same way. The pattern is easy to read at a glance, which matters on the first morning of a new week.

#### 3.2 The handover process

Picture a new primary who sees a quiet dashboard and assumes the week is calm, when a SEV-3 has been running in the background for days. A handover moves the context from the outgoing engineer to the incoming one. Without it, the new on-call may not know that an incident is still open. Write the handover in a template, so nothing gets skipped.

```markdown
# On-call Handover: 2024-04-08

## Outgoing on-call
Alice (primary, last week)

## Incoming on-call
Bob (primary, this week); Carol (secondary)

## Current state
- Cluster is healthy
- SLO compliance is 99.99% (above the 99.9% target)
- Error budget remaining is 38 minutes (down from 43.2 minutes)

## Open incidents
- INC-2024-04-07-002: churn-model inference latency degraded (SEV-3; ongoing; monitoring)

## Upcoming changes
- 2024-04-09 14:00 UTC: GPU driver upgrade (CR-2024-04-09)
- 2024-04-10 02:00 UTC: Kubernetes version upgrade (CR-2024-04-10)

## Notes
- Watch the memory pressure on the H100 nodes; the workload is at 85% utilisation
- The on-call training is scheduled for 2024-04-15
```

The numbers in this example are illustrative. Check them against your own error budget before you copy the template. The two figures in it agree. A 30-day month has 43,200 minutes, so 5.2 minutes of downtime is about 0.012 percent, which gives 99.988 percent, shown here as 99.99. A handover that reports a figure nobody can recompute is a handover nobody can trust, so do the arithmetic once by hand.

Notice that the template gives open incidents and upcoming changes their own headings. Those are the two things a handover most often forgets. The template makes the outgoing engineer write them down, and it makes the incoming engineer read them.

#### 3.3 The on-call responsibilities

Picture a new engineer on the first shift, asking what to do before the first page arrives. The on-call engineer has duties before, during and after the shift. The table lists them phase by phase. Think of the three phases as preparation, response and cleanup. Skipping any one of them leaves the next person to pay for it. The five-minute response time in the table is an example value, so agree on your own with the team.

| Phase | Responsibility |
|---|---|
| Before | Review the runbooks, review the open incidents, review the upcoming changes |
| During | Respond to pages within 5 minutes, follow the runbook, escalate when needed |
| After | Write the post-mortem, update the runbook, hand over to the next on-call |

Read the table before your first shift. Then confirm with the team that the response time it names is one everyone can meet. A response time that looks good on paper but nobody can keep will teach people to ignore the page.

### 4. Maintaining the runbooks

Picture a runbook that still names a metric renamed in the last upgrade. A runbook is only as good as its last update. Over time the cluster changes, metrics get renamed and commands drift. This section covers how to review, update and check runbooks on a schedule.

#### 4.1 The review cycle

Picture a runbook that still tells the engineer to look at a metric renamed in the last upgrade. A runbook nobody reviews slowly drifts away from the system it describes. The engineer finds nothing and loses time. A review finds runbooks that are stale, missing or out of date with new failure modes. The example below uses a 90-day staleness threshold. That is a value you should set for your own team. Run the review yourself once before you rely on it.

```bash
# Review the runbooks
python code/part17/runbook_review.py \
  --staleness-threshold-days 90
# expected: a list of stale runbooks; a list of missing runbooks; a list of new runbooks
```

The review produces three lists. Stale runbooks are the ones nobody has touched in a long time. Missing runbooks are alerts with no page to point to. New runbooks are pages that have appeared since the last review. Each list needs an owner who decides what happens next.

#### 4.2 The update process

Picture the week after an incident, when the details have already started to fade. Update the runbook right after an incident, while the details are still fresh. The update adds the new failure mode and the mitigation that worked. Waiting a month means the next engineer gets a vaguer version of the lesson, or none at all.

```bash
# Update the runbook after the incident
python code/part17/runbook_update.py \
  --runbook-url https://wiki.example.com/runbooks/gpu-memory-pressure \
  --incident-id INC-2024-03-15-001 \
  --new-mitigation "Reduce batch size to 1; enable gradient checkpointing"
```

The runbook lives in Git. Git is the version-control system that keeps every change with its author and its reason. The update script writes a commit, and a reviewer checks it in a pull request. Every change to the runbook therefore has an owner and a record. You can always see when a step was added and who approved it.

#### 4.3 The freshness check

Picture a pull request that changes the alert but leaves the runbook untouched for a year. The freshness check turns the review rule into an automatic test. It checks the age of each runbook and fails when a runbook has not changed within the threshold. A stale runbook fails CI before anyone relies on it. CI is the automated testing that runs on every change.

```bash
# Check the runbook freshness
python code/part17/runbook_freshness.py \
  --staleness-threshold-days 90
# expected: a list of stale runbooks; an exit code that fails the CI if any runbook is stale
```

Add this check to CI first. That way, staleness is caught during a normal change, not in the middle of an incident. A check that runs only when someone remembers it will be forgotten in the first busy month.

### 5. How it fails

Ten on-call failures come back again and again. Each one shows up first as a stressful moment on a night shift. Each entry below describes what the on-call sees, the likely cause and the fix you can apply.

#### 5.1 "The runbook is missing"

The on-call gets paged, opens the runbook link and finds nothing there. This is the worst kind of empty page, because the engineer was counting on it. The likely cause is that nobody wrote a runbook for this alert, or that the link points to the wrong place. Create the runbook, check the link, and make a runbook part of creating every new alert.

#### 5.2 "The runbook is out of date"

The engineer follows the runbook, but its mitigation no longer works, and the incident escalates. The engineer did exactly what the page said, which makes the failure feel personal. The runbook was probably not updated after the last incident, or the fix has changed since then. Update the runbook, automate the freshness check, and review every runbook each quarter.

#### 5.3 "The on-call does not know the rotation"

The on-call is paged but does not know that the rotation has moved to them, so they have little context. The phone rings, and the person answering has to ask which system is involved. Usually the rotation was never published, or nobody told the engineer. Publish the rotation in advance, notify the on-call early, and enforce it in PagerDuty.

#### 5.4 "The handover is missing"

The rotation changes hands, and the new engineer has no idea what is still open. A change or a fragile system that was flagged last week becomes a surprise. The handover was skipped, was never written down, or nobody checked it. Schedule the handover, use a written template, and tie the template to the runbook.

#### 5.5 "The escalation is not clear"

The engineer needs to escalate but does not know whom to call or when. The policy is probably not written down, the contacts are out of date, or the triggers are vague. Write the policy down, check the contacts, and state the triggers in the runbook itself.

#### 5.6 "The on-call is overwhelmed"

The on-call is paged 50 times in one week and cannot keep up. Too many alerts bury the ones that matter and wear the engineers down. The Production Kubernetes book, in chapter 9, makes the same warning. Excessive critical alerts burn out on-call engineers and drown out real events. Tune the alert routing, improve the runbooks and add on-call staff. Put the on-call load on the agenda of your quarterly review.

#### 5.7 "The escalation table has no row for an SLO breach"

An SLO is missed for an hour, but nothing pages the next person, because the policy only handles failed mitigations and customer escalations. The likely cause is that the policy was written around the mitigation clock and never checked against the other triggers. The fix is to add a row for SLO breach to the trigger table, and to test that the row reaches the right person.

#### 5.8 "The always-firing alert is missing"

The alerting pipeline breaks overnight. No pages arrive, so the on-call assumes the platform is healthy. The likely cause is that nothing checks whether the alerting path still works. The fix is a dead man's switch, which is an alert that always fires under normal conditions. When it goes quiet, it pages someone. A quiet week then means healthy systems, because the switch is still ringing.

#### 5.9 "The post-mortem closes without a prevention answer"

The incident ticket is closed. The post-mortem lists what happened but not what will change. The symptom is the same incident returning a few months later under a new name. The likely cause is that the prevention question is optional in the template. The fix is to make the prevention answer a required field, and to close the ticket only after that field is filled.

#### 5.10 "A runbook change skips review"

Someone edits a runbook directly in the wiki during a busy shift. The change is wrong, and nobody else sees it before the next page. The likely cause is that the runbook is not kept in Git with a review step. The fix is to keep runbooks in Git, require a pull request for each change, and let a reviewer check the content before it goes live.

### Checkpoint questions

<details><summary>1. A page arrives and the runbook link opens an empty page. What likely happened, and what do you change?</summary>

Nobody wrote a runbook for this alert, or the link points to the wrong place. Create the runbook and check the link. Then make a runbook part of creating every new alert, so the gap cannot return.

</details>

<details><summary>2. The engineer follows the runbook exactly, but the mitigation no longer works and the incident escalates. What was the cause?</summary>

The runbook was probably not updated after the last incident, or the fix has changed since. Update it, automate the freshness check, and review every runbook each quarter. Updates should happen right after an incident, while the details are fresh.

</details>

<details><summary>3. A new primary on-call starts a shift and does not know a SEV-3 is still open. What process was skipped?</summary>

The handover. A handover moves context from the outgoing engineer to the incoming one, including current state, open incidents and upcoming changes. Schedule it, use a written template, and tie the template to the runbook.

</details>

<details><summary>4. A mitigation on churn-model has failed for an hour. What does the example policy tell you to do, and what goes in the message?</summary>

Declare SEV-2 and page the IC. The message states the severity, the impact, what you already tried and what you need from the reader. The example reads 30 percent of requests affected and p99 at 800 ms against an SLO of 300 ms.

</details>

<details><summary>5. A customer escalates directly, and the technical impact looks small. What severity does the example table assign?</summary>

SEV-1, regardless of impact. The table says a customer escalation declares SEV-1 no matter how the metrics look. Several incidents at once also declare SEV-1 and an IC.

</details>

<details><summary>6. The on-call has been paged 50 times in one week and cannot keep up. What does the chapter say is happening, and what do you do?</summary>

Too many alerts bury the ones that matter and wear the engineers down. The Production Kubernetes book, in chapter 9, makes the same warning about burnout. Tune the alert routing, improve the runbooks, add on-call staff, and put the load on the quarterly review agenda.

</details>

<details><summary>7. Why do diagnostic steps come before mitigation steps?</summary>

They confirm the alert is real before anyone changes anything. Restarting a healthy workload because of a false alarm costs far more than a few minutes of checking. Each step also narrows the cause before you touch the workload.

</details>

<details><summary>8. Why should the symptoms section describe what users see rather than what metrics show?</summary>

An alert can be real while users are fine, and the reverse can also happen. A symptom list written in user terms helps the engineer judge urgency and explain the impact. The engineer can also confirm each symptom in a minute.

</details>

<details><summary>9. Why does the example mitigation list put draining the node last?</summary>

The list runs from the smallest change to the largest. Draining a node moves every workload on it, so it is the final option. Smaller steps, such as reducing the batch size or enabling gradient checkpointing, come first.

</details>

<details><summary>10. Why add a runbook freshness check to CI?</summary>

It fails when a runbook has not changed within the threshold, such as 90 days. A stale runbook is then caught during a normal change instead of in the middle of an incident. The check turns the review rule into an automatic test.

</details>

<details><summary>11. A week goes by with no pages at all, and the on-call assumes the platform is healthy. Is that silence good news, and what alert would tell you whether the alerting path still works?</summary>

Not necessarily, because a broken alerting system looks the same as a quiet, healthy one. A dead man's switch is an alert that fires on a schedule. When it stops firing, the on-call hears that metrics or alerting have failed. PagerDuty offers an integration for this, called Dead Man's Snitch.

</details>

<details><summary>12. Would you keep a weekly rotation or choose another length, and what do you give up?</summary>

A weekly rotation is only an example. A larger or smaller team may choose a different length. Whatever you pick, publish it early and require a thorough handover. Short shifts mean more handovers, and long shifts mean more load on each person.

</details>

<details><summary>13. A new alert is ready but has no runbook. Do you start paging on it or wait, and what do you give up?</summary>

Wait until a runbook exists. Before adding someone to the rotation, every alert they receive needs a runbook. If you cannot explain the alert in one paragraph, it is probably not ready to page anyone. You give up early coverage for a page that someone can act on.

</details>

<details><summary>14. Do you escalate to the secondary on-call early or try longer alone, and what are the costs?</summary>

The example policy pages the secondary after 30 minutes of failed mitigation and the IC after 1 hour. Escalating early costs other people's time. Waiting risks a growing incident. The chapter asks you to agree the times with your team before the first incident.

</details>

<details><summary>15. Should every runbook change go straight into the wiki or through Git with review, and what do you give up?</summary>

The chapter keeps runbooks in Git. The update script writes a commit, and a reviewer checks the pull request. You give up the speed of editing a wiki page, but every change gets an owner and a record.

</details>

<details><summary>16. A handover starts with an error budget of 43.2 minutes and ends with 38 minutes left. How much was used?</summary>

The budget used is 43.2 minus 38, which is 5.2 minutes. This matches a month where the target is 99.9 percent. The remaining budget is therefore about 88 percent of the original.

</details>

<details><summary>17. The same handover reports 99.99 percent compliance and 38 minutes left. Do the two figures agree?</summary>

Yes. A 30-day month has 43,200 minutes, and 43.2 minutes is 0.1 percent of it. Using 5.2 minutes of budget is about 0.012 percent downtime, so compliance is about 99.988 percent, which rounds to 99.99.

</details>

<details><summary>18. The alert for page frequency fires above 30 pages per week and the escalation alert above 10 percent of pages. With 50 pages, how many escalations trip the second alert?</summary>

The page count is 50, which is more than 30, so that alert fires. Ten percent of 50 is 5. More than 5 escalations trips the escalation alert.

</details>

<details><summary>19. The GPU memory alert fires. What do you check first, second, third, and fourth?</summary>

First run nvidia-smi inside the pod to verify HBM utilisation. Second check the pod's memory with kubectl top. Third search the logs for CUDA OOM. Fourth look at the DCGM framebuffer metric. Each step narrows the cause before you change anything.

</details>

<details><summary>20. An incident is mitigated. What do you do after, in order?</summary>

First write the post-mortem and fill in the prevention question before closing the ticket. Second update the runbook with the new mitigation. Third hand over to the next on-call with the open items.

</details>

## Part 4. Failure modes and detection

### Basics before you start

In simple words, a failure mode is a specific way that a system stops meeting its goal. A detection signal is the metric or log line that shows the failure is happening. Good detection means you see the failure before a customer does.

Some terms come up again and again in this part.

- Failure domain. A group of parts that can fail together, such as one node, one rack or one region.
- ECC memory. Error-correcting code memory. It can fix a single-bit error. It cannot fix a double-bit error, so the error is uncorrectable.
- Xid error. An error code that the NVIDIA GPU driver writes when the GPU hits a problem.
- NCCL. The NVIDIA Collective Communications Library, which moves data between GPUs.
- Rank. One process in a distributed training job, usually one for each GPU.
- Collective. A step where all the ranks exchange data together. One slow or missing rank holds up all of them.
- CVE. A public record of a known security weakness in a piece of software.
- Admission controller. A Kubernetes check that accepts or refuses a pod before it starts.
- OOMKilled. A status that means the kernel stopped a container because it used more memory than its limit.

A tiny example: a pod shows the reason OOMKilled. That names a host memory limit that was crossed. It does not, by itself, prove that the GPU ran out of memory.

### The six failure families

Picture a GPU node that starts logging memory errors late at night, while a training job is still running on it. Nobody has written down what those errors mean, so the on-call engineer has to start from nothing. A failure mode is a specific way the cluster stops meeting its objectives. The goal of this part is to name each one before it happens. Then the response is already written down when the page arrives.

Each family below is a short entry. It gives the symptom you see first, the signal that detects the failure and the first action to take. The diagram shows where each family is caught.

```mermaid
flowchart LR
    subgraph Categories["Six failure categories"]
        HW[GPU hardware<br/>ECC, Xid, thermal]
        NET[Network<br/>NCCL, RDMA, partition]
        STO[Storage<br/>object store, disk]
        SCH[Scheduler<br/>OOMKilled, image pull]
        IMG[Container image<br/>signature, CVE]
        SVC[Model serving<br/>OOM, quality]
    end

    subgraph Detection["Detection layer"]
        DCGM[DCGM exporter<br/>GPU metrics]
        PROM[Prometheus<br/>SLI metrics]
        LOGS[Loki<br/>log patterns]
        ALERT[Alertmanager<br/>inhibit rules]
    end

    subgraph Response["Response layer"]
        RB[Runbook]
        IC[Incident Commander]
        DR[Disaster recovery]
    end

    HW --> DCGM
    NET --> DCGM
    STO --> PROM
    SCH --> PROM
    IMG --> LOGS
    SVC --> DCGM

    DCGM --> ALERT
    PROM --> ALERT
    LOGS --> ALERT
    ALERT --> RB
    RB --> IC
    IC --> DR
```

### 1. Network failures

#### 1.1 The network failure catalogue

Picture a training run across many nodes, where one switch uplink fails and half the ranks stop hearing from the other half. Network problems hit distributed training hard, because every GPU depends on its neighbours. When one link slows or drops, every rank that waits on it slows as well. In the same Meta record, network switches and cables caused 35 of the 419 interruptions, which is 8.4 percent. The table lists the network failures this chapter covers. Start from the symptom column.

| Failure mode | Symptom | Detect | First action |
|---|---|---|---|
| NCCL timeout | Training step hangs | PyTorch watchdog line "Watchdog caught collective operation timeout" in the rank logs | Find the first rank that logged an error |
| NCCL error | Training step fails | `NCCL WARN` lines in the rank logs, with `NCCL_DEBUG=WARN` | Read the first error, not the last |
| InfiniBand or RoCE port errors | Slow collectives | Port error counters from the fabric manager or the node exporter InfiniBand collector | Compare both ends of the link, replace the cable or transceiver |
| Network partition | Multi-node training fails | Probe failures between node groups, for example `probe_success == 0` from the blackbox exporter | Locate the failed switch or uplink |
| DNS failure | Service discovery fails | CoreDNS `SERVFAIL` or `NXDOMAIN` response rates | Check the CoreDNS pods and upstream resolver |
| Load balancer or ingress failure | External traffic not routed | 5xx rate spike at the gateway | Check the controller and backend health |
| Mesh mTLS failure | Handshake errors between services | Proxy logs and the mesh's handshake failure counters | Check certificate expiry first |

#### 1.2 The network partition

Picture a multi-node training job where the ranks in one rack suddenly stop hearing from the ranks in another rack. A network partition splits the cluster into two halves that cannot reach each other. Multi-node training stops, because the ranks on one side wait for peers they can no longer reach. The detection signal is a failed ping between nodes, and the alert is critical. A partition looks the same as a dead host from one side. You need a second viewpoint before you decide which one you have.

One quick check is an Ansible ping across all hosts. Ansible is a tool that connects to many machines and runs a simple command on each one. A host that does not answer is either on the other side of the split or simply down. You need to tell those cases apart. Run the check from a host on each side of the suspected split. If the set of unreachable hosts changes with the viewpoint, you have a partition. If the same host is unreachable from everywhere, that host is probably down. Run it from a host you trust.

```bash
# Check which hosts this machine can reach. Run it from a host on each side of the suspected split.
ansible all -m ping
# expected: the set of unreachable hosts differs depending on where you run it
```

A GPU that shows much lower utilisation than its peers may have dropped out of the NCCL group. Look in the logs for the line `WARN NCCL_COMM_FAILURE`. That line is easy to overlook, so set `NCCL_DEBUG=WARN` to make silent errors visible. The setting is cheap to leave on, and it is the first place to look after an unexplained slowdown.

When the ping fails, alert, investigate the fabric, restart the affected workloads and drain the affected nodes. Work in that order, and write down what you found at each step. The record helps the next on-call engineer who meets the same symptom.

### 2. Storage failures

#### 2.1 The storage failure catalogue

Picture a training job that reads its data from object storage and suddenly starts waiting at every batch. Storage failures either stop a job from starting or slow it down while it runs. Training reads its data from object storage or a shared filesystem, so an outage there starves the GPUs. Object storage is a service that keeps files as objects in buckets. A client library is the code your job uses to talk to that service. A read error and a slow read need different alerts, which is why the table separates them. The object storage metric names in this section are illustrative, because every client library names its counters differently.

Read the table with the running job in mind. A read that fails stops the job at once. A read that is slow lets the job limp along with idle GPUs. The two need different responses, so ask first whether the job is failing or only slowing down.

| Failure mode | Symptom | Detect | First action |
|---|---|---|---|
| Object storage 5xx | Training cannot read data | Your object store client's error counter by status class (the metric name depends on the client) | Switch to a replica region if you have one |
| Object storage 4xx | Reads fail for one job | Same counter, 4xx class, plus the 403 in the job log | Check the job's credentials and bucket policy |
| Object storage latency | Training is slow, GPUs wait | p99 of the client's request duration | Check regional status, then the egress path |
| Shared filesystem failure | Mounts hang, reads fail | Mount errors in the kernel log, stalled processes in D state | Check the filesystem servers, then remount |
| Local disk full | Pods evicted or fail to start | `node_filesystem_avail_bytes` below 10 percent of size | Find the writer, clean up, resize |
| Disk I/O error | Slow or failing writes | `I/O error` lines in the kernel log, SMART status | Drain the node and replace the disk |
| PVC not bound | Pod stays Pending | `kube_persistentvolumeclaim_status_phase{phase="Pending"} == 1` | Check the storage class and provisioner events |

#### 2.2 The object storage 5xx

Picture a data loader that asks the object store for the next batch and gets an error back instead of the bytes it wanted. A 5xx error means the object storage service failed to answer. In HTTP, a 5xx status code means the server failed. A 4xx code means the request itself was wrong. The training job asks for the next batch and gets an error back. The detection signal is the `s3_errors_total` metric. The query below counts the 5xx rate over five minutes.

```promql
# The S3 5xx rate
sum(rate(s3_errors_total{status=~"5.."}[5m]))

# Alert: 5xx rate > 0
sum(rate(s3_errors_total{status=~"5.."}[5m])) > 0
```

The alert in that example fires on any 5xx at all. That is a deliberately sensitive starting point, so tune the threshold to the normal error rate of your traffic. A small background rate of errors is normal for a busy service. An alert that fires on it every hour teaches people to ignore it. When the outage lasts, switch to a backup region if you have one. If you do not, wait for the service to recover while the job holds its state.

#### 2.3 The local disk full

Picture a node whose disk fills overnight, because a container writes logs without any limit. A full disk stops a workload in an ordinary way. Logs, caches and checkpoints all grow on the node's disk. Once the disk fills, new work cannot start. A checkpoint is a saved copy of the model's state, written so that a job can resume after a failure. The detection signal is the `node_filesystem_avail_bytes` metric, which tells you how much space is left.

```promql
# The available disk space per node
node_filesystem_avail_bytes{mountpoint="/"}

# Alert: disk space < 10%
node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"} < 0.1
```

The example alert fires below 10 percent free space, which is a starting point. A node that writes large checkpoints may need more margin, because one big write can use up the rest of the disk in a single step. When the alert fires, find the workload that is filling the disk. Check the largest directories first, so you clean up the right thing. Then clean up its logs, resize the disk, and drain the node only if you cannot free enough space safely.

### 3. How it fails

Picture an on-call engineer who opens the catalogue during a page and finds that the failure is not listed. Ten patterns come back again and again when the catalogue or its alerts stop helping. Each pattern below describes what you see, what usually causes it and what to do about it.

#### 3.1 "The on-call cannot find the failure mode in the catalogue"

The on-call engineer is paged and searches the catalogue. The failure mode is not there, so the engineer starts debugging from scratch. The minutes add up while the users wait.

The cause is an incomplete catalogue. Either the team never wrote this failure mode down, or the discovery step missed it. Both are common when a team moves quickly.

After the post-mortem, add the failure mode. Give it a detection signal, an alert and a runbook, so the next on-call engineer finds it. When you write the entry, use the words an on-call engineer would search for, not the words the vendor uses.

#### 3.2 "The detection signal is wrong"

The alert fires on every small variation in the metric. The on-call engineer starts ignoring it, and then the real failure slips past without a response.

The signal is too sensitive, the threshold is too low or the alert is misconfigured. Any of the three produces the same flood of noise.

Tune the signal, raise the threshold, add hysteresis and measure the alert's precision and recall. Hysteresis means the condition has to hold for a while before the alert fires, and has to clear for a while before it resolves. Brief wobbles then do not page anyone. Precision is the share of alerts that were real. Recall is the share of real failures the alert caught. Too many critical alerts burn out on-call engineers and let false positives hide real events. Tune each alert until it is worth a page.

#### 3.3 "The runbook is missing the recovery step"

The on-call engineer follows the runbook step by step. The recovery step fails, and the incident escalates while the engineer is still at the keyboard.

The runbook was not updated after the last incident, so the recovery step has since changed. A runbook is only as good as its last review.

Update the runbook after every incident, review it quarterly and automate a freshness check. Before you trust a runbook during an incident, check when someone last changed it. An old date is a reason to ask the team, not a reason to skip the check.

#### 3.4 "The failure mode cascades"

A GPU fails. The failure spreads to its node. The node failure spreads to the cluster, and the cluster SLO is breached.

Failure isolation is missing, so the failure travels along the dependency chain. Each link passes the problem to the next one, much like a row of dominoes.

Drain the node when its GPU fails. Add circuit breakers, so a workload stops calling a failing service. A circuit breaker is a switch that cuts calls to a service that keeps failing. It closes again once the service recovers. Add bulkheads, so one team's failure does not reach another team. A bulkhead is a wall between groups of resources, so trouble stays in one compartment. Anti-affinity rules spread pods across failure domains, which limits the damage from one disturbance. They cannot remove the disturbance itself.

#### 3.5 "The alert is inhibited at the wrong moment"

A less important alert hides a critical one. The on-call engineer never sees the critical alert, and the first sign of trouble is a customer complaint.

The inhibit rule is too broad, or it matches the wrong alerts. An inhibit rule tells Alertmanager to mute one alert while another is firing. That is useful, and it becomes dangerous when the match is loose. Alertmanager is the component that routes alerts to people.

Review the inhibit rules, and check that each one matches only the alerts it should. If you cannot explain why an alert was hidden, read the inhibit rules first. Add an integration test that fires both alerts and checks which one reaches the on-call engineer. Also keep an alert that always fires under normal conditions and pages when it goes quiet. That alert tells you when the alerting path itself has failed.

#### 3.6 "The catalogue is stale"

The catalogue links to runbooks that are gone, metrics that no longer exist and vendors that have changed. The on-call engineer trusts the page and loses time to each dead link.

Nobody updated the catalogue after the last incident, and nobody reviewed it on schedule. The gap between the catalogue and the cluster grows quietly.

Update the catalogue after every incident, review it quarterly and automate the freshness check. A freshness check is a small script or CI step that flags entries whose last update is too old.

#### 3.7 "The network partition is mistaken for a dead host"

A multi-node job fails. The team restarts the node that looks unreachable, and the job still fails, because the real problem is a split between two halves of the cluster. The symptom is a restart that changes nothing. The likely cause is that the check was run from one side only. The fix is the two-viewpoint check earlier in this part. Run the Ansible ping from each side of the split, and compare the lists of unreachable hosts before you restart anything.

#### 3.8 "The NCCL timeout is blamed on the network"

The training step hangs, and the watchdog reports a collective timeout. The network team says the fabric looks fine. The likely cause is a crashed rank on another GPU. The other ranks then wait for a peer that will never answer, so the crash looks like a network timeout. The fix is to find the first rank that logged an error, search the logs for `WARN NCCL_COMM_FAILURE`, and set `NCCL_DEBUG=WARN` so that silent errors show. If every rank is healthy, then investigate the network.

#### 3.9 "The local disk fills overnight"

Pods are evicted in the morning, and the node shows no free space. The symptom is a disk alert that fired hours earlier, which nobody answered. The likely cause is a container that writes logs or checkpoints without any limit. The fix is to find the writer, check the largest directories first, clean up the logs, and resize the disk. Drain the node only when you cannot free enough space safely.

#### 3.10 "Object storage errors are treated as slow reads"

The job is failing with read errors, but the on-call treats it as a slowdown and waits. The symptom is a job that stops, while the dashboard shows only a latency rise. The likely cause is that the 5xx and latency signals were not separated. The fix is to ask first whether the job is failing or only slowing down. A failing read calls for a backup region or a credentials check. A slow read calls for a check of the regional status and the egress path.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. A training step hangs and the logs show an NCCL timeout. The network team says the fabric looks fine. What do you check before blaming the network?</summary>

Check the peer ranks. When one GPU rank hits an error, the other ranks can hang waiting for it, so a crashed rank looks like a network timeout. Search the logs for `WARN NCCL_COMM_FAILURE`, and set `NCCL_DEBUG=WARN` so silent errors show. If every rank is healthy, investigate the network.

</details>

<details><summary>2. A GPU's single-bit ECC error rate climbs, and two hours later the first double-bit error appears. What do you do?</summary>

A double-bit error cannot be corrected, so the GPU may be corrupting data. Cordon and drain the node, flag the outputs of jobs that ran there, and replace the GPU. The rising single-bit rate was the earlier warning. That is why the ECC alert watches the week-over-week growth in single-bit errors.

</details>

<details><summary>3. A multi-node job fails, and a ping between two nodes fails. How do you tell a network partition from a dead host?</summary>

Run `ansible all -m ping` from a host on each side of the suspected split. In a partition, the set of unreachable hosts differs depending on where you run the check. A host that is simply down is unreachable from everywhere. Run it from a host you trust.

</details>

<details><summary>4. A churn model returns answers all day, no errors appear in the logs, and `model_quality_score` has fallen below 0.85. What do you do?</summary>

This is a quality regression, which error logs cannot show. Retrain with recent data and check the drift detector. If the retrain does not recover the score, roll back to the previous model version. The 0.85 is an example, so set your own from the score the model had when it was approved.

</details>

<details><summary>5. A pod is killed with the reason `OOMKilled`. Does that prove the GPU ran out of memory?</summary>

No. `OOMKilled` means the container exceeded its host memory limit and the kernel killed it, usually with exit code 137. A GPU out-of-memory error is raised by the CUDA runtime inside the application, and it shows in the application log. Check the host memory limit, the dataloader and the pinned-buffer use. Do not raise the container limit to fix a CUDA error.

</details>

<details><summary>6. A pod will not start and the events show "Failed to verify signature". What do you do and what must you never do?</summary>

Alert on any mismatch, investigate the signing pipeline, and rotate the signing key if you think it was exposed. Confirm the exact event text in your own cluster first. Never bypass the admission controller to get the pod running, because refusing the pod is the behaviour you want.

</details>

<details><summary>7. Why does one crashed rank stall the whole training job, and what does the timeout setting change?</summary>

Every GPU waits on each collective, so one missing rank blocks them all. The timeout is set on the process group, here 10 minutes, and PyTorch ignores an `NCCL_TIMEOUT` environment variable. With async error handling on, the job aborts after the timeout instead of hanging forever.

</details>

<details><summary>8. Why does a GPU hang go unnoticed until the job stalls?</summary>

Nothing crashes. The workload still runs, kernels sit in the queue, and the GPU makes no progress. The check needs two signals, one from the GPU and one from the job. Utilisation stays high while the step counter stays flat for several step times. The SM clock alone cannot show a hang. Timeouts around calls make a hang fail fast.

</details>

<details><summary>9. Why must image scans repeat on a schedule?</summary>

An image that passed its scan at pull time can gain new CVEs later, because new vulnerabilities are found after the image was built. A single scan at pull time cannot catch those. Run Trivy on every image in CI, repeat the scans, alert on HIGH severity or above, and rebuild on an updated base image.

</details>

<details><summary>10. Why does a GPU failure turn into a cluster SLO breach, and what stops it?</summary>

Without failure isolation, the failure travels along the dependency chain from the GPU to the node and then to the cluster. Drain the node when its GPU fails. Add circuit breakers, so workloads stop calling a failing service, and add bulkheads between teams. Anti-affinity limits the damage but cannot remove the disturbance.

</details>

<details><summary>11. Why is a model quality regression the hardest serving failure to detect?</summary>

The request succeeds and the model returns an answer, so nothing appears in the error logs. The detection signal has to measure quality itself. That is the `model_quality_score` metric. Without that metric, the failure is invisible.

</details>

<details><summary>12. An alert fires on every small variation and the on-call ignores it. How far do you loosen it, and what do you give up?</summary>

Tune the signal, raise the threshold and add hysteresis. Then measure the alert's precision and recall. You give up some sensitivity, so a real failure could fire later. That is acceptable when too many alerts hide real events. Tune each alert until it is worth a page.

</details>

<details><summary>13. A GPU hang returns after a restart. When do you restart, drain or replace, and what does each cost?</summary>

The suggested order is to alert, restart the workload, drain the node, and replace the GPU if the hang returns. A restart is cheap but does not fix hardware. Draining removes capacity until the repair. Replacing the GPU costs the most, but it is the only fix for a bad part.

</details>

<details><summary>14. A model server hits OOM errors. When do you use backpressure and when do you change the deployment?</summary>

Backpressure rejects new requests or reduces the batch size for a while. That gives the system room to recover during a spike. You give up some requests. The lasting fixes are to shrink the KV cache budget, move to a larger GPU, or lower the number of concurrent requests.

</details>

<details><summary>15. The disk alert fires below 10 percent free space. When would you set a higher margin, and what do you give up?</summary>

A node that writes large checkpoints may need more margin, because the disk can fill before anyone reacts. A higher margin gives earlier warning, but it fires more often and wastes usable space. The 10 percent is a starting point, so tune it to your workload.

</details>

<details><summary>16. In Meta's 54 days of Llama 3 405B pretraining, 419 interruptions were unexpected. Faulty GPUs caused 148 and HBM3 memory 72. What share is that together?</summary>

Add the counts, 148 plus 72, which is 220. Divide by 419 to get 52.5 percent, with 35.3 percent from faulty GPUs and 17.2 percent from HBM3. More than half of all unexpected interruptions came from those two causes. Network switches and cables added 35, which is 8.4 percent.

</details>

<details><summary>17. The disk alert is `node_filesystem_avail_bytes / node_filesystem_size_bytes < 0.1`. At what free space does it fire on a 2 TB disk?</summary>

The ratio is below 0.1 when free space is under 10 percent of 2 TB. Ten percent of 2,000 GB is 200 GB. So the alert fires when less than about 200 GB is free.

</details>

<details><summary>18. In the example storm, why would an alert on 100 single-bit errors per hour miss the warning?</summary>

The single-bit rate reaches only 50 per hour in the first hour, and the first double-bit error appears at two hours. The rate never reaches 100 before the double-bit page, so the fixed threshold adds nothing. Alerting on week-over-week growth of the single-bit count, as the ECC alert does, catches the climb earlier.

</details>

<details><summary>19. Pods are stuck in `ImagePullBackOff`. What do you check first, second and third?</summary>

First check the image name and tag, because that is the cheapest fix. Second check whether the registry is applying a pull rate limit, as Docker Hub does for anonymous pulls. Third configure an image pull secret if the registry requires authentication. A network timeout is the other common cause.

</details>

<details><summary>20. A real critical failure happened and the on-call never saw the alert. What do you check, in order?</summary>

First read the inhibit rules, since a less important alert may be hiding the critical one. Second check that each rule matches only the alerts it should. Third add an integration test, and add an always-firing alert that pages when it goes quiet, so a failure of the alerting path becomes visible.

</details>

## Part 5. Performance method and bottleneck trees

### Basics before you start

In simple words, performance engineering means finding the one thing that slows a workload down, and fixing that thing first. A bottleneck is the resource that limits the whole workload.

Some terms come up again and again in this part.

- Utilisation. How busy a resource is, as a share of its time or capacity.
- Saturation. Work waiting in a queue because the resource cannot keep up.
- Errors. Failure counts that a resource reports.
- USE method. A checklist that checks every resource for utilisation, saturation and errors.
- Kernel. A function that runs many threads on a GPU at once.
- FLOP. One floating-point math operation. A FLOP per second rate is written as FLOPS. TFLOPS means trillions of FLOPS.
- Arithmetic intensity. The number of FLOPs a kernel does for each byte it moves from memory.
- Roofline. A chart that compares a kernel's speed with two limits, the compute peak and the memory bandwidth.
- Ridge point. The intensity where the two limits meet. Kernels to the left wait on memory. Kernels to the right wait on arithmetic.
- Goodput. The useful work a system delivers each second, not just how busy it looks.

A tiny example: a disk shows 100 percent busy, but its queue holds no waiting requests. The disk is busy, yet it is not saturated.

### 1. The USE method

#### 1.1 The USE method in detail

Picture the page itself. It has one line in it: the workload is slow. You do not yet know whether the GPU, the disk, the network or the code is at fault, and the team is waiting for an answer. The USE method gives you a fixed set of questions, so you check every resource in the same order each time. You do not start with whatever you happen to suspect. The handbook's source for the method is *Systems Performance*.

For each resource, the method asks three questions. How busy is it? Is work waiting in a queue? Is it producing errors? Busy means the resource is doing work. Waiting means requests are lining up behind it, and that is the sign of saturation. Errors are the faults the resource reports, such as a bad memory bit or a failed I/O. The table is a checklist that names the metric to pull for each resource. Do not skip a row just because you do not suspect it. The rows you skip are often the ones that hide the problem.

A practical habit helps here. Write the three answers for each resource in a shared note, before anyone names a cause. Teams that skip this step tend to argue from memory, and memory favours the resource that was broken last week.

| Resource | Utilisation | Saturation | Errors |
|---|---|---|---|
| GPU | SM utilisation, memory utilisation | Queue depth, pending collectives | ECC errors, Xid errors |
| CPU | Utilisation per core | Run queue length, load average | Context switch rate, page faults |
| Memory | Used vs total | Page-in rate, swap activity | OOM kills, allocation failures |
| Disk I/O | IOPS utilisation, bandwidth | Queue depth, await time | I/O errors, SMART warnings |
| Network | Bandwidth utilisation | Queue depth, dropped packets | CRC errors, link flaps |
| Storage | Object store request rate | 5xx rate, latency p99 | Object lock failures, 4xx rate |

SM stands for streaming multiprocessor, which is one of the compute units inside a GPU. The bottleneck is the resource that stands out on one or more of the three questions. Fix that resource, then measure again, because a fix often exposes the next limit. A team that stops after the first fix may find the same symptom again, one layer further down the stack.

Expect the bottleneck to move. A system that is limited by storage today may be limited by the network after the storage fix. That is normal.

#### 1.2 The USE method in action

Picture the same page, now with the metrics open on the screen. The workload is slow, and each resource shows its three readings. Here is the check applied to a slow workload. Each resource gets a short line with its three readings and a verdict. The lines are example data, so read them for the pattern, not the exact values.

Notice that the check goes resource by resource. Each reading stays on the page while you decide. That habit makes the verdict easy to defend when someone asks why a resource was ruled out.

```text
USE method application:
- GPU: SM utilisation 95%, memory utilisation 60%, queue depth 0, ECC errors 0
  - Utilisation is high; saturation is low; errors are zero
  - The GPU is doing useful work; the GPU is not the bottleneck
- CPU: utilisation 30%, run queue 0, context switches 100/s
  - Utilisation is low; saturation is low; errors are zero
  - The CPU is not the bottleneck
- Memory: used 60%, page-in rate 0, OOM kills 0
  - Utilisation is moderate; saturation is low; errors are zero
  - The memory is not the bottleneck
- Disk I/O: IOPS utilisation 80%, bandwidth 60%, queue depth 50, I/O errors 0
  - Utilisation is moderate; saturation is high; errors are zero
  - The disk is saturated; the disk is the bottleneck
- Network: bandwidth 30%, queue depth 0, errors 0
  - The network is not the bottleneck
- Storage: object store 5xx 0, latency p99 200ms
  - The storage is not the bottleneck
```

The disk stands out. Its queue depth is 50, which means 50 requests are waiting at the same time. That queue is the clue. The utilisation alone looked moderate, so a glance at a single panel would have missed it. The remedy is either faster storage or fewer, larger reads. The whole check took one pass over the metrics, before anyone opened a profiler. That order of work is the point of the method.

The lesson is about order more than about disks. A team that starts with the GPU panel would have spent its time on the wrong resource. The table pointed straight at the queue.

### 2. The performance decision tree

#### 2.1 The decision tree structure

Picture the on-call engineer at a slow hour, with one question to answer before the next page arrives. The USE table asks you to check every resource. When you are under pressure, you want a shorter route to the same answer. The decision tree is that route. Each question has a yes or no answer, and each answer moves you one step closer to a likely cause.

Use the tree for speed and the table for completeness. The tree answers the question you are asked now. The table makes sure you did not skip a resource that could be the real cause.

```mermaid
flowchart TD
    A[Workload is slow] --> B{GPU utilisation > 90%?}
    B -- yes --> C{Memory utilisation > 90%?}
    B -- no --> D{CPU utilisation > 90%?}
    C -- yes --> E{Memory bound or compute bound?}
    C -- no --> F[Kernel optimisation<br/>Tensor Cores, FP8]
    E -- memory bound --> G[Memory access pattern<br/>coalescing, vectorisation]
    E -- compute bound --> H[Use Tensor Cores<br/>reduce precision]
    D -- yes --> I{CPU bound?}
    D -- no --> J{Network bound?}
    I -- yes --> K[CPU optimisation<br/>vectorisation, batching]
    I -- no --> L[Profile CPU<br/>find hot function]
    J -- yes --> M{Network congestion or failure?}
    J -- no --> N[Storage bound?]
    M -- congestion --> O[QoS, traffic shaping]
    M -- failure --> P[Investigate network]
    N -- yes --> Q[Storage optimisation<br/>batching, caching]
    N -- no --> R[Profile kernel<br/>find bottleneck]
```

The percentages in the diamonds, such as 90 percent, are example thresholds. Your team should choose its own values from its own workloads. AI Systems Performance Engineering, in chapter 16, adds one point. If GPU utilisation is lower than you expect, check GPU memory first. When memory is nearly full, the inference engine may be moving cache data to host memory or disk. The GPUs then sit idle while they wait. A rise in copy-engine activity while SM utilisation falls is a sign of that swapping. The copy engine is the part of the GPU that moves data, and it runs alongside the compute units.

Thresholds drift as the workload changes, so write the date next to each one. A threshold set during a quiet quarter can be wrong after a new model ships. The date tells the next reviewer when to look again.

#### 2.2 The decision tree in action

Suppose the training job is slow and the on-call engineer starts at the top of the tree. The walk below follows the steps the way the tree asks them. Each step records a reading and a decision, so anyone who reads the log later can see why the team went where it did.

Keep the walk short when you can. Each extra step is another reading to collect while the job is still slow, and that adds up under pressure.

```text
Decision tree application:
- Step 1: GPU utilisation > 90%? Yes -> continue to step 2; No -> go to step 5
- Step 2: Memory utilisation > 90%? No -> kernel optimisation (Tensor Cores, FP8)
- Step 5: CPU utilisation > 90%? No -> continue to step 8
- Step 8: Network bound? Yes -> check for congestion
- Step 9: Network congestion? Yes -> apply QoS
- Step 10: Network QoS applied -> training is faster
```

The walk ends at the network. The fix was QoS, which is a way of giving important traffic priority over the rest. The workload improved. The example ends in a network fix rather than a GPU change, which is the kind of result the tree is meant to reach. Without the tree, the first instinct would have been to buy more GPUs.

Notice what the example did not do. It did not add GPUs, and it did not change the model. The tree pointed at the cheapest branch that the readings supported. That discipline keeps the cost down.

### 3. How it fails

Picture a performance review where the team asks why the last slow job took so long to fix. Nine failure patterns come back again and again in performance reviews. Each one below gives the symptom you will recognise, the likely cause and the first fix to try. The numbers are illustrative, so they show the shape of each failure rather than a real measurement.

#### 3.1 "The team cannot find the bottleneck"

The workload is slow, and the team runs the USE method with care. No resource stands out, so the team has no clear next step.

The bottleneck may be a mix of resources, such as CPU and GPU together. It may sit below the alert threshold, as a CPU at 70 percent can hide an inefficient kernel. Or the limit may be the code itself, such as slow Python.

Add a check for combinations of resources to the method. Lower the thresholds for the resources you suspect, then profile the kernel and the Python code.

#### 3.2 "The decision tree is too shallow"

The tree says GPU utilisation is high, so the on-call tunes the GPU, and the job is still slow. The team spends a day on the wrong resource.

The tree may be missing a branch for network or storage. Its thresholds may be wrong for your workload. It may also miss a bottleneck that spans more than one resource.

Add the missing branches and tune the thresholds on your own data. Then replay the tree against past incidents, to see whether it would have found the cause.

#### 3.3 "The capacity planning forecast is wrong"

The forecast says 156 GPUs, but actual usage is 100 GPUs. The team over-provisioned by 56, and the purchase order is already signed.

The growth rate, the buffer or the history behind the forecast may be wrong. Any one of them is enough to push the result far from the real count.

Check the history first. Add a confidence range to the forecast, and review it every quarter.

#### 3.4 "The performance methodology is not followed"

The team tunes ad hoc, and nobody uses the USE method, the roofline or the decision tree. Each engineer has a different favourite fix.

The method is not part of the workflow, nobody has been trained on it, and nobody enforces it. A method that is optional tends to be skipped under pressure.

Train the team, add the method to the workflow, check it in code review, and automate the dashboards that support it.

#### 3.5 "Lower GPU utilisation is read without checking memory"

GPU utilisation is lower than expected, and the team tunes the compute kernels. The GPU memory is nearly full, and the copy engine is busy. The symptom is idle GPUs during a job that should be busy. The likely cause is data moving to host memory or disk because the GPU memory is full. The fix is to check GPU memory first, and relieve the memory pressure so that the cache stays on the GPU.

#### 3.6 "A busy GPU is taken as useful work"

A training job that used to finish overnight now runs past the morning. The GPU graphs look busy, so a manager suggests adding nodes. The symptom is more hardware with no gain in finished work. The likely cause is that the GPUs are busy moving redundant data. The fix is to measure goodput, which is the useful work delivered, and to run the USE method before buying capacity.

#### 3.7 "Thresholds have no date"

A threshold set last year still triggers alerts, even though the model it was set for has been replaced. The symptom is a threshold that is too loose or too tight for the current workload. The likely cause is that nobody wrote down when the threshold was set or why. The fix is to write the date next to each threshold, and to review it when the workload changes, such as after a new model ships.

#### 3.8 "Tuning continues after the bottleneck has moved"

The team fixed the storage queue, and the job got faster. The team then keeps tuning the storage path, and the job does not improve. The symptom is effort with no gain. The likely cause is that the bottleneck moved to another resource after the first fix, and nobody measured again. The fix is to measure again after each fix, and to move to the resource that now stands out.

#### 3.9 "Roofline numbers are taken from estimates"

A roofline chart shows a kernel that looks compute-bound, but the team's measured run is far below the predicted peak. The symptom is a chart that disagrees with the measured run. The likely cause is that the FLOP counts came from the profiler's formula-based estimates, not from hardware counters. The fix is to use Nsight Compute on the kernel that matters, because it measures the values directly.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. You are paged for a slow workload. Disk I/O shows 80 percent IOPS use, 60 percent bandwidth and a queue depth of 50, and every other resource looks fine. What is the bottleneck and the remedy?</summary>

The disk is the bottleneck. Its saturation is high, because 50 requests are waiting at the same time, and that queue is the clue. The remedy is either faster storage or fewer, larger reads. The whole check took one pass over the metrics, before anyone opened a profiler.

</details>

<details><summary>2. A training job that used to finish overnight now runs past the morning, the GPU graphs look busy, and a manager suggests adding nodes. What do you say?</summary>

Busy time can mislead, because a GPU can look fully busy while it moves redundant data. Measure goodput, the useful work actually delivered, and run the USE method before buying capacity. Adding nodes without finding the bottleneck is guessing, and it may pay for capacity the workload never uses.

</details>

<details><summary>3. The decision tree says GPU utilisation is high, so the on-call tunes the GPU, and the job is still slow. What went wrong?</summary>

The tree may be missing a branch for network or storage. Its thresholds may be wrong for your workload, or the bottleneck may span more than one resource. Add the missing branches and tune the thresholds on your own data. Then replay the tree against past incidents, to see whether it would have found the cause.

</details>

<details><summary>4. Inference GPU utilisation is lower than expected, GPU memory is nearly full, and copy-engine activity rises while SM utilisation falls. What is likely happening?</summary>

The inference engine may be moving cache data to host memory or disk, and the GPUs sit idle while they wait. That is why you check GPU memory first when utilisation is low. The fix is to relieve memory pressure so the cache stays on the GPU.

</details>

<details><summary>5. The roofline predicts 989 TFLOPS for a kernel, but the measured run reaches 600 TFLOPS. How big is the gap and what explains it?</summary>

The gap is 989 minus 600, which is 389 TFLOPS, about 39 percent. The roofline describes the kernel alone. The measured time also includes launch overhead, memory allocation and data transfer. Include launch overhead in the comparison, and time the data transfers separately.

</details>

<details><summary>6. The team runs the USE method and no resource stands out. Where can the bottleneck still hide?</summary>

It may be a mix of resources, such as CPU and GPU together. It may sit below the alert threshold, as a CPU at 70 percent can hide an inefficient kernel. Or the limit may be the code itself, such as slow Python. Add a check for combinations, lower thresholds for suspects, and profile the kernel and the Python code.

</details>

<details><summary>7. An attention kernel on an H100 works out to 2048 FLOP per byte, and the ridge point is about 295 FLOP per byte. Why does the ridge decide the fix, and which side is the kernel on?</summary>

The ridge is the compute peak divided by the memory bandwidth. A kernel left of it waits on memory, and a kernel right of it waits on arithmetic. At 2048 FLOP per byte, the attention kernel is far right of 295, so it is compute-bound. The chapter suggests lower precision or fuller use of Tensor Cores. A memory-bound kernel needs better access patterns instead, so a wrong guess sends the team to the wrong part of the code.

</details>

<details><summary>8. Why should you not trust the PyTorch profiler's FLOP counts for a roofline?</summary>

They are formula-based estimates for a limited set of operators, not hardware counters. A roofline is only as good as the numbers fed into it. For measured values, run Nsight Compute on the kernel you care about.

</details>

<details><summary>9. Why does the USE method tell you to measure again after fixing a resource?</summary>

A fix often exposes the next limit. Once the worst resource is no longer the bottleneck, another resource becomes the one that stands out. Measuring again shows what limits the workload now, so you do not keep tuning something that no longer matters.

</details>

<details><summary>10. Why does the 80 percent utilisation in the capacity model not change the forecast?</summary>

The model counts GPUs, not busy GPU hours. The order is 100 times the growth times the buffer, regardless of utilisation. If utilisation is low, the count alone will overstate the order. A better basis is the load where tail latency climbs sharply, because that shows the practical limit.

</details>

<details><summary>11. Why does raising the batching wait help throughput and yet risk your service level?</summary>

A longer wait lets more requests join a batch, which raises throughput. If the wait is too high, every request sits longer before it runs, which hurts tail latency. Tune the wait against your service level, not against throughput alone.

</details>

<details><summary>12. In the chapter's example, Option A doubles the GPUs, Option B optimises the kernel. When would you still pick A, and what do you give up?</summary>

Option A cuts p99 from 500 to 250 ms but adds $32 per hour. Option B cuts it to 350 ms at no extra cost, so B has the best return. Pick A only if the service level needs the full 250 ms and B cannot reach it. You give up the extra $32 per hour. The figures are invented for illustration.

</details>

<details><summary>13. Should you order 156 GPUs with the 30 percent buffer, or fewer, and what is the risk each way?</summary>

The buffer covers spikes. A forecast that is too high wastes GPUs, and one that is too low puts service levels at risk. Rather than trust the count, watch where tail latency climbs as load rises, and use that practical limit as the basis. The growth and buffer values are examples.

</details>

<details><summary>14. When would you use the decision tree and when the full USE table, and what do you give up with each?</summary>

Under pressure, the tree is the shorter route, with yes or no questions that move you toward a likely cause. You give up completeness, because the tree can miss a branch. The USE table checks every resource and misses nothing it lists, but it takes longer. Walk the tree against last month's slow job to test it.

</details>

<details><summary>15. Should you count a kernel's arithmetic intensity by hand or take it from Nsight Compute, and what do you give up?</summary>

Nsight Compute reports the arithmetic intensity directly, and it plots each kernel against both roofs, so you do not count by hand. A wrong byte count changes the answer. You give up the quick estimate, and you need a profiling run on the kernel.

</details>

<details><summary>16. With the H100 figures of 989 TFLOPS and 3,350 GB/s, what is the ridge point, and what performance does a kernel at 100 FLOP per byte reach?</summary>

The ridge is 989 TFLOPS divided by 3,350 GB/s, which is about 295 FLOP per byte. At 100 FLOP per byte, the kernel is left of the ridge, so it is memory-bound. Performance is bandwidth times intensity, 3,350 GB/s times 100, which is 335 TFLOPS.

</details>

<details><summary>17. Use the capacity model with 100 GPUs, 20 percent growth and a 30 percent buffer. What is the Q+1 order and hourly cost at $4.00 per GPU hour?</summary>

The forecast is 100 times 1.20 times 1.30, which is 156 GPUs. At $4.00 per GPU hour, the cost is 156 times 4.00, which is $624 per hour. The $4.00 is an example rate, so replace it with the rate in your contract.

</details>

<details><summary>18. The attention example has 6.87e10 FLOPs and 3.36e7 bytes. What is the intensity and which side of the 295 ridge is it?</summary>

Divide 6.87e10 by 3.36e7, which gives about 2,048 FLOP per byte. That is far above 295, so the kernel is compute-bound. The suggested fixes are lower precision, such as FP8, and fuller use of Tensor Cores. Check the counts first, because a wrong byte count changes the answer.

</details>

<details><summary>19. Following the decision tree, what do you check first, second and third when GPU utilisation is not above 90 percent?</summary>

The first question is whether GPU utilisation is above 90 percent, and the answer is no. Second, ask whether CPU utilisation is above 90 percent. Third, if it is not, ask whether the workload is network bound, then storage. Each answer moves you one step closer to a likely cause.

</details>

<details><summary>20. The forecast says 156 GPUs but actual usage is 100, so the team over-provisioned by 56. What do you check, in order?</summary>

Check the history behind the forecast first. Then check the growth rate and the buffer. Add a confidence range to the forecast, and review it every quarter, writing down the error against the real GPU count.

</details>

## Common mistakes and weak answers

Across all five parts, the same few mistakes show up in reviews and in interviews. Each one can be fixed with a sentence you practise in advance.

- Setting an SLO target from a guess. Say that you will measure the SLI first, then set the target.
- Paging on every small wobble. Say that you will add hysteresis and tune the threshold until the alert is worth a page.
- Picking the severity from the alert name. Say that you will decide after you see what is failing, and ask whether customers can still use the service.
- Waiting for the root cause before you mitigate. Say that you will roll back first and write the decision and its time in the record.
- Restarting before you save the evidence. Say which logs, status files and lists you will capture first.
- Reading "no alerts" as "healthy". Say that a dead man's switch tells you when the alerting path has failed.
- Naming a person in the post-mortem. Say that you will describe what the system allowed.
- Quoting a number you cannot recompute. Say the formula, and do the arithmetic once by hand.
- Tuning one resource after the bottleneck has moved. Say that you will measure again after each fix.

## Console troubleshooting practice

In simple words, each case gives you a situation, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom. Look at the wide picture first, then get evidence. Fix the smallest thing you can, and then check that the symptom is gone. Say each step out loud, as you would in the round.

The outputs in these cases are example readings. They are not from a real system. Metric names in cases 1 and 3 come from the dashboards in this chapter, or are marked as illustrative. Check them against your own monitoring before you use them.

#### Case 1: error-budget burn alert at 3am

Situation: A page arrives at 03:10. The alert says the availability burn rate over one hour is far above normal. You are the on-call engineer. The month's budget was about 60 percent left at the start of the week.

What you check first:

1. Read the budget remaining on the error budget dashboard, from `cluster_availability_budget_remaining`.
2. Compare the one-hour and 24-hour burn rates, from `cluster_availability_burn_rate_1h` and `cluster_availability_burn_rate_24h`.
3. Read the end-of-month forecast, from `cluster_availability_budget_forecast_eom`.
4. Open the runbook linked in the alert annotations.
5. Check the deploy log for any change in the last few hours.

What the output tells you: Example readings are 58 percent budget remaining, a one-hour burn rate of 10, a 24-hour burn rate of 2, and a forecast below zero. A high one-hour rate with a calm 24-hour rate means a new spike started within the last few hours. A burn rate of 10 would use the whole monthly budget in about 3 days, so this is not a steady drain. A forecast below zero means the policy's freeze rules apply.

The fix: Stop the bleeding first. If the deploy log shows a change in the last few hours, roll it back, as in Part 2. Freeze deployments under the policy. If mitigation has not worked within 30 minutes, page the secondary on-call, as the escalation table says. Write each decision and its time in the incident record. Leave the full post-mortem for the morning.

<details><summary>Checkpoint: why check the one-hour and 24-hour burn rates together?</summary>

A high one-hour rate with a normal 24-hour rate points to a new spike. A high 24-hour rate points to a steady drain. The two readings call for different responses.

</details>

#### Case 2: a bad deploy and the rollback decision

Situation: At 15:00, churn-model v8 finishes rolling out. At 15:20 the p99 latency climbs from about 200 ms to about 900 ms, against an SLO of 300 ms. The team lead wants to wait and investigate a config change first. You must decide what to do now.

What you check first:

1. Compare the deploy time with the first latency breach. Run the latency query, `histogram_quantile(0.99, rate(inference_request_duration_seconds_bucket[5m]))`, and find where the curve steps up.
2. Read the error lines from the previous container, with `kubectl logs -n mlops deployment/churn-model --previous | grep error`.
3. Find the revision to roll back to. Run `kubectl rollout history deployment/churn-model` (not verified here).
4. Write down the decision and its time before you act.

What the output tells you: Example readings show the latency curve stepping up at the deploy time, and the error lines show repeated memory errors on the new pods. The change is the most likely cause. A rollback is the cheapest way to cut the impact, and you do not need the root cause to take it.

The fix: Save the error output first, because the rollback removes the new pods. Then run `kubectl --context=production rollout undo deployment/churn-model`. Run the latency query again and confirm the curve falls back toward 200 ms. After that, investigate the bad build with the saved evidence.

<details><summary>Checkpoint: why roll back before the root cause is known?</summary>

A rollback returns the previous version. It often works without anyone understanding the bug, so it cuts impact faster than an investigation can. You give up some evidence, so save the logs before the rollback.

</details>

#### Case 3: cascading failure from retries

Situation: At 10:00 the inference API starts returning 503 errors, after a slowdown in its database. Client services retry each failed call three times. The retry traffic is about four times normal. The API pods begin to restart, and the cluster SLO is breached. The interviewer asks what you do.

What you check first:

1. Compare the request rate with the normal baseline, using `sum(rate(inference_requests_total[1m]))`. This metric name is illustrative.
2. Split the errors by status code, with `sum by (status) (rate(inference_requests_total{status=~"5.."}[5m]))`.
3. Find the first service that started failing, and check its dependency, the database latency.
4. Check whether the retries are multiplying the load. The request rate rises while the success rate falls.
5. Check the circuit breaker state and any bulkhead limits on the calls to the database.

What the output tells you: Example readings show the request rate at four times normal, while the database latency was the first to rise. The database slowdown started the chain. The retries turned a slow dependency into a flood. This is a cascade, and the failure grew because the response to failure added load.

The fix: First stop the amplifier. Turn off the retries, or cap them, and add a backoff, which is a growing wait between attempts. Add random spread to the waits, called jitter, so retries do not arrive together. Next, open the circuit breaker on the slow database path, so callers stop calling it while it recovers. Reduce concurrency on the database path. After the incident, add bulkheads and failure isolation, as the cascade pattern in Part 4 describes.

<details><summary>Checkpoint: why does a retry make an outage longer?</summary>

Retries add load to a service that is already slow. The slow service then gets slower, more callers time out, and more callers retry. The retries keep the failure going after its first cause has passed.

</details>

#### Case 4: an incident with unclear ownership

Situation: A SEV-1 has been open for 40 minutes. Three engineers are changing cluster settings in parallel. Nobody has posted an update. Two people say they are in charge. Stakeholders in the chat keep asking for news. The roles needed are an incident commander, an ops engineer who makes the changes, and a comms engineer who writes the updates.

What you check first:

1. Ask who holds each role, the commander, the ops engineer and the comms engineer. Confirm the names in the incident channel.
2. Check the change log for who changed what, and when. Use the deploy log or the cluster audit log.
3. Check the time of the last status update against the SEV-1 cadence of every 30 minutes.
4. Check the handover. Is the on-call engineer still in the room, and does anyone know what they tried?

What the output tells you: Example readings show two changes that overlap, and no update for 40 minutes. The IC and comms roles are missing. This is the process gap in the IC and comms failure patterns of Part 2. The changes are colliding because nobody assigns them.

The fix: Name the IC in the channel now. The IC assigns one engineer to ops, who makes the agreed change, and one to comms, who posts updates on the 30-minute cadence. A third person writes the timeline. Freeze all changes except the agreed one. Post an update using the IC template, with the incident number, severity, status, root cause, mitigation, ETA and next update time.

<details><summary>Checkpoint: what does the commander do that the ops engineer does not?</summary>

The commander coordinates, decides and communicates. The ops engineer carries out the fix. Splitting the roles stops one person from doing both badly, and it stops changes from colliding.

</details>

#### Case 5: writing the post-mortem timeline

Situation: The incident is over, and the team must write the timeline for the post-mortem. People remember different times. The example timeline has these events. At 13:45 the deploy completed. At 13:50 the SLO was breached. At 13:55 the alert fired. At 14:00 it was acknowledged. At 14:10 the team identified the deploy. At 14:15 they rolled back. At 14:30 latency returned to normal. At 14:35 the SLO was met. At 14:45 the incident closed.

What you check first:

1. Collect the raw times from the alerting system, the deploy log, the chat log and the rollback record.
2. Put every event on one clock, in one time zone.
3. Mark the three gaps. These are the time from breach to alert, which is detection, the time from alert to rollback, which is response, and the time from rollback to SLO met, which is recovery.
4. Check that each line has a source record that someone else can check.

What the output tells you: The detection gap is 5 minutes, from 13:50 to 13:55. The response gap is 20 minutes, from 13:55 to 14:15. The recovery gap is 20 minutes, from 14:15 to 14:35. The SLO breach lasted 45 minutes, from 13:50 to 14:35. The response gap is the larger one, so the action items should aim there.

The fix: Write one line per event, with the time, the source and the actor. Keep the blame out of the line, and describe what the system did. Then write the action items, each with an owner and a due date. Fill in the prevention answer before you close the ticket. Share the draft with the team before the review.

<details><summary>Checkpoint: why does each timeline line need a source?</summary>

Times are hard to recall accurately after an incident. A source record lets another person check each line. It also lets the review trust the gaps that the timeline shows.

</details>

## Not verified here

The items below appear in this chapter but were not checked against a live system or an official source during the rewrite. Check them on your own system before you rely on them in the round.

- Meta's Llama 3 405B interruption counts, 419 unexpected interruptions with 148 faulty GPUs, 72 HBM3 failures and 35 network failures, and the 54-day run length. These come from the source text.
- The dcgm-exporter 4.9.0 release date of 2026-11-06 and the metric renames and unit changes described in the diagnostic steps of Part 3.
- The PagerDuty integration named Dead Man's Snitch.
- The PyTorch collective timeout behaviour, the 10-minute timeout in the example, and the claim that `NCCL_TIMEOUT` is ignored.
- Claims attributed to the Production Kubernetes book (chapter 9) and to AI Systems Performance Engineering (chapter 16 and the appendix checklist).
- The Trivy scan recommendation and the HIGH severity threshold.
- The Grafana dashboard JSON and the metric names `cluster_availability_*`, which are example names from the source.
- The metric names `inference_requests_total` and `inference_request_duration_seconds_bucket`, and the `kubectl rollout history` command. The first two are illustrative, and the last was not run.
- The scripts under `code/part17/` are not included in this study chapter. Their paths are kept as they appear in the source.
- Meanings of Xid, NCCL and CVE, and the definitions of backoff and jitter in the console cases. These are general definitions added for study, not facts from the source.
- Source gaps. The source has no section 4.1 in Part 1 (the spare node section is only mentioned in checkpoint 13), no section 2.2 in the Part 4 network catalogue (the table points to it), and no sections 6 and 7.2 and 7.4 in the source numbering. This chapter renumbers the headings, and it does not add missing source content.
- Every number in the worked examples and the console cases is illustrative. None of them is a measurement from a real system.
