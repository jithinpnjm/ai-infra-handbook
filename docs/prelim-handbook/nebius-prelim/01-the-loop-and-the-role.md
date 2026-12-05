---
id: "ph-n20-01"
title: "The Nebius loop and the role"
sidebar_label: "1. The loop and the role"
sidebar_position: 1
description: "What the Nebius SRE interview tests, how it runs, and the job posting line by line."
---

# The Nebius loop and the role

## 20.1 The Nebius loop and how to use this volume

![The Nebius Senior SRE interview loop](/img/linux-prelims/nb-201-loop.jpg)

*Figure: Interview stages, what each tests, evidence tags and how to use the volume.*

### What the interviewer is testing

Imagine the moment the email lands. It is short and friendly, and it says only "we would like to talk". You have the job posting open, a handful of anonymous reports from people who sat a similar loop, and a volume of 30 chapters in front of you. The first practical question is this: which stage does each chapter serve, so that you do not spend a week preparing for the wrong one?

This chapter is the map, so it serves every stage, including the very first conversation. Think of it as the page you keep open while you study. The recruiter call asks about your career, your skills and your interest. The official page tells you to have your resume and the job posting ready, so expect questions about both. Chapter 20.2 takes that posting apart line by line, and it is the next thing to read.

Evidence tags appear throughout this volume, and they mean the same thing in every chapter. They tell you what kind of source stands behind a statement. [official] means a Nebius page. [report] means an anonymous candidate report. [vendor] means Nebius marketing. [gap] means Nebius has not published it. Every Nebius fact in this chapter was read from the official interview page or the job posting on 2026-11-09, or comes from the research notes in the volume plan.

A question like the one below can open the recruiter call, and it has no single right answer. It is open on purpose: "Tell me about the systems you have run in production, and which part of inference reliability you would want to own first."

### The core ideas

#### 1. The process, stage by stage

Suppose you send your CV on a quiet morning and wait. The official page says you will hear back within three business days. That reply is the first gate, and the rest of the loop only opens if it goes well. You start by sending a CV. Then comes a recruiter call with a talent specialist, who is the person who checks that your background fits the role before engineers spend their time on you. After that come three technical interviews of 60 to 90 minutes each, run by interviewers from different teams. The last step is a final hour with a team leader. After that you discuss an offer with the recruiter and the team lead.

The page says the interviews can be spread across several days. It also says that after each interview your recruiter contacts you within a week to talk about the meeting and the next steps. That follow-up matters, because it is how you learn where you stand between rounds. The page names Zoom for every video interview.

The page describes the technical content as formats, not as a fixed order. The initial interview covers your experience with languages, operating systems, databases and other technologies. It includes questions on service management, Linux, Unix and networks, at least one coding or algorithms task, and practical tasks in the Linux console. The technical interview is a standardised session on coding, troubleshooting and debugging. The system design interview asks you to design all or part of a distributed system, estimate the compute it needs and discuss storage and processing trade-offs. A distributed system is one that runs on several machines that talk to each other, so a failure on one of them is a normal event to plan for.

The final meeting is a conversation with a team leader about the team and its projects. You may get extra technical questions, and the page says you are told in advance. Being told in advance is useful, because it lets you change your preparation for that hour.

| Stage | What Nebius states | Tag | Prepare with |
| --- | --- | --- | --- |
| CV review | Reply within 3 business days | [official] | Chapter 20.2 |
| Recruiter call | Career, skills, interest | [official] | This chapter, 20.2 |
| Initial interview | Languages, OS, databases, Linux, networks, one coding task, console tasks | [official] | 20.3 to 20.8 |
| Technical interview | Coding, troubleshooting, debugging | [official] | 20.3 to 20.11 |
| System design | Design a distributed system, estimate resources, trade-offs | [official] | 20.12 to 20.17 |
| Final hour | Team leader, projects, possible extra technical questions | [official] | 20.27, 20.28 |

Treat this table as the only firm structure you have. Everything after it about order and content is softer, and you should hold it loosely until your recruiter confirms the details.

#### 2. What is known and what is not

Imagine a friend asks you what the interview will cover, and you want to answer precisely. The honest answer is that Nebius has published more than many companies do, and less than you would like. Nebius has published the stages, the formats, the tips, the setup checklist and a reading list. Nebius has not published a scoring rubric, the order of the three technical interviews, how many problems each includes, or what the interview teams are. The page lists areas that are assessed: Linux and networking, console tools, handling common service operation issues, writing working and testable code, system design, and algorithms and data structures. It gives no weights and no pass mark. [official] for the list, [gap] for everything else here.

The list is useful, but it is a list of topics and not a list of questions. A topic such as "handling common service operation issues" can mean a question about a restart loop, a slow dashboard or a full disk. You will only learn which one from your recruiter or from the room itself.

Nebius also has not said whether a take-home task or a long project deep dive is part of the SRE loop. A take-home task is a problem you solve on your own time and send back. The page only says the final meeting may include extra technical tasks. One candidate report mentions a stage where you solve a production incident in 30 minutes. The official page does not name that stage. So the incident round in this volume is [report] only.

The practical result is simple. **Prepare for the hardest plausible loop and learn the real one from your recruiter.** The questions in section 9 are how you do that. Preparing for the hard version costs you little if the loop turns out to be easier, and preparing only for the easy version can leave you exposed if it is not.

The gaps in this section are not a reason to wait. Read them as a to-do list. Each unanswered question is one that your recruiter can answer in a short email, and each answer narrows the preparation you need to do. A gap that you have named and tracked is far easier to work with than a gap you only sense in the middle of a round.

#### 3. How the candidate reports differ, and what to make of it

Imagine two people who sat interviews for similar SRE jobs and then compare notes. One says the whole process took about a week. The other says it dragged on for one to three months. Both are telling the truth about their own experience, and neither tells you what the next candidate will face. That is the situation with the reports in this section.

You will find reports that disagree with each other. That is normal here, and you should read them as a range, not as promises. The research found only about four Nebius-specific reports, and none for this exact role. Several pages could not be fetched in full.

| Report | What it said | Tag |
| --- | --- | --- |
| Amsterdam SRE | Four stages: Linux troubleshooting on the command line for an hour, two easy or medium algorithm problems for an hour, system design for an hour, then a 30-minute production-incident "stress interview". Topics seen included file descriptors, syscalls and a file a service could not read where chmod did not help. | [report] |
| Dublin SRE or DevOps | A recruiter screen, then up to six or seven rounds. | [report] |
| London Senior SRE | Five rounds, mostly junior-level questions, no proper system design, some rescheduling and poor communication. | [report] |
| Czech Senior SRE, June 2025 | About a week, no offer, an interviewer without a technical background. | [report] |

