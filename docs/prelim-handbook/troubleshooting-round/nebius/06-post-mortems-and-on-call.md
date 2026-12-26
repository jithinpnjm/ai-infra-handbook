---
id: "tr-neb-06"
title: "Post-mortems, on-call and incident leadership"
sidebar_label: "6. Post-mortems and on-call"
sidebar_position: 6
description: "Interview practice for incidents and on-call: running an incident, roles and severity, blameless post-mortems and action items, toil, runbooks, on-call health and error budgets, with five practice cases."
---

# Post-mortems, on-call and incident leadership

This chapter is the interview-practice version of incident leadership for the Nebius Token Factory SRE loop. Part 1 covers how you run an incident and write a blameless post-mortem. Part 2 covers the work that comes after: toil, runbooks, on-call load and error budgets. It adds the basics for each part, a table of common failures and five practice cases at the end.

## Part 1. Running an incident and writing the post-mortem

### Basics before you start

In simple words, an incident is a period when a service does not work the way users expect. A post-mortem is the written review that comes after. It asks what happened, why, and what will change. On-call means you are the engineer who answers alerts for a service, including outside working hours. An alert is an automatic message that says something may be wrong. A page is an alert that reaches a person right away, often by phone.

Some terms come up again and again in this part.

- **Incident.** A period when users are affected, or are at risk, and someone must act.
- **Incident commander.** The person who leads the response and decides what happens next. This is a role, not a job title.
- **Mitigation.** An action that reduces harm to users right away, such as sending traffic away from a bad group. It does not have to fix the cause.
- **Root cause.** The deeper reason the harm happened.
- **Severity (SEV).** A level that says how big an incident is. SEV1 is the most serious level in the example table.
- **Blameless.** A review style that looks for the conditions in the system that allowed an error, and does not blame a person.
- **Action item.** A task from the review, with one owner, a due date and a way to check that it is done.

A tiny example: at 03:10 a page says that chat replies are slow. You name yourself the commander. You send traffic away from the bad group first. You write the post-mortem later, once users are fine.

### The core ideas

Picture a team lead with a folder of old incidents, choosing which story fits which question. Each idea below is a habit that makes those stories easier to tell.

#### 1. A behavioural answer about an incident is a short report with numbers

Picture a candidate who starts an outage story with the weather on the day it began. The listener waits for the impact and never hears it. You are asked about a past outage. The common failure is a long, chronological story that ends with "and then we fixed it". The interviewer learns nothing about your judgement. They cannot tell whether the incident was small or large, or whether you led it or watched it. A short report with numbers answers those questions in the first few seconds.

Numbers are not decoration. A share of requests, a duration and a count of people affected tell the listener how much to care, and they give you something concrete to defend if the interviewer pushes back. A vague word like "big" or "bad" gives them nothing to hold. If you do not remember an exact figure, give your best estimate and say how you got it, which is a stronger answer than a blank.

Use a five-part shape, adapted from the STAR pattern for SRE work. STAR stands for situation, task, action and result. This shape keeps that rhythm while adding an impact line and a change line. Say the **impact in numbers**: who was affected, how badly, for how long. Say your **role**: commander, operator, or one of several. Say two or three **decisions** you made, each with the alternative you rejected and why. Say the **result** in time to mitigate and time to resolve. Finish with **what you changed**, with one measurable outcome. Each part gives the interviewer one thing to remember. Impact tells them how bad it was, role tells them what you owned, and decisions show your judgement. The result shows how fast you recovered, and the change shows that the lesson stuck.

| Part | What to say | A number to include |
|---|---|---|
| Impact | Who, how bad, since when | Share of requests, minutes, error budget used |
| Role | What you owned and what you delegated | Team size, roles filled |
| Decisions | Two or three choices, with the rejected option | Time each decision took |
| Result | How you mitigated, then resolved | Minutes to detect, mitigate, resolve |
| Change | The fix that stops it recurring | Alert window, gate, drill time |

Mitigation comes before root cause in the Google SRE book chapter Effective Troubleshooting. Its triage step says to keep the system running as well as possible, for example by shifting traffic or shedding load, and to preserve evidence. Root-causing comes after stopping the damage. Picture a team that paused to write the root cause while customers were still getting errors. An interviewer would notice that at once. Your story should follow that order, because the interviewer will notice if you went digging while users were still suffering.

