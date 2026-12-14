---
id: "tr-obs-02"
title: "Reliability, incidents, failure modes and on-call"
sidebar_label: "2. Reliability and on-call"
sidebar_position: 2
description: "Error budgets and SLOs, incident response and post-mortems, on-call runbooks and escalation, failure modes and detection, and performance bottleneck methods, with five console practice cases for the SRE round."
---

# Reliability, incidents, failure modes and on-call

This chapter prepares you for the reliability and on-call questions in the Nebius Senior SRE (Token Factory) round. It adds plain basics before each part, a table of common failure modes, and five practice cases at the end.

The chapter has five parts. Part 1 covers reliability targets and error budgets. Part 2 covers incident response and post-mortems. Part 3 covers on-call runbooks and escalation. Part 4 covers failure modes and how to detect them. Part 5 covers the performance method for finding a bottleneck.

## Part 1. Reliability, SLOs and error budgets

### Basics before you start

In simple words, reliability means the service works when users need it. A site reliability engineer, or SRE, keeps a service reliable with measurements, targets, alerts and process.

Some terms come up again and again in this part.

- SLI, or service level indicator. A measured value that shows how the service behaves, such as uptime or response time.
- SLO, or service level objective. The target for an SLI, such as 99.9 percent uptime in a month.
- Error budget. The amount of failure that an SLO allows. If the SLO is 99.9 percent, the other 0.1 percent is the budget.
- Burn rate. How fast the budget is being used. A burn rate of 1 uses the budget evenly across the month.

A tiny example: a 99.9 percent monthly SLO allows 43.2 minutes of downtime in a 30-day month.

### 1. The reliability model

Picture a manager who asks why the team spends so much time on targets when the service looks fine. This section builds the model that answers that question.

#### 1.1 The reliability metrics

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

### 2. The error budget

![Error budget and burn rate](/img/tr/obs-02/01-error-budget.jpg)

*Figure 8.1.1. Error budget arithmetic, burn rate, multi-window alerts and the budget policy.*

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

### 5. How it fails

Picture a Monday review where the budget reads zero, yet the deploy log shows three releases went out on Friday. Ten failure modes come up again and again. You may recognise one of them from your own team. Each one below names what you see, what usually sits underneath it and what to do about it. Most of them share one root. The practice exists on paper only.

#### 5.1 "The error budget is exhausted but the team continues to deploy"

The budget dashboard reads 0 percent, yet new deployments keep going out, and the SLO stays breached. That is the symptom. The likely cause is that the policy exists on paper, but nobody enforces it. The team may not even know the budget is gone, because the number lives in a tool nobody opens. The fix is to enforce the policy in CI, which is the automated build and release system. Also alert when the budget runs out, and train the team on what the policy requires. Consider which of these you can add this week.

#### 5.4 "The SLO is breached but the team does not know"

The dashboard shows the breach, but nobody acts on it, and the customer raises the problem first. The likely cause is that the SLO alert is missing, or that nobody watches the dashboard. The breach goes undetected, which is the worst way to learn about it. The fix is to add an SLO alert, name an owner for the dashboard, and add breach checks to the on-call routine.

Hardware signals belong on the same alert list. Treat any uncorrectable ECC memory error as a critical alert, because it corrupts data and requires a reset. ECC is the error-correcting code memory that GPUs use. An uncorrectable error is one that the memory cannot repair on its own.

#### 5.7 "The SLO targets were set from a guess"

The targets were copied from a template, or chosen in a meeting, and nobody checked them against the measured SLI. The symptom is a target that the service either always beats or always misses, so the number carries no information. The likely cause is that the steady state was never measured first. The fix is to measure each SLI for a few weeks, look at what users actually see, and then set the target. Write the date and the reason next to the target, so the next reviewer knows where it came from.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. The error budget is at 0 percent, yet deployments keep going out and the SLO stays breached. What went wrong and how do you fix it?</summary>

The policy exists on paper, but nobody enforces it, and the team may not even know the budget is gone. At 0 percent remaining, the policy says all deployments freeze and the IC convenes a war room. Enforce the policy in CI, alert when the budget runs out, and train the team on what it requires.

</details>

<details><summary>4. The dashboard shows an SLO breach, but nobody acts and the customer reports the problem first. What is missing?</summary>

The SLO alert is missing, or nobody watches the dashboard, so the breach goes undetected. Add an SLO alert, name an owner for the dashboard, and add breach checks to the on-call routine.

</details>

<details><summary>19. The fast burn-rate page fires. What do you look at first, second, and third?</summary>

First check the error budget remaining, to see how much room is left. Second compare the one-hour and six-hour burn rates, to see whether the spend is a spike or a steady drain. Third read the end-of-month forecast, to decide whether to freeze deployments under the policy.

</details>

## Part 2. Incident response and post-mortems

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