Two things stand out. The number of rounds ranges from about four to seven, while the official page says three technical interviews plus a final hour. The duration also differs. The page suggests days, and the reports say one to three months.

Reasons are my reasoning, not facts. Different teams may run different loops. The reports span years and offices. Anonymous reports also skew toward bad experiences, because people who had a smooth process rarely write about it.

What to do with it: prepare for the Amsterdam version, because it is the most detailed and the hardest. Expect some rounds to be easier than you prepared for. Do not read the easy reports as a reason to skip system design, because system design is the stage that the official page describes most clearly.

A useful habit is to turn each report into a question for your recruiter. The Amsterdam report makes you ask whether there is an incident round. The Czech report makes you ask how long the process usually takes. The reports cannot answer those questions for you, but the recruiter can, and the answer replaces a guess with a fact that you can plan around.

#### 4. How interviews are scored, in general

Suppose the end of a technical round. The video call closes, and you wonder what the person on the other side of the screen wrote down. This is the shortest section, because Nebius has said very little. The official page does not publish a rubric. It publishes advice on how to behave, in these words: "Articulate your thought process aloud." It also says not to hesitate to ask for a hint, to offer alternative solutions, to review your code for errors before submitting, and that "You can use any technology and any language." It adds that you should tell the interviewer if you find a better answer later and adjust gracefully if the problem's parameters change.

From that advice you can see what the interviewer is allowed to see. They see your reasoning, how you use a hint, whether you can compare options and whether you check your own work. Nebius has not said that these are scored, or how. My reading, labelled as inference, is that an interviewer writes notes on exactly these things. So behave as if every one of them goes into the notes.

Think of the interviewer as a careful colleague who must explain your work to someone else later. That colleague needs enough detail to write a fair note, and a silent solution gives them very little to write.

This reading also gives you a plan. A correct answer with no reasoning shows less than a partly correct answer with a clear chain of thought. A hint taken well can look better than a silent struggle. **Make your reasoning visible, because that is the only thing you control.** You cannot control whether the problem suits you on the day, but you can control how clearly you talk while you work on it.

#### 5. The think-aloud protocol as a script

You get a problem and your mind goes quiet. The interviewer cannot hear quiet. Many good engineers have frozen at this point, not because they lack skill, but because speaking while thinking feels unnatural. This script gives you words to say in a fixed order, so you speak even when you are not sure. It works for coding, console, design and incident rounds. I wrote it from the official advice above, so it is a technique, not Nebius policy.

1. Restate the problem in one sentence. Say: "So the input is ..., the output is ..., and the limit is ...". This shows that you understood the task before you began to solve it.
2. Ask two clarifying questions. Say: "Can the input be empty? What size should I plan for?" The answers change the solution, so asking is part of the work and not a delay.
3. Say your plan before you act. Say: "My first approach is X. It costs about Y. I will start with that and improve it if there is time." The interviewer can then comment on the plan before you spend the time on it.
4. Work in small steps and name each one. Say: "Now I am parsing the line. Next I will count." Each named step gives the interviewer a place to follow you.
5. Check as you go. Say: "Let me test this on a small example." A small example catches most mistakes before they grow.
6. Review at the end. Say: "Let me read it once for off-by-one errors and empty input." An off-by-one error is a mistake where a loop or index is one step too far, and it is one of the most common bugs in a finished solution.
7. Offer an alternative. Say: "A different way is Z, which trades memory for speed. I would pick it if ..." Offering a second option shows that you know more than one way, even when you only build one.

In a console round the same seven steps become: state the symptom, say what you will check first and why, run one command, say what the output means, and name your next hypothesis. In a design round step 3 is where you state your assumptions and numbers. In an incident round step 3 is where you say what you will do to protect users before you know the cause. Chapter 8 has the coding version with timing, and chapter 26 has the incident version.

Say your numbers out loud with their units. Say "about 40 gigabytes of KV cache per replica", not just "40". The interviewer cannot check what they did not hear. The KV cache is the memory that holds the attention data for tokens a model has already processed, so a number for it means little without the unit and the context.

Practise this script until the sentences are boring. Then they are free when stress arrives. A script you have said a dozen times in your kitchen will come out of your mouth on the day, even when your head is busy.

Rehearsal works best with a friend who plays the interviewer. Ask them to stay quiet while you speak, and to interrupt only when you go silent. After the practice, ask them one question: could they repeat your plan back to a colleague? If the answer is yes, your reasoning is visible enough. If the answer is no, the script needs more of the small named steps in the middle.

#### 6. How to handle being stuck

Think of the middle of a coding problem. You have tried one idea, it fails, and the next idea does not come. You will get stuck. Everyone does, and the page itself tells you that asking for a hint is fine. The mistake is not being stuck. The mistake is staying silent about it.

Use this order. First, say it plainly: "I am not sure how to get below this complexity." Second, shrink the problem. Solve a smaller case by hand and say what you see. Third, say what you do know: "I know the answer must visit every item once, so I need a way to find the partner quickly." Fourth, ask a specific question: "Would a hash map be the right direction here?" A specific question is a better hint request than "I give up". Fifth, offer the slow answer and improve it: "The brute force is quadratic. Let me write that first, then look for the speed-up." Quadratic means the work grows with the square of the input, so a larger input costs much more time than it first seems to.

A rule I suggest, and label as my advice: do not stay silent for more than half a minute. If you need to think, say "I need a moment to think about X", and then do. The interviewer can wait with you, but only if they know that you are still working.

#### 7. Logistics: Zoom and the setup checklist

Consider the evening before your first video call. The link has arrived, the laptop is charged and you want to know that nothing will fail in the middle of a sentence. The official page names Zoom for all video interviews and tells you to install it beforehand. Its checklist has four items: a stable internet connection, headphones to reduce background noise, a tested microphone and headphones, and a tidy background. [official] That is the whole list.

My advice, not Nebius policy: join a Zoom test meeting the evening before, and keep a phone hotspot ready as a second connection. A hotspot is a mobile phone that shares its data connection with your laptop, so a broken home network does not end the interview.

Ask the recruiter what the shared editor or terminal will be. The page says any language is allowed and mentions Python and Go as examples. It also suggests practice on LeetCode or HackerRank, which are websites with practice problems for coding interviews. It does not say which editor is used, and Nebius has not published that. Chapter 8 teaches you to be fluent in a plain editor with no autocomplete, which is the safe choice. If you can only write code when your editor finishes your sentences, the first unfamiliar setup will slow you down.

Your background matters too. A tidy background means nothing that distracts the interviewer, such as an open laundry basket or a bright window behind you. Test it on the call itself, because what you see in the preview is what they see.

#### 9. Questions to ask the recruiter this week

Imagine the recruiter has just replied to your CV and asks if you have any questions. This is the moment to turn a vague plan into facts. You have a recruiter who must reply to you, so use that. Five questions turn the gaps in section 2 into facts.

