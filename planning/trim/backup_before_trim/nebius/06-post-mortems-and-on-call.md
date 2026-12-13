---
id: "tr-neb-06"
title: "Post-mortems, on-call and incident leadership"
sidebar_label: "6. Post-mortems and on-call"
sidebar_position: 6
description: "Interview practice for incidents and on-call: running an incident, roles and severity, blameless post-mortems and action items, toil, runbooks, on-call health and error budgets, with five practice cases."
---

# Post-mortems, on-call and incident leadership

This chapter is the interview-practice version of incident leadership for the Nebius Token Factory SRE loop. Part 1 covers how you run an incident and write a blameless post-mortem. Part 2 covers the work that comes after: toil, runbooks, on-call load and error budgets. This chapter keeps all of the source material, adds the basics for each part, a table of common failures and five practice cases at the end.

## Part 1. Running an incident and writing the post-mortem

### Basics before you start

In simple words, an incident is a period when a service does not work the way users expect. A post-mortem is the written review that comes after. It asks what happened, why, and what will change. On-call means you are the engineer who answers alerts for a service, including outside working hours. An alert is an automatic message that says something may be wrong. A page is an alert that reaches a person right away, often by phone.

Some terms come up again and again in this part.

- Incident. A period when users are affected, or are at risk, and someone must act.
- Incident commander. The person who leads the response and decides what happens next. This is a role, not a job title.
- Mitigation. An action that reduces harm to users right away, such as sending traffic away from a bad group. It does not have to fix the cause.
- Root cause. The deeper reason the harm happened.
- Severity (SEV). A level that says how big an incident is. SEV1 is the most serious level in the example table.
- Blameless. A review style that looks for the conditions in the system that allowed an error, and does not blame a person.
- Action item. A task from the review, with one owner, a due date and a way to check that it is done.

A tiny example: at 03:10 a page says that chat replies are slow. You name yourself the commander. You send traffic away from the bad group first. You write the post-mortem later, once users are fine.

### What the interviewer is testing

Picture the end of a long interview day. The interviewer leans back and asks about the worst night you have had on call, and you have a short time to answer before the next question.

The interviewer says: "Tell me about an incident you led." You have about three minutes. They are listening for numbers, for decisions you made under pressure, and for what you changed afterwards. Many strong engineers fail here because they tell a story about the system and forget to tell a story about themselves. The system matters, but the interviewer is deciding about you, so your part of the story has to be clear.

This part serves two stages of the loop. It sharpens the production-incident stress round, and it prepares the behavioural questions that follow your project deep dive. The job posting asks you to "detect, isolate and remediate incidents quickly using automation and runbooks, then lead post-mortems to prevent recurrence". It also asks you to "work with software engineers to make reliability a built-in feature". Each phrase maps to a section below. The first covers the incident itself, and the second covers what you do with the team afterwards.

Nebius has not published its on-call setup, its severity levels or its post-mortem template. Everything here about how a team could work comes from the Google SRE book and workbook, and from other reference books. Treat the severity table and the post-mortem template as examples to adapt, and say so in the interview. Saying that out loud is a sign of judgement, not weakness.

A realistic question in the interviewer's voice: "Tell me about the worst incident you have led. What was the impact, what did you decide, and what is different now because of it?"

A good answer to that question has a fixed order, and the order is what keeps you calm. Start with the impact, move to your role, then the decisions, the result and the change. Practise in that order every time, so that under pressure your voice follows the shape without you having to remember it.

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

#### 3. Severity definitions: tie them to customer impact and to a response

Picture two engineers arguing on a call about whether to wake a manager at night. The argument is not really about the bug. It is about how much the outage matters, and nobody agreed on that in advance. Severity answers two questions fast. How quickly must someone move, and who must be woken up? Without agreed levels, every incident gets argued about at the worst moment.

The table below is an example to adapt, not a standard. Nebius has not published its levels. The idea is to define each level by customer impact, then attach a response time and a communication cadence. The workbook chapter On-Call makes the same point with a table of response times: a revenue-impacting outage needs a response in 5 minutes, a stuck batch system 30 minutes, and a failing pre-launch backup only a ticket. Notice that the response time comes from the impact, not from how alarming the failure looks.

