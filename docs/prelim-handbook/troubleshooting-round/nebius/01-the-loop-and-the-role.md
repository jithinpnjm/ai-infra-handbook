---
id: "tr-neb-01"
title: "The Nebius loop and the role"
sidebar_label: "1. The loop and the role"
sidebar_position: 1
description: "What the Nebius Senior SRE interview tests, how the loop runs, the job posting line by line, a short question bank and console practice cases."
---

# The Nebius loop and the role

This chapter is the map for the whole Nebius interview preparation. It has three parts. Part A explains the loop and how to act in it. Part B takes the job posting apart line by line. Part C is a short question bank for speaking out loud. After the three parts you will find a preparation order, the ways candidates usually fail, and four console practice cases.

## Basics before you start

In simple words, a Site Reliability Engineer (SRE) is an engineer who keeps a service running well for users. An SRE watches dashboards and alerts, responds when something breaks, writes automation so the same break does not happen again, and sets targets for how reliable the service must be. A reliability target is often written as an SLO, which stands for service level objective. An SLO is a goal such as "99.9 percent of requests succeed this month".

In simple words, Token Factory is the name of Nebius's inference platform. Inference means running a trained model to answer a request. A token is a small piece of text, often a word or part of a word, that a model reads or writes. A customer sends a request, the platform runs the model on GPUs, and the answer comes back as tokens. The posting says the platform serves text, vision, audio and multimodal foundation models at large scale. A foundation model is a large model trained on broad data, and multimodal means it handles more than one kind of input, such as text and images. [official]

Why does this matter for the interview? The team wants an SRE who can keep this kind of service up. Speed, uptime and cost all matter, and a fault can sit in the model server, the GPU, the network, the autoscaler or a dependency. The interview tests whether you can find the fault with evidence, reduce the harm first, and explain your reasoning out loud.

A tiny example makes the job clear. A customer says answers are slow. An SRE does not guess. The SRE asks what changed, checks whether the problem is visible to users, and then looks at the layer that most likely holds the fault. The interview asks you to do the same thing in front of an interviewer.

A question like the one below can open the recruiter call, and it has no single right answer. It is open on purpose: "Tell me about the systems you have run in production, and which part of inference reliability you would want to own first."

## Part A: The loop and how to use this chapter

### Basics before you start

In simple words, the loop is the full set of interview stages. Each stage tests something different. A recruiter checks your background and fit. Engineers check your skills in technical rounds. A final meeting checks how you work with a team leader.

A few terms come up in Part A.

- **Recruiter call.** A short talk about your career, your skills and your interest in the role.
- **Technical interview.** A timed session of 60 to 90 minutes with an engineer from one team.
- **System design.** A session where you design all or part of a distributed system. A distributed system runs on several machines that talk to each other, so a failed machine is a normal event to plan for.
- **Evidence tag.** A short label that shows where a fact came from. The tags are explained below.

A tiny example: the loop is like a set of gates. You pass one gate, then the next one opens. The recruiter tells you which gate comes next, so ask early.

This chapter is the map, so it serves every stage, including the very first conversation. Think of it as the page you keep open while you study. The recruiter call asks about your career, your skills and your interest. The official page tells you to have your resume and the job posting ready, so expect questions about both. Part B of this chapter takes the posting apart line by line, and it is the next thing to read.

### What the interviewer is testing

Imagine the moment the email lands. It is short and friendly, and it says only "we would like to talk". You have the job posting open, a handful of anonymous reports from people who sat a similar loop, and a long set of study topics in front of you. The first practical question is this: which stage does each topic serve, so that you do not spend a week preparing for the wrong one?

Evidence tags appear throughout this chapter, and they mean the same thing in every part. They tell you what kind of source stands behind a statement.

- [official] means a Nebius page.
- [report] means an anonymous candidate report.
- [vendor] means Nebius marketing material.
- [gap] means Nebius has not published it.
- [inference] means the author's reasoning, not a fact from a source.

Every Nebius fact in this chapter was read from the official interview page or the job posting on 2026-11-09, or comes from the research notes in the volume plan. The job posting copy used here is dated 27 Jul 2026.

### The core ideas

#### 1. The process, stage by stage

Suppose you send your CV on a quiet morning and wait. The official page says you will hear back within three business days. That reply is the first gate, and the rest of the loop only opens if it goes well. You start by sending a CV. Then comes a recruiter call with a talent specialist, who checks that your background fits the role before engineers spend their time on you. After that come three technical interviews of 60 to 90 minutes each, run by interviewers from different teams. The last step is a final hour with a team leader. After that you discuss an offer with the recruiter and the team lead.

The page says the interviews can be spread across several days. It also says that after each interview your recruiter contacts you within a week to talk about the meeting and the next steps. That follow-up matters, because it is how you learn where you stand between rounds. The page names Zoom for every video interview.

The page describes the technical content as formats, not as a fixed order. The initial interview covers your experience with languages, operating systems, databases and other technologies. It includes questions on service management, Linux, Unix and networks, at least one coding or algorithms task, and practical tasks in the Linux console. The technical interview is a standardised session on coding, troubleshooting and debugging. The system design interview asks you to design all or part of a distributed system, estimate the compute it needs and discuss storage and processing trade-offs.