First, ask which technical interviews will take place and in what order, and how long each is. Say: "I am preparing for a console round, a coding round and a design round. Are those the right three?" Second, ask about languages and environment: "Which language may I use, and will it be a shared editor, a terminal or my own machine?" Third, ask about project work: "Is there a project deep dive or a take-home task, and if so for how long?" Fourth, ask which teams the interviewers come from, because the page says they come from different teams, and ask whether the role's day-to-day work is closer to the platform or the infrastructure side. Fifth, ask for the timeline and the status of the posting, because the posting I fetched is dated 27 Jul 2026 and shows "4 months ago" in the aggregator copy. Ask whether the role is still open. An old posting may be closed, or it may have been renamed, and the recruiter can say which.

Write the replies down as they come in, next to the chapter each one affects. A reply that the coding round is the hardest stage, for example, tells you to move Part C up your list. The answers are only useful if you connect them to what you study next.

Ask for the format, not the questions themselves. A recruiter can tell you how long each round runs and what it covers, but they will not give you the actual prompt.

### How to answer out loud

Think of the first conversation. The recruiter asks a question, you start to answer, and the first minute of what you say sets the tone for the rest of the call. These are the likely questions in the first conversation. The order of speaking matters more than the exact words, so the outlines below show the order.

**Question 1. "Tell me about yourself and your background."** Imagine you are a little way into your answer and the recruiter is still listening. Speak for about two minutes. First, give your current role in one sentence. Second, describe one system you ran in production, with one number such as traffic, cluster size or an uptime figure you can defend. Third, describe one incident you handled, and what you changed afterwards. Fourth, explain why this role: it is about reliability of GPU inference, and your next step is to move from general DevOps into that. Expect the follow-up "what was your part in that system?", so know the answer without hedging.

**Question 2. "Why Nebius, and why this role?"** Picture yourself asked this with no notes in front of you. Use only what is public. The posting says the role owns reliability, performance and observability for the inference stack of Token Factory, and that the platform serves text, vision, audio and multimodal models. Say what attracts you in your own words, for example the combination of autoscaling, telemetry and incident work on GPUs. Do not claim knowledge of internal systems. If you are asked what you know about Token Factory, give the public points from chapter 20.2 and say you would like to learn the rest.

**Question 3. "Which part of this job is your weakest?"** This question tests honesty more than knowledge. Name a real gap from your self-assessment in chapter 20.2, then say what you did about it this month. For example, you might say you have not run vLLM in production, so you ran it on a laptop and read its metrics. A specific gap with a specific action sounds stronger than a hidden gap, and it is also the answer that is easiest to defend under a follow-up question.

**Question 4. "Do you have questions for us?"** The interviewer has been waiting for your questions, and a blank answer suggests you have not thought about the role. Ask two. One about how the team measures reliability for inference and what the on-call load looks like. One about what the first 90 days include.

### Worked scenarios

#### Scenario 1. You freeze during the coding round

The interviewer gives you: "Given a log of request times, find the busiest one-minute window." You read it twice and nothing comes. Say so. "I want to be sure of the input first. Are timestamps sorted? Can there be millions of lines?" The answer is probably yes to both.

Now shrink it. With five timestamps, you could count by hand. "For each timestamp I could count how many fall in the next 60 seconds. That is quadratic." Then ask the specific question: "Since they are sorted, could two pointers do this in one pass?" Two pointers means two indexes that move through the sorted list together, so each timestamp is visited only a fixed number of times. Even if the interviewer smiles, you have shown the full path from slow to fast. Write the slow version if the fast one does not come. Then test it on an empty log and a single line. Chapter 20.9 covers the sliding window pattern in depth.

#### Scenario 2. A console round with a silent terminal

You get a shell and the sentence "the service is slow". Do not type yet. Say: "First I want to know what slow means. Since when, for whom, and what changed?" Then say what you will run and why: "I will start with load, memory and disk pressure, because they take a few seconds and rule things out." Run one command. Read the output aloud: "Load is high but CPU is idle, so the machine is waiting on something, probably disk or locks."

Each step costs ten seconds of speech and gives the interviewer a reason to believe your method. Chapter 20.3 gives the first-minute order and chapter 20.4 the file and permission puzzles that one report mentions. If the terminal is silent for a moment while the command runs, say so. Silence while a command is working is fine, but silence while you think is not, and the interviewer cannot tell the two apart unless you speak.

### Drill questions

<details><summary>1. List the stages of the Nebius loop in order, with the time limits the official page gives.</summary>
CV review with a reply in three business days. A recruiter call. Three technical interviews of 60 to 90 minutes each, run by interviewers from different teams. A final hour with a team leader. Then an offer discussion. The recruiter follows up within a week after each interview.
</details>

<details><summary>2. Name three things the official page tells you to do during a technical interview.</summary>
Say your thought process aloud, ask for a hint when needed, offer alternative solutions, review your code before submitting and adjust gracefully if the problem changes. Any three of these is a full answer.
</details>

<details><summary>3. Does Nebius publish a scoring rubric for the SRE interview?</summary>
No. The page lists the areas assessed and gives advice on how to behave. It gives no weights and no pass mark. Anything more specific is inference.
</details>

<details><summary>4. What do the candidate reports disagree about?</summary>
The number of rounds, from about four to seven. The difficulty, from junior-level questions to hard console and design tasks. And the duration, from about a week to one to three months. They are anonymous and few, so they are a range and not a promise.
</details>

<details><summary>5. Which stage appears only in a candidate report and not on the official page?</summary>
The 30-minute production-incident "stress interview" reported by the Amsterdam candidate. The official page says the final meeting may have extra technical tasks but does not name an incident round.
</details>

<details><summary>6. Give the seven steps of the think-aloud script.</summary>
Restate the problem. Ask clarifying questions. Say your plan and its cost. Work in small named steps. Check on a small example. Review the finished work. Offer an alternative. The script is a technique built from the official advice, not Nebius policy.
</details>

<details><summary>7. You are stuck in a coding round. What do you say and do?</summary>
Say plainly that you are stuck. Solve a smaller case by hand. State what you do know. Ask a specific question about a direction. Offer the brute-force version and improve it. Never stay silent for long.
</details>

<details><summary>8. What is on the official setup checklist?</summary>
A stable internet connection, headphones to reduce background noise, a tested microphone and headphones, and a tidy background. Interviews run on Zoom, which you should install beforehand.
</details>

<details><summary>9. Which of the official reading-list books is in the library, and which chapter of this volume leans most on it?</summary>
Systems Performance, second edition, is in the library. Chapter 20.3 leans on its methodology chapter for triage, and 20.5 leans on its CPU and memory chapters. The others on the list were not found in the corpus checked.
</details>

