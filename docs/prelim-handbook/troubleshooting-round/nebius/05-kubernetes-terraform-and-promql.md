---
id: "tr-neb-05"
title: "Kubernetes, Terraform and PromQL practice"
sidebar_label: "5. Kubernetes, Terraform, PromQL"
sidebar_position: 5
description: "Interview practice for the Nebius SRE round: Kubernetes failure drills for GPU platforms, Terraform for resilient GPU clusters, and PromQL, Grafana and tracing traps, with basics, failure tables and six console practice cases."
---

# Kubernetes, Terraform and PromQL practice

This chapter is the interview-practice version of three topics for the Nebius console and system design rounds. Part 1 covers Kubernetes failure drills for GPU platforms. Part 2 covers Terraform for resilient GPU clusters. Part 3 covers PromQL, Grafana and tracing, the query traps that hide problems on a dashboard.

Each part starts with basics for a beginner. Each part then gives the core theory and, for Kubernetes, two worked drills. Each part ends with a table of common failures. The chapter ends with six console practice cases in the style of the round.

The numbers in the drills are teaching data made up to make a pattern easy to read.

## Part 1. Kubernetes failure drills for GPU platforms

![Kubernetes failure drills for GPU platforms](/img/tr/neb-05/01-k8s-drills.jpg)

*Figure 8.5.1. Seven Kubernetes failure drills: first commands, cause and fix.*

### Basics before you start

In simple words, Kubernetes is a system that runs containers on many machines. A container is a packaged program with its own files and settings. Kubernetes decides where each container runs, starts it, watches it and restarts it when it fails. On a GPU platform, some of the machines have graphics cards (GPUs) that a model server needs.

Some terms come up again and again in this part.

- **Cluster.** A set of machines that Kubernetes manages as one system.
- **Node.** One machine in the cluster.
- **Pod.** The smallest unit Kubernetes runs. A pod holds one or more containers that share a network address.
- **Control plane.** The parts that make decisions for the cluster. They include the API server, the scheduler, the controllers and etcd.
- **API server.** The front door of the cluster. Every kubectl command talks to it. kubectl is the command-line tool for Kubernetes.
- etcd. The key-value store that holds the cluster state.
- **Scheduler.** The control plane part that picks a node for each new pod.
- kubelet. The agent on each node. It starts containers, probes them and reports back.
- **Deployment and ReplicaSet.** A Deployment keeps a set of identical pods running and handles updates. It uses a ReplicaSet to keep the right number of pods.
- **Label and selector.** A label is a key and value tag on an object. A selector picks objects by their labels.
- **Service.** A stable name and address that sends traffic to a set of pods.
- **EndpointSlice.** The list of pod addresses behind a Service.
- **Readiness probe.** A check that decides whether a pod may receive traffic.
- **Liveness probe.** A check that decides whether a container must be restarted.
- **Requests and limits.** A request is what the scheduler reserves for a container. A limit is the most the container may use.
- **Taint and toleration.** A taint repels pods from a node. A toleration is a pod's permission to land on a tainted node.
- **PodDisruptionBudget (PDB).** A rule that says how many pods may be taken down at once for planned work.
- **HPA, the Horizontal Pod Autoscaler.** A controller that changes the number of replicas based on a metric.
- **Device plugin.** A small program on a node that tells the kubelet about special hardware, such as GPUs.
- **Lease.** A small object that each node renews to show it is alive.
- **Admission webhook.** A service that the API server calls before it saves an object.
- **Cordon and drain.** Cordon marks a node so it accepts no new pods. Drain cordons the node and then evicts the pods on it.

A tiny example: `kubectl get pod` prints a line such as `llm-gpu-7d9f  0/1  Pending  0  10m`. The word Pending in the STATUS column says the scheduler has not placed the pod on a node yet.

### The core ideas

#### 1. Debug in a fixed order, from the object outward

Picture the page: an inference pod is misbehaving, and you have a dozen places to look. If you pick at random, you lose time, and the interviewer sees it. The order below goes from the cheapest question to the most expensive one. Each step answers one question: is the problem in this layer, or in the one below it?

Start with `kubectl get pod`. The STATUS column often names the failure, such as `Pending`, `CrashLoopBackOff` or `ImagePullBackOff`. It is a one-word summary, and it is the cheapest clue you will get. CrashLoopBackOff means a container keeps starting and failing, and the kubelet waits longer before each new try. ImagePullBackOff means the kubelet cannot download the container image, and it keeps retrying with growing waits.

Next run `kubectl describe pod`. Its Events table at the bottom is where the scheduler and the kubelet explain themselves. Kubernetes: Up and Running, chapter 5, says `Pending` means the pod was submitted but not yet scheduled, and the Kubernetes pod-debugging page sends you to `describe` for the scheduler's reason.

Then read `kubectl get events` for the namespace, sorted by time. A namespace is a named group of objects inside the cluster. Events from the ReplicaSet and the node never appear in the pod's own table, so the namespace view shows you the story around the pod.

After that read the logs. Kubernetes: Up and Running chapter 5 text says `kubectl logs` shows the running container, and `--previous` shows the earlier instance. That is what you want when a container restarts at startup. Only then exec into the container, because exec changes the environment you are trying to observe. Exec means running a command inside a running container.

If the pod looks fine, move down a layer. Look at the node with `kubectl describe node` for Conditions, Taints and Lease. The Lease is the small object each node renews to show it is alive. Then check the kubelet with `journalctl -xeu kubelet`, which the kubeadm upgrade page gives for checking a kubelet. journalctl is the systemd log reader.

Then the container runtime, with `crictl` as in the container runtime command topic. crictl is the command-line tool for the container runtime on a node. Then the network plugin, and last DNS. Each layer has its own owner, so a clean answer at one layer tells you where to go next.

The seams matter more than the order. Think of each seam as a handoff between two teams, and ask which team holds the object right now. A Pending pod belongs to the scheduler and never reaches the kubelet. A restart belongs to the kubelet. A Service with no backends belongs to the EndpointSlice controller. **Name which component owns the symptom before you run the next command.**

#### 2. Know who owns each decision

A pod is stuck, and three parts of the cluster each seem to think it is someone else's problem. That is the normal shape of a Kubernetes failure. Most of them are a disagreement between three loops. The scheduler places a pod using requests and node capacity. The kubelet starts it, probes it, restarts it and evicts it. Controllers watch objects and make more of them. Each loop reads different fields, so each fails in its own way.

| Symptom | Owner | First object to read |
|---|---|---|
| Pending, no node assigned | kube-scheduler | Pod events, node Allocatable and Taints |
| Waiting, ImagePullBackOff | kubelet and runtime | Pod events, registry |
| Restart count rising | kubelet | `Last State`, probe events, `logs --previous` |
| Pod missing from a Service | EndpointSlice controller | Pod Ready condition, selector |
| Replica count not following load | HPA controller | HPA conditions, metrics |
| Pods vanish when a node dies | node controller | Node conditions, taints |
| Deploy rejected or hangs | API server and webhooks | Event text, webhook configuration |