Keep the story to about three minutes and stop. If the interviewer wants more, they will ask. A story that runs past its time suggests you cannot tell which details matter. Before the interview, write down three real incidents in this shape and say them aloud with a timer.

A three-minute story has room for one clear decision and one clear change. Trying to fit five decisions into it usually means none of them is clear.

#### 2. Incident roles: one person decides, one person changes things, one person talks

An incident grows from one engineer to five. Everyone starts typing in the same chat, two people restart the same service, and nobody tells the customer anything. Roles fix this by giving each kind of work one owner.

Picture yourself as the commander with that chat open. Your first job is not to fix anything. It is to say, in one sentence, who holds each role, so that the engineer who would have restarted the service knows to wait for the operations lead. That sentence is short, and it changes the whole room.

The Google SRE book chapter Managing Incidents defines four roles. The incident commander holds the high-level state, assigns the other roles and removes roadblocks. The operations lead is the only group that should modify the system. The communications lead is the public face and sends periodic updates. The planning role files bugs, arranges handoffs and tracks how the system differs from normal so it can be reverted. The commander holds any role they have not delegated. Think of the four as jobs that do not overlap. The commander decides, operations acts, communications talks, and planning keeps the record of what has changed.

The workbook chapter Incident Response adds that the person who declares the incident usually starts as commander. They can hand the role on and take operations instead. It also says that once three or more people work an incident, you should start a shared state document with working theories, eliminated causes and suspect graphs. Chat is for decisions. The document is for evidence. A shared state document is simply a page everyone writes to, and it is the place to look when the chat has become too busy to read.

The Google SRE book gives three signs that you should declare an incident. A second team is needed, the outage is visible to customers, or the problem is unsolved after an hour of focused analysis. Declaring early is better than starting the process hours into a worsening problem. Declaring costs very little, while declaring late can cost the whole night.

Handover is where incidents lose time. In the same chapter, the outgoing commander fully briefs the successor and then says "You're now the incident commander, okay?". They stay on the call until the successor firmly acknowledges. Then they tell everyone else who is in charge. Picture a commander who is exhausted after a long night and hands over with a short sentence. The successor does not know what has been tried, so the hour that follows is wasted. A full briefing closes that gap. The workbook's PagerDuty case study says that company rotated on-call engineers and the incident commander every four hours during a long incident, to give people rest and fresh ideas.

In an interview, name the roles you filled. If you did everything yourself, say so, and say what you would delegate with more people. When you are asked about a team incident, say who held which role. If the interviewer asks what you would hand away first with more people, the usual answer is communications, because it frees the commander to keep thinking.

A useful test is whether someone else could tell, from your answer alone, who did what. If the answer leaves that open, add one sentence that names the role and the person.

#### 3. A blameless post-mortem has a fixed structure and measured impact

Picture a post-mortem meeting where the first question is who pressed the button. The room goes quiet, and the next person who makes a mistake learns to stay quiet too. An incident ends and someone must write it up. If the writing hunts for the person who pushed the button, the next engineer hides their mistake. The Google SRE book chapter Postmortem Culture says blame discourages escalation and can lead to incidents being hidden. A blameless post-mortem identifies contributing causes without blaming any individual or team. It assumes people acted in good faith with the information they had. Blameless does not mean nobody did anything. It means the review looks for the conditions that let the action happen.

The same chapter lists what triggers a post-mortem: user-visible downtime beyond a threshold, any data loss, an on-call intervention such as a rollback or traffic reroute, a long resolution time, and a monitoring failure. Define triggers before the incident, not after. A trigger agreed in advance is easy to apply on a bad day. A trigger invented afterwards looks like a judgement about the people involved.

The workbook chapter Postmortem Culture gives an example structure. This chapter uses a shorter version. It keeps only the key sections, so you can see at a glance what a complete write-up contains.

| Section | What it must contain |
|---|---|
| Metadata | One owner, status, incident date, severity |
| Summary | Impact and cause in two or three sentences |
| Impact | Numbers: share of traffic, minutes, errors, budget used |
| Detection | How you found out and how long it took |
| Timeline | Timestamped events, with detect, mitigate, resolve times |
| Root cause and trigger | The system flaw, and the event that set it off |
| What went well, what went poorly, where we got lucky | Three short lists, with luck named honestly |
| Action items | Table with action, type, owner, due date, measure |