<details><summary>10. Which five things should you ask the recruiter this week?</summary>
Which interviews and in what order. Which language and what environment. Whether a project deep dive or take-home exists. Which teams the interviewers come from. The timeline and whether the posting is still open.
</details>

### Common mistakes and weak answers

Imagine the interviewer's notepad at the end of a round. Most of the bad notes on it come from a few habits, and each one is easy to avoid once you know it. The first mistake is treating one report as the loop. Say "one candidate reported" in your own notes and keep preparing for all stages. The second is silence. An interviewer who cannot hear you cannot score your reasoning. Use the script.

The third mistake is to answer "why Nebius" with claims about internals. You do not know them. Say what the posting and public pages say and ask about the rest. The fourth is hiding a gap. A named gap with an action beats a vague "I am good at everything".

The fifth is leaving logistics to the last minute. The sixth is ignoring the recruiter as a source. Five short questions can replace a week of guessing.

A quick test for all six habits is to ask yourself what the interviewer would write down about you in the first ten minutes. If the honest answer is "nothing, because they could not hear me", go back to the script. If the answer is "a clear method and a named gap", you are on track.

## 20.2 The role in one page: the job posting line by line

![The Nebius Senior SRE role decoded](/img/linux-prelims/nb-202-role.jpg)

*Figure: Responsibilities, requirements, skills-to-evidence mapping and example answers.*

### What the interviewer is testing

Suppose yourself opening the posting the night before the recruiter call. You read it fast, and everything sounds familiar. You have used most of these words at work, so you feel ready. Then the recruiter asks, "Which of these have you done yourself?" and you realise you never separated the lines you can prove from the lines you can only talk about. That gap between familiar and proven is what this chapter is designed to close.

This chapter serves the recruiter call, the first technical interview and every later stage, because the interviewers read the same posting. The skills it checks are the ones the posting lists, so each line of the posting is a possible question. Evidence tags work as in chapter 20.1: [official] is a Nebius page, [vendor] is Nebius marketing, [report] is an anonymous candidate report, [gap] is not public. I label any statement of mine about daily work as [inference].

A realistic question in the interviewer's voice: "The posting says you would tune autoscalers for GPU efficiency. Have you done something like that, and how would you start here?" Notice that the question does not ask for a definition. It asks for your experience and then for your method, and both parts matter.

### The core ideas

#### 1. The posting in one picture

Think of the posting as a long paragraph with no headings, the way many job ads are written. You need to turn it into a list you can point at during the call. The posting I fetched is titled Senior Site Reliability Engineer, Token Factory (Inference Platform). It shows "Posted 27 Jul 2026", a location line "London" and a work location "Remote". This is a copy on a job aggregator, which means a site that collects postings from other places, so ask your recruiter to confirm the role is open and where it sits. [official, via an aggregator copy]

It has no headings for duties and requirements. The responsibilities and requirements run as prose paragraphs. I split them into numbered lines so that we can refer to them. R is a responsibility and Q is a requirement or a preference. A requirement is something the posting asks for, and a preference is something it welcomes without making it a condition. The lines fall into three families: seeing the system, scaling the system and responding when it breaks. Those three families are a useful way to remember the whole posting, because every line fits into one of them.

#### 2. Responsibilities, line by line

Think of each row below as a question the interviewer could ask you. Each quote is under 15 words and comes from the fetched posting on 2026-11-09. Where a quote is cut, the posting continues. The last two columns point to the chapters of this volume and the earlier handbook parts that cover the topic. Earlier parts are listed as part and chapter, for example 5.23 is Part 5, chapter 23.

| ID | Posting wording | This volume | Earlier parts |
| --- | --- | --- | --- |
| R1 | "own the reliability, performance, and observability of the entire" inference stack | 20.18, 20.19 | 15.16, 17.13 |
| R2 | "designing and refining telemetry pipelines" for metrics, logs and traces | 20.15, 20.25 | 17.1 to 17.3, 17.5 |
| R3 | "tune Kubernetes autoscalers to squeeze more efficiency out of GPUs" | 20.20 | 5.23, 15.15, 11.6 |
| R4 | "craft Terraform modules that bake resilience into every new cluster" | 20.24 | 4.18 to 4.24, 4.27 |
| R5 | "harden our request-routing and retry logic" | 20.21 | 2.20, 15.9 |
| R6 | "rely on the automation and runbooks you helped create" | 20.26 | 17.7, 17.11, 17.15 |
| R7 | "drive the post-mortem culture that prevents recurrence" | 20.27 | 17.11 |
| R8 | "scaling the platform smoothly while hitting" targets | 20.12, 20.16 | 15.18, 17.12 |

The posting continues R8 with cost and reliability targets. The summary I fetched said so, but I did not capture the exact words, so I quote only the start. When you read the full posting yourself, you may find the targets are stated more precisely than my summary shows.

Decide now which of these eight lines you can back with a real story from your own work. Those are your strongest openings. A story is strongest when it has a start, a problem, a change you made and a result you can measure. If you cannot find one for a line, that line belongs in your gap list rather than in your answers.

#### 3. What each responsibility likely means day to day

Consider a new colleague on their first week, reading this posting and trying to guess what Monday will look like. That is roughly the position of anyone preparing for this role. Everything in this section is [inference], because Nebius has not published how the team works. I describe what such a job usually involves, using the posting's own verbs, so that you can test your picture against the questions in the room.

R1 is the umbrella. Owning reliability of the stack means you are the person who is paged and also the person who changes the system so that the page does not come again. Being paged means your phone rings at night because an alert fired. R2 is about the pipes that carry measurements. At very high volume, the work is deciding what not to collect, because every label and log line has a cost. A label is a tag on a metric, such as the name of a model or a region, and each new value of a label creates a new series to store. Chapter 20.15 is built on that point.

R3 mixes two ideas that are often confused. Autoscaling decides how many replicas you run. A replica is one copy of a server process that can answer requests. GPU efficiency asks whether those replicas do useful work. For inference, the usual trap is scaling on a signal that looks fine when the system is drowning. Drowning here means the queue of waiting requests keeps growing while the GPUs still show as busy. Nebius has not published its autoscaling signals, so the interviewer will probe your reasoning and not your recall. [gap]

R4 is about modules and the shape of failure. A module is a reusable block of infrastructure code. A resilient cluster module sets defaults such as spreading machines across zones and safe upgrade settings, so every new cluster starts safe. A zone is an isolated part of a data centre, so spreading across zones means one failing zone does not take everything down. R5 is about the path of a request. Retries hide a transient failure from a user, and the same retries can multiply load in a partial outage. A partial outage is one where some parts of the system still work, which is exactly when extra retries are most dangerous. The vendor case study in section 6 mentions exactly that problem. [vendor]