The final meeting is a conversation with a team leader about the team and its projects. You may get extra technical questions, and the page says you are told in advance. Being told in advance is useful, because it lets you change your preparation for that hour.

| Stage | What Nebius states | Tag | Prepare with |
| --- | --- | --- | --- |
| CV review | Reply within 3 business days | [official] | Part B of this chapter |
| Recruiter call | Career, skills, interest | [official] | Part A and Part B of this chapter |
| Initial interview | Languages, OS, databases, Linux, networks, one coding task, console tasks | [official] | Linux triage, console round and coding round topics |
| Technical interview | Coding, troubleshooting, debugging | [official] | Linux, console, coding, Kubernetes and GPU topics |
| System design | Design a distributed system, estimate resources, trade-offs | [official] | Design, scaling and cost topics |
| Final hour | Team leader, projects, possible extra technical questions | [official] | Incident leadership and post-mortem topics, and Part B |

Treat this table as the only firm structure you have. Everything after it about order and content is softer, and you should hold it loosely until your recruiter confirms the details.

#### 2. What is known and what is not

Imagine a friend asks you what the interview will cover, and you want to answer precisely. The honest answer is that Nebius has published more than many companies do, and less than you would like. Nebius has published the stages, the formats, the tips, the setup checklist and a reading list. Nebius has not published a scoring rubric, the order of the three technical interviews, how many problems each includes, or what the interview teams are. The page lists areas that are assessed: Linux and networking, console tools, handling common service operation issues, writing working and testable code, system design, and algorithms and data structures. It gives no weights and no pass mark. [official] for the list, [gap] for everything else here.

The list is useful, but it is a list of topics and not a list of questions. A topic such as "handling common service operation issues" can mean a question about a restart loop, a slow dashboard or a full disk. You will only learn which one from your recruiter or from the room itself.

Nebius also has not said whether a take-home task or a long project deep dive is part of the SRE loop. A take-home task is a problem you solve on your own time and send back. The page only says the final meeting may include extra technical tasks. One candidate report mentions a stage where you solve a production incident in 30 minutes. The official page does not name that stage. So the incident round in this chapter is [report] only.

The practical result is simple. **Prepare for the hardest plausible loop and learn the real one from your recruiter.** Asking your recruiter is how you do that. Preparing for the hard version costs you little if the loop turns out to be easier, and preparing only for the easy version can leave you exposed if it is not.

The gaps in this section are not a reason to wait. Read them as a to-do list. Each unanswered question is one that your recruiter can answer in a short email, and each answer narrows the preparation you need to do. A gap that you have named and tracked is far easier to work with than a gap you only sense in the middle of a round.

#### 3. The think-aloud protocol as a script

You get a problem and your mind goes quiet. The interviewer cannot hear quiet. Many good engineers have frozen at this point, not because they lack skill, but because speaking while thinking feels unnatural. This script gives you words to say in a fixed order, so you speak even when you are not sure. It works for coding, console, design and incident rounds. It is built from the official advice above, so it is a technique, not Nebius policy.

1. Restate the problem in one sentence. Say: "So the input is ..., the output is ..., and the limit is ...". This shows that you understood the task before you began to solve it.
2. Ask two clarifying questions. Say: "Can the input be empty? What size should I plan for?" The answers change the solution, so asking is part of the work and not a delay.
3. Say your plan before you act. Say: "My first approach is X. It costs about Y. I will start with that and improve it if there is time." The interviewer can then comment on the plan before you spend the time on it.
4. Work in small steps and name each one. Say: "Now I am parsing the line. Next I will count." Each named step gives the interviewer a place to follow you.
5. Check as you go. Say: "Let me test this on a small example." A small example catches most mistakes before they grow.
6. Review at the end. Say: "Let me read it once for off-by-one errors and empty input." An off-by-one error is a mistake where a loop or index is one step too far, and it is one of the most common bugs in a finished solution.
7. Offer an alternative. Say: "A different way is Z, which trades memory for speed. I would pick it if ..." Offering a second option shows that you know more than one way, even when you only build one.

In a console round the same seven steps become: state the symptom, say what you will check first and why, run one command, say what the output means, and name your next hypothesis. In a design round step 3 is where you state your assumptions and numbers. In an incident round step 3 is where you say what you will do to protect users before you know the cause. The coding and incident topics in this book have the detailed versions of these steps.

Say your numbers out loud with their units. Say "about 40 gigabytes of KV cache per replica", not just "40". The interviewer cannot check what they did not hear. The KV cache is the memory that holds the attention data for tokens a model has already processed, so a number for it means little without the unit and the context.

Practise this script until the sentences are boring. Then they are free when stress arrives. A script you have said a dozen times in your kitchen will come out of your mouth on the day, even when your head is busy.

Rehearsal works best with a friend who plays the interviewer. Ask them to stay quiet while you speak, and to interrupt only when you go silent. After the practice, ask them one question: could they repeat your plan back to a colleague? If the answer is yes, your reasoning is visible enough. If the answer is no, the script needs more of the small named steps in the middle.