The workbook says to quantify impact even when you must estimate, because unmeasured impact is hard to fix. An estimate with its method written beside it is more useful than a blank field. It also says to publish while details are fresh, ideally within about a week of the incident closing. And it asks leaders to model blameless language, steering discussion back to system improvements when someone slips.

Below is a complete worked example. It is fictional. The company, the people, the dates and the numbers are invented to show the shape. Read it the way you would read a colleague's draft, looking for what is missing and what is already clear.

```markdown
# Post-mortem: slow first token on chat-large (FICTIONAL EXAMPLE)

- Owner: Dana Okoye
- Status: reviewed
- Incident date: 2026-03-14
- Severity: SEV2

## Summary

A config change that cut the KV-cache budget reached one of four replica groups. Requests routed there saw slow first tokens for 40 minutes. We removed the group from the gateway and rolled the config back.

## Impact

About 25 percent of chat-large requests had time to first token above 4 s for 40 minutes. No requests failed and no data was lost. The change used about 18 percent of the 30-day latency error budget.

## Detection

The TTFT p99 alert fired 19 minutes after the rollout began. The alert needed five bad minutes to fire and group B carried only a quarter of traffic, so the global p99 moved slowly.

## Timeline

| Time (UTC) | Event | Marker |
|---|---|---|
| 2026-03-14 09:12 | Rollout of config v42 to replica group B begins | started |
| 2026-03-14 09:31 | Pager fires: TTFT p99 above 4 s for 5 minutes | detected |
| 2026-03-14 09:35 | On-call declares SEV2, takes commander role |  |
| 2026-03-14 09:44 | Preemption counter rising only on group B pods |  |
| 2026-03-14 09:52 | Group B set to weight 0 at the gateway, p99 recovers | mitigated |
| 2026-03-14 10:40 | Config v41 restored on group B, traffic ramped back |  |
| 2026-03-14 11:05 | SLO burn back to normal, incident closed | resolved |

- Time to detect: 19 min
- Time to mitigate: 40 min
- Time to resolve: 113 min

## Root cause and trigger

The trigger was config v42, which lowered the cache budget on group B. The root cause was that our rollout tool promotes a group once pods are Ready, and Ready only checks that the process answers. It does not send a test generation under load.

## What went well

The on-call declared the incident within four minutes of the page. The preemption counter pointed at group B quickly. Weight 0 at the gateway was a one-line, reversible mitigation.

## What went poorly

The alert waited five minutes and measured the global p99, which hid a bad quarter of traffic. The canary stage had no latency gate.

## Where we got lucky

Group B was the smallest group and the change rolled out at off-peak traffic. At peak the same fault would have queued requests on all four groups.

## Action items

| Action | Type | Owner | Due | Measure | Tracking |
|---|---|---|---|---|---|
| Add a latency gate to the canary stage that blocks promotion if TTFT p99 exceeds 1.5 s for 3 minutes | prevent | Dana Okoye | 2026-04-11 | Replay of the 2026-03-14 change is blocked in staging | OPS-1201 |
| Add a per-group TTFT p99 alert with a 2 minute window | detect | Luis Ferreira | 2026-04-04 | Detection time for a synthetic fault in one group is under 5 min | OPS-1202 |
| Write the gateway weight-0 step into the runbook for the TTFT alert | mitigate | Mei Tanaka | 2026-03-28 | Runbook drill completed by a new on-call in under 10 min | OPS-1203 |
```

Notice what the example does. It separates the trigger, a config change, from the root cause, a rollout tool that trusts a weak readiness check. It names luck: the affected group was small and traffic was low. It gives three actions, one of each type, each with an owner, a date and a check that someone can run. Each of those choices is a habit you can copy into your own write-ups.

When you write a post-mortem, write the impact and the action table first, because those are the two parts that decide whether anything changes. Those two parts decide what happens after the meeting ends, and the rest of the document supports them.

Write the timeline as it happened, not as you wish it had happened. A timeline that shows a fast detection the team did not really have will fall apart the first time someone checks the alert history. Use the timestamps from the systems you watched, and mark any gap as a gap.

### How it fails