| Level | Customer impact, in plain words | Example for a token API | First response | Update cadence |
|---|---|---|---|---|
| SEV1 | Most users cannot use the service | Gateway returns errors for most chat requests | 5 minutes, page the commander | Every 15 minutes |
| SEV2 | A real share of users see a worse service | One replica group slow, 25 percent of requests affected | 15 minutes | Every 30 minutes |
| SEV3 | Few users affected or a workaround exists | One tenant on a rarely used model sees errors | Within working hours | Daily |
| Ticket | No user effect yet | Certificate expires in 20 days | Next planning round | None |

Pick the level from impact, not from how hard the bug looks. A small bug that breaks checkout can be a higher level than a loud failure that only hits an internal dashboard. Say in the interview that you can raise the level later and that raising it early is cheap.

A level is a setting, not a verdict. You can raise it when the impact grows and lower it when the damage is contained, and each change should be written in the incident record with its reason. Treating the level as a setting keeps people from arguing about a label when the real question is what the users are feeling now.

When an interviewer gives you an incident, declare a level within the first two minutes and say why. That is the habit the production-incident stress round drills. Saying the reason is what turns a declared level into a judgement the interviewer can follow.

#### 4. A blameless post-mortem has a fixed structure and measured impact

Picture a post-mortem meeting where the first question is who pressed the button. The room goes quiet, and the next person who makes a mistake learns to stay quiet too. An incident ends and someone must write it up. If the writing hunts for the person who pushed the button, the next engineer hides their mistake. The Google SRE book chapter Postmortem Culture says blame discourages escalation and can lead to incidents being hidden. A blameless post-mortem identifies contributing causes without blaming any individual or team. It assumes people acted in good faith with the information they had. Blameless does not mean nobody did anything. It means the review looks for the conditions that let the action happen.

The same chapter lists what triggers a post-mortem: user-visible downtime beyond a threshold, any data loss, an on-call intervention such as a rollback or traffic reroute, a long resolution time, and a monitoring failure. Define triggers before the incident, not after. A trigger agreed in advance is easy to apply on a bad day. A trigger invented afterwards looks like a judgement about the people involved.

The workbook chapter Postmortem Culture gives an example structure. This chapter uses a shorter version that the linter below checks. The shorter version keeps only the sections the linter needs, so you can see at a glance what a complete write-up contains.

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

Below is a complete worked example. It is fictional. The company, the people, the dates and the numbers are invented to show the shape. It is the input to the linter that follows, and the timeline section inside it was produced by the timeline builder. Read it the way you would read a colleague's draft, looking for what is missing and what is already clear.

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

#### 5. Action items are where most post-mortems fail

Picture the review meeting ending with a long list of actions and nobody assigned to check on them. Three weeks after the review, nobody can say what happened to the action items. The usual reasons are vague wording, shared ownership and no way to tell when an item is done. The workbook says to prefer changing automation and processes over asking people to behave differently, since human vigilance is unreliable. It says each item needs a single owner, a priority and a tracking reference, and a verifiable end state. Words like "improve" are hard to measure.

Classify every action by what it does. A **prevent** action stops the same failure from happening again, for example a canary gate. A **detect** action finds the failure sooner, for example a per-group alert. A **mitigate** action makes the response faster or safer, for example a runbook step. A prevent item is the one that changes tomorrow. A detect item makes the next outage shorter, and a mitigate item makes it less painful. The workbook says to include preventive fixes, not just mitigations. If all your items are detect and mitigate, you have described how to live with the failure.

| Weak action | Why it fails | Strong version |
|---|---|---|
| Improve monitoring | No end state, no owner | Add a per-group TTFT p99 alert with a 2 minute window, owned by one person, due on a date |
| Be more careful with config pushes | Relies on vigilance | Block promotion in the rollout tool when TTFT p99 exceeds the gate |
| Investigate cache sizing | Ends when someone gets bored | Replay the failing change in staging and show it is blocked |
| Team to add runbook | No single owner | One named owner, a drill time as the measure |

The workbook's example error budget policy adds a rule you can borrow. If a single incident consumes more than 20 percent of the error budget over four weeks, the team must hold a post-mortem with at least one P0 action item that addresses the root cause. P0 is the top priority label in that policy. The fictional example above used 18 percent, just under that line, and still produced a prevent item. The rule is a reason to take action items seriously, because a large incident triggers the policy rather than a vote.

The linter below enforces these rules: one named owner, an ISO due date, no vague opening verb, a measure that contains a number or the word zero, a known type, and at least one prevent item. ISO means the international date format, year first, such as 2026-04-11. It is crude on purpose. A linter cannot judge whether an action is wise, only whether it is checkable. Read the list of rules as the minimum that a checkable action needs.