#### 4. How to handle being stuck

Think of the middle of a coding problem. You have tried one idea, it fails, and the next idea does not come. You will get stuck. Everyone does, and the page itself tells you that asking for a hint is fine. The mistake is not being stuck. The mistake is staying silent about it.

Use this order. First, say it plainly: "I am not sure how to get below this complexity." Second, shrink the problem. Solve a smaller case by hand and say what you see. Third, say what you do know: "I know the answer must visit every item once, so I need a way to find the partner quickly." Fourth, ask a specific question: "Would a hash map be the right direction here?" A specific question is a better hint request than "I give up". Fifth, offer the slow answer and improve it: "The brute force is quadratic. Let me write that first, then look for the speed-up." Quadratic means the work grows with the square of the input, so a larger input costs much more time than it first seems to.

A rule suggested here, labelled as advice and not as Nebius policy: do not stay silent for more than half a minute. If you need to think, say "I need a moment to think about X", and then do. The interviewer can wait with you, but only if they know that you are still working.

### How to answer out loud

Think of the first conversation. The recruiter asks a question, you start to answer, and the first minute of what you say sets the tone for the rest of the call. These are the likely questions in the first conversation. The order of speaking matters more than the exact words, so the outlines below show the order.

#### Question 1. "Tell me about yourself and your background."

Imagine you are a little way into your answer and the recruiter is still listening. Speak for about two minutes. First, give your current role in one sentence. Second, describe one system you ran in production, with one number such as traffic, cluster size or an uptime figure you can defend. Third, describe one incident you handled, and what you changed afterwards. Fourth, explain why this role: it is about reliability of GPU inference, and your next step is to move from general DevOps into that. Expect the follow-up "what was your part in that system?", so know the answer without hedging.

#### Question 2. "Why Nebius, and why this role?"

Picture yourself asked this with no notes in front of you. Use only what is public. The posting says the role owns reliability, performance and observability for the inference stack of Token Factory, and that the platform serves text, vision, audio and multimodal models. Say what attracts you in your own words, for example the combination of autoscaling, telemetry and incident work on GPUs. Do not claim knowledge of internal systems. If you are asked what you know about Token Factory, give the public points from Part B and say you would like to learn the rest.

#### Question 3. "Which part of this job is your weakest?"

This question tests honesty more than knowledge. Name a real gap from the posting in Part B, then say what you did about it this month. For example, you might say you have not run vLLM in production, so you ran it on a laptop and read its metrics. A specific gap with a specific action sounds stronger than a hidden gap, and it is also the answer that is easiest to defend under a follow-up question.

#### Question 4. "Do you have questions for us?"

The interviewer has been waiting for your questions, and a blank answer suggests you have not thought about the role. Ask two. One about how the team measures reliability for inference and what the on-call load looks like. One about what the first 90 days include.

### Common mistakes and weak answers

Imagine the interviewer's notepad at the end of a round. Most of the bad notes on it come from a few habits, and each one is easy to avoid once you know it. The first mistake is treating one report as the loop. Say "one candidate reported" in your own notes and keep preparing for all stages. The second is silence. An interviewer who cannot hear you cannot score your reasoning. Use the script.

The third mistake is to answer "why Nebius" with claims about internals. You do not know them. Say what the posting and public pages say and ask about the rest. The fourth is hiding a gap. A named gap with an action beats a vague "I am good at everything".

The fifth is leaving logistics to the last minute. The sixth is ignoring the recruiter as a source. Five short questions can replace a week of guessing.

A quick test for all six habits is to ask yourself what the interviewer would write down about you in the first ten minutes. If the honest answer is "nothing, because they could not hear me", go back to the script. If the answer is "a clear method and a named gap", you are on track.

## Part B: The role in one page: the job posting line by line

### Basics before you start

In simple words, a job posting is a list of what the team does and what it expects. Many postings are long paragraphs with no headings. You need to turn the paragraph into a list you can point at during the call.

Some words in this posting come up often.

- **Own.** You are responsible for the outcome, not only for a task.
- **Observability.** How well you can see what a system is doing, using metrics, logs and traces. A metric is a number over time, a log is a text record of an event, and a trace follows one request across several services.
- **Autoscaler.** A tool that adds or removes copies of a service as the load changes. A replica is one running copy of a server.
- **Terraform.** A tool that writes infrastructure, such as machines and networks, as code. A module is a reusable block of that code.
- **Alert.** A message that fires when a signal crosses a line you set.
- **Runbook.** A written set of steps for a known problem.

A tiny example: "own the reliability of the stack" means that if the stack is unreliable, you are the person who makes it reliable, and you show the proof.

### What the interviewer is testing

Suppose you open the posting the night before the recruiter call. You read it fast, and everything sounds familiar. You have used most of these words at work, so you feel ready. Then the recruiter asks, "Which of these have you done yourself?" and you realise you never separated the lines you can prove from the lines you can only talk about. That gap between familiar and proven is what this part is designed to close.