In simple words, these are the incident and post-mortem failures that come up most often. Each row gives the symptom that you or the interviewer would see, the evidence that shows the cause, and the fix. Read each row from left to right.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Story with no numbers | The interviewer cannot tell whether the incident was small or large | The answer is a chronology with no impact line | Start with the impact in numbers: share of users, minutes, budget used |
| 2 | Root cause hunted before mitigation | Users still see errors while the team writes theories | The timeline shows investigation before any traffic was moved | Mitigate first, keep the evidence, then dig for the cause |
| 3 | Roles overlap | Two people restart the same service and nobody updates customers | No one holds the commander role, and the chat shows several people changing the system | Name the four roles in one sentence, and let only operations change the system |
| 4 | Incident declared late | The problem is unsolved after an hour and no second team has been called | None of the three declaration signs was checked early | Declare when a second team is needed, customers see it, or it is unsolved after an hour |
| 5 | Severity argued on the call | The team debates waking a manager while users wait | The levels were never agreed, so each person uses their own | Define levels by customer impact, attach response times, and write each change with its reason |
| 6 | Blame in the write-up | The summary names a person, and colleagues stop reporting errors | The review looks for who acted, not for what the system allowed | Rewrite around system conditions. Reread the draft for any sentence that names a person as the cause |
| 7 | Timeline built from memory | Detection time disagrees with the alert history | Times were typed from recall, not taken from the systems | Use the timestamps from the systems, and mark any gap as a gap |
| 8 | Detection measured from the page | Detection looks fast on paper, but users felt the fault for longer | The clock started at the page, not at the start of the impact | Measure from the start tag of the impact, and say the honest number aloud |
| 9 | Vague action items | Three weeks later, nobody can say what happened to the actions | No owner, no date, and words like "improve" with no end state | Use one owner, a date and a measure with a number. Check each action against those three |
| 10 | No prevent item | The same outage happens again next quarter | Every action is detect or mitigate, so the cause was never addressed | Add at least one prevent item, such as a canary gate or a promotion block |

## Part 2. On-call, toil and error budgets

![On-call, toil and error budgets](/img/tr/neb-06/01-oncall-toil.jpg)

*Figure 8.6.1. Sustainable rotation, toil reduction, alert to runbook, error budgets and alert quality.*

### Basics before you start

In simple words, toil is repetitive manual work that a computer could do, and that brings no lasting improvement. Overhead is the work that keeps a team running, such as meetings and planning. A runbook is a step-by-step guide for handling an alert. A service level objective, or SLO, is the reliability target for a service, such as 99.9 percent of minutes available. An error budget is the amount of failure the SLO allows in a time window. Pager load is the number of pages an on-call engineer receives per shift.

Some terms come up again and again in this part.

- **Toil.** Manual, repetitive, automatable work with no lasting value that grows with the service.
- **Overhead.** Work that keeps the team running, such as meetings, planning and reviews.
- **Runbook.** A short guide for one alert, with the steps to take and the result to expect.
- **Pager load.** Pages per shift. One incident can cause more than one page.
- **SLO.** The reliability target, written as a percentage over a window.
- **Error budget.** The allowed share of failure in the window, which is 100 percent minus the SLO.
- **Release freeze.** A pause on risky changes when the budget is used up.

A tiny example: a 99.9 percent SLO over 30 days leaves 0.1 percent of 43,200 minutes, which is 43.2 minutes of allowed downtime. A 40-minute outage uses most of that budget in one event.

### The core ideas

Picture a team that talks about on-call and reliability in feelings. Each idea below replaces a feeling with a count or a rule that both sides can check.

#### 1. A runbook is for the engineer who is half asleep

Picture a runbook as the only help available at that hour. The page arrives at 03:10. The engineer is tired, does not know this service well, and has the runbook in one tab. If the runbook is an essay, they will skip to a command and run it without reading the warning.

The Production Kubernetes book, in its chapter Observability, says to add useful descriptions to alert annotations and to link runbooks so the engineer has context. The workbook chapter On-Call says to keep playbooks current, with an entry for every alert, and to automate deterministic steps. A standard runbook template has six sections, as used in the wider handbook. This chapter adds the writing rules for tired readers. Each rule in the table below answers something a tired reader cannot do well at that hour.

| Rule | Example |
|---|---|
| Open with the user impact, then the first safe action | "Users see slow replies. First step: set the group weight to 0." |
| One action per numbered step | "Run this command. You should see this." |
| Say what the result should look like | "Expected: weight 0 in the output" |
| State the undo before the risky step | "To undo, set the weight back to 25." |
| Give a stop point and a name to call | "If errors continue after step 4, page the platform on-call." |
| No background theory in the steps | Put theory under a link at the bottom |
| Date and owner on the first line | "Reviewed 2026-03-28 by Mei Tanaka" |