R6 and R7 are about the rest of the incident life. Detection, isolation and remediation should be automated where possible, and runbooks cover the rest. A runbook is a written set of steps for a known problem, so that a tired person at night does not have to invent the fix. Leading post-mortems means you write the document and also push the follow-up work to completion. A post-mortem that ends in a document and no changes has not prevented anything.

#### 4. Requirements, line by line

The same rule applies here. Each row gives short quotes, then where to study. Requirements tell you what the team expects on day one, and preferences tell you where you can grow. Read each row as a pair: the posting's words on one side and your own evidence on the other.

| ID | Posting wording | This volume | Earlier parts |
| --- | --- | --- | --- |
| Q1 | "deep fluency with Kubernetes, Prometheus, Grafana, Terraform" | 20.23, 20.24, 20.25 | 5.3, 5.9, 5.18, 5.25, 17.2 |
| Q2 | "script comfortably in Python or Bash" | 20.7 to 20.11 | 1.9, 3.5, 3.8 |
| Q3 | "nuances of alert design and SLOs" | 20.19, 20.25 | 17.6 |
| Q4 | "how distributed back-ends fail" | 20.18, 20.21, 20.23 | 17.7, 17.13 |
| Q5 | "shepherding GPU-heavy workloads" with vLLM, Triton, Ray | 20.22 | 15.3 to 15.6, 16.5 |
| Q6 | "a background in MLOps or model-hosting platforms" | 20.14 | 16.1, 16.6, 16.7 |
| Q7 | "building self-healing systems, thrive on debugging performance" | 20.3 to 20.6, 20.16 | 1.11, 1.23, 1.24, 2.30, 5.25, 10.21 |

Q4 and Q7 also contain wording I took from the volume plan: "how distributed back-ends fail" and debugging "from kernel to application layer". The aggregator copy I fetched later gave the same lines in different words. Q5 and Q6 are described as desirable, not required. That matters for how you pitch yourself. If you have not run vLLM, you are not disqualified. You are expected to show how you would learn it. vLLM is an open-source server for running language models efficiently on GPUs, and Triton and Ray are two other serving and compute tools named in the same line.

Three things stand out. Alert design and SLOs appear for "high-throughput APIs", which is why chapter 20.19 is a core chapter and not an extra. An SLO, or service level objective, is a target for how well a service should behave over time, such as the share of requests that must succeed. Kubernetes, Prometheus, Grafana and Terraform are named as a group, so expect at least one question on each. Python or Bash is a minimum, and the coding round tests more than scripts. A script that works on your laptop is a start, but the round asks whether your code is correct, clear and testable.

The posting does not mention security, fabrics or storage. Parts 12 and 18 of the handbook cover networking for AI and security. They are adjacent and may come up in design questions on multi-tenancy. Multi-tenancy means several customers share the same platform, so one customer's load or failure must not harm the others. That is my reasoning, not Nebius content.

Pick your two weakest lines from this table and read their chapters first. Weakest here means lowest evidence, not lowest interest. A line you find fascinating but cannot yet back with a story is still a weak line for this interview, and the study time belongs there.

A good way to use the table during the call is to keep it open in a second window. When the interviewer names a line, you can find its ID in a glance and remember which story you planned for it. That small habit stops you from drifting into a long answer about the wrong topic.

#### 5. The self-assessment template

Imagine a blank table on your screen, with a full column of skills waiting to be filled and nothing to show you what a good answer looks like. You need a table that is honest and that a script can read. The columns are the skill, the posting lines it maps to, your confidence from 1 to 5, your evidence, and the chapters to study. Confidence 5 means you could teach it and have run it in production. Confidence 1 means you have only read about it. Evidence means a real thing you did, such as "ran HPA on queue depth for six months". Leave confidence blank until you can write the evidence. A blank is honest, and a number without evidence is a guess.

Copy the template below into a file, fill in confidence and evidence, and run the tracker in section 7. The template is also saved as `code/part20/c02_assessment_template.md`. Keep your filled copy outside the repository if it contains personal details about your employer.

```markdown
| Skill | Posting lines | Confidence (1-5) | Evidence | Chapter to study |
| --- | --- | --- | --- | --- |
| Kubernetes operations and GPU autoscaling | R3, R8, Q1 |  |  | 20.20, 20.23 |
| Prometheus and PromQL | R2, Q1, Q3 |  |  | 20.25 |
| Grafana dashboards | R2, Q1 |  |  | 20.25 |
| Telemetry pipelines at very high volume | R1, R2 |  |  | 20.15 |
| Terraform and infrastructure as code | R4, Q1 |  |  | 20.24 |
| Python or Bash scripting | R6, Q2 |  |  | 20.8, 20.9 |
| SLOs and alert design | R1, R6, Q3 |  |  | 20.19 |
| Distributed back-end failure modes | R1, R5, Q4 |  |  | 20.18, 20.21 |
| Request routing, retries and overload | R5, Q4 |  |  | 20.21 |
| Incident response, runbooks and automation | R1, R6, Q7 |  |  | 20.26 |
| Post-mortems | R7 |  |  | 20.27 |
| Debugging from kernel to application | R1, Q7 |  |  | 20.3 to 20.6 |
| vLLM, Triton or Ray in production | R1, R3, Q5 |  |  | 20.22 |
| Model hosting and MLOps | Q5, Q6 |  |  | 20.14 |
| Cost and capacity at scale | R3, R8 |  |  | 20.12, 20.16 |
| Self-healing systems | R6, Q7 |  |  | 20.16, 20.23 |
```

The posting-lines column is not decoration. It tells the tracker how much a skill matters. A skill that appears in three posting lines hurts you three times if it is weak. That is why a weak Kubernetes row matters more than a weak row for a single niche tool.

Fill the table in one sitting, without looking things up. Your first honest answer is the best data. If you spend an evening searching your memory and your old tickets, the numbers will drift toward what you wish were true.

#### 6. What Token Factory is, from public sources only

Imagine the moment an interviewer asks what you know about the product. You want to answer with facts and not with a guess about the internals. Token Factory is the inference platform within Nebius Cloud. Inference is the step where a trained model answers a request, as opposed to the training step where the model learns. The posting says it serves text, vision, audio and multimodal foundation models at large scale. [official] A foundation model is a large model trained on broad data that many tasks can build on, and multimodal means it handles more than one kind of input, such as text and images. Beyond that, what follows is from Nebius marketing and documentation as recorded in the volume plan, and I did not re-fetch those pages today. [vendor]