Picture a Service that has no endpoints, next to a pod whose logs look healthy. The link between them is a single chain. Production Kubernetes, chapter 6, says the Endpoints controller marks an address ready by reading the pod's Ready condition. The pod's Ready condition in turn depends on readiness probes, which are the checks that decide whether a pod should receive traffic. That single chain explains half of the "service has no endpoints" calls, so check the probe before you blame the selector. A selector is the label match that decides which pods a Service uses.

#### 3. GPUs add three facts you must be able to say

A new GPU node joins the cluster, and the scheduler sees no GPUs on it. The reason is that a GPU is not built in to Kubernetes. A vendor device plugin advertises it. The Kubernetes scheduling-GPUs page says an administrator installs drivers and the vendor plugin, and then the cluster exposes a resource such as `nvidia.com/gpu`. If the plugin is not running on a node, that node advertises zero and every GPU pod stays Pending. Advertising is the word for the node telling the scheduler what it has.

The next question is where to write the GPU count. GPUs go in `limits`. The same page says you can give a limit without a request, because the limit becomes the request. You can give both only if they are equal. You cannot give a request alone. There is no overcommit, so the scheduler will not hand the same card to two pods. Overcommit means promising more than the machine really has.

GPU nodes are usually tainted. A taint is a mark on a node that repels pods unless they say they tolerate it. Kubernetes for Generative AI Solutions, chapter 5, shows a node group tainted with key `nvidia.com/gpu`, value `true` and effect `NoSchedule`, so that non-GPU workloads stay off. Production Kubernetes, chapter 2, notes the cost: node pools need node selectors and taints, and every GPU workload needs a matching toleration. A toleration is the pod's matching permission to land on a tainted node. A node selector is a label rule that says which nodes a pod wants. **Pending GPU pods are a capacity, plugin, taint or quota question, in that order of likelihood once the pod is valid.**

### Worked scenarios

Picture the interviewer sliding a page across the table, with one drill on it. The figure shows seven drills, and two of them, Drill 1 and Drill 3, are worked through below. Each drill is a short reveal table. You ask for a row, the partner reads it, and then you give the root cause, the fix, and the line to say about prevention.

#### Drill 1: Pending pod that requests nvidia.com/gpu

Opening line: "The model pod `llama-gpu` has been Pending for ten minutes. The cluster has H100 nodes. Go."

Before you reach for the table, repeat the symptom back in one sentence. Pending with a GPU request is a scheduling question, so the scheduler's event is where you start.

| Ask about | The interviewer says |
|---|---|
| Pod events | `0/6 nodes are available: 4 node(s) had untolerated taint(s), 2 Insufficient nvidia.com/gpu.` |
| Node Allocatable | The four tainted nodes show 8 GPUs allocatable each. The two untainted nodes show 0. |
| Node taints | `nvidia.com/gpu=true:NoSchedule` on the four GPU nodes. |
| Pod spec | `limits: nvidia.com/gpu: 1`. No tolerations. |
| Quota | Namespace has no ResourceQuota on GPUs. |
| GPUs in use | `kubectl describe node` shows 6 of 8 GPUs requested on one GPU node, 8 of 8 on the others. |

Read the table the way the scheduler reads the cluster. The first row is what the scheduler said, the next rows are what it saw, and only then do you form a cause.

Root cause: The pod is valid, so the API server accepted it. It has no toleration for the GPU taint, so the four GPU nodes reject it at scheduling time. The two nodes it may use have no GPUs, so the scheduler has nowhere to place it.

Fix: Add the toleration that matches the taint. The toleration below is the part of the fixed manifest that matters. The toleration tells the scheduler that the pod accepts the taint, and it does not give the pod a GPU by itself. A taint reason message exists in the scheduler source as "node(s) had untolerated taint(s)", and older releases used "node(s) had taints that the pod didn't tolerate".

```yaml
tolerations:
  - key: nvidia.com/gpu
    operator: Exists
    effect: NoSchedule
```

Other branches to name: If Allocatable is zero on a GPU node, the device plugin is missing. If the message says Insufficient on all nodes, the GPUs are all requested. Because a GPU is a whole unit and a container asks for whole units, a four-GPU pod can fail while eight GPUs are free in total, scattered one or two per node. That fragmentation point is my reasoning from whole-unit allocation. For a hard quota, the Kubernetes quota page says a quota on an extended resource uses the `requests.` prefix, for example `requests.nvidia.com/gpu: 4`, and a violation gives 403 Forbidden at creation, so no Pod exists to be Pending.

Prevention line: "Every GPU workload template carries the toleration, and a pre-merge check runs the manifest against a node-pool description."

Notice what this line does. It moves the check to the merge request, before a pod ever reaches a node, so the mistake costs a review comment and not an outage.

#### Drill 3: CrashLoopBackOff, OOM or probe kill

Opening line: "The `llm-server` pods restart every four minutes. Restart count is 40. Go."

A restart count that climbs by one every few minutes is the signal to read the previous container, not the current one. The previous container holds the last words before the kill.

| Ask about | The interviewer says |
|---|---|
| `get pod` | `CrashLoopBackOff`, restarts 40. |
| `describe`, Last State | `Terminated`, Reason `Error`. No OOMKilled. |
| Events | `Unhealthy: Liveness probe failed` three times, then `Killing: ... failed liveness probe, will be restarted`. |
| Probe config | Liveness `initialDelaySeconds: 5`, `periodSeconds: 10`, `failureThreshold: 1`. No startup probe. |
| Logs, previous | `loading weights 62%` and then nothing. The container was killed mid-load. |
| Model load time | Weights take about 90 seconds to load from disk. |

The restart pattern and the previous logs tell the story together. Read the events and the probe config side by side, because a probe that fires early leaves a clear trail.

Root cause: The liveness probe starts at 5 seconds and allows one failure, but the model needs about 90 seconds to load. The kubelet kills a container that was healthy but slow. The probe is not wrong about a stuck process. It is wrong about a slow one, because it cannot tell them apart. The Kubernetes probes page says a startup probe with failureThreshold times periodSeconds long enough to cover the worst start time solves this, and that liveness takes over after the startup probe succeeds once.

The other branch: For an OOM kill the signs differ. The Kubernetes resource-management page shows `Last State: Terminated`, `Reason: OOMKilled` and `Exit Code: 137`, and says the kernel enforces memory limits with OOM kills. Then the fix is the memory limit, the leak, or the batch and context size, as covered in the inference serving topic. Read the `Last State` block first, because it decides which branch you are on.

Fix: Add a startup probe, as in the fixed manifest: failureThreshold 30 and period 10 gives 300 seconds. The probes page shows exactly that example. The restart delay itself starts at 10 seconds, doubles, and is capped at 300 seconds, and resets after ten clean minutes. The startup probe is the piece that gives a slow loader its time, and liveness stays strict after that.

Prevention line: "Liveness answers 'is this process stuck', not 'is it ready'. Slow-starting servers get a startup probe sized to a measured load time."

A prevention line works best when it names the probe type. A reviewer can check the probe fields in a manifest in seconds, so the rule is easy to enforce.

### Common mistakes and weak answers

Interviewers often write down the weak answer as well as the good one. The table below pairs the two, so you can hear the difference before the interview.