Test a runbook by giving it to an engineer who has not used it. Watch where they pause, because each pause is a sentence that needs to be clearer. The workbook describes a Wheel of Misfortune exercise, where new engineers act out a past incident from its post-mortem. The example action item above uses the same idea: a new on-call finishes the runbook drill in under 10 minutes.

A runbook is also a promise. Every step you write is a claim that the step works today, so review the runbook after every change to the service it covers, and check the date on the first line. An old runbook that looks confident is more dangerous than a missing one.

If a runbook step is deterministic, ask whether a script should do it instead. A step that always does the same thing with the same input is a poor use of a tired person's attention. The workbook says to automate deterministic playbook steps.

#### 2. On-call health is measured, not felt

Picture a team that says its on-call is fine, while two people quietly look for other jobs. Pager load and sleep are measurable, and you should treat them like any other service level.

The Google SRE book chapter Being On-Call gives figures. On-call should take no more than 25 percent of an SRE's time, with at least 50 percent for engineering. The maximum is two incidents per 12-hour shift, because handling one incident, including root cause and follow-up, averages about 6 hours. A single-site team needs 8 engineers for a rotation, or 6 per site with two sites. Read these as Google's figures for Google's teams, and use them as a reference point. The workbook defines pager load as paging incidents per shift and adds that an incident may involve more than one page. It says a 21-day trailing average is useful for spotting trends. A trailing average is the average of the last 21 days, which smooths out one bad night.

To keep load down, the same chapter says to align paging alerts with symptoms that threaten SLOs, make every paging alert actionable, group related alerts so one incident does not generate many pages, and tune toward one alert per incident. Each of those rules removes a page that teaches nobody anything. The workbook recommends limiting shifts to 12 hours and says a 12-hour overnight shift beats 24 hours or more. It says out-of-hours work should be compensated. One of its case studies praises psychological safety: even when engineers escalated, they were still regarded as competent.

Each of those rules is easy to agree with and hard to keep, so review the alert list each month and remove the pages that nobody acted on.

| Measure | What to track | Warning sign |
|---|---|---|
| Incidents per shift | Count problems, not alerts | More than 2 on average |
| Alerts per incident | Pages divided by incidents | Far above 1 |
| Night pages | Pages between local midnight and 06:00 | Rising over 21 days |
| Actionable rate | Pages that needed a human action | Lower than most pages |
| Toil share | Hours on repetitive work | Above 50 percent |

Nebius has not published its rotation size. If asked, answer with the figures above and say they are Google's, not Nebius's. Then say what you would do first on a new team: measure pages per shift for four weeks before changing anything. Measuring first is the cheapest way to learn where the load really sits.

Think of on-call health as a service you run for your own team. It has a load, a response time and a failure mode, which is people leaving. The measures in the table are the dashboard for that service, and reviewing them each month is as normal as reviewing an error budget.

#### 3. Error budgets turn a reliability argument into arithmetic

Picture a product engineer who wants to ship a risky feature on Friday, and you who want to delay it. Without a shared number, the argument becomes a contest of seniority and charm. The Google SRE book chapter Embracing Risk describes the way out. Product and SRE jointly set an error budget derived from the SLO. It is the amount of unreliability allowed in the period. While budget remains, releases ship. When it is gone, risk-taking slows. The book says this gives both sides a shared, objective metric so decisions do not depend on negotiating skill.

The same chapter warns that a budget policy only works if SRE has the authority to stop launches when the SLO is broken. The workbook's example policy is concrete. If the service exceeds its budget over the preceding four weeks, changes and releases stop except for P0 issues and security fixes, until the service is back within its SLO. The team must work on reliability if a code bug or process error caused the overrun. It may continue feature work if a company-wide network problem caused it. Disputes go to a named senior person, in the example the CTO. A policy with a named tie-breaker is what keeps the budget from becoming a suggestion.

Here is the arithmetic for a negotiation. A 99.9 percent SLO over 30 days allows 0.1 percent of 43,200 minutes, which is 43.2 minutes. A fictional 40-minute incident uses 92.6 percent of that. Say the number first. Then offer the product engineer a choice: spend the remaining 3.2 minutes of risk on the Friday release, or hold it until the budget recovers. A number said first turns the conversation from who is right into what the options cost.