It offers serverless endpoints and dedicated endpoints, with an OpenAI-compatible API and the full set of vLLM parameters. An endpoint is the address your application calls to reach a model. An OpenAI-compatible API accepts the same request shape as the OpenAI interface, so client code written for that interface can often be reused. The control plane, which handles create, update, enable, disable and delete, is separate from a region-specific data plane. The control plane is where you manage endpoints, and the data plane is where requests are served. For a dedicated endpoint you choose the GPU type from L40, H100, H200 and B200, the number of GPUs per replica, the minimum and maximum replicas, and the region, either EU or US, which is a data-residency choice. Data residency is the question of which country or region your data is stored and processed in. There are two flavors, base and fast. Fast uses smaller batches and speculative decoding. A batch is a group of requests processed together on the GPU, and speculative decoding is a technique where a small model proposes tokens that a larger model then checks. The listed optimisations include KV cache, paged attention, flash attention, quantisation, continuous batching, context caching and speculative decoding. [vendor]

Customers see latency at p50, p90 and p99, time to first token, token throughput, active replicas and scaling, errors by status code, traffic by prompt size and region, and the link between KV-cache reuse and tail latency. Percentile labels of this kind each name the latency that a fixed share of requests beat, so that the slowest requests can be seen next to the typical ones. Time to first token is how long a user waits before the first word appears, and tail latency is the slow end of that spread. [vendor] That list is useful to you, because it tells you what Nebius thinks a user should be able to see.

A chat-application case study, published by Nebius, describes separate prefill and decode pools, cache-aware routing with the hit rate rising from about 5 percent to 30 percent and then 50 to 60 percent, and backpressure to stop decode queues from overrunning. Prefill is the step that reads the whole prompt, and decode is the step that writes the answer one token at a time, so separating them lets each pool be sized for its own work. Backpressure is a signal that tells the sender to slow down when the receiver is full. It describes a change to retry logic to stop amplification in partial outages. It reports that aggressive liveness probes restarted healthy workers, and that restarted workers sometimes did not rejoin the pool, so capacity shrank silently. A liveness probe is a regular health check that restarts a process when it fails, and an aggressive one can restart a process that was merely slow. It describes X+1 redundancy, alerts on tail time to first token, cache drops, finish-reason drift and decode error bursts, and a 99.9 percent SLA on dedicated endpoints. An SLA, or service level agreement, is the uptime promise made to a customer. It says latency must be "stable, not just fast". [vendor] Each of these is a failure story you can discuss, and chapters 20.18 and 20.21 teach them.

Nebius states the current hardware as B200 and has announced Vera Rubin NVL72 and Groq 3 LPX. [vendor] You do not need to know the hardware specifications in the room. You do need to know that the hardware list changes, so check the current page before you quote it.

What is not public: the autoscaling signals and thresholds, the router algorithm, the targets for time per output token and the probe settings. [gap] When asked about these, say: "Nebius has not published this. A reasonable design is ...", and then give your reasoning. Chapter 20.30 maps the public architecture further. Saying "not published" is not a weakness. It shows that you know where public knowledge stops and your own design begins.

#### 7. The gap tracker: turning the table into a study order

Suppose a Friday afternoon with the filled table open and a long list of chapters in front of you. You cannot read thirty chapters evenly before the call, so you need an order. Reading all 30 chapters evenly is a poor plan. The tracker ranks skills by how much confidence you lack and by how many posting lines the skill touches. The priority of a skill is five minus confidence, multiplied by the number of posting lines. A skill rated 2 that maps to three lines scores 9. A skill rated 4 that maps to one line scores 1.

The formula is simple on purpose. A skill with low confidence that touches many lines is the one that will hurt you most in the room, so it goes first. A skill you rate highly drops to the bottom, even if it is important, because your evidence already covers it.

The script reads the first markdown table that has Skill and Confidence columns. It ignores blank confidence cells and lists those skills as not rated. It raises an error for a confidence outside 1 to 5. It warns when you rate yourself 4 or 5 with no evidence. Ties go to the lower confidence and then to the name. The file uses only the standard library, which means it needs no packages to install.

```python
#!/usr/bin/env python3
"""Rank study order from the filled self-assessment table in chapter 20.2.

Reads a markdown file, finds the first table whose header has the columns
"Skill", "Posting lines", "Confidence" and "Chapter to study", and prints the
skills in study order. Priority = (5 - confidence) * number of posting lines.
Standard library only.

Usage: python3 c02_gap_tracker.py assessment.md
"""
import re
import sys
from dataclasses import dataclass

SEPARATOR = re.compile(r"^:?-{3,}:?$")
BLANKS = {"", "?", "-", "_", "n/a", "tbd"}

@dataclass
class Row:
    skill: str
    confidence: "int | None"
    lines: int
    evidence: str
    chapter: str

    @property
    def priority(self):
        return 0 if self.confidence is None else (5 - self.confidence) * self.lines

def split_row(line):
    cells = line.strip().strip("|").split("|")
    return [c.strip() for c in cells]

def count_lines(cell):
    """'R3, Q1, R8' -> 3. A bare number such as '3' is used as the count. Empty -> 1."""
    cell = cell.strip()
    if re.fullmatch(r"\d+", cell):
        return max(1, int(cell))
    items = [x for x in re.split(r"[,;]", cell) if x.strip()]
    return max(1, len(items))

def parse_confidence(cell, skill):
    cell = cell.strip()
    if cell.lower() in BLANKS:
        return None
    if not re.fullmatch(r"[1-5]", cell):
        raise ValueError(f"confidence for {skill!r} must be 1 to 5, got {cell!r}")
    return int(cell)

def parse_table(text):
    """Return a list of Row from the first matching table. Raise ValueError if none."""
    rows, cols = [], None
    for raw in text.splitlines():
        if not raw.strip().startswith("|"):
            if cols and rows:
                break
            continue
        cells = split_row(raw)
        if all(SEPARATOR.match(c) for c in cells if c):
            continue
        lowered = [c.lower() for c in cells]
        if cols is None:
            if "skill" in lowered and any(c.startswith("confidence") for c in lowered):
                cols = {
                    "skill": lowered.index("skill"),
                    "lines": next((i for i, c in enumerate(lowered) if c.startswith("posting")), None),
                    "conf": next(i for i, c in enumerate(lowered) if c.startswith("confidence")),
                    "evidence": next((i for i, c in enumerate(lowered) if c.startswith("evidence")), None),
                    "chapter": next((i for i, c in enumerate(lowered) if c.startswith("chapter")), None),
                }
            continue
        def cell(key):
            i = cols[key]
            return cells[i] if i is not None and i < len(cells) else ""
        skill = cell("skill")
        if not skill:
            continue
        rows.append(Row(skill, parse_confidence(cell("conf"), skill),
                        count_lines(cell("lines")), cell("evidence"), cell("chapter")))
    if cols is None:
        raise ValueError("no table with Skill and Confidence columns found")
    return rows

def study_order(rows):
    """Rated rows, highest priority first. Ties: lower confidence, then skill name."""
    rated = [r for r in rows if r.confidence is not None]
    return sorted(rated, key=lambda r: (-r.priority, r.confidence, r.skill.lower()))

def warnings(rows):
    out = []
    for r in rows:
        if r.confidence is None:
            out.append(f"not rated: {r.skill}")
        elif r.confidence >= 4 and not r.evidence.strip():
            out.append(f"confidence {r.confidence} without evidence: {r.skill}")
    return out

def render(rows):
    lines = []
    for n, r in enumerate(study_order(rows), 1):
        study = r.chapter or "(no chapter given)"
        lines.append(f"{n:>2}. {r.skill} | priority {r.priority} "
                     f"(5-{r.confidence})x{r.lines} | study: {study}")
    lines += [f"warning: {w}" for w in warnings(rows)]
    return "\n".join(lines)

def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        text = f.read()
    try:
        rows = parse_table(text)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(render(rows))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

The tests cover the helper functions, the ordering, the tie-break, the warnings, the command line and the template file.

```python
import pytest
from c02_gap_tracker import (Row, count_lines, main, parse_confidence, parse_table,
                             render, study_order, warnings)