| Weak answer | What loses points | Say instead |
|---|---|---|
| "I would restart the pod" | No diagnosis | "I read describe and the previous logs first" |
| "Delete the PDB" | Removes protection | "Change it to maxUnavailable 1, then drain" |
| "Delete the pod to finish the drain" | Bypasses the budget | "Eviction respects the PDB. Deletion does not" |
| "Increase the memory limit" | Guess | "Last State says OOMKilled, so I check usage against the limit" |
| "Raise the liveness timeout" | Treats a slow start as a hang | "Add a startup probe sized to load time" |
| "Delete the webhook" | Opens a hole silently | "I narrow it and fail open, and I say what that risks" |
| "Scale on CPU" for GPU servers | Wrong signal | "Scale on queue depth" |
| Running `kubectl delete node` first | Loses evidence | "Read conditions and kubelet logs first, protect capacity" |

### How it fails

In simple words, these are the Kubernetes failures that come up most often for GPU platforms. Each row gives the symptom a user or an interviewer sees, the evidence that proves the cause, and the fix.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | GPU pod without a toleration | GPU pod stays Pending for minutes on a GPU pool | The node has a `nvidia.com/gpu` taint. Events show `untolerated taint(s)` | Add the matching toleration to the template. Check the taint and the pod spec side by side |
| 2 | Device plugin missing on a node | GPU pods Pending on new nodes only | Allocatable shows `nvidia.com/gpu: 0`. The plugin DaemonSet has no pod on that node | Add the plugin toleration. Check Allocatable before uncordon |
| 3 | Image pull blocked from a new pool | ImagePullBackOff on new nodes, old nodes fine | Pull times out or returns unauthorized. The pool lacks egress or the pull secret | Fix the egress rule or the secret. Delete the stuck pods to retry now |
| 4 | Liveness probe kills a slow starter | Restart count climbs, logs stop mid-load, no OOMKilled | Events show Unhealthy and Killing. The probe starts before the model can load | Add a startup probe sized to the measured load time |
| 5 | Memory limit kill read as a probe kill | Restarts blamed on probes, but the real cause is memory | Last State shows Reason OOMKilled and exit code 137 | Check usage against the limit, then fix the limit, the leak or the batch size |
| 6 | Drain blocked by a zero-budget PDB | Node upgrade hangs for a long time | ALLOWED DISRUPTIONS is 0. Eviction returns 429 | Set maxUnavailable to 1 and check replacements are Ready before the next eviction |
| 7 | Service with no endpoints | Connection refused while all pods are Running | EndpointSlice has no addresses. The selector differs from the pod labels, or readiness fails | Correct the selector, or fix the readiness probe and its dependency |
| 8 | HPA cannot read its metric | Load doubles and replicas stay the same | Target shows unknown. The container has no CPU request, or the metric is the wrong signal | Set requests. Scale on queue depth for inference |
| 9 | Webhook blocks its own recovery | Every deploy fails, including system pods | Error says failed calling webhook. Webhook pods are down and in scope of their own rule | Exclude kube-system and the webhook namespace. Set the failure policy on purpose |
| 10 | Node not ready, eviction too fast or too slow | Pods move in a burst, or stay on a dead node for a long time | Ready is Unknown. Taints show unreachable. The eviction timer has run or not run | Confirm capacity first. Read the Lease and kubelet logs before deleting anything |

## Part 2. Terraform for resilient GPU clusters

![Terraform workflow for GPU clusters](/img/tr/neb-05/02-terraform.jpg)

*Figure 8.5.2. Terraform workflow, state locking, drift, failed applies and safe GPU pool changes.*

### Basics before you start

In simple words, Terraform is a tool that describes cloud resources in code and then creates, changes or removes them to match that code. You write files that say "I want a cluster with four GPU nodes". Terraform works out what is different from what exists, and it shows you the changes before it makes them. Infrastructure as code is the name for this way of working. IaC is the short form.

Some terms come up again and again in this part.

- **Resource.** One thing Terraform manages, such as a cluster, a node pool or a bucket.
- **Provider.** A plug-in that knows how to talk to one cloud or service. The Nebius provider talks to the Nebius API.
- **Data source.** A read-only lookup of something that already exists.
- **State.** A file that records which real object each resource in your code maps to. Terraform's memory of what it built.
- **Backend.** The place where the state file is kept. A remote backend keeps it in a bucket instead of on your laptop.
- **Lock.** A marker in the backend that says one run is writing the state now. A lock stops two runs from writing at once.
- **Plan.** A preview of the changes. Terraform shows what it will add, change or destroy.
- **Apply.** The step that makes the changes shown in a plan.
- **Destroy.** Removing an object. A destroy can be a single resource or a whole stack.
- **Module.** A folder of Terraform code that other folders can call, like a function.
- for_each. A way to create one object per key in a map. Each object gets a stable address.
- **Moved block.** A line that tells Terraform an object changed its address, so it should not be destroyed and created again.
- **Drift.** The gap between what the code says and what really exists, often because someone changed the cloud by hand.
- **Import.** A way to put an existing object under Terraform's management by linking it to a resource address in code.
- **Lifecycle block.** Settings on a resource that change how Terraform replaces or protects it. prevent_destroy is one of them.

A tiny example: a plan ends with the line `Plan: 0 to add, 0 to change, 1 to destroy.` That single destroy is the line to read first, because it can remove the one object that took the longest to build.

### The core ideas

#### 1. Remote state, locking and why the state is the crown jewel

Picture two engineers who both run apply on the same cluster within one minute. Without locking, both read the same state, both write back, and one write wins. The other write is lost without an error. Terraform Up and Running, chapter 3, lists exactly three problems with shared state: manual error, no locking, and secrets in plain text. A remote backend solves all three.

The state file is a JSON map from resource addresses in your code to real object IDs. Think of it as Terraform's notebook of what it built. The format is a private API of Terraform, which means the tool owns it and may change it between versions. Never edit it by hand. If you must change it, use `import` or the `terraform state` commands, which keep the notebook consistent.

Locking works like this. Before any operation that could write state, Terraform takes a lock in the backend. If someone else holds it, you wait or fail. The flag `-lock-timeout` tells Terraform to retry for a period, for example `-lock-timeout=10m`. The Terraform docs add that locking is automatic and silent, and that `force-unlock` exists for the case when automatic unlocking failed. The docs warn "Be very careful with this command", because unlocking while another run is live gives you two writers. A lock is a promise that one run is writing, and force-unlock breaks that promise.

Which backend locks, and how, varies. The S3 backend page says locking is opt-in through `use_lockfile`, which defaults to false, and that DynamoDB locking is deprecated. The same page says it highly recommends bucket versioning, so state can be recovered after accidental deletion. It also calls support for S3-compatible stores best effort, tested only against Amazon S3. Best effort means the vendor will try, but it does not promise the behaviour.

In practice, this means two checks before anyone trusts a backend. Confirm that locking is switched on in the backend block itself. Confirm that bucket versioning is on in the bucket, because the lock protects the write and only versioning protects the earlier copies.