This part serves the recruiter call, the first technical interview and every later stage, because the interviewers read the same posting. The skills it checks are the ones the posting lists, so each line of the posting is a possible question. The evidence tags work as in Part A. [official] is a Nebius page, [vendor] is Nebius marketing, [report] is an anonymous candidate report, [gap] is not public. Any statement about daily work that is the author's own reasoning is marked [inference].

A realistic question in the interviewer's voice: "The posting says you would tune autoscalers for GPU efficiency. Have you done something like that, and how would you start here?" Notice that the question does not ask for a definition. It asks for your experience and then for your method, and both parts matter.

### The core ideas

#### 1. The posting in one picture

Think of the posting as a long paragraph with no headings, the way many job ads are written. The posting copy used here is titled Senior Site Reliability Engineer, Token Factory (Inference Platform). It shows "Posted 27 Jul 2026", a location line "London" and a work location "Remote". This is a copy on a job aggregator, which means a site that collects postings from other places, so ask your recruiter to confirm the role is open and where it sits. [official, via an aggregator copy]

It has no headings for duties and requirements. The responsibilities and requirements run as prose paragraphs. The numbered lines below split them so that you can refer to them. R is a responsibility and Q is a requirement or a preference. A requirement is something the posting asks for, and a preference is something it welcomes without making it a condition. The lines fall into three families: seeing the system, scaling the system and responding when it breaks. Those three families are a useful way to remember the whole posting, because every line fits into one of them.

#### 2. Responsibilities, line by line

Think of each row below as a question the interviewer could ask you. Each quote is under 15 words and comes from the posting copy fetched on 2026-11-09. Where a quote is cut, the posting continues. The last column names the study topics in this book that cover the line.

| ID | Posting wording | Where to study |
| --- | --- | --- |
| R1 | "own the reliability, performance, and observability of the entire" inference stack | Failure modes of distributed back-ends, SLOs and alerting, GPU health |
| R2 | "designing and refining telemetry pipelines" for metrics, logs and traces | Telemetry and PromQL, Grafana dashboards |
| R3 | "tune Kubernetes autoscalers to squeeze more efficiency out of GPUs" | Autoscaling and cost, Kubernetes operations |
| R4 | "craft Terraform modules that bake resilience into every new cluster" | Terraform for resilient GPU clusters |
| R5 | "harden our request-routing and retry logic" | Request routing, retries and overload |
| R6 | "rely on the automation and runbooks you helped create" | Incident response, runbooks and automation |
| R7 | "drive the post-mortem culture that prevents recurrence" | Post-mortems and incident leadership |
| R8 | "scaling the platform smoothly while hitting" targets | Capacity and scaling, Token Factory architecture |

The posting continues R8 with cost and reliability targets. The summary copy said so, but the exact words were not captured, so only the start is quoted here. When you read the full posting yourself, you may find the targets are stated more precisely than the summary shows.

Decide now which of these eight lines you can back with a real story from your own work. Those are your strongest openings. A story is strongest when it has a start, a problem, a change you made and a result you can measure. If you cannot find one for a line, that line belongs in your gap list rather than in your answers.

#### 3. Requirements, line by line

The same rule applies here. Each row gives short quotes and the study topics. Requirements tell you what the team expects on day one, and preferences tell you where you can grow. Read each row as a pair: the posting's words on one side and your own evidence on the other.

| ID | Posting wording | Where to study |
| --- | --- | --- |
| Q1 | "deep fluency with Kubernetes, Prometheus, Grafana, Terraform" | Kubernetes failure drills, PromQL and Grafana, Terraform |
| Q2 | "script comfortably in Python or Bash" | Coding round and scripting |
| Q3 | "nuances of alert design and SLOs" | SLOs and alerting, PromQL traps |
| Q4 | "how distributed back-ends fail" | Failure modes, request routing, overload |
| Q5 | "shepherding GPU-heavy workloads" with vLLM, Triton, Ray | Inference serving with vLLM, Triton and Ray |
| Q6 | "a background in MLOps or model-hosting platforms" | Model hosting and MLOps |
| Q7 | "building self-healing systems, thrive on debugging performance" | Linux triage, console round, debugging from kernel to application |

Q4 and Q7 also contain wording from the volume plan: "how distributed back-ends fail" and debugging "from kernel to application layer". The aggregator copy gave the same lines in different words. Q5 and Q6 are described as desirable, not required. That matters for how you pitch yourself. If you have not run vLLM, you are not disqualified. You are expected to show how you would learn it. vLLM is an open-source server for running language models efficiently on GPUs, and Triton and Ray are two other serving and compute tools named in the same line.

Three things stand out. Alert design and SLOs appear for "high-throughput APIs", which is why alerting is a core topic and not an extra. An SLO, or service level objective, is a target for how well a service should behave over time, such as the share of requests that must succeed. Kubernetes, Prometheus, Grafana and Terraform are named as a group, so expect at least one question on each. Python or Bash is a minimum, and the coding round tests more than scripts. A script that works on your laptop is a start, but the round asks whether your code is correct, clear and testable.