![Incident response: from page to post-mortem](/img/tr/obs-02/02-incident-response.jpg)

*Figure 8.2.1. Incident stages, severity levels, roles and the blameless post-mortem.*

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

### 6. How it fails

Ten failure patterns recur in incident response. Each one below has a symptom you can see, a likely cause and a fix. Read them as warning signs for your own process. Most of them are process gaps rather than tool gaps, which is why the fixes are mostly about training, templates and enforcement. Read each one against your last incident, and ask which failure it resembles.

#### 6.1 "The on-call is paged but does not know what to do"

The on-call engineer is paged and opens the runbook, but the recovery step is missing, so the engineer is stuck. The runbook was not updated after the last incident. It has gaps, and the on-call was never trained on it. Update the runbook, train the on-call on it, and add an integration test that follows the runbook. A runbook that nobody has opened since the last reorganisation is unlikely to match the cluster as it is today.

#### 6.2 "The IC is missing"

A SEV-1 is open with no IC. The response is uncoordinated, and the incident escalates. The IC role is not defined, so there is no IC rotation, and the team does not know who the IC is. Define the role, set up the rotation, train the team on it, and add the IC declaration to your alerting. A rotation that is written down, with names and handover times, turns the question of who is IC into a lookup rather than a debate.

#### 6.4 "The post-mortem is not written"

The incident is resolved, but no post-mortem exists. The team does not learn from the incident, and it recurs. There is no template, so people do not know how to start one. Nobody enforces the step either. Create the template, train the team to use it, and make it a required step in the incident management tool. Without a template, the first draft is a blank page, and a blank page is easy to put off.

#### 6.7 "The team skips mitigation to hunt the root cause"

Users are failing, and the team spends an hour looking for the bug before anyone rolls back. The symptom is a long outage with a known bad change still live. The likely cause is that the team treats the root cause as the first job. The fix is to mitigate first, usually with a rollback, and write the choice and its time in the incident record. Then investigate the cause with the logs and the previous version.

#### 6.8 "The severity is picked from the alert name"

The alert is named "latency critical", so the team declares SEV-1. The customers are slow but still able to use the service. The symptom is a severity that does not match customer impact. The likely cause is that the level was chosen before anyone looked at the dashboard. The fix is to decide the severity during triage, after you have seen what is failing, and to ask whether customers can still use the service.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. A page arrives at 02:00. Customers cannot run inference at all and revenue has stopped. Which severity is it, and what clock starts?</summary>

It is a SEV-1, because customers cannot use the service. The on-call is paged at once. The Incident Commander must be involved within 15 minutes, the VP Engineering within 30 minutes, and the CEO within 1 hour. Updates go out every 30 minutes.

</details>

<details><summary>3. Three engineers are all changing settings on a failing cluster at once, and the outage is getting longer. What is missing, and what should it do?</summary>

There is no Incident Commander. The IC is the single point of contact and the single point of decision. They assign tasks, track progress, and decide the mitigation, rollback and escalation. Everyone else reports to the IC, so that changes stop colliding.

</details>

<details><summary>8. Why does the process put mitigation before the root cause is known?</summary>

Mitigation buys time by reducing customer impact now. A rollback returns the workload to the version that was running before the change, so it often works without understanding the bug. Resolution comes after, once the root cause is found and a fix is applied and checked against the SLO.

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

### 2. The escalation policy

Picture an on-call engineer who is not sure whether to wake the IC. An escalation policy is the written rule that says when a problem has grown too big for one person. This section covers the triggers, the contacts and the message that goes with each escalation.

### 3. The on-call rotation

Picture one engineer who has carried the pager every week for a whole quarter. A rotation spreads the pager across the team, so no single person carries it forever. This section covers the schedule, the handover that passes context between people, and the duties of the person on call.

### 5. How it fails

Ten on-call failures come back again and again. Each one shows up first as a stressful moment on a night shift. Each entry below describes what the on-call sees, the likely cause and the fix you can apply.

#### 5.1 "The runbook is missing"

The on-call gets paged, opens the runbook link and finds nothing there. This is the worst kind of empty page, because the engineer was counting on it. The likely cause is that nobody wrote a runbook for this alert, or that the link points to the wrong place. Create the runbook, check the link, and make a runbook part of creating every new alert.

#### 5.2 "The runbook is out of date"

The engineer follows the runbook, but its mitigation no longer works, and the incident escalates. The engineer did exactly what the page said, which makes the failure feel personal. The runbook was probably not updated after the last incident, or the fix has changed since then. Update the runbook, automate the freshness check, and review every runbook each quarter.

#### 5.6 "The on-call is overwhelmed"