That last point matters for Nebius. Its documentation page on storing Terraform state in an Object Storage bucket uses the `s3` backend with a Nebius endpoint, sets `use_lockfile = true`, and skips the AWS-specific checks. The page also notes that Terraform recommends bucket versioning, and that keeping many object versions adds cost. The solutions library says every state lives in a bucket created once by a bootstrap script outside Terraform, that generated credentials end up in state, and that the bucket must stay private. A bootstrap script is the one-time setup script that runs before any Terraform. The S3 compatibility is the vendor's claim here, and HashiCorp says it tests the backend only against Amazon S3. The bootstrap-outside-Terraform pattern is the important idea. A common alternative is to create the S3 bucket with Terraform first and then migrate state in, with `prevent_destroy` on the bucket. Either way, the state store must exist before the first stack and must outlive every stack.

Locks protect the state file. They do not protect the code. Picture two engineers, Anna and Bill, on different branches. Bill's plan would quietly undo Anna's change, and no lock stops that, because the conflict is in code and not in the state file. The rule that follows is the Golden Rule of Terraform: the main branch of the live repository is a one-to-one picture of what is deployed. Apply shared environments only from main, so the code you review is the code that runs.

Decide: use a versioned, private, locking remote backend created outside the stacks it serves, and apply only from main.

#### 2. Safe changes: read the plan, guard the stateful things, keep history

The plan is where you catch disasters, if you read it. Picture a reviewer who scrolls past a thousand lines of plan and approves the change at the bottom. The Terraform book in the source warns that a plan of thousands of lines hides the one line that deletes the database. So keep plans small, and add a machine check for the lines that matter. The usual machine check is a small script that reads the plan and fails when it finds a destroy line.

Start with what Terraform does when you rename things. By default a renamed resource is a destroy and a create, because Terraform sees a new address and an old address with nothing linking them. The `moved` block fixes that by telling Terraform that the object kept its identity. The Terraform refactoring docs show `moved { from = ... to = ... }` for renaming a resource, adding `for_each`, and switching from `count` to `for_each`. They say to keep moved blocks, because removing one makes callers on older versions plan a delete. This module keeps one in `moved.tf`, because version 1 of the module had a single group named `gpu` and version 2 keys pools in a map.

```hcl
# code/part20/c24_module/moved.tf
# History of renames. Keep every block: removing one makes old callers plan a destroy.
# Version 1.x of this module had a single group called "gpu". Version 2.x keyed pools.
moved {
  from = nebius_mk8s_v1_node_group.gpu
  to   = nebius_mk8s_v1_node_group.pool["gpu"]
}
```

Each moved block is one line in the history of the module. Read it as a sentence: this object used to live at the first address, and it now lives at the second. With that sentence in place, the plan shows a move instead of a destroy.

The same warning comes from the other side. Renaming an input like `cluster_name` can rename a security group or load balancer, and the old one is deleted before the new one exists. In a GPU cluster the equivalent is renaming a pool key. The pool is destroyed and rebuilt, and scarce GPU nodes may not be available again when the rebuild is ready.

Next, `prevent_destroy`. The lifecycle docs say it makes Terraform reject any plan that would destroy the object. They also give three caveats that interviewers love. It does not help if you delete the resource block from the code. It can make some changes impossible. And it blocks `terraform destroy`. Here is the real output when the `gpu` pool is removed from the variables while this module still has `prevent_destroy`. The state was hand-written for the demo, so treat it as a demonstration of the mechanism, not a Nebius run.

```text
  # nebius_mk8s_v1_node_group.pool["gpu"] will be destroyed
  # (because key ["gpu"] is not in for_each map)
Plan: 0 to add, 0 to change, 1 to destroy.
Error: Instance cannot be destroyed
```

The message at the bottom is the one that matters. A plan that prints a destroy line and then fails is safer than a plan that quietly carries the destroy through to apply.

The plan still prints, but Terraform ends with an error, so an automated apply fails. That is the safety net. It is also why guards belong on both layers: the lifecycle block in the module and a policy check on the plan. One layer can be removed by a careless edit, and the other one catches the edit.

This is the difference between a guard and a wish. The guard stops the apply. A comment in the code only asks the next engineer to be careful, and careful people still make mistakes at the end of a long day.

Then `create_before_destroy`. The docs say it creates the replacement before destroying the old object, and that both must be able to coexist. It also spreads to dependencies, which is a surprise, because a setting on one object changes how its neighbours are replaced. It is used for zero-downtime Auto Scaling Group swaps, but it has limits. It resets size back to the minimum after each deployment, and gluing workarounds together is fragile. The advice is to prefer a native rolling mechanism if the resource has one. For Nebius node groups, the provider documents a `strategy` block with `max_surge`, `max_unavailable` and `drain_timeout`. That is the native mechanism, so use it instead of `create_before_destroy` on pools. A named object like a node group could also fail to coexist with a copy of itself. This was not tested.

Then `import`. The Terraform material in the source says a valid-looking plan can still fail, because plan only knows what is in state. If someone created a resource by hand, apply collides with it. The fix is to import the object into state, so Terraform knows it already exists. The Terraform docs describe `import` blocks and a `-generate-config-out` flag that writes the resource block for you. After an import, run plan and expect no changes. A diff means your code does not match reality yet.

A simple habit reduces the risk here. After every import, read the plan before doing anything else, even if you are sure the import was right. The plan is the only proof that the code and the cloud agree.

Last, apply a saved plan. Run `terraform plan -out=plan.bin` and then apply that exact file. The plan docs say the saved plan holds your full configuration and may hold sensitive values, so treat it as sensitive. This closes the gap between what the reviewer saw and what runs, because a fresh plan at apply time can differ from the one that was reviewed.

Think of the saved plan as a sealed envelope. The reviewer reads what is inside, and the apply step opens exactly that envelope and nothing else. If the envelope is opened and rewritten, the review means nothing.

Decide: guard stateful resources in the module, check the plan by machine, keep moved blocks forever, and apply only the plan that was reviewed.

#### 3. Drift, and why the plan is a health check

Drift is the gap between code and reality. Picture someone scaling a pool from the console during an incident, which is a sensible move in the middle of the night and a problem for Terraform the next morning. Terraform now disagrees with the world, and the next apply would try to undo the console change. A simple health check: run plan in a few random live folders. If the answer is always no changes, your code matches reality. A small diff now and then means someone edited by hand. A huge diff means the code is useless.

Drift is easy to ignore, because nothing breaks on the day it starts. The cost shows up later, when a routine apply quietly reverts a change that someone made for a reason. That is the moment the drift check earns its place.

Two flags turn drift into a signal you can alert on. The Terraform plan docs describe `-refresh-only`, which updates state to match the outside world without proposing changes to resources. They also describe `-detailed-exitcode`: zero for no changes, one for error, two for changes present. Together they give you a scheduled drift job. The job runs plan with a detailed exit code, and exit code 2 opens a ticket with the diff. The mechanism was exercised on a local file resource, not on Nebius. A refresh-only plan with no outside change exits 0. After the file is edited by hand, the same command exits 2 and printed a note that objects had changed outside Terraform. The plan changes nothing, and an ordinary plan also exits 2 and wants to recreate the file. Running `apply -refresh-only` then only rewrites the state. Treat that as a demonstration of exit codes, not a drift job against a GPU cluster.