TABLE = """Some intro text.

| Skill | Posting lines | Confidence (1-5) | Evidence | Chapter to study |
| --- | --- | --- | --- | --- |
| Terraform | R4, Q1 | 2 | used it a year | 20.24 |
| SLOs | R1, R6, Q3 | 2 | | 20.19 |
| Bash | R6, Q2 | 5 | wrote the deploy tool | 20.7 |
| vLLM | R1, R3, Q5 | | | 20.22 |

Text after the table.
"""

def test_count_lines_list_number_and_empty():
    assert count_lines("R3, Q1, R8") == 3
    assert count_lines("R3;Q1") == 2
    assert count_lines("4") == 4
    assert count_lines("") == 1
    assert count_lines("0") == 1

def test_parse_confidence_blank_and_valid():
    assert parse_confidence("", "x") is None
    assert parse_confidence("?", "x") is None
    assert parse_confidence(" 3 ", "x") == 3

@pytest.mark.parametrize("bad", ["0", "6", "high", "3.5"])
def test_parse_confidence_rejects(bad):
    with pytest.raises(ValueError, match="1 to 5"):
        parse_confidence(bad, "x")

def test_parse_table_skips_separator_and_stops_at_text():
    rows = parse_table(TABLE)
    assert [r.skill for r in rows] == ["Terraform", "SLOs", "Bash", "vLLM"]
    assert rows[0].lines == 2 and rows[1].lines == 3
    assert rows[3].confidence is None

def test_parse_table_without_table_raises():
    with pytest.raises(ValueError, match="no table"):
        parse_table("just text\n| a | b |\n| - | - |\n")

def test_parse_table_bad_confidence_raises():
    bad = TABLE.replace("| 2 | used", "| 9 | used")
    with pytest.raises(ValueError):
        parse_table(bad)

def test_priority_is_gap_times_lines():
    assert Row("a", 2, 3, "", "").priority == 9
    assert Row("a", 5, 3, "", "").priority == 0
    assert Row("a", None, 3, "", "").priority == 0

def test_study_order_weights_by_lines_and_excludes_unrated():
    order = study_order(parse_table(TABLE))
    assert [r.skill for r in order] == ["SLOs", "Terraform", "Bash"]
    assert [r.priority for r in order] == [9, 6, 0]

def test_study_order_tie_breaks_on_lower_confidence_then_name():
    rows = [Row("b", 3, 2, "", ""), Row("a", 3, 2, "", ""), Row("c", 1, 1, "", "")]
    # priorities: b=4, a=4, c=4 -> lower confidence first, then name
    assert [r.skill for r in study_order(rows)] == ["c", "a", "b"]

def test_warnings_for_unrated_and_unevidenced_high_confidence():
    w = warnings(parse_table(TABLE))
    assert "not rated: vLLM" in w
    assert not any("Bash" in x for x in w)
    rows = [Row("Go", 4, 1, "", "")]
    assert warnings(rows) == ["confidence 4 without evidence: Go"]

def test_render_lines_and_warnings():
    out = render(parse_table(TABLE)).splitlines()
    assert out[0].startswith(" 1. SLOs | priority 9 (5-2)x3 | study: 20.19")
    assert out[-1] == "warning: not rated: vLLM"