The posting does not mention security, fabrics or storage. The networking and security topics in this book are adjacent and may come up in design questions on multi-tenancy. Multi-tenancy means several customers share the same platform, so one customer's load or failure must not harm the others. That is inference, not Nebius content.

Pick your two weakest lines from this table and study their topics first. Weakest here means lowest evidence, not lowest interest. A line you find fascinating but cannot yet back with a story is still a weak line for this interview, and the study time belongs there.

A good way to use the table during the call is to keep it open in a second window. When the interviewer names a line, you can find its ID in a glance and remember which story you planned for it. That small habit stops you from drifting into a long answer about the wrong topic.

#### 4. What Token Factory is, from public sources only

Imagine the moment an interviewer asks what you know about the product. You want to answer with facts and not with a guess about the internals. Token Factory is the inference platform within Nebius Cloud. Inference is the step where a trained model answers a request, as opposed to the training step where the model learns. The posting says it serves text, vision, audio and multimodal foundation models at large scale. [official] Beyond that, what follows is from Nebius marketing and documentation as recorded in the volume plan. The vendor pages were not re-checked for this chapter. [vendor]

It offers serverless endpoints and dedicated endpoints, with an OpenAI-compatible API and the full set of vLLM parameters. An endpoint is the address your application calls to reach a model. An OpenAI-compatible API accepts the same request shape as the OpenAI interface, so client code written for that interface can often be reused. The control plane, which handles create, update, enable, disable and delete, is separate from a region-specific data plane. The control plane is where you manage endpoints, and the data plane is where requests are served. For a dedicated endpoint you choose the GPU type from L40, H100, H200 and B200, the number of GPUs per replica, the minimum and maximum replicas, and the region, either EU or US, which is a data-residency choice. Data residency is the question of which country or region your data is stored and processed in. There are two flavors, base and fast. Fast uses smaller batches and speculative decoding. A batch is a group of requests processed together on the GPU, and speculative decoding is a technique where a small model proposes tokens that a larger model then checks. The listed optimisations include KV cache, paged attention, flash attention, quantisation, continuous batching, context caching and speculative decoding. [vendor]

Customers see latency at p50, p90 and p99, time to first token, token throughput, active replicas and scaling, errors by status code, traffic by prompt size and region, and the link between KV-cache reuse and tail latency. Percentile labels of this kind each name the latency that a fixed share of requests beat, so that the slowest requests can be seen next to the typical ones. Time to first token is how long a user waits before the first word appears, and tail latency is the slow end of that spread. [vendor] That list is useful to you, because it tells you what Nebius thinks a user should be able to see.

A chat-application case study, published by Nebius, describes separate prefill and decode pools, cache-aware routing with the hit rate rising from about 5 percent to 30 percent and then 50 to 60 percent, and backpressure to stop decode queues from overrunning. Prefill is the step that reads the whole prompt, and decode is the step that writes the answer one token at a time, so separating them lets each pool be sized for its own work. Backpressure is a signal that tells the sender to slow down when the receiver is full. The case study describes a change to retry logic to stop amplification in partial outages. It reports that aggressive liveness probes restarted healthy workers, and that restarted workers sometimes did not rejoin the pool, so capacity shrank silently. A liveness probe is a regular health check that restarts a process when it fails, and an aggressive one can restart a process that was merely slow. It describes X+1 redundancy, alerts on tail time to first token, cache drops, finish-reason drift and decode error bursts, and a 99.9 percent SLA on dedicated endpoints. An SLA, or service level agreement, is the uptime promise made to a customer. It says latency must be "stable, not just fast". [vendor] Each of these is a failure story you can discuss, and the failure-mode and request-routing topics teach them.

Nebius states the current hardware as B200 and has announced Vera Rubin NVL72 and Groq 3 LPX. [vendor] You do not need to know the hardware specifications in the room. You do need to know that the hardware list changes, so check the current page before you quote it.

What is not public: the autoscaling signals and thresholds, the router algorithm, the targets for time per output token and the probe settings. [gap] When asked about these, say: "Nebius has not published this. A reasonable design is ...", and then give your reasoning. The Token Factory architecture topic maps the public design further. Saying "not published" is not a weakness. It shows that you know where public knowledge stops and your own design begins.

### How to answer out loud

Imagine the first conversation again. The recruiter has your CV in front of them and asks what you have actually done. The answer you give should be specific, short and checkable. These outlines show the order of speaking, and the words are yours to change.

#### Question 1. "Which parts of this role have you done?"

Imagine the recruiter pausing for your answer and writing a note as you speak. Speak for two minutes. Pick the three posting lines where your evidence is strongest. For each, say what you ran, one number that describes its scale and one thing that went wrong and what you changed. Then name one line where you are newer and say what you are doing about it. The interviewer will follow up on the number, so use one you can defend.

#### Question 2. "What do you know about Token Factory?"