A drift job is the scheduled version of the health check above. Each run answers one question: has the world moved away from the code? The exit code is the answer, so the job can open a ticket without a human reading the whole plan.

Decide, per drift item, whether the code or the world is right. Fix the code if the emergency change was right. Re-apply if it was wrong. Never leave it.

### Common mistakes and weak answers

- Saying "I would just run plan first" with no mention of who reads it. Say that a machine checks for destroys and a named human approves them.
- Using one state for everything. Say that the blast radius equals the state, so a large state means a large blast radius.
- Treating `prevent_destroy` as complete protection. Name its three caveats.
- Forgetting that GPU capacity is scarce. A restore plan that assumes new nodes appear at once is wrong.
- Claiming Nebius specifics you cannot source, such as zones or default strategies. Say what is public and label the rest as your design.
- Restoring state without reading the plan afterwards. A restored state can be behind reality.
- Fixing drift by ignoring it. Decide whether the code or the world is right.
- Putting driver and operator releases in the same state as the cluster. Split them so an upgrade cannot touch the pool.

### How it fails

In simple words, these are the Terraform failures that come up most often for GPU clusters. Each row gives the symptom, the evidence that proves the cause, and the fix.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Pool key renamed without a moved block | Plan shows a destroy and a create for a GPU pool | The key is part of the address. `pool["gpu"]` disappears and `pool["h100"]` appears | Add a moved block. Require the plan to show zero destroys before approval |
| 2 | `prevent_destroy` removed with the block | Plan shows a destroy with no error | The guard lived in the resource block that was deleted | Review removed blocks as carefully as changed ones. Add a plan risk check |
| 3 | Two runs write the state at once | State is inconsistent, or a resource appears twice | No lock, or a lock that is not enabled in the backend block | Turn on locking. Use `-lock-timeout` in CI so jobs queue |
| 4 | Lock left behind after a crashed run | Every run waits, then fails on the lock | The lock was not released when the run died | Confirm no run is live. Then use force-unlock with the lock ID and record why |
| 5 | State bucket deleted without versioning | Every plan wants to create everything | No old object versions to restore | Rebuild by import in dependency order. Turn on versioning and restore drills |
| 6 | Console change reverted by apply | A setting changes back overnight, with no pipeline run | Drift. The plan shows the console value as wrong | Decide whether the code or the world is right. Fix one of them. Run a scheduled drift check |
| 7 | Apply of a fresh plan, not the reviewed one | The applied change differs from the approved one | The plan was not saved, so apply planned again | Save the plan with `-out` and apply that file only |
| 8 | Taint change that does nothing to nodes | Plan looks right, but existing nodes keep old taints | Taints and labels apply only to new nodes | Roll the pool, or replace nodes, and check the taints on live nodes |
| 9 | Secret in state read by too many people | A broad read role can see a password in state | The secret is stored in plain text in state | Use write-only or ephemeral values. Keep the bucket private and give CI a narrow identity |
| 10 | Module bump changes addresses | A routine module upgrade plans a large replace | Module internals were renamed without a moved block | Keep every moved block. Test the upgrade in staging first |

## Part 3. PromQL, Grafana and tracing traps

![PromQL traps: wrong versus right](/img/tr/neb-05/03-promql-traps.jpg)

*Figure 8.5.3. Seven PromQL traps shown as wrong versus right queries.*

### Basics before you start

In simple words, Prometheus is a system that collects numbers from your services at a fixed interval and stores them as time series. A time series is one number tracked over time, with a timestamp for each value. PromQL is the query language that reads those numbers. Grafana is a dashboard tool that draws the query results as panels. A trace is the record of one request as it moves through several services.

Some terms come up again and again in this part.

- **Metric.** A named number, such as `gateway_requests_total`.
- **Label.** A key and value tag on a metric, such as `model="m1"`. Each label value creates its own series.
- **Series.** One metric with one set of label values.
- **Scrape.** One visit by Prometheus to a service to read its current numbers. The scrape interval is the time between visits, often 30 seconds.
- **Counter.** A number that only goes up, and goes back to zero when the process restarts.
- **Gauge.** A number that rises and falls, such as a queue length.
- **Histogram.** A set of counters that count how many requests finished at or under each size limit, called a bucket.
- le label. The label on a histogram bucket that says the upper limit, short for less than or equal to.
- **Range vector.** A set of samples over a time window, written with square brackets, such as `[5m]`.
- **Instant vector.** One value per series at one moment.
- **Quantile.** A value under which a stated share of requests fall. The 0.99 quantile, also called p99, is the value that 99 percent of requests beat.
- **Alert rule.** A query plus a condition that sends an alert when the condition holds.
- **Alertmanager.** The component that receives alerts and groups, routes, silences and inhibits them before a person is paged.
- **Recording rule.** A query that Prometheus runs on a schedule and saves as a new series.
- **Span and trace.** A span is one timed piece of work. A trace is a set of spans for one request.
- **Exemplar.** A sample attached to a metric that holds a trace ID, so a graph point can link to one trace.

A tiny example: `rate(gateway_requests_total[5m])` reads five minutes of samples and gives the per-second rate of requests. Each word in that query has a job, and the rest of this part explains the traps around each one.

### The core ideas

Picture a dashboard review where every panel on the wall hides one trap in its query. The ideas below are the traps, in the order you are likely to meet them while you read a screen out loud.

#### 1. Counters, resets and what rate really computes

Picture a deploy that goes out in the middle of the afternoon. The gateway pods restart, and the request counter on each one falls back to zero. A dashboard that subtracts this morning's counter from this evening's counter now shows a negative number of requests, and no user caused that.

A counter only goes up, except when a process restarts and it falls back to zero. Dashboards that subtract two counter values break at that moment, because the subtraction has no idea a restart happened. The Prometheus docs say `rate` adjusts automatically for breaks in monotonicity, such as counter resets after target restarts. Monotonicity is the plain word for only going up. So the function spots the drop and repairs it, and you do not have to write that repair yourself.

The `rate` function gives the per-second average increase over the range you pass. The docs say it extrapolates to the ends of that range. Think of the range as a ruler laid over the graph. `rate` draws a straight line through the samples inside the ruler and reads its slope, then stretches that line to reach both edges of the ruler. `increase` is the same maths multiplied by the number of seconds in the window. That is why `increase` over ten minutes often returns 1.11 for a counter that went up by exactly one. The stretching is a feature, and an equality check against a whole number will never match.

Take a counter that climbs by ten a minute and restarts at zero partway through the window. Subtracting its value from ten minutes earlier gives minus ten. The same counter through `increase` gives 88.9, which is the real work done once the reset is repaired. Read that pair slowly. The subtraction gets the sign wrong, and the `increase` answer is the work the service really did. Nothing in the data changed between the two queries. Only the function did.

**Never subtract counters yourself. Use `rate` or `increase`, and never compare the result with a whole number.**

#### 2. Aggregate after rate, never before

Your gateway runs as two pods behind one service, and a manager asks for the total request rate across the fleet. The quick answer feels natural. Two pods report a request counter. One restarts. You want the fleet rate. The tempting query sums the counters first and then asks for the rate of the sum.