```python
#!/usr/bin/env python3
"""Lint a markdown post-mortem against the structure and action-item rules.

Rules (each finding has a code):
  S1 a required section is missing
  M1 owner, status or incident date line is missing
  I1 the Impact section has no number
  A1 no action items table, or it lacks required columns
  A2 an action has no single named owner
  A3 an action has no ISO due date
  A4 an action starts with a vague verb
  A5 an action has no measurable end state
  A6 an action has an unknown type
  A7 there is no item of type prevent
  B1 blame language found
Usage: python3 c27_postmortem_lint.py postmortem.md   (exit 1 on any error)
"""
import re
import sys

REQUIRED_SECTIONS = [
    "summary",
    "impact",
    "detection",
    "timeline",
    "root cause and trigger",
    "what went well",
    "what went poorly",
    "where we got lucky",
    "action items",
]
ACTION_COLUMNS = ["action", "type", "owner", "due", "measure"]
ACTION_TYPES = {"prevent", "detect", "mitigate"}
VAGUE_STARTS = (
    "improve", "investigate", "look into", "consider", "review", "be more",
    "make better", "monitor better", "ensure", "try to", "think about",
)
NOT_AN_OWNER = {"", "tbd", "team", "everyone", "sre", "sre team", "all", "none", "?"}
BLAME_PHRASES = (
    "human error", "careless", "carelessness", "negligen", "was at fault",
    "fault of", "should have known", "forgot to", "failed to notice",
    "incompetent", "sloppy",
)
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEADING = re.compile(r"^#{2,3}\s+(.*?)\s*$")

class Finding:
    def __init__(self, level, code, message):
        self.level = level
        self.code = code
        self.message = message

    def __str__(self):
        return f"{self.level} {self.code} {self.message}"

def split_sections(text):
    """Return {lower-case heading: body text}. Level 2 and 3 headings count."""
    sections, current, body = {}, None, []
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            if current is not None:
                sections[current] = "\n".join(body)
            current, body = m.group(1).strip().lower(), []
        elif current is not None:
            body.append(line)
    if current is not None:
        sections[current] = "\n".join(body)
    return sections

def parse_table(body):
    """Return (header list, list of row dicts) for the first table in body."""
    rows = [l.strip() for l in body.splitlines() if l.strip().startswith("|")]
    if len(rows) < 2:
        return [], []
    cells = lambda l: [c.strip() for c in l.strip().strip("|").split("|")]
    header = [h.lower() for h in cells(rows[0])]
    out = []
    for line in rows[1:]:
        values = cells(line)
        if all(set(v) <= set("-: ") for v in values):
            continue
        out.append(dict(zip(header, values)))
    return header, out

def check_actions(body):
    findings = []
    header, rows = parse_table(body)
    missing = [c for c in ACTION_COLUMNS if c not in header]
    if not rows or missing:
        why = f"missing columns {missing}" if rows else "no table rows"
        return [Finding("error", "A1", f"action items table: {why}")]
    kinds = set()
    for n, row in enumerate(rows, start=1):
        label = f"action {n}"
        action = row["action"].lower()
        owner = row["owner"].strip().lower()
        if owner in NOT_AN_OWNER or " and " in owner or "," in owner or "/" in owner:
            findings.append(Finding("error", "A2", f"{label}: owner must be one named person"))
        if not DATE.match(row["due"]):
            findings.append(Finding("error", "A3", f"{label}: due must be YYYY-MM-DD"))
        if action.startswith(VAGUE_STARTS):
            findings.append(Finding("error", "A4", f"{label}: vague verb at the start"))
        measure = row["measure"]
        if not re.search(r"\d", measure) and "zero" not in measure.lower():
            findings.append(Finding("error", "A5", f"{label}: measure needs a number or zero"))
        kind = row["type"].strip().lower()
        if kind not in ACTION_TYPES:
            findings.append(Finding("error", "A6", f"{label}: type must be one of {sorted(ACTION_TYPES)}"))
        kinds.add(kind)
    if "prevent" not in kinds:
        findings.append(Finding("error", "A7", "no action of type prevent"))
    return findings

def lint(text):
    findings = []
    sections = split_sections(text)
    for name in REQUIRED_SECTIONS:
        if name not in sections:
            findings.append(Finding("error", "S1", f"missing section: {name}"))
    for field in ("owner", "status", "incident date"):
        if not re.search(rf"^\s*[-*]?\s*\**{field}\**\s*:\s*\S", text, re.I | re.M):
            findings.append(Finding("error", "M1", f"missing metadata line: {field}"))
    if "impact" in sections and not re.search(r"\d", sections["impact"]):
        findings.append(Finding("error", "I1", "impact has no number"))
    if "action items" in sections:
        findings.extend(check_actions(sections["action items"]))
    lowered = text.lower()
    for phrase in BLAME_PHRASES:
        if phrase in lowered:
            findings.append(Finding("error", "B1", f"blame language: {phrase!r}"))
    return findings

def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        findings = lint(handle.read())
    for f in findings:
        print(f)
    print(f"{len(findings)} finding(s)")
    return 1 if findings else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

Before you close a post-mortem, run every action through the question: could a stranger tell, in one minute, whether this is done? If the answer is no, rewrite the action until it passes, because a vague action is a promise nobody will keep.

Owners matter for a practical reason. When an action has several names on it, each name assumes another name will do it, and nothing ships. One person can ask for help, but one person is answerable for the result.

### How it fails

In simple words, these are the incident and post-mortem failures that come up most often. Each row gives the symptom that you or the interviewer would see, the evidence that shows the cause, and the fix. Read each row from left to right.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Story with no numbers | The interviewer cannot tell whether the incident was small or large | The answer is a chronology with no impact line | Start with the impact in numbers: share of users, minutes, budget used |
| 2 | Root cause hunted before mitigation | Users still see errors while the team writes theories | The timeline shows investigation before any traffic was moved | Mitigate first, keep the evidence, then dig for the cause |
| 3 | Roles overlap | Two people restart the same service and nobody updates customers | No one holds the commander role, and the chat shows several people changing the system | Name the four roles in one sentence, and let only operations change the system |
| 4 | Incident declared late | The problem is unsolved after an hour and no second team has been called | None of the three declaration signs was checked early | Declare when a second team is needed, customers see it, or it is unsolved after an hour |
| 5 | Severity argued on the call | The team debates waking a manager while users wait | The levels were never agreed, so each person uses their own | Define levels by customer impact, attach response times, and write each change with its reason |
| 6 | Blame in the write-up | The summary names a person, and colleagues stop reporting errors | The review looks for who acted, not for what the system allowed | Rewrite around system conditions. The linter flags blame language (rule B1) |
| 7 | Timeline built from memory | Detection time disagrees with the alert history | Times were typed from recall, not taken from the systems | Use the timestamps from the systems, and mark any gap as a gap |
| 8 | Detection measured from the page | Detection looks fast on paper, but users felt the fault for longer | The clock started at the page, not at the start of the impact | Measure from the start tag of the impact, and say the honest number aloud |
| 9 | Vague action items | Three weeks later, nobody can say what happened to the actions | No owner, no date, and words like "improve" with no end state | Use one owner, a date and a measure with a number. Run the linter rules A2 to A5 |
| 10 | No prevent item | The same outage happens again next quarter | Every action is detect or mitigate, so the cause was never addressed | Add at least one prevent item, such as a canary gate or a promotion block |

## Part 2. On-call, toil and error budgets

### Basics before you start

In simple words, toil is repetitive manual work that a computer could do, and that brings no lasting improvement. Overhead is the work that keeps a team running, such as meetings and planning. A runbook is a step-by-step guide for handling an alert. A service level objective, or SLO, is the reliability target for a service, such as 99.9 percent of minutes available. An error budget is the amount of failure the SLO allows in a time window. Pager load is the number of pages an on-call engineer receives per shift.

Some terms come up again and again in this part.

- Toil. Manual, repetitive, automatable work with no lasting value that grows with the service.
- Overhead. Work that keeps the team running, such as meetings, planning and reviews.
- Runbook. A short guide for one alert, with the steps to take and the result to expect.
- Pager load. Pages per shift. One incident can cause more than one page.
- SLO. The reliability target, written as a percentage over a window.
- Error budget. The allowed share of failure in the window, which is 100 percent minus the SLO.
- Release freeze. A pause on risky changes when the budget is used up.

A tiny example: a 99.9 percent SLO over 30 days leaves 0.1 percent of 43,200 minutes, which is 43.2 minutes of allowed downtime. A 40-minute outage uses most of that budget in one event.

### The core ideas

Picture a team that talks about on-call and reliability in feelings. Each idea below replaces a feeling with a count or a rule that both sides can check.

#### 6. Toil is the work that tells you what to automate

An on-call engineer restarts the same pod for the fifth time this week. Each restart takes four minutes, and it never gets better. That is toil. The restart is quick, which is why nobody complains about it. Toil is the sum of many quick things that wear people down over a quarter.

The Google SRE book chapter Eliminating Toil defines toil as operational work that is manual, repetitive, automatable, tactical, without enduring value, and scaling linearly with the service. Read the definition as a checklist. A task that fails one of the tests is not toil, and a task that passes all of them is a strong candidate for automation. Overhead such as meetings is not toil. Grungy work that leaves lasting improvement is not toil either. The chapter sets a goal of keeping toil below half of each SRE's time, because toil expands to fill all available time if left alone. It names burnout, slower feature delivery and talent leaving as harms.

The line that matters most is the difference between toil and overhead. Overhead is the work that keeps a team running, such as meetings and planning, and it does not shrink with automation in the same way. Toil is the repetitive work that a computer could do, and it is the work that deserves a ticket to remove it.

To prioritise, measure. For each recurring task, count how often it happens and how long it takes, and add the cost of mistakes. Then compare with the cost to automate. The workbook gives a break-even example. A fix that takes 120 working hours pays for itself after about 30 pages if each page costs about 4 hours to handle. The break-even point is the number to say in an interview, because it turns "this is annoying" into a decision.

Here is the arithmetic for a made-up task. A restart is needed 15 times a month at 20 minutes each. That is 300 minutes, or 5 hours a month. Automation that takes 40 hours pays back in 8 months. Compare that with a weekly certificate rotation of 90 minutes that has caused one outage. The rotation costs about 6 hours a month, but each failure is expensive, so it moves up the list. The repetition is what adds up, and the arithmetic makes that visible.

**Rank toil by hours per month and by the cost of getting it wrong, then automate the top of the list first.** In the interview, say how you would measure toil, not just that you want less of it.

#### 7. A runbook is for the engineer who is half asleep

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

#### 8. On-call health is measured, not felt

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

#### 9. Error budgets turn a reliability argument into arithmetic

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

## How to answer out loud

Picture a panel of two interviewers with a timer on the table, asking for an incident story and then a follow-up question about it. Use the same shape for every answer: impact, role, decisions, result, change. The eight prompts below are practice. Each outline is an order to speak in. Use your own real incident for the details.

1. **"Tell me about an incident you led."** Start with the impact line, because the interviewer needs the size before the story. Say "About a quarter of requests were slow for forty minutes." Then say whether you were commander and operator, or commander only. Name the decisions in order: mitigate with traffic weight first, delay root cause, communicate every 15 minutes. Close with the result in minutes, then one gate and one alert, each with a number. Expect "what would you do differently?" and answer with something concrete, not a general promise to be careful.
2. **"Tell me about a time you made a mistake in production."** Own the mistake in your first sentence, because hedging in the opening sounds like blame. Give the impact, then how you noticed and how you reverted. Then say what the system lacked that let one person cause it, and what you added so the next person is protected. Never blame a colleague, even when the colleague was involved. Expect "was anyone blamed?" and answer that the review asked what the system allowed, not who acted.
3. **"Tell me about a post-mortem you wrote or led."** Start by naming the structure, so the interviewer knows you have a method: summary, impact, timeline, cause and trigger, lessons, actions. Give one action with its owner, its date and its measure. Say how you ran the review so people spoke freely, for example by asking about the system first. Expect "what happened to the action items?" and have a closure rate ready, even if it is a rough one.
4. **"How do you decide an incident's severity?"** Lead with customer impact, because that is what the level is for. Then add SLO risk, which tells you how fast the budget is burning, and then the response time each level carries. Say that levels can be raised, and that you declare early. Mention the three signs from Managing Incidents, since they are a published reference point. Expect a scenario to classify, and say the level out loud before you give the reason.
5. **"Tell me about a time you reduced toil or on-call load."** Begin with the baseline, because a reduction without a starting number sounds like a feeling. Say the pages per shift or the hours a month. Then say how you measured it, what you automated, and the new number. Include one thing you chose not to automate and why, since it shows you can say no to a tempting project. Expect "how did you know it was worth it?" and give the break-even arithmetic from core idea 6.
6. **"Tell me about a time you pushed back on a release for reliability."** Lead with the budget, not with your opinion of the release. Give the SLO, the minutes consumed and the options you offered. Say that you looked for a way to ship safely, such as a flag or a smaller canary, because that shows you were trying to help the release happen. Expect "what if the VP overrides you?" and say you would record the risk and escalate through the agreed policy, not around it.
7. **"Tell me about a time an incident was handed over, or you took over one."** Describe the briefing first, then the explicit line "You're now the incident commander" and the moment the outgoing person stayed on the call until you acknowledged. Say what you wrote in the state document. Say what you checked on taking over: the current mitigation, the open hypotheses, and who holds each role. Expect "what if the handover is unclear?" and answer that you would ask for those three facts again before touching anything.
8. **"Tell me about a time you worked with developers to make a service more reliable."** Pick one concrete change, such as a readiness check that tests generation, a retry budget, or a load-shedding path. Show how you made it the developers' problem too, and use data to do it. State the measurable result, then say how the developers owned it afterwards, since ownership is what keeps the change alive. Expect "what did they resist?" and be honest about the answer, because a little resistance is normal.

Rehearse each answer aloud and time it. Three minutes is enough, and a shorter answer with a clear number beats a longer one without one.

## Worked scenarios

Picture a Monday review where a colleague hands you a draft post-mortem that has already caused trouble, and asks you to fix it before it goes out.

### Scenario 1: repair a weak post-mortem

A teammate hands you the bad fixture. The Summary says "Human error during a config push broke the endpoint". The action table says "Improve monitoring" owned by everyone, and "Be more careful with config pushes". Read the draft as its reader will. The person is the story, and nothing in the action table can be checked.

Run the linter first, so the list of problems comes from a rule and not from your mood. It reports fifteen findings, from missing sections to blame language. Take them in order of value, not in the order the linter prints them. First, rewrite the summary without a person in it: "A config change reduced the cache budget and the rollout tool promoted it." Second, add the impact numbers. Third, replace each action using the table in core idea 5.

The actions become: add a canary latency gate (prevent), add a per-group alert with a 2 minute window (detect), add a gateway weight step to the runbook (mitigate). Each has one owner, a date, and a measure such as "replay of the failing change is blocked in staging". The good fixture is the result, and the linter reports zero findings on it. Each new action passes the same checks the linter applies, which is why the zero result is worth showing.

A good post-mortem reads as a plan. The reader should finish it knowing what changed, who will check it, and how they will know it worked.

### Scenario 2: timeline and time-to-resolve from messy notes

Picture the notes after the call, written in a hurry and out of order. You were commander. At the end of the incident you have seven lines of notes. The builder parses them, sorts them and computes three figures from the start tag. The fixture notes give detect at 19 minutes, mitigate at 40, resolve at 113.

Read each number on its own before you add them up. Detect at 19 minutes is slow for a tail-latency fault: the alert needed five bad minutes and looked at the global p99. Mitigate at 40 minutes shows 21 minutes between page and mitigation, which was acceptable for a first response of this kind. Resolve at 113 minutes is long because the rollback was verified slowly. Each number points to a different action: alert design, runbook, rollout speed.

The builder measures from the moment impact started, not from the page. If you measure from the page, your detection delay disappears and your numbers look better than the users' experience. Use this definition in interviews and say it aloud, because it is the honest starting point.

```python
#!/usr/bin/env python3
"""Turn timestamped incident notes into a timeline table and compute
time-to-detect, time-to-mitigate and time-to-resolve.

Note format, one per line:
    2026-03-14 09:12 UTC - Replica set 2 rolled out [started]
    2026-03-14 09:31 UTC - Pager fires on TTFT p99 [detected]
Optional tags: started, detected, mitigated, resolved. Lines starting with
# and blank lines are ignored. All times are measured from the "started" tag.

Usage: python3 c27_timeline_builder.py notes.txt
"""
import re
import sys
from datetime import datetime, timezone