The on-call is paged 50 times in one week and cannot keep up. Too many alerts bury the ones that matter and wear the engineers down. The Production Kubernetes book, in chapter 9, makes the same warning. Excessive critical alerts burn out on-call engineers and drown out real events. Tune the alert routing, improve the runbooks and add on-call staff. Put the on-call load on the agenda of your quarterly review.

#### 5.7 "The escalation table has no row for an SLO breach"

An SLO is missed for an hour, but nothing pages the next person, because the policy only handles failed mitigations and customer escalations. The likely cause is that the policy was written around the mitigation clock and never checked against the other triggers. The fix is to add a row for SLO breach to the trigger table, and to test that the row reaches the right person.

### Checkpoint questions

<details><summary>1. A page arrives and the runbook link opens an empty page. What likely happened, and what do you change?</summary>

Nobody wrote a runbook for this alert, or the link points to the wrong place. Create the runbook and check the link. Then make a runbook part of creating every new alert, so the gap cannot return.

</details>

<details><summary>19. The GPU memory alert fires. What do you check first, second, third, and fourth?</summary>

First run nvidia-smi inside the pod to verify HBM utilisation. Second check the pod's memory with kubectl top. Third search the logs for CUDA OOM. Fourth look at the DCGM framebuffer metric. Each step narrows the cause before you change anything.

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

#### 3.7 "The network partition is mistaken for a dead host"

A multi-node job fails. The team restarts the node that looks unreachable, and the job still fails, because the real problem is a split between two halves of the cluster. The symptom is a restart that changes nothing. The likely cause is that the check was run from one side only. The fix is the two-viewpoint check earlier in this part. Run the Ansible ping from each side of the split, and compare the lists of unreachable hosts before you restart anything.

#### 3.8 "The NCCL timeout is blamed on the network"

The training step hangs, and the watchdog reports a collective timeout. The network team says the fabric looks fine. The likely cause is a crashed rank on another GPU. The other ranks then wait for a peer that will never answer, so the crash looks like a network timeout. The fix is to find the first rank that logged an error, search the logs for `WARN NCCL_COMM_FAILURE`, and set `NCCL_DEBUG=WARN` so that silent errors show. If every rank is healthy, then investigate the network.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>1. A training step hangs and the logs show an NCCL timeout. The network team says the fabric looks fine. What do you check before blaming the network?</summary>

Check the peer ranks. When one GPU rank hits an error, the other ranks can hang waiting for it, so a crashed rank looks like a network timeout. Search the logs for `WARN NCCL_COMM_FAILURE`, and set `NCCL_DEBUG=WARN` so silent errors show. If every rank is healthy, investigate the network.

</details>

<details><summary>19. Pods are stuck in `ImagePullBackOff`. What do you check first, second and third?</summary>

First check the image name and tag, because that is the cheapest fix. Second check whether the registry is applying a pull rate limit, as Docker Hub does for anonymous pulls. Third configure an image pull secret if the registry requires authentication. A network timeout is the other common cause.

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

### 3. How it fails

Picture a performance review where the team asks why the last slow job took so long to fix. Nine failure patterns come back again and again in performance reviews. Each one below gives the symptom you will recognise, the likely cause and the first fix to try. The numbers are illustrative, so they show the shape of each failure rather than a real measurement.

#### 3.1 "The team cannot find the bottleneck"

The workload is slow, and the team runs the USE method with care. No resource stands out, so the team has no clear next step.

The bottleneck may be a mix of resources, such as CPU and GPU together. It may sit below the alert threshold, as a CPU at 70 percent can hide an inefficient kernel. Or the limit may be the code itself, such as slow Python.

Add a check for combinations of resources to the method. Lower the thresholds for the resources you suspect, then profile the kernel and the Python code.

#### 3.5 "Lower GPU utilisation is read without checking memory"

GPU utilisation is lower than expected, and the team tunes the compute kernels. The GPU memory is nearly full, and the copy engine is busy. The symptom is idle GPUs during a job that should be busy. The likely cause is data moving to host memory or disk because the GPU memory is full. The fix is to check GPU memory first, and relieve the memory pressure so that the cache stays on the GPU.

#### 3.6 "A busy GPU is taken as useful work"

A training job that used to finish overnight now runs past the morning. The GPU graphs look busy, so a manager suggests adding nodes. The symptom is more hardware with no gain in finished work. The likely cause is that the GPUs are busy moving redundant data. The fix is to measure goodput, which is the useful work delivered, and to run the USE method before buying capacity.

### Checkpoint questions

Answer each question in your head before you open it. If you cannot answer it, reread the section it comes from.

<details><summary>19. Following the decision tree, what do you check first, second and third when GPU utilisation is not above 90 percent?</summary>

The first question is whether GPU utilisation is above 90 percent, and the answer is no. Second, ask whether CPU utilisation is above 90 percent. Third, if it is not, ask whether the workload is network bound, then storage. Each answer moves you one step closer to a likely cause.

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