Summing first throws away the reset. When pod A falls from 100 to 0 while pod B climbs by 100, the sum stays flat. In the sum, the drop in A and the climb in B cancel each other out, so the reset is invisible. The work pod A did before the restart is lost from the total. The docs say to take a `rate` first and then aggregate, so each pod's reset is repaired before anything is added together. In the exercise test the sum-first form reports 1.38 per second and the correct form reports 1.79.

The same order applies to ratios. The Prometheus recording-rule guide says to aggregate numerator and denominator separately and then divide. A ratio of two summed rates is correct. An average of ratios is not, because it gives every pod the same vote even when one pod served most of the traffic. The guide also says never to take the average of a ratio or an average of an average.

**Rate per series, sum by the labels you want to keep, then divide.**

#### 3. Histograms: keep le, then take the quantile once

Your p99 panel looks simple, but underneath it sits a set of counters called buckets. Think of a histogram as a row of boxes. Each box has an upper bound, and it counts every request that finished at or under that bound. The boxes are cumulative, so the box for a larger bound also holds everything the smaller boxes hold.

A latency histogram is a set of cumulative bucket counters, one per upper bound, with a label called `le`. The label stands for less than or equal to. The function `histogram_quantile` reads those buckets and interpolates inside the bucket that holds your quantile. Interpolate means estimate a value between the two bounds of that bucket. The function needs the `le` label to do that, because without it the function cannot tell one bucket from another.

Here is the trap in practice. A dashboard author wants a p99 for each model, so they write a sum that keeps the model label and drops everything else. The docs say that when you aggregate classic histograms, `le` has to be in the `by` clause. Write `sum by (le)` or `sum by (model, le)`. If you write plain `sum`, the label is gone and the function returns nothing. If you write `sum by (pod)`, you get nothing too, because `le` is dropped there as well. The exercise test confirms both return an empty result.

The next trap is averaging percentiles, and it is the one interviewers like best. A percentile of a pod says nothing about how many requests that pod served. Picture a busy pod next to a nearly idle one. In the test, pod A serves 1,000 requests per step and has a p99 of 0.95 seconds. Pod B serves ten and has a p99 of 1.99 seconds. The average of the two is 1.47. The p99 of all the requests together is 0.99 seconds. The busy pod dominates the truth, because most of the users sat on it. The average gives both pods equal weight, so a nearly idle pod drags the number up by half.

There is also a limit that no query fixes. The docs say the highest bucket must have an upper bound of `+Inf`, which means everything above the last named bound. A histogram with no observations returns `NaN`, which is the not-a-number value. So an empty histogram looks like a broken panel rather than a quiet one. The SLO topic in the observability material covers choosing bucket boundaries at your SLO limit, and that choice decides how precise the answer can be.

**Sum buckets by le across everything you want in the answer, take the quantile once, and never average quantiles.**

#### 4. Staleness, absent and silent alerts

Imagine a Tuesday night when one exporter stops reporting. An exporter is a small program that turns a system's numbers into metrics that Prometheus can read. The error panel goes blank, nobody is paged, and in the morning the team finds the errors were climbing the whole time. An alert never fires because the metric stopped existing. This is the quietest failure in monitoring, and it deserves more attention than the loud ones.

The docs say a series is marked stale when a scrape or rule evaluation no longer returns it, and that queries then return no value for it. Without a stale marker the lookback applies, five minutes by default. So a vanished series does not make a query return zero. It makes it return nothing. An alert on `errors > 0` cannot fire when the errors series is gone, because there is no value left to compare with the threshold.

The function `absent` returns a one-element vector when its argument is empty. The docs say it is useful when no series exists for a metric name and label combination. The trap is scope. `absent(up{job="vllm"})` fires only when every vllm target is gone. In the test, one of two pods disappears and `absent` returns nothing. The fix for partial loss is to count: `count(up{job="vllm"}) < 2`. The test returns 1 for that. The count sees the loss that `absent` cannot see, because `absent` only looks for total silence.

Two layers belong together. `up == 0` catches a target that exists but cannot be scraped. A count catches series that vanished. `absent` catches a total blackout. None of the three covers all the cases alone, so use them together.

**Pair every "no data" risk with a count or an absent alert, and test it by deleting the series.**

#### 5. Alert rules: for, flapping and keep_firing_for

Picture a queue that spikes for a few seconds every time a batch of requests lands. A person who gets paged for every spike will stop trusting the pager. An alert without a `for` clause becomes active on the first evaluation, as the docs say, so one noisy sample pages a person. A `for` clause holds the alert in the pending state until it has been active for the whole duration.

The opposite problem is flapping. When a metric hovers around the threshold, the alert resolves and fires again, and every flip sends a notification. The `keep_firing_for` clause tells Prometheus to keep the alert firing for a stated time after the condition was last met. The docs say it prevents flapping and false resolutions caused by data gaps.

The rules test in this part feeds queue depth with two short spikes and a long plateau. The alert without `for` fires at the first spike at minute two. The fixed alert stays quiet through both spikes, fires during the plateau, and keeps firing for three minutes after the queue drains. You can read the difference on the timeline. The first alert is a pager that rings for nothing, and the second one rings for the long problem and then stops cleanly.

A burn-rate alert from the SLO topic can skip `for` because its two windows already filter noise. Everything else should have one.

**Use for to ignore blips and keep_firing_for to stop flapping, and say why when you leave either out.**

#### 6. Cardinality: the cost behind every label

A new label named `request_id` ships on a Friday afternoon. By Monday Prometheus is out of memory. Cardinality means the number of distinct series. Every distinct value makes a new series, and a histogram makes many series per value. The label looked like one extra dimension. In fact it multiplied everything by the number of requests.

*Production Kubernetes*, in its chapter on observability, warns that overusing labels makes resource use untenable and points to the instrumentation guide. The arithmetic is the lesson. A histogram with 10 finite buckets has 13 series per label set, counting `+Inf`, `_sum` and `_count`. With 20 models and 1,000 tenants that is 260,000 series. Those counts are my assumed inputs, not a Nebius figure. A single request ID label multiplies that by the number of requests.

Keep user, request and prompt identifiers out of metric labels. They belong in logs and traces, where one line per request is the normal shape of the data. The pipeline architecture topic covers how a pipeline controls cardinality at scale, and the SLO topic covers the page-by-model, ticket-by-tenant split.

**Label metrics by things you can count on one hand, and put identifiers in traces.**

### Common mistakes and weak answers

Imagine the interviewer's notes at the end of the round. The same few marks show up on weak answers, and each one has a one-sentence fix that you can practise before the interview.

- Saying "I would average the p99s". Say you would merge buckets and take the quantile once, because an average of percentiles ignores how many requests stand behind each one.
- Using a window of one scrape interval. Say at least four, and name `$__rate_interval`, which does the arithmetic for you when the data source is set right.
- Alerting on `irate`. Say rate, and explain the missed burst that `irate` hides at the end of the window.
- Writing `absent` and calling the outage covered. Say it only covers a total blackout, and add a count for partial loss.
- Showing average KV cache usage alone. Say you show the maximum and the waiting queue beside it.
- Putting a request ID in a metric label. Say it belongs in the trace and the log, where one line per request is the right shape.
- Claiming Nebius uses a given monitoring stack. Say what is public and label the rest as your design.