TAGS = ("started", "detected", "mitigated", "resolved")
LINE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::\d{2})?\s*(?:Z|UTC)?\s*[-|]\s*"
    r"(.+?)(?:\s*\[(\w+)\])?\s*$"
)

class NoteError(ValueError):
    pass

def parse_notes(text):
    """Return a list of (datetime, text, tag-or-None) sorted by time."""
    events = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = LINE.match(line)
        if not m:
            raise NoteError(f"line {number}: cannot parse {line!r}")
        day, clock, what, tag = m.groups()
        if tag is not None:
            tag = tag.lower()
            if tag not in TAGS:
                raise NoteError(f"line {number}: unknown tag [{tag}]")
        when = datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M")
        events.append((when.replace(tzinfo=timezone.utc), what.strip(), tag))
    events.sort(key=lambda e: e[0])
    return events

def tag_times(events):
    """Map each tag to its first time. A repeated tag is an error."""
    found = {}
    for when, _what, tag in events:
        if tag is None:
            continue
        if tag in found:
            raise NoteError(f"tag [{tag}] used twice")
        found[tag] = when
    return found

def compute_metrics(events):
    """Return minutes for time_to_detect, time_to_mitigate, time_to_resolve.

    A metric is None when its tag is missing. Order must be
    started <= detected <= mitigated <= resolved.
    """
    found = tag_times(events)
    if "started" not in found:
        raise NoteError("no [started] tag: cannot measure from impact start")
    order = [t for t in TAGS if t in found]
    for a, b in zip(order, order[1:]):
        if found[b] < found[a]:
            raise NoteError(f"[{b}] happens before [{a}]")
    start = found["started"]

    def minutes(tag):
        return None if tag not in found else (found[tag] - start).total_seconds() / 60

    return {
        "time_to_detect": minutes("detected"),
        "time_to_mitigate": minutes("mitigated"),
        "time_to_resolve": minutes("resolved"),
    }