Picture yourself answering with the public facts only, because the interviewer knows you have no inside view. Use only the public facts in the Token Factory section above. Say it serves several model types, has serverless and dedicated endpoints with an OpenAI-compatible API, and separates a control plane from a regional data plane. Mention one public failure story, such as silent pool shrink after restarts. Then say what you do not know, for example the autoscaling signals, and offer how you would reason about them. Do not claim anything about Nebius internals.

#### Question 3. "What would you do in your first 90 days?"

This is your reasoning. Give three phases. First, learn the system: read the dashboards, the alerts, the last ten incidents and the on-call load. Second, fix one small recurring problem end to end so that you learn the release and review process. Third, pick one larger reliability theme, such as retries or autoscaling signals, and propose a measured change. Say you would measure before and after. A plan that changes nothing until it has been measured is the kind of plan most interviewers trust.

#### Question 4. "Where are you weakest against this posting?"

Picture the question landing when you are already tired. Stay calm and name the lowest-confidence line from your table, say what evidence you do have that is nearest to it, and say what you did this month. The same answer works in the recruiter call.

### Common mistakes and weak answers

Imagine the interviewer's face when a candidate recites the posting back word for word. The interviewer already has the posting. What they want is your story. The first mistake is rating every skill 4 or 5. The tracker will then have nothing to rank and you will have no study plan. Honest low numbers are more useful than flattering high ones, because they tell you where to spend the next week.

The second is quoting the posting back to the interviewer. Say what you did, not what the line says. The third is claiming knowledge of how Token Factory works inside. Public facts are fine and everything else is a reasoned design.

The fourth is treating the desirable lines as requirements and panicking, or treating them as optional and skipping them. Learn the basics of vLLM metrics even if you never ran it. Reading the metric names, what each one counts and which one you would alert on is a concrete thing you can talk about in the room. The fifth is forgetting that the posting is dated. It was posted on 27 Jul 2026 per the copy used here, so ask whether it is still open and whether the scope has changed.

## Part C: Question bank, short answers

This part is the short question set for the loop. Each answer is short on purpose. Say the answer out loud first, then open the checkpoint to compare.

### Basics before you start

In simple words, these questions test quick recall and a clear method. An interviewer may ask one of them on its own, or as the first step of a longer task. Learn the routine first, then the facts that support it. Each question has a short answer that you can say in about 30 seconds.

A tiny example: "A pod is Pending for ten minutes. Who owns it?" The answer is the scheduler, because the pod never reached a node. Once you know the owner, you know which command to run next.

### The one routine for every question

1. Clarify: what is broken, since when, who is affected, what changed?
2. Hypothesise the likely layer (app, kernel, network, node, cluster, dependency).
3. Cheapest check first, saying why. Read evidence; do not guess.
4. Mitigate (roll back, drain, scale, fail over), then **find the root cause**, then **prevent** it.
5. Say all of it **aloud**. Ask for a hint if stuck. Review your answer before finishing.

### The loop at a glance

![The loop and how to prepare](/img/tr/neb-01/01-loop-prepare.jpg)

*Figure 8.1.1. The interview loop, the one routine for every troubleshooting question, and the order to prepare.*

- Behaviour asked for in the official advice: say your thought process aloud, ask for a hint when needed, offer alternative solutions, review your code before submitting, and adjust gracefully if the problem changes.
- Method for every question: clarify, then hypothesis, then cheapest check, then evidence, then fix, then prevent.
- Order of attack on any broken system: what changed, then is it user-visible, then which resource or dependency, then logs and metrics, and mitigate first with root cause after.
- Nebius publishes no scoring rubric. Reports from candidates vary from about 4 to 7 rounds and from one week to three months.

### A. The loop and the role

<details><summary>1. What are the stages and what does Nebius say to do?</summary>

CV review with a reply in about three business days, then a recruiter call, then three technical interviews of 60 to 90 minutes from different teams, then a final hour with a team leader, then an offer discussion. In technical interviews: think aloud, ask for hints, offer alternatives, review your code before submitting, and adapt if the problem changes.
</details>

<details><summary>3. What does the role ask for, in three families?</summary>

See the system (telemetry, alerts, SLOs), scale it (autoscaling, Terraform, routing, cost) and respond when it breaks (failure modes, incidents, post-mortems). Core tools named together: Kubernetes, Prometheus, Grafana, Terraform. Nice to have: GPU-heavy inference (vLLM, Triton, Ray) and MLOps or model-hosting background.
</details>

<details><summary>4. How do you answer "which of these have you actually done?"</summary>

Separate what you can prove from what you only know. For each line in the posting, have one real example: what you did, the numbers, what broke, what you changed. Be honest about the gaps and say how you would learn them.
</details>

### B. Linux triage

<details><summary>5. A box is slow and you have a shell. What do you do?</summary>

Ask the first questions (what makes you think there is a problem, did it ever perform well, what changed). Then run the **60-second checklist** in order: `uptime`, `dmesg -T | tail`, `vmstat -SM 1`, `mpstat -P ALL 1`, `pidstat 1`, `iostat -sxz 1`, `free -m`, `sar -n DEV 1`, `sar -n TCP,ETCP 1`, `top`. Find which resource is saturated, then which process, then why.
</details>