def test_main_prints_order(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text(TABLE)
    assert main(["prog", str(f)]) == 0
    assert "SLOs" in capsys.readouterr().out

def test_main_errors(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("nothing here")
    assert main(["prog", str(f)]) == 1
    assert "error:" in capsys.readouterr().err
    assert main(["prog"]) == 2

def test_template_parses_and_is_unrated():
    import pathlib
    text = (pathlib.Path(__file__).parent / "c02_assessment_template.md").read_text()
    rows = parse_table(text)
    assert len(rows) == 16
    assert all(r.confidence is None for r in rows)
    assert study_order(rows) == []
```

Run the tracker once a week. The order should change as your confidence changes. If it does not, you are reading and not practising. A tracker that never moves is a sign that the reading has replaced the work.

#### 9. The honest gaps list

Consider a preparation plan that looks complete on paper, and then a question you could not have predicted. These are the limits of what anyone can know before the interview. Read them so that you do not mistake a hole in the research for a hole in you.

- The scoring rubric, the order of rounds and the interview teams are not public. [gap]
- Autoscaling signals, router algorithm, TPOT targets and probe settings are not public. [gap]
- On 2026-11-09 a search found many aggregator copies of this posting, none from nebius.com itself. They list Amsterdam, Berlin, London, Prague and remote Europe, and some add remote United States. One reports senior level as 5 to 10 years and one reports a closing date of 22 November. These are third-party claims and I did not confirm them. A similar posting titled AI Studio (Inference Platform) also exists, so the role may have been renamed. Ask the recruiter which title and location apply to you.
- I could not confirm the posting against nebius.com, and the plan says it lists Remote Europe, London, Amsterdam, Berlin and Prague while the aggregator shows London and Remote. Confirm with the recruiter.
- I did not read the sister postings.
- The day-to-day descriptions in section 3 are my inference.
- The Token Factory facts are from the plan, which recorded them from vendor pages. I did not re-check the vendor pages today.

Prepare for these by reasoning aloud, and ask the recruiter for the rest. A gap you name calmly in the room counts for more than a claim you cannot back up.

### How to answer out loud

Imagine the first conversation again. The recruiter has your CV in front of them and asks what you have actually done. The answer you give should be specific, short and checkable. These outlines show the order of speaking, and the words are yours to change.

**Question 1. "Which parts of this role have you done?"** Imagine the recruiter pausing for your answer and writing a note as you speak. Speak for two minutes. Pick the three posting lines where your evidence is strongest. For each, say what you ran, one number that describes its scale and one thing that went wrong and what you changed. Then name one line where you are newer and say what you are doing about it. The interviewer will follow up on the number, so use one you can defend.

**Question 2. "What do you know about Token Factory?"** Picture yourself answering with the public facts only, because the interviewer knows you have no inside view. Use only the public facts in section 6. Say it serves several model types, has serverless and dedicated endpoints with an OpenAI-compatible API, and separates a control plane from a regional data plane. Mention one public failure story, such as silent pool shrink after restarts. Then say what you do not know, for example the autoscaling signals, and offer how you would reason about them. Do not claim anything about Nebius internals.

**Question 3. "What would you do in your first 90 days?"** This is your reasoning. Give three phases. First, learn the system: read the dashboards, the alerts, the last ten incidents and the on-call load. Second, fix one small recurring problem end to end so that you learn the release and review process. Third, pick one larger reliability theme, such as retries or autoscaling signals, and propose a measured change. Say you would measure before and after. A plan that changes nothing until it has been measured is the kind of plan most interviewers trust.

**Question 4. "Where are you weakest against this posting?"** Picture the question landing when you are already tired. Stay calm and name the lowest-confidence line from your table, say what evidence you do have that is nearest to it, and say what you did this month. Chapter 20.1 has the same question in the recruiter-call setting.

### Worked scenarios

#### Scenario 1. Reading a filled table

Suppose a table that you have just filled in after a long evening. You fill the template and cut it to three skills for this example. The first has confidence 2 and evidence "ran it on one cluster". The second is SLOs at 4 with no evidence. The third is cost and capacity at 1. Running the tracker gave this real output, from the file `mini.md` I made for this chapter:

```text
 1. Kubernetes operations and GPU autoscaling | priority 9 (5-2)x3 | study: 20.20, 20.23
 2. Cost and capacity at scale | priority 8 (5-1)x2 | study: 20.12, 20.16
 3. SLOs and alert design | priority 3 (5-4)x3 | study: 20.19
warning: confidence 4 without evidence: SLOs and alert design
```

Read it in order. Kubernetes autoscaling comes first because it appears in three posting lines and your confidence is low. Cost comes second even though your confidence there is the lowest, because it touches only two lines. The warning is the most useful line. If you cannot write evidence for SLOs, then 4 was a hope and not a fact. Correct it and the ranking will change.

#### Scenario 2. A line you have never done

Imagine the interviewer leaning back and saying: "You have not run vLLM in production. Why should we consider you?" Q5 is desirable, so you have room. Answer in three parts. State the truth: "I have not run it in production." Show the nearest evidence: "I have run GPU workloads on Kubernetes and I read its metrics on a test server." State the plan: "I read the metrics design and I know the three places a request waits, which are the waiting queue, the running batch and the KV cache." Chapter 20.18 teaches those three places. That answer uses a gap as proof of how you learn.

#### Scenario 3. Explaining "tune autoscalers for GPU efficiency"

Think of the interviewer asking, with a slight smile, what that phrase means to you. Start with the problem: GPUs are expensive and idle capacity costs money, while too little capacity makes users wait. Say that scaling on GPU utilisation alone can mislead, because a drowning engine and a healthy one can both look busy. Say you would prefer signals such as queue depth and time spent waiting, and that you would add headroom because a new GPU replica takes minutes to be ready. State that Nebius has not published its signals, so this is your design. Chapter 20.20 gives the full argument and the sources.

### Drill questions

<details><summary>1. What are the three families of work in the posting, and which chapters match each?</summary>
Seeing the system, scaling the system and responding when it breaks. Seeing: telemetry, alerts and SLOs in chapters 20.15, 20.19 and 20.25. Scaling: autoscaling, Terraform, routing and cost in 20.12, 20.20, 20.21 and 20.24. Responding: failure modes, incident drills and post-mortems in 20.18, 20.26 and 20.27.
</details>

<details><summary>2. Which two requirements does the posting describe as desirable and not required?</summary>
Experience with GPU-heavy workloads on vLLM, Triton, Ray or similar, and a background in MLOps or model-hosting platforms.
</details>

<details><summary>3. Which tools does the posting name as one group of deep fluency?</summary>
Kubernetes, Prometheus, Grafana and Terraform, together with infrastructure as code in general.
</details>

<details><summary>4. What is the formula the gap tracker uses?</summary>
Priority equals five minus confidence, times the number of posting lines the skill maps to. A skill with confidence 5 scores zero.
</details>

<details><summary>5. What does the tracker do with a blank confidence cell and with a 4 that has no evidence?</summary>
A blank cell is not ranked and is listed as "not rated". A 4 or 5 with empty evidence is ranked normally but produces a warning.
</details>

<details><summary>6. Name the two endpoint types and the two flavors of Token Factory.</summary>
Serverless and dedicated endpoints. Base and fast, where fast uses smaller batches and speculative decoding. This is vendor material.
</details>

<details><summary>7. How are the control plane and the data plane arranged, according to Nebius?</summary>
The control plane handles the lifecycle, which is create, update, enable, disable and delete. It is separate from a data plane that is specific to a region. This is vendor material.
</details>

<details><summary>8. Name three failure stories from the chat-application case study.</summary>
Retry amplification in partial outages, aggressive liveness probes restarting healthy workers, and restarted workers that did not rejoin the pool so capacity shrank silently. This is vendor material.
</details>

<details><summary>9. Name three things about Token Factory that Nebius has not published.</summary>
The autoscaling signals and thresholds, the router algorithm, the targets for time per output token and the probe settings. Any three are correct.
</details>

<details><summary>10. How should you answer a question about a line of the posting you have never done?</summary>
Say plainly that you have not done it. Give the nearest real evidence. Then state a concrete step you have taken to learn it, with something you can name from the topic.
</details>

### Common mistakes and weak answers

Imagine the interviewer's face when a candidate recites the posting back word for word. The interviewer already has the posting. What they want is your story. The first mistake is rating every skill 4 or 5. The tracker will then have nothing to rank and you will have no study plan. Honest low numbers are more useful than flattering high ones, because they tell you where to spend the next week.

The second is quoting the posting back to the interviewer. Say what you did, not what the line says. The third is claiming knowledge of how Token Factory works inside. Public facts are fine and everything else is a reasoned design.

The fourth is treating the desirable lines as requirements and panicking, or treating them as optional and skipping them. Learn the basics of vLLM metrics even if you never ran it. Reading the metric names, what each one counts and which one you would alert on is a concrete thing you can talk about in the room. The fifth is forgetting that the posting is dated. It was posted on 27 Jul 2026 per the copy I fetched, so ask whether it is still open and whether the scope has changed.