### How it fails

In simple words, these are the PromQL, alerting and tracing failures that come up most often. Each row gives the symptom, the evidence that proves the cause, and the fix.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | p99 averaged across pods | Panel shows a calm p99 while users complain | Average of per-pod quantiles. The busy pod is outweighed by the idle one | Sum buckets by `le` and take the quantile once |
| 2 | Range too short for rate | Graph is empty while traffic flows | The range holds one sample at a 30 s scrape | Use at least four scrape intervals, such as `[2m]` |
| 3 | `irate` in an alert | Alert is quiet after a burst ended a minute ago | `irate` uses only the last two samples | Use `rate` over five minutes for alerts |
| 4 | Sum before rate | Fleet rate looks lower than the work done after a restart | A counter reset cancels out in the sum | Take `rate` per series, then `sum` |
| 5 | `le` dropped from the histogram sum | Quantile panel is empty | `histogram_quantile` has no buckets to read | Keep `le` in every `by` clause on bucket sums |
| 6 | `absent` used for partial loss | Half the fleet is gone and no alert fires | `absent` returns nothing while any series exists | Add a count of expected series and `up == 0` |
| 7 | Alert without `for` | Pages for every short spike | The alert is active on the first evaluation | Add `for` and `keep_firing_for` |
| 8 | Metric vanishes and the alert goes silent | Errors climbed all night and no alert fired | A stale series returns no value, and the query returns nothing | Alert on the count or on `up`, and test by deleting a series |
| 9 | Pager floods during one incident | Forty pages for one node failure | No grouping and no inhibition between the alerts | Group by cluster and model. Inhibit symptoms under the cause |
| 10 | Request ID as a metric label | Prometheus memory climbs until it fails | Each request creates a new series | Move identifiers to logs and traces. Keep labels to a few values |

## Console troubleshooting practice

In simple words, each case gives you a situation, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone. Say each step out loud, as you would in the round.

Cases 1 to 3 cover Terraform: an unexpected destroy, a stuck lock and drift. Case 4 covers PromQL. Cases 5 and 6 cover Kubernetes. Commands marked `(not run in the source)` were not run against a live system in the source material. Check their flags on your own system before you use them in the round.

#### Case 1: terraform plan shows an unexpected destroy

Situation: A pull request changes the GPU pool module. The CI job posts a plan with `Plan: 0 to add, 0 to change, 1 to destroy`. The destroy is on the pool `pool["gpu"]`. Nobody meant to remove the pool. The interviewer asks whether you would approve the merge.

What you check first:

1. Read the destroy line in full. Run `terraform plan -out=plan.bin` (not run in the source) and then `terraform show plan.bin` to read the saved plan. Find the resource address and the reason text, such as `delete_because_each_key`.
2. Compare the address in the plan with the code. Look for a key that was renamed or removed from the map that feeds `for_each`.
3. Look for a moved block. Run a search in the module folder for `moved` and check whether a block links the old address to the new one.
4. Check the lifecycle block. Confirm that `prevent_destroy` is still on the pool resource. A plan that destroys a guarded object should fail, so a plan that succeeds with a destroy means the guard was removed.
5. Run the plan risk checker if the pipeline has one, and read its exit code.

What the output tells you: A destroy with a reason of `delete_because_each_key` means the instance key is gone from the map. The address changed, so Terraform sees a delete and a create. If a moved block exists and points from the old key to the new key, the destroy line should have gone. If the destroy line is still there, the block is missing or points to the wrong address. If `prevent_destroy` is missing from the resource block, the guard was removed in this same change, and the review needs to focus on that line.

The fix: Do not approve the merge. Add a moved block from `pool["gpu"]` to the new key, or restore the original key. Run the plan again and require zero destroys on the pool before approval. If the destroy is wanted, a named approver must write the address into the allow list, and the change must be planned in a sandbox first. Do not apply from a fresh plan at merge time. Apply the saved plan that was reviewed.

<details><summary>Checkpoint: why does a renamed key look like a delete to Terraform?</summary>

The key is part of the resource address. Terraform tracks objects by address, so a new key is a new address with nothing linking it to the old one. Without a moved block, the old address is removed and the new one is created.

</details>

#### Case 2: state lock stuck

Situation: A CI run for the staging cluster fails with a message that the state is locked. The lock holder is a run from two hours ago. The runner that started it was restarted by the platform team last night. Two engineers are waiting. One asks if you can run force-unlock now.

What you check first:

1. Read the lock message in full. It names a lock ID, a who field, a created time and an operation. Copy the lock ID into your notes.
2. Check whether any run is still live. Look at the CI system for a running job on the same state path. Look at the runner list for a machine that still runs that job.
3. Check the backend settings. Confirm that locking is on in the backend block. For an S3-style backend that uses `use_lockfile`, confirm the flag is set.
4. Check the time. A lock held by a run that has been dead for hours is more likely to be a leftover than a live writer.
5. Check the CI job for a `-lock-timeout` setting. A job that waits with a timeout queues behind others and fails with a clear message, instead of hanging.

What the output tells you: A lock whose holder is a dead job, with no live run on the state path, is a leftover. A lock whose holder is still running is a live writer, and forcing it would let two runs write the state at once. A missing `-lock-timeout` explains a job that fails at once, while a wrong or missing lock setting means the backend may not lock at all, which is a bigger problem than this one lock.

The fix: If no run is live, use force-unlock with the lock ID from the message, for example `terraform force-unlock <LOCK_ID>` (not run in the source). Write down who ran it, why, and the lock ID, so the record shows the decision. Then run the plan and read it before any apply. If a run is live, wait for it or stop it through the CI system, and do not break its lock. Add `-lock-timeout` to the CI job so the next wait ends with a message and not a hang. Check the state afterwards with a plan, because a run that died in the middle of an apply can leave the state behind reality.

<details><summary>Checkpoint: what is the first thing to confirm before force-unlock?</summary>

That no run is live on the same state. Unlocking under a live run gives two writers. Confirm with the CI system and the runners, then use the lock ID from the message and record why.

</details>

#### Case 3: drift between state and reality

Situation: During an incident last week, an engineer scaled the GPU pool from the cloud console from four nodes to six. The incident is over. The scheduled plan job now shows a change to the pool, with `fixed_node_count` going back from six to four. The job exited with code 2. A teammate says to just apply and move on.

What you check first:

1. Read the plan diff. Run `terraform plan -detailed-exitcode` (not run in the source) and read the line for `fixed_node_count` and the other changed fields.
2. Check for changes outside Terraform. Run `terraform plan -refresh-only` (not run in the source). A refresh-only plan updates the state to the real world and proposes no resource changes. Read which values the refresh says changed.
3. Check the console change log or the audit log for the pool. Confirm who changed the count, when, and why.
4. Check the autoscaling and fixed count settings in the code. Confirm that the code does not already allow autoscaling that would change the count by itself.
5. Check whether the pool is in use by serving pods that rely on the six nodes.