<details><summary>6. Why can load average be high while CPUs are idle?</summary>

Linux counts tasks in uninterruptible sleep (state D, usually waiting for disk) in the load. So I/O wait raises load without using CPU. Also the 1-minute average lags: a new CPU hog takes about a minute to show. The `r` column in `vmstat` reacts at once.
</details>

<details><summary>8. How do you prove CPU throttling in a container?</summary>

Read the cgroup v2 `cpu.stat`: `nr_periods`, `nr_throttled`, `throttled_usec`. Sample twice. A rising `throttled_usec` proves it. Example: a 1-CPU limit with five busy threads uses its 100 ms quota in 20 ms, then is throttled for 80 ms of every period.
</details>

<details><summary>9. Cgroup OOM kill vs node OOM kill?</summary>

The `oom-kill:` line in `dmesg` shows `constraint=CONSTRAINT_MEMCG` for a cgroup limit and `CONSTRAINT_NONE` for a whole-node OOM. A cgroup OOM only kills inside that container. A node OOM picks a victim by `oom_score`.
</details>

<details><summary>13. Connection refused vs timeout?</summary>

Refused: a host answered with RST: it is up, nothing listens (or bind address wrong). Timeout: nobody answered: a packet or its reply was dropped (firewall, route, full queue). Default 6 SYN retries is about 127 seconds before Linux gives up.
</details>

The full Linux triage topics in this book cover these in depth.

### C. The console round

<details><summary>17. `Requires` vs `Wants` in systemd? A unit hit its start limit: what clears it?</summary>

`Requires=` is strict: if the dependency fails, this unit stops too. `Wants=` only asks and tolerates failure. After too many restarts the unit is blocked: fix the cause, then `systemctl reset-failed`.
</details>

<details><summary>18. A container exited with 137. What does that mean?</summary>

128 + 9 = SIGKILL. Usually the OOM killer, or a grace period that ran out so the runtime killed it. Check `OOMKilled` and `dmesg`.
</details>

The console practice cases at the end of this chapter use these commands in full.

### Last-day checklist

- Say out loud: the packet path in Linux, how a pod is created, how a request reaches a pod through ingress, and what each of `exit 137`, `connection refused` and `Pending` means.
- Be ready with two real stories (an incident you led, something you automated) with numbers.
- Keep the routine: clarify, hypothesise, cheapest check, evidence, mitigate, prevent.

## How to prepare in order

1. Ask your recruiter this week about the stages, the format of each round and whether there is a coding or take-home task.
2. Read the posting line by line in Part B and note the five lines where your evidence is weakest.
3. Learn the think-aloud script in Part A. Practise it with a friend until it sounds routine.
4. Study Linux triage and the 60-second checklist. Run each command on a Linux box you own, and say what each output means.
5. Study the console round topics: access logs, percentiles, systemd units and exit codes.
6. Study Kubernetes failure drills: Pending pods, OOM and liveness kills, restarts and node loss.
7. Study the GPU and networking topics that support the Kubernetes work, especially fabric and node health.
8. Study the coding topics with the routine in the coding chapter. Solve three problems on paper, then type each solution with no autocomplete.
9. Study PromQL traps and alert design. Write one alert with `for` and one SLO, and explain each.
10. Study design, scaling and cost, then Terraform. For design, always state assumptions and numbers with units.
11. Prepare two real stories, one incident you led and one thing you automated. Give numbers for each.
12. Run two mock sessions with a friend playing the interviewer. Ask them whether they could repeat your plan back to a colleague.
13. In the last day, use the last-day checklist in Part C.

## How it fails

These are the ways candidates most often fail each stage. Each item gives the stage, the symptom and the fix.

1. Recruiter call: the answers are vague. The candidate says "I have used Kubernetes" with no example. Fix: have one real example per posting line, with a number.
2. Recruiter call: the candidate claims knowledge of Nebius internals. The answer to "why Nebius" uses private facts. Fix: use only the public points and ask about the rest.
3. Initial interview: no method for the Linux questions. The candidate reaches for one command and stops. Fix: follow the 60-second checklist and say what each output shows.
4. Console round: silent typing. The candidate runs commands without saying why. Fix: state the symptom, the check and the expected result before each command.
5. Console round: a number read without its meaning. Load average is taken as CPU use. Fix: read the number with its context, such as CPU idle with high load, which points to waiting on disk.
6. Coding round: code before the plan. The candidate starts typing at once. Fix: restate the problem, ask two clarifying questions and state the brute force first.
7. Coding round: silence when stuck. The candidate stares at the screen for minutes. Fix: say you are stuck, shrink the problem and ask a specific question.
8. Coding round: a correct answer with no test or complexity. The solution works once and is never checked on an empty or single-element input. Fix: test the edge cases by hand and state the time and space cost.
9. System design: no numbers and no assumptions. The design has no units and no failure modes. Fix: state the assumptions, the load and the failure cases before you draw.
10. Incident or final hour: the first action is the root-cause hunt. The candidate skips mitigation and wants the cause first. Fix: protect users first, find the root cause second, and prevent the repeat third. The final hour also fails when the candidate asks no questions or names no real gap.