To work with product engineers, bring the budget, not opinions. Offer cheap reliability: canary gates, feature flags and rollbacks. Ask what latency or error figure their users notice, and set the SLO from that. The same chapter adds that if the budget is exhausted so often that launches stall, the team can loosen the SLO.

The budget works because it turns a debate about feelings into a count of minutes that both sides can see. When the count is public, the decision moves to the policy, and the people involved can stop defending their positions.

**Say the budget in minutes, offer the engineer a choice, and let the policy make the decision.**

### How it fails

In simple words, these are the on-call and reliability failures that come up most often. Each row gives the symptom, the evidence that shows the cause, and the fix.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Toil treated as normal | The same restart happens every week, and nobody has counted it | No count of hours per month exists, so the task never reaches the list | Count occurrences and minutes per month, then rank by hours and by the cost of errors |
| 2 | Cheap task automated before the costly one | The team spends a month on a small task, while a 4-hour weekly chore continues | The work was chosen by annoyance, not by the break-even arithmetic | Compare hours per month with the cost to automate, and pick the one that pays back first |
| 3 | Overhead counted as toil | Meetings are put on the toil list, and the list loses its meaning | The definition was not used as a checklist | Apply the five tests: manual, repetitive, automatable, tactical, no lasting value |
| 4 | Runbook assumes expert knowledge | A new on-call stops at step 3 and waits for someone to wake up | Steps mix theory with commands, and no stop point is given | Put user impact first, one action per step, an expected result and a stop point |
| 5 | Stale runbook with confident steps | A step fails at 03:10 because the service changed last month | The date on the first line is old, and nobody reviewed it after the change | Review the runbook after every change to its service, and check the date on the first line |
| 6 | Pages nobody acts on | On-call fatigue grows, and people start to leave | The actionable rate is low, and no alert was ever removed | Review the alert list each month and remove or change the pages that needed no action |
| 7 | Night shifts too long | Night pages rise over three weeks and the team is tired | Shifts run 24 hours or more, and out-of-hours work is not compensated | Limit shifts to 12 hours, compensate out-of-hours work, and track the 21-day trend |
| 8 | On-call judged by feel | The team says on-call is fine, while two people are looking for other jobs | No pages-per-shift count exists | Track incidents per shift, alerts per incident, night pages, actionable rate and toil share |
| 9 | Release argued by seniority | Product and SRE argue, and the senior person wins | The minutes of error budget were never said aloud | Say the budget in minutes, offer options, and let the policy decide |
| 10 | Policy with no tie-breaker | The budget is over, but releases continue because nobody can enforce the freeze | The policy names no senior person who can stop launches | Name the freeze rule and the senior person who settles disputes in the written policy |

## Common mistakes and weak answers

Picture the interviewer's notes at the end of the round. Each weak answer leaves the same few marks, and each mark has a one-line fix you can rehearse.

- **Telling the story of the system, not of you.** Say your role, your decisions and your numbers. Name what you rejected, because a rejected option shows the interviewer that you weighed something.
- **Describing root-cause hunting while users suffered.** Say mitigate first, then dig. The Effective Troubleshooting triage step puts stopping the damage first.
- **No numbers.** "It was a big outage" loses. "A quarter of requests, 40 minutes, 18 percent of the monthly budget" wins, because each number gives the interviewer something to check.
- **Blaming a person or a team.** Say what the system allowed. Blame teaches colleagues to hide errors, and the next incident then hides more.
- **Actions that cannot be checked.** "We will be more careful" is not an action. Give an owner, a date and a measure. A reviewer can check the measure without asking you what you meant.
- **Claiming Nebius facts.** Say what you would build, and mark Google's figures as Google's. An interviewer who checks will find the difference, and the difference matters more than any single figure.
- **Rehearsed glory only.** Include something that went poorly and something lucky. It signals honesty, and interviewers trust a story that has a rough edge.
- **Treating on-call as a badge.** Pager load is a metric. Say how you measure it and cut it. Heroics that hide the load teach the team that the load is normal.

## Console troubleshooting practice

In simple words, each case gives you a situation, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone. Say each step out loud, as you would in the round.

The first case is a story you tell, not a command you run. The other four use the console. Commands that were not run in the source material are marked `(not verified here)`. Check their flags on your own system before you run them.

#### Case 1: the three-minute story for an outage you owned