def format_minutes(value):
    if value is None:
        return "not recorded"
    return f"{value:g} min"

def build_timeline(text):
    """Return the markdown timeline section for the given notes."""
    events = parse_notes(text)
    metrics = compute_metrics(events)
    lines = ["## Timeline", "", "| Time (UTC) | Event | Marker |", "|---|---|---|"]
    for when, what, tag in events:
        lines.append(f"| {when:%Y-%m-%d %H:%M} | {what} | {tag or ''} |")
    lines += [
        "",
        f"- Time to detect: {format_minutes(metrics['time_to_detect'])}",
        f"- Time to mitigate: {format_minutes(metrics['time_to_mitigate'])}",
        f"- Time to resolve: {format_minutes(metrics['time_to_resolve'])}",
        "",
    ]
    return "\n".join(lines)

def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    try:
        with open(argv[1], encoding="utf-8") as handle:
            print(build_timeline(handle.read()))
    except (OSError, NoteError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

Here is the notes file that produced the timeline in the example. Each line is one event, and a tag at the end marks a milestone.

```text
# Fictional incident notes: slow chat endpoint after a config change
2026-03-14 09:12 UTC - Rollout of config v42 to replica group B begins [started]
2026-03-14 09:31 UTC - Pager fires: TTFT p99 above 4 s for 5 minutes [detected]
2026-03-14 09:35 UTC - On-call declares SEV2, takes commander role
2026-03-14 09:44 UTC - Preemption counter rising only on group B pods
2026-03-14 09:52 UTC - Group B set to weight 0 at the gateway, p99 recovers [mitigated]
2026-03-14 10:40 UTC - Config v41 restored on group B, traffic ramped back
2026-03-14 11:05 UTC - SLO burn back to normal, incident closed [resolved]
```

### Scenario 3: negotiate a Friday release with a budget in hand

Picture a Friday afternoon request arriving in the team channel. A product engineer wants to ship a new model version on Friday at 16:00. The SLO is 99.9 percent monthly availability. Earlier this month a 40-minute partial outage affected all traffic. The budget is 43.2 minutes, so 3.2 minutes remain.

Say it plainly first, because the number is the neutral party in the room. "We have 3.2 minutes of budget left this month. A bad canary on this release could cost more than that in five minutes." Do not say no. Offer three options. Ship Monday with a 5 percent canary and a latency gate. Ship Friday behind a flag with a one-line rollback. Or ship Friday with a smaller scope. Ask which option the product engineer prefers.

If the engineer insists on a full Friday rollout, follow the policy. The policy decides here, not your persuasion. The workbook's policy freezes changes except P0 and security fixes when the budget is exceeded, but the budget here is not yet exceeded. So record the risk, set a rollback owner, and agree on the trigger for rolling back. Then report at the Monday review what it cost.

Keep the Monday review short. Name the risk, the owner, the trigger and the cost, in that order, and let the policy and the numbers carry the argument.

## Drill questions

Picture the interviewer asking the questions below in a row, with no notes allowed. Answer each one aloud before you open it.

<details><summary>1. What are the four incident roles in the Google SRE book, and which one may change the system?</summary>
Incident command, operations, communication and planning. Only operations should modify the system. The commander holds any role not delegated.
</details>

<details><summary>2. State three conditions for declaring an incident.</summary>
A second team is needed, the outage is customer-visible, or the problem is unsolved after an hour of focused analysis.
</details>

<details><summary>3. What is the handover line, and what must the outgoing commander do after saying it?</summary>
"You're now the incident commander, okay?" They stay on the call until the successor firmly acknowledges, then tell everyone else who is in charge.
</details>

<details><summary>4. Name three things that should trigger a post-mortem.</summary>
User-visible downtime beyond a threshold, any data loss, an on-call intervention such as a rollback, a long resolution time, or a monitoring failure. Any three.
</details>

<details><summary>5. What are the three action types in this chapter and why must one be prevent?</summary>
Prevent, detect and mitigate. Without a prevent item you have only described how to live with the failure.
</details>

<details><summary>6. Rewrite "Improve monitoring" as a good action.</summary>
"Add a per-group TTFT p99 alert with a 2 minute window", one named owner, a due date, and a measure such as detection of a synthetic fault under 5 minutes.
</details>

<details><summary>7. What is toil, and what is the Google goal for it?</summary>
Manual, repetitive, automatable, tactical work with no enduring value that scales with the service. The goal is to keep it below half of each SRE's time.
</details>

<details><summary>8. A fix costs 120 hours and each page costs 4 hours. When does it pay off?</summary>
After about 30 pages, since 120 divided by 4 is 30. This is the workbook's example.
</details>

<details><summary>9. What on-call limits does the Google SRE book give?</summary>
No more than 25 percent of time on-call, at least 50 percent on engineering, at most two incidents per 12-hour shift, and 8 engineers for a single-site rotation.
</details>

<details><summary>10. A 99.9 percent monthly SLO has how many minutes of budget in 30 days?</summary>
0.1 percent of 43,200 minutes, which is 43.2 minutes.
</details>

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

The first case is a story you tell, not a command you run. The other four use the console. Commands that were not run in the source material are marked `(not verified here)`. Check their flags on your own system before you run them. The full list is at the end of this chapter.

#### Case 1: the three-minute story for an outage you owned

Situation: the interviewer asks you to tell one incident story in three minutes, with you as the lead. You have one real incident in mind. If you do not have one ready, practise on the fictional record in Scenario 2 and replace the details with your own when you can.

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

The fix: mitigate first. Cordon the node so no new pods land on it (`kubectl cordon NODE_NAME`, not verified here). Then drain the pods (`kubectl drain`, not verified here). Then replace or reset the GPU, following the vendor's own runbook. For the write-up, the summary names the system conditions and no person. The root cause is that the node health check did not remove a faulty GPU node from the pool. The actions are one prevent item, an automatic cordon on GPU fault lines, one detect item, a per-pool alert on NotReady GPU nodes with a window, and one mitigate item, a runbook step for the cordon. Run the linter on the draft before you share it.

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

## Not verified here

- The Google SRE figures in this chapter (25 percent on-call, 50 percent engineering, two incidents per shift, 8 engineers, the 43.2 minute budget) are quoted from the source. They were not checked against the book text in this rewrite.
- The workbook figures (the 5 and 30 minute response times, the 20 percent budget policy, the 120 hour break-even example, the 21-day trend and the 12-hour shift limit) come from the source and were not checked against the workbook.
- Nebius has not published its on-call setup, severity levels, post-mortem template or rotation size. Everything about Nebius in this chapter is the source's statement, not a verified fact.
- The job posting phrases quoted in "What the interviewer is testing" come from the source and were not checked against the live posting.
- The worked examples, the notes file and the post-mortem example are fictional, as the source states.
- The GPU and Kubernetes commands in Cases 2, 4 and 5 (`kubectl`, `nvidia-smi`, `journalctl`, `dmesg` Xid lines) were not run in the source material. The Xid description is general background and was not checked on a GPU node.
- The reasoning readings of the output in Cases 2 and 5 are not verified against real logs or a real vendor.
- The "six-section" runbook template mentioned in core idea 7 is named in the source but its section names are not included in this chapter.
- The source cites "other reference books" for some points. The source did not list which books, so this chapter uses that plain wording.
- The source's review of the linter and the timeline builder was not run again in this rewrite. The code is copied from the source and was not executed here.