## Console troubleshooting practice

These four cases follow the console round format. Each case gives a situation, the checks to run first, what the output tells you and the fix. Work through them on a Linux box you own before the interview.

#### Case 1: A service is slow and the terminal is silent

Situation: a service on one Linux server answers slowly. Users report that pages take several seconds. You have a shell and no other information. The interviewer says, "The service is slow. Start."

What you check first:

1. Say the symptom and ask: since when, for whom, and what changed? Do not type yet.
2. `uptime` to read the load average.
3. `vmstat 1 5` to see the run queue (`r`), the blocked tasks (`b`), the CPU split (`us`, `sy`, `id`, `wa`) and swapping (`si`, `so`).
4. `free -m` to check memory and swap.

What the output tells you: if the load is high but `us` is low and `wa` is high, the machine is waiting on disk, not busy with CPU. A large `b` column means tasks are blocked, usually on I/O. If `us` is high, the CPU is the limit. If `si` and `so` are non-zero, memory pressure is forcing swap.

The fix: for disk waits, run `iostat -xz 1 3` to find the busy device, then `pidstat -d 1 3` to find the process. Stop or move the heavy job, or fix the slow device. Mitigate first by moving traffic or pausing the batch job. Then find why the job started, and add an alert on disk wait so the next slow day is seen early.

#### Case 2: One client is hammering the service

Situation: the access log of a web service shows slow responses and a rising error rate. You have one file, `access.log`, in the standard format where the first field is the client address.

What you check first:

1. `awk '{print $1}' access.log | sort | uniq -c | sort -rn | head` to count requests per client address.
2. `awk '{print $9}' access.log | sort | uniq -c | sort -rn | head` to count the status codes (the ninth field).
3. `tail -n 1000 access.log | awk '{print $1}' | sort | uniq -c | sort -rn | head` to see whether the same client is still active now.

What the output tells you: if one address has far more lines than the next one, that client is the likely cause. If the status codes are mostly `429` or `503`, the service is already rejecting traffic. If the recent sample shows the same address, the problem is still live. A count with no sort first would be wrong, because `uniq` merges only adjacent lines.

The fix: mitigate at the edge, for example by rate limiting or blocking that client address at the load balancer, and confirm the error rate falls. Then check whether the client is a bug, a retry storm or an attack. Retries from one client can multiply load in a partial outage, so ask whether the client has a retry limit. Write the change down, and add a rate-limit alert.

#### Case 3: A systemd service will not start

Situation: a service called `trainer-agent` restarts in a loop on a node after a reboot. `systemctl status` shows it failed, and it will not start again on its own.

What you check first:

1. `systemctl status trainer-agent.service` to read the state and the last lines.
2. `journalctl -u trainer-agent.service -n 50 --no-pager` to read the error lines in order.
3. `systemctl show trainer-agent.service -p Requires -p Wants -p After` to see the dependencies.
4. `ls -l /etc/trainer-agent/` to check that the config file the unit needs is present.

What the output tells you: a line that says `start request repeated too quickly` means the unit hit its start limit, which blocks further tries. An error such as `No such file or directory` on the config path names the missing file. If the unit has `Requires=` on a service that failed, this unit stops with it. If it only has `Wants=`, the dependency failure does not stop it, so the unit's own error is the one to read.

The fix: correct the cause first, such as restoring the config file or starting the dependency. Then run `systemctl reset-failed trainer-agent.service` to clear the start limit, and `systemctl restart trainer-agent.service`. Check `systemctl status` again. If the unit depends on the GPU fabric service, use `After=` as well as `Wants=`, so the order is set and not only the request.

#### Case 4: A pod restarts and the exit code is unclear

Situation: a training pod `trainer-0` in namespace `team-a` restarts every few minutes. The application logs stop in the middle of a step. The container status shows an exit code, and the node is healthy.

What you check first:

1. `kubectl get pod trainer-0 -n team-a -o wide` to see the restart count and the node.
2. `kubectl describe pod trainer-0 -n team-a` and read the `Last State` block and the events from the bottom up.
3. `kubectl get pod trainer-0 -n team-a -o jsonpath='{.status.containerStatuses[0].lastState.terminated.exitCode}{"\n"}'` to read the exit code directly.
4. On the node, `dmesg -T | grep -i -E 'oom|killed' | tail` to see kernel kill messages.

What the output tells you: `Last State: Terminated` with `Reason: OOMKilled` and exit code 137 means the memory limit was hit, because 128 + 9 is SIGKILL. A `Killing` event with `Unhealthy` before it, and no `OOMKilled` reason, means the liveness probe failed and the kubelet restarted the container. If `dmesg` shows `constraint=CONSTRAINT_MEMCG`, the kill came from the container's own cgroup limit, not from the whole node.

The fix: for an OOM kill, measure real memory use over a full training step, then set the memory limit above that peak with a margin, and fix any leak. For a liveness kill, check whether the probe timeout is shorter than a slow step, and lengthen the timeout or the period. Commit the change in Git, and check the restart count again after the change.