Situation: the interviewer asks you to tell one incident story in three minutes, with you as the lead. You have one real incident in mind. If you do not have one ready, practise on the fictional post-mortem in Part 1 and replace the details with your own when you can.

What you check first:

1. Write the impact first: the share of users or requests, the minutes, and the errors. Use an estimate if you must, and write the method beside it.
2. Pull the timeline or chat log, and read the timestamps for the start of impact, the detection, the mitigation and the resolution.
3. Check the alert history for the time the alert fired. Use it to confirm the detection time.
4. Note two or three decisions. For each, write the option you rejected and why.
5. Note one change that you made afterwards, and the measure that shows it worked.

What the output tells you: if the impact has no number, the story is not ready. If the detection time is measured from the page and not from the start of impact, use the honest number and say what it means. If a decision has no rejected option, add one. If the change has no measure, it is a wish and not a change. Then time yourself. Three minutes is the limit.

The fix: rewrite the story in the five-part order: impact, role, decisions, result, change. Say it aloud, with a timer, three times. Stop at three minutes, even if you have more to say. The interviewer will ask for more if they want it.

<details><summary>Checkpoint: what are the five parts of the incident story, in order?</summary>

Impact, role, decisions, result, change. Start with the impact in numbers, and end with one measurable change.

</details>

#### Case 2: blameless post-mortem for a GPU node failure

Situation: this case is fictional. A GPU worker node in one serving pool went NotReady at 02:14 UTC. The scheduler moved its pods to other nodes. About one in six requests to that pool failed for 22 minutes. The interviewer asks you to write the post-mortem in blameless style, and to name the trigger and the root cause separately.

What you check first:

1. Confirm the node state and its events. Run `kubectl get nodes` and `kubectl describe node NODE_NAME` (not verified here).
2. Read the kernel log on the node for GPU fault lines. Run `dmesg -T | grep -i xid` (not verified here). Xid is the code that the NVIDIA driver writes for GPU errors.
3. Read the GPU state. Run `nvidia-smi` on the node (not verified here).
4. Read the kubelet log for the same window. Run `journalctl -u kubelet --since "02:00"` (not verified here).
5. Rule out memory pressure. Run `dmesg -T | grep -i "out of memory"` and read the lines around 02:14.
6. Build the timeline in order: the first kernel fault line, the NotReady event, the first alert, and the first mitigation.

What the output tells you: if the GPU fault lines come before the NotReady event, the GPU or its driver faulted first, and that is the trigger. If there are no GPU fault lines but the kernel log shows out-of-memory kills, memory pressure is the trigger. If the kubelet log shows a lost connection with no GPU or memory line, look at the node network or the control plane. This reading is reasoning, and the sources here do not verify it. Measure the detection time from the first fault line, not from the NotReady event, and mark any gap in the logs as a gap.

The fix: mitigate first. Cordon the node so no new pods land on it (`kubectl cordon NODE_NAME`, not verified here). Then drain the pods (`kubectl drain`, not verified here). Then replace or reset the GPU, following the vendor's own runbook. For the write-up, the summary names the system conditions and no person. The root cause is that the node health check did not remove a faulty GPU node from the pool. The actions are one prevent item, an automatic cordon on GPU fault lines, one detect item, a per-pool alert on NotReady GPU nodes with a window, and one mitigate item, a runbook step for the cordon. Reread the draft once for blame language before you share it.

<details><summary>Checkpoint: in this case, what is the trigger and what is the root cause?</summary>

The trigger is the GPU fault that set the event off. The root cause is the system flaw that let it reach users, which is that no health check cordoned the faulty node. Keep them as two separate lines in the write-up.

</details>

#### Case 3: on-call handoff with an incident still open

Situation: this case is fictional. It is the end of your shift. The incident has been open for two hours. The mitigation is in place, with the weight of one replica group set to 0 since 09:52. One hypothesis is still open: a cache budget change that is not yet confirmed. You are the commander, and the next engineer is starting their shift.

What you check first:

1. Read the state document and the chat for the last 30 minutes, so you know what was decided and what is still open.
2. Read the current mitigation at the source, such as the gateway weight, instead of trusting the notes.
3. Check the alerts that are firing now and the error rate. An alert still firing means the incident is not over.
4. List who holds each role, and who is awake and ready to take it.
5. Write the three facts a successor needs: the current mitigation, the open hypotheses, and the role holders.