What the output tells you: Exit code 2 means changes are present, and the diff shows the count that the code wants. A refresh-only run that shows the console value in state means the state is now behind reality, and the plan is correct about the code. The audit log tells you whether the console change was an emergency fix or a mistake. A serving pool with six nodes and load on them means the code is the problem, not the world.

The fix: Decide which side is right. If the six-node count is what the service needs, change the code to six, plan, read the result, and apply that. If four was correct and the console change was a temporary fix that should end, apply the code, but do it in a window that the service owner agrees to, and make sure the spare capacity is not needed during the change. Do not apply blind. Record the decision with the drift job ticket. For the long term, either move the count into code through a pipeline, or set the field so Terraform ignores changes made by the autoscaler, if the autoscaler owns it.

<details><summary>Checkpoint: what does exit code 2 from a detailed-exitcode plan mean?</summary>

It means the plan found changes between the code and the real world or the state. Exit code 0 means no changes and exit code 1 means an error. A scheduled drift job uses code 2 to open a ticket with the diff.

</details>

#### Case 4: PromQL for error rate and p99 latency

Situation: The interviewer gives you a dashboard for the gateway and asks for two panels. The first is the error rate across the fleet over five minutes. The second is p99 latency across the fleet. Both must be correct across all pods. The metric names are `gateway_errors_total`, `gateway_requests_total` and `req_seconds_bucket`, which are this chapter's own design names.

What you check first:

1. Write the error rate as a ratio of two summed rates, not a rate of a ratio. Start with `sum(rate(gateway_errors_total[5m]))` and `sum(rate(gateway_requests_total[5m]))`.
2. Divide the two sums: `sum(rate(gateway_errors_total[5m])) / sum(rate(gateway_requests_total[5m]))`.
3. For p99, keep `le` in the sum and take the quantile once: `histogram_quantile(0.99, sum by (le) (rate(req_seconds_bucket[5m])))`.
4. Check the range. At a 30 second scrape, `[5m]` gives about ten samples, which is above the four-sample floor.
5. Test both panels by reading the result on a quiet period and on a burst. A correct panel moves with the burst.

What the output tells you: A ratio near 0.002 with a burst that moves it to 0.25 means the error rate is working. A p99 result that is empty points to a missing `le` in the sum. A p99 that sits flat while a single pod is slow points to an average of quantiles somewhere in the query. A panel that is empty on a short range points to a range that holds too few samples.

The fix: Use the two queries in step 2 and 3, with the `by (le)` form for latency. Put the quantile on the summed buckets, not on each pod. Add a saturation panel next to any utilisation panel. For the alert on the error ratio, add `for: 5m` so one noisy sample does not page anyone. If you want a per-model split, add `by (model)` to both sums and keep `le` in the latency sum.

<details><summary>Checkpoint: why must the sum for latency keep le, and why is averaging per-pod p99 wrong?</summary>

`histogram_quantile` needs the `le` label to read the buckets. Without it the result is empty. An average of per-pod percentiles gives every pod the same weight, so a nearly idle pod can pull the number far from the true fleet percentile.

</details>

#### Case 5: a kubectl task with a crashing deployment

Situation: A deployment named `llm-server` in the `serving` namespace has been crashing since the last rollout. The task is to find why the pods keep restarting, and to report the cause and the fix. You have read access and can change the deployment after you have the evidence.

What you check first:

1. Find the pods and their status. Run `kubectl get pods -n serving -l app=llm-server` and read the STATUS and RESTARTS columns.
2. Read the reason in the pod. Run `kubectl describe pod <POD_NAME> -n serving` and read the Last State block and the Events table.
3. Read the logs of the previous container. Run `kubectl logs <POD_NAME> -n serving --previous`, because the current container may have just started.
4. Read the probes and the resources in the deployment. Run `kubectl get deployment llm-server -n serving -o yaml` and check `livenessProbe`, `readinessProbe`, `startupProbe` and `resources`.
5. Read the recent events in the namespace. Run `kubectl get events -n serving --sort-by=.lastTimestamp`.

What the output tells you: Last State with Reason OOMKilled and exit code 137 means a memory kill, so the memory limit or the usage is the problem. Events with Unhealthy and Killing and no OOMKilled mean a probe killed the container. The previous logs show how far the process got. If the logs stop during model loading and the liveness probe starts at a few seconds, the probe is too early for a slow loader. If the events say the image cannot be pulled, the crash is not in the process at all.

The fix: For a memory kill, check the usage against the limit and fix the limit, the leak, or the batch size, as in the CrashLoopBackOff drill. For a probe kill on a slow loader, add a startup probe sized to the measured load time and keep liveness strict after it. Change the deployment through the normal pipeline or with a reviewed manifest, not by editing the live object. After the change, watch the restart count for at least ten minutes. The restart count should stop climbing. If it climbs again, the cause is not fixed.

<details><summary>Checkpoint: what does Last State tell you that the current container status does not?</summary>

Last State shows how the previous container ended, with its reason and exit code. OOMKilled with exit code 137 points to memory. A liveness kill shows Unhealthy and Killing events without OOMKilled. The current status shows only the state of the new container.

</details>

#### Case 6: a failing rollout

Situation: An engineer updated the `llm-server` image to a new version. `kubectl rollout status deployment/llm-server -n serving` has been waiting for more than ten minutes. Some new pods are Running but not Ready. The old pods still serve traffic. The on-call asks for the cause and whether to roll back.

What you check first:

1. Read the rollout state. Run `kubectl rollout status deployment/llm-server -n serving` and note the message, such as waiting for rollout to finish.
2. Read the ReplicaSets. Run `kubectl get rs -n serving -l app=llm-server` to see how many new pods exist and how many are ready.
3. Read a new pod that is not Ready. Run `kubectl describe pod <NEW_POD> -n serving` and read the readiness probe line and the Events table.
4. Check the image name and tag in the deployment. Run `kubectl get deployment llm-server -n serving -o jsonpath='{.spec.template.spec.containers[0].image}'` (not run in the source).
5. Read the rollout history. Run `kubectl rollout history deployment/llm-server -n serving` to see the last working revision.

What the output tells you: New pods that are Running but not Ready mean the readiness probe fails, not that the container crashed. The describe output names the probe and the failure. If the new image is correct and the probe fails, the new version may be slower to start or may depend on a service that is not reachable. If the image tag is wrong, the events show a pull error. A rollout that waits with old pods still serving traffic is working as designed, because the deployment keeps old pods until new ones are Ready.

The fix: If the new version is broken and users are affected, roll back first, with `kubectl rollout undo deployment/llm-server -n serving` (not run in the source), and then find the cause with the rolled-back state still in place. If the image is right and the probe is too strict, add a startup probe or fix the readiness dependency, and roll forward through the pipeline. Check the rollout status again and confirm the old and new ReplicaSet counts move the right way. Do not delete the stuck pods by hand as the first step, because that hides the evidence and does not fix the probe.

<details><summary>Checkpoint: why does an old pod keep serving while the rollout waits?</summary>

A Deployment rollout keeps old pods until enough new pods are Ready. Running but not Ready is not enough to take traffic, so the old pods keep serving. That protects users while the new version is checked.

</details>