What the output tells you: if the gateway weight reads 0, the mitigation holds. If an alert is still firing, the handover must say the incident is still open. If the open hypothesis has no owner in the state document, the successor will start it again from zero. If the gateway shows a weight other than 0, the notes are out of date, so trust the system and correct the notes before you hand over.

The fix: give the full briefing in the three facts. Say the explicit line: "You're now the incident commander, okay?" Stay on the call until the successor firmly acknowledges. Then tell the rest of the team who is in charge. Update the state document with the handover time and the new owner. Do not hand over at the end of a long shift with a short sentence. Shifts should be limited to 12 hours, as the on-call section says.

<details><summary>Checkpoint: what are the three facts a successor needs, and what is the handover line?</summary>

The current mitigation, the open hypotheses, and who holds each role. The handover line is "You're now the incident commander, okay?" The outgoing commander stays on the call until the successor acknowledges.

</details>

#### Case 4: a noisy alert, fixed at the rule and not the symptom

Situation: this case is fictional. A pager fires about 14 times a week for "pod restart count high" on a nightly batch job. Most restarts are harmless, and the job recovers on its own. The team's first response was to silence the alert on weekends. The on-call engineers say they are tired of it.

What you check first:

1. Pull the alert history for four weeks, and count the pages.
2. For each page, mark whether a human took an action. That gives the actionable rate.
3. Read the alert rule: what it measures, the time window, and what it pages on. Run `kubectl get pods` to see the restarts (not verified here).
4. Check whether the job's users or its outputs saw any failure in the same window. This is the user-facing signal.
5. Count alerts per incident: the number of pages divided by the number of real incidents.

What the output tells you: if 13 of 14 pages needed no action, the alert is noise. If the rule counts restarts and not failed work, it measures a symptom that does not threaten the SLO. If the failed-job count does not move when the alert fires, the alert should not page at all. If each restart storm does come with one real failure, keep the alert, but tie it to that failure.

The fix: do not just silence the alert, because silencing hides the signal and the next real failure hides with it. Change the rule to the user-facing signal, such as failed jobs over a longer window. Route the restart count to a ticket or a dashboard. Group related alerts so one incident gives one page. Add a runbook link that says what the on-call engineer should do. Then measure for four weeks: pages per shift and the actionable rate. Compare with the numbers you wrote down before the change.

<details><summary>Checkpoint: why is silencing the alert the wrong first fix?</summary>

Silencing hides the signal but leaves the rule as it was, so the next real failure is hidden too. The right fix changes the rule so it pages only on a symptom that needs a human action.

</details>

#### Case 5: escalating a suspected hardware fault to a vendor

Situation: this case is fictional. Two GPU nodes in your pool logged uncorrectable memory errors within one day. The vendor's support team is the only team that can replace the hardware or change the firmware. You are the commander of a SEV2 incident, and the mitigation is to drain the two nodes.

What you check first:

1. Confirm the fault is outside your control. Read the error lines with their timestamps on both nodes, and check whether the same firmware version runs on both. Check your own change history for the window to rule your own changes out.
2. Prepare the evidence bundle: the node names, the error lines with timestamps, the versions, what you already tried, and the impact in numbers.
3. Read the vendor's severity definitions and their escalation path. Nebius's own escalation path is not published, so use the vendor's documented route and say so.
4. Name one internal owner who speaks to the vendor, so the vendor does not get three different stories.
5. Record the time you escalated and the ticket number in the incident record.

What the output tells you: if the same error appears on several nodes after one shared firmware version, the vendor is the likely next step, and your own rollback may also help. If the error appears on only one node, the fault is more likely that node alone. If your own change log shows a config push in the same window, fix your side first and ask the vendor in parallel. This reading is reasoning, and no source here verifies it for a real vendor.

The fix: open the ticket with the impact in numbers, the severity you declared and why, the evidence, what you ruled out, and the specific ask, such as a node replacement or a confirmed firmware fix. Give the next update time, and keep to the update cadence of your severity table. Keep the mitigation running, with the nodes drained. Track the vendor's response against that cadence. Put the vendor timeline in the post-mortem, with any gap marked as a gap.

<details><summary>Checkpoint: what must the vendor ticket contain before you escalate?</summary>

The impact in numbers, the severity and the reason for it, the error lines with timestamps, the versions, what you ruled out, the specific ask, and the time of the next update. One internal owner keeps the thread.

</details>
